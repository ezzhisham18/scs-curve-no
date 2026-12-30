# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
step2_delineate_and_vectorize.py — Pure ArcPy Spatial Analyst Pipeline (No osgeo.gdal Import)
Stages:
  --stage delineate : Fills DEM, computes FlowDirection & FlowAccumulation, inspects radial snap distances
                      to snap outlet to main channel, delineates Watershed, checks boundary safety (prints
                      EXPAND_BBOX JSON if watershed touches within 1 km of DEM boundary), extracts Strahler
                      stream orders, traces D8 Longest Hydraulic Flow Path vertex-by-vertex, and computes
                      full morphometry + multi-method Time of Concentration (Tc).
  --stage vectorize : Vectorizes & clips ESA WorldCover LULC and ISRIC SoilGrids HSG rasters into Inputs.gdb
                      and standalone shapefiles with attributes LU and HSG read by scs_runoff.py.
"""
import argparse
import json
import math
import os
import numpy as np
import arcpy
from classes import HSG_CODE_MAP, SNAP_TESTS_M, WC_TO_NRCS_LU, choose_snap
from arcpy.sa import (
    Fill, FlowDirection, FlowAccumulation, SnapPourPoint,
    Watershed, FlowLength, Slope, Con, StreamOrder, StreamToFeature, ExtractByMask
)

arcpy.env.overwriteOutput = True
arcpy.CheckOutExtension("Spatial")

# D8 direction codes in ArcGIS FlowDirection: 1=E, 2=SE, 4=S, 8=SW, 16=W, 32=NW, 64=N, 128=NE
D8_STEP = {
    1: (0, 1), 2: (1, 1), 4: (1, 0), 8: (1, -1),
    16: (0, -1), 32: (-1, -1), 64: (-1, 0), 128: (-1, 1),
}


def ensure_gdb(in_dir: str) -> str:
    gdb = os.path.join(in_dir, "Inputs.gdb")
    if not arcpy.Exists(gdb):
        arcpy.management.CreateFileGDB(in_dir, "Inputs.gdb")
    return gdb


def run_delineate(work_dir: str, snap_m):
    in_dir = os.path.join(work_dir, "Input_Data")
    gdb = ensure_gdb(in_dir)
    with open(os.path.join(in_dir, "outlet_info.json"), "r", encoding="utf-8") as fh:
        info = json.load(fh)

    utm_epsg = int(info["utm_epsg"])
    sr_wgs = arcpy.SpatialReference(4326)
    sr_utm = arcpy.SpatialReference(utm_epsg)
    dem_tif = os.path.join(in_dir, "DEM_Copernicus30m_UTM.tif")

    # Project raw outlet point to UTM
    lon, lat = info["outlet_wgs84"]["lon"], info["outlet_wgs84"]["lat"]
    pt_utm = arcpy.PointGeometry(arcpy.Point(lon, lat), sr_wgs).projectAs(sr_utm)
    ox, oy = pt_utm.firstPoint.X, pt_utm.firstPoint.Y

    outlet_raw_fc = os.path.join(gdb, "Outlet_Raw")
    arcpy.management.CreateFeatureclass(gdb, "Outlet_Raw", "POINT", spatial_reference=sr_utm)
    with arcpy.da.InsertCursor(outlet_raw_fc, ["SHAPE@XY"]) as cur:
        cur.insertRow([(ox, oy)])
    arcpy.conversion.FeatureClassToShapefile(outlet_raw_fc, in_dir)

    print("Running Fill, FlowDirection, FlowAccumulation...", flush=True)
    dem_ras = arcpy.Raster(dem_tif)
    cell_m = float(dem_ras.meanCellWidth)
    dem_ext = dem_ras.extent

    filled = Fill(dem_ras)
    fdir = FlowDirection(filled, "NORMAL")
    facc = FlowAccumulation(fdir, "", "FLOAT")

    # Drainage area reached at several snap distances, to judge whether --snap-m finds the intended channel
    auto = snap_m == "auto"
    tests = sorted(set(SNAP_TESTS_M) | (set() if auto else {float(snap_m)}))
    k = int(math.ceil(max(tests) / cell_m)) + 1
    c0, r0 = int((ox - dem_ext.XMin) / cell_m), int((dem_ext.YMax - oy) / cell_m)
    c1, r1 = max(c0 - k, 0), max(r0 - k, 0)
    r2 = min(r0 + k + 1, dem_ras.height)
    win = arcpy.RasterToNumPyArray(facc, arcpy.Point(dem_ext.XMin + c1 * cell_m, dem_ext.YMax - r2 * cell_m), min(c0 + k + 1, dem_ras.width) - c1, r2 - r1, nodata_to_value=0)
    ii, jj = np.ogrid[r1:r1 + win.shape[0], c1:c1 + win.shape[1]]
    away = np.hypot(ii - r0, jj - c0) * cell_m
    opts = {str(int(q)): round(float(np.where(away <= q, win, 0).max() + 1) * cell_m ** 2 / 1e6, 3) for q in tests}
    snap_radius_m = choose_snap(opts) if auto else float(snap_m)
    print("SNAP_OPTIONS_KM2=" + json.dumps(opts), flush=True)
    print("SNAP_USED=" + json.dumps({"m": snap_radius_m, "auto": auto, "area_km2": opts[str(int(snap_radius_m))]}), flush=True)

    # Snap pour point to highest-accumulation channel cell within snap_radius_m
    snapped_ras = SnapPourPoint(outlet_raw_fc, facc, snap_radius_m)
    outlet_snap_fc = os.path.join(gdb, "Outlet_Snapped")
    arcpy.conversion.RasterToPoint(snapped_ras, outlet_snap_fc, "VALUE")
    arcpy.conversion.FeatureClassToShapefile(outlet_snap_fc, in_dir)

    with arcpy.da.SearchCursor(outlet_snap_fc, ["SHAPE@XY"]) as cur:
        sx, sy = next(cur)[0]
    snap_shift_m = math.hypot(sx - ox, sy - oy)

    ws_ras = Watershed(fdir, snapped_ras)
    catch_raw = os.path.join(gdb, "_Catch_Raw")
    arcpy.conversion.RasterToPolygon(ws_ras, catch_raw, "NO_SIMPLIFY", "VALUE")
    catch_fc = os.path.join(gdb, "Catchment")
    arcpy.management.Dissolve(catch_raw, catch_fc)
    arcpy.management.Delete(catch_raw)

    # Check if catchment hits within 1,000 m of DEM boundary
    c_ext = arcpy.Describe(catch_fc).extent
    margin_m = 1000.0
    hit_w = (c_ext.XMin - dem_ext.XMin) < margin_m
    hit_e = (dem_ext.XMax - c_ext.XMax) < margin_m
    hit_s = (c_ext.YMin - dem_ext.YMin) < margin_m
    hit_n = (dem_ext.YMax - c_ext.YMax) < margin_m

    if any([hit_w, hit_e, hit_s, hit_n]):
        db = info["dem_bbox_wgs84"]
        new_bbox = [
            db["xmin"] - (0.45 if hit_w else 0.0),
            db["ymin"] - (0.45 if hit_s else 0.0),
            db["xmax"] + (0.45 if hit_e else 0.0),
            db["ymax"] + (0.45 if hit_n else 0.0),
        ]
        print("EDGE_HIT_EXPAND_BBOX=" + json.dumps(new_bbox), flush=True)
        return

    arcpy.conversion.FeatureClassToShapefile(catch_fc, in_dir)

    # Save clipped conditioned rasters inside catchment
    filled_clip = ExtractByMask(filled, catch_fc)
    fdir_clip = ExtractByMask(fdir, catch_fc)
    facc_clip = ExtractByMask(facc, catch_fc)
    filled_clip.save(os.path.join(gdb, "DEM_Catchment_Filled"))
    arcpy.management.CopyRaster(os.path.join(gdb, "DEM_Catchment_Filled"),
                                os.path.join(in_dir, "DEM_Catchment_Clipped_UTM.tif"))

    with arcpy.da.SearchCursor(catch_fc, ["SHAPE@"]) as cur:
        c_geom = next(cur)[0]
    area_m2 = float(c_geom.area)
    area_km2 = area_m2 / 1e6
    perim_km = float(c_geom.length) / 1000.0
    cent_wgs = arcpy.PointGeometry(c_geom.centroid, sr_utm).projectAs(sr_wgs).firstPoint
    ext_wgs = c_geom.projectAs(sr_wgs).extent

    # Elevation & slope stats
    dem_arr = arcpy.RasterToNumPyArray(filled_clip, nodata_to_value=np.nan)
    valid_z = dem_arr[~np.isnan(dem_arr)]
    h_min = float(np.min(valid_z))
    h_max = float(np.max(valid_z))
    h_mean = float(np.mean(valid_z))
    relief_m = h_max - h_min

    slp_ras = Slope(filled_clip, "PERCENT_RISE")
    slp_arr = arcpy.RasterToNumPyArray(slp_ras, nodata_to_value=np.nan)
    mean_basin_slope_pct = float(np.nanmean(slp_arr))

    # Downstream FlowLength & Traced D8 Longest Hydraulic Flow Path
    flen_down = FlowLength(fdir_clip, "DOWNSTREAM")
    flen_arr = arcpy.RasterToNumPyArray(flen_down, nodata_to_value=-1.0)
    fdir_arr = arcpy.RasterToNumPyArray(fdir_clip, nodata_to_value=0)
    z_arr = arcpy.RasterToNumPyArray(filled_clip, nodata_to_value=np.nan)

    r_start, c_start = np.unravel_index(int(np.argmax(flen_arr)), flen_arr.shape)
    max_flen_m = float(flen_arr[r_start, c_start]) + cell_m

    ext_c = filled_clip.extent
    x_ul, y_ul = ext_c.XMin, ext_c.YMax
    nrows, ncols = fdir_arr.shape

    pts_xy = []
    dists_m = []
    elevs_m = []
    cum_d = 0.0
    rr, cc = int(r_start), int(c_start)
    visited = set()
    while 0 <= rr < nrows and 0 <= cc < ncols and (rr, cc) not in visited:
        visited.add((rr, cc))
        zv = float(z_arr[rr, cc])
        if math.isnan(zv):
            break
        px = x_ul + (cc + 0.5) * cell_m
        py = y_ul - (rr + 0.5) * cell_m
        pts_xy.append((px, py))
        dists_m.append(cum_d)
        elevs_m.append(zv)
        code = int(fdir_arr[rr, cc])
        if code not in D8_STEP:
            break
        dr, dc = D8_STEP[code]
        cum_d += cell_m * (math.sqrt(2.0) if (dr != 0 and dc != 0) else 1.0)
        rr += dr
        cc += dc

    traced_len_m = dists_m[-1] if dists_m else max_flen_m
    L_m = max(max_flen_m, traced_len_m)
    L_km = L_m / 1000.0

    # Save Longest_Flow_Path feature class & shapefile
    lfp_fc = os.path.join(gdb, "Longest_Flow_Path")
    if arcpy.Exists(lfp_fc):
        arcpy.management.Delete(lfp_fc)
    arcpy.management.CreateFeatureclass(gdb, "Longest_Flow_Path", "POLYLINE", spatial_reference=sr_utm)
    arcpy.management.AddField(lfp_fc, "Length_km", "DOUBLE")
    arr_pts = arcpy.Array([arcpy.Point(x, y) for x, y in pts_xy])
    pline = arcpy.Polyline(arr_pts, sr_utm)
    with arcpy.da.InsertCursor(lfp_fc, ["SHAPE@", "Length_km"]) as cur:
        cur.insertRow([pline, round(L_km, 4)])
    arcpy.conversion.FeatureClassToShapefile(lfp_fc, in_dir)

    # Slopes & Multi-method Tc
    s_relief = max(relief_m / L_m, 0.0001)
    z_div, z_out = elevs_m[0], elevs_m[-1]
    s_lfp = max((z_div - z_out) / max(traced_len_m, 1.0), 0.0001)

    d_arr = np.array(dists_m)
    e_arr = np.array(elevs_m)
    # Distance from outlet = traced_len_m - d_arr; 10% and 85% from outlet = 90% and 15% from divide
    z_85_from_out = float(np.interp(0.15 * traced_len_m, d_arr, e_arr))
    z_10_from_out = float(np.interp(0.90 * traced_len_m, d_arr, e_arr))
    s_10_85 = max((z_85_from_out - z_10_from_out) / max(0.75 * traced_len_m, 1.0), 0.0001)

    tc_kirpich_min = 0.0195 * (L_m ** 0.77) * (s_relief ** -0.385)
    tc_kirpich_hr = tc_kirpich_min / 60.0
    tc_usbr_hr = ((0.87075 * (L_km ** 3)) / max(relief_m, 1.0)) ** 0.385
    tc_lfp_hr = (0.0195 * (L_m ** 0.77) * (s_lfp ** -0.385)) / 60.0
    tc_1085_hr = (0.0195 * (L_m ** 0.77) * (s_10_85 ** -0.385)) / 60.0
    tc_giandotti_hr = (4.0 * math.sqrt(area_km2) + 1.5 * L_km) / (0.8 * math.sqrt(max(h_mean - h_min, 1.0)))

    # Strahler Stream Network (adaptive threshold ~0.05% of basin cells, clamped between 150 and 2500 cells)
    total_cells = area_m2 / (cell_m * cell_m)
    thresh_cells = int(max(150, min(2500, round(total_cells * 0.0005))))
    thresh_km2 = round(thresh_cells * cell_m * cell_m / 1e6, 3)

    stream_bin = Con(facc_clip >= thresh_cells, 1)
    s_order = StreamOrder(stream_bin, fdir_clip, "STRAHLER")
    streams_fc = os.path.join(gdb, "Streams_Strahler")
    if arcpy.Exists(streams_fc):
        arcpy.management.Delete(streams_fc)
    StreamToFeature(s_order, fdir_clip, streams_fc, "SIMPLIFY")
    arcpy.conversion.FeatureClassToShapefile(streams_fc, in_dir)

    strahler_km = {}
    with arcpy.da.SearchCursor(streams_fc, ["grid_code", "SHAPE@LENGTH"]) as cur:
        for gc, slen in cur:
            k = str(int(gc))
            strahler_km[k] = strahler_km.get(k, 0.0) + float(slen) / 1000.0
    strahler_km = {k: round(v, 3) for k, v in sorted(strahler_km.items(), key=lambda x: int(x[0]))}
    tot_stream_km = round(sum(strahler_km.values()), 3)

    # Downsample profile to ~400 points for lightweight JSON storage
    step_idx = max(1, len(dists_m) // 400)
    prof_d_km = [round(dists_m[i] / 1000.0, 4) for i in range(0, len(dists_m), step_idx)]
    prof_z_m = [round(elevs_m[i], 2) for i in range(0, len(elevs_m), step_idx)]
    if prof_d_km[-1] != round(traced_len_m / 1000.0, 4):
        prof_d_km.append(round(traced_len_m / 1000.0, 4))
        prof_z_m.append(round(elevs_m[-1], 2))

    morph_json = {
        "engine": "arcgis",
        "basin_display_name": info["basin_display_name"],
        "basin_slug": info["basin_slug"],
        "utm_epsg": utm_epsg,
        "utm_crs_name": info["utm_crs_name"],
        "outlet_wgs84": info["outlet_wgs84"],
        "outlet_raw_utm": {"x": round(ox, 2), "y": round(oy, 2)},
        "outlet_snapped_utm": {"x": round(sx, 2), "y": round(sy, 2), "snap_shift_m": round(snap_shift_m, 2)},
        "centroid_wgs84": {"lon": round(cent_wgs.X, 6), "lat": round(cent_wgs.Y, 6)},
        "catchment_bbox_wgs84": {
            "xmin": round(ext_wgs.XMin, 5), "ymin": round(ext_wgs.YMin, 5),
            "xmax": round(ext_wgs.XMax, 5), "ymax": round(ext_wgs.YMax, 5),
        },
        "morphometry": {
            "area_km2": round(area_km2, 4),
            "area_m2": round(area_m2, 1),
            "perimeter_km": round(perim_km, 3),
            "elev_min_m": round(h_min, 2),
            "elev_max_m": round(h_max, 2),
            "elev_mean_m": round(h_mean, 2),
            "relief_m": round(relief_m, 2),
            "mean_basin_slope_pct": round(mean_basin_slope_pct, 2),
            "longest_flow_path_m": round(L_m, 1),
            "longest_flow_path_km": round(L_km, 3),
            "channel_slope_mm": round(s_relief, 6),
            "channel_slope_pct": round(s_relief * 100.0, 4),
            "tc_kirpich_min": round(tc_kirpich_min, 2),
            "tc_kirpich_hr": round(tc_kirpich_hr, 4),
            "tc_usbr_hr": round(tc_usbr_hr, 4),
            "tc_kirpich_lfp_hr": round(tc_lfp_hr, 4),
            "tc_kirpich_1085_hr": round(tc_1085_hr, 4),
            "tc_giandotti_hr": round(tc_giandotti_hr, 4),
        },
    }
    with open(os.path.join(in_dir, "catchment_morphometry.json"), "w", encoding="utf-8") as fh:
        json.dump(morph_json, fh, indent=2)

    lfp_json = {
        "traced_length_m": round(traced_len_m, 1),
        "traced_length_km": round(traced_len_m / 1000.0, 3),
        "n_vertices": len(pts_xy),
        "divide_elev_m": round(z_div, 2),
        "outlet_elev_m": round(z_out, 2),
        "lfp_overall_slope_mm": round(s_lfp, 6),
        "lfp_overall_slope_pct": round(s_lfp * 100.0, 4),
        "z_85_m": round(z_85_from_out, 2),
        "z_10_m": round(z_10_from_out, 2),
        "slope_10_85_mm": round(s_10_85, 6),
        "slope_10_85_pct": round(s_10_85 * 100.0, 4),
        "stream_threshold_cells": thresh_cells,
        "stream_threshold_km2": thresh_km2,
        "strahler_lengths_km": strahler_km,
        "total_stream_length_km": tot_stream_km,
        "profile_dist_km": prof_d_km,
        "profile_elev_m": prof_z_m,
    }
    with open(os.path.join(in_dir, "lfp_and_streams_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(lfp_json, fh, indent=2)

    print("DELINEATION_SUCCESS=" + json.dumps(morph_json["morphometry"]), flush=True)


def run_vectorize(work_dir: str):
    in_dir = os.path.join(work_dir, "Input_Data")
    gdb = ensure_gdb(in_dir)
    catch_fc = os.path.join(gdb, "Catchment")

    # 1. Vectorize LandUse
    lulc_tif = os.path.join(in_dir, "LULC_WorldCover_UTM.tif")
    lu_raw = os.path.join(gdb, "_LU_Raw")
    lu_clip = os.path.join(gdb, "_LU_Clip")
    lu_fc = os.path.join(gdb, "LandUse")
    arcpy.conversion.RasterToPolygon(lulc_tif, lu_raw, "SIMPLIFY", "Value")
    arcpy.analysis.Clip(lu_raw, catch_fc, lu_clip)
    arcpy.management.AddField(lu_clip, "LU", "TEXT", field_length=40)
    with arcpy.da.UpdateCursor(lu_clip, ["gridcode", "LU"]) as cur:
        for gc, _ in cur:
            cur.updateRow([gc, WC_TO_NRCS_LU.get(int(gc), "Bare soil / desert")])
    arcpy.management.Dissolve(lu_clip, lu_fc, ["LU"])
    arcpy.management.Delete(lu_raw)
    arcpy.management.Delete(lu_clip)
    arcpy.conversion.FeatureClassToShapefile(lu_fc, in_dir)

    lu_areas = {}
    with arcpy.da.SearchCursor(lu_fc, ["LU", "SHAPE@AREA"]) as cur:
        for nm, ar in cur:
            lu_areas[nm] = round(float(ar) / 1e6, 4)

    # 2. Vectorize Soil HSG
    hsg_tif = os.path.join(in_dir, "Soil_HSG_250m_UTM.tif")
    so_raw = os.path.join(gdb, "_Soil_Raw")
    so_clip = os.path.join(gdb, "_Soil_Clip")
    so_fc = os.path.join(gdb, "Soil")
    arcpy.conversion.RasterToPolygon(hsg_tif, so_raw, "SIMPLIFY", "Value")
    arcpy.analysis.Clip(so_raw, catch_fc, so_clip)
    arcpy.management.AddField(so_clip, "HSG", "TEXT", field_length=10)
    with arcpy.da.UpdateCursor(so_clip, ["gridcode", "HSG"]) as cur:
        for gc, _ in cur:
            cur.updateRow([gc, HSG_CODE_MAP.get(int(gc), "D")])
    arcpy.management.Dissolve(so_clip, so_fc, ["HSG"])
    arcpy.management.Delete(so_raw)
    arcpy.management.Delete(so_clip)
    arcpy.conversion.FeatureClassToShapefile(so_fc, in_dir)

    hsg_areas = {}
    with arcpy.da.SearchCursor(so_fc, ["HSG", "SHAPE@AREA"]) as cur:
        for nm, ar in cur:
            hsg_areas[nm] = round(float(ar) / 1e6, 4)

    with open(os.path.join(in_dir, "catchment_morphometry.json"), "r", encoding="utf-8") as fh:
        cmeta = json.load(fh)
    cmeta["land_use_km2"] = lu_areas
    cmeta["soil_hsg_km2"] = hsg_areas
    with open(os.path.join(in_dir, "catchment_morphometry.json"), "w", encoding="utf-8") as fh:
        json.dump(cmeta, fh, indent=2)

    print("VECTORIZE_SUCCESS=" + json.dumps({"land_use_km2": lu_areas, "soil_hsg_km2": hsg_areas}), flush=True)


def main():
    ap = argparse.ArgumentParser(description="Delineate catchment & vectorize LULC/Soil HSG in ArcGIS Pro.")
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--stage", choices=["delineate", "vectorize"], required=True)
    ap.add_argument("--snap-m", default="auto", help="Snapping distance in metres, or auto")
    args = ap.parse_args()

    if args.stage == "delineate":
        run_delineate(args.work_dir, args.snap_m)
    else:
        run_vectorize(args.work_dir)


if __name__ == "__main__":
    main()
