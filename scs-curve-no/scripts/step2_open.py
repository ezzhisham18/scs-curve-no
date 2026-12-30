# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
step2_open.py — Delineation and vectorizing WITHOUT ArcGIS (numpy, pyflwdir, rasterio, shapely, pyshp).
Same stages, console messages and output files as step2_delineate_and_vectorize.py, but shapefiles only (no geodatabase).

Method: priority-flood depression filling (Wang & Liu, 2006); D8 steepest descent on the filled surface; the flooding order
gives the direction across flats. Areas and lengths can differ slightly from ArcGIS Pro, which resolves flats another way.
"""
import argparse
import json
import math
import os
import numpy as np
import rasterio
import rasterio.features
import shapefile
import pyflwdir
from rasterio.transform import Affine
from shapely.geometry import shape, mapping
from shapely.ops import unary_union
import geo
from classes import HSG_CODE_MAP, SNAP_TESTS_M, WC_TO_NRCS_LU, choose_snap
from scs_runoff import CN_TABLE

STEPS = [(0, 1, 1), (1, 1, 2), (1, 0, 4), (1, -1, 8), (0, -1, 16), (-1, -1, 32), (-1, 0, 64), (-1, 1, 128)]
D8_STEP = {c: (dr, dc) for dr, dc, c in STEPS}
NODATA = -9999.0


def write_shp(path, epsg, kind, fields, records):
    """kind 'point' | 'line' | 'polygon'; records: [(geometry, [values])]; polygons are shapely, lines are [[x, y], ...]."""
    base = os.path.splitext(path)[0]
    for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx", ".shp.xml"):  # the writer cannot replace old files
        if os.path.exists(base + ext):
            os.remove(base + ext)
    with shapefile.Writer(base, shapeType={"point": 1, "line": 3, "polygon": 5}[kind], encoding="utf-8") as w:
        for f in fields:
            w.field(*f)
        for g, vals in records:
            if kind == "point":
                w.point(*g)
            elif kind == "line":
                w.line([g])
            else:
                w.shape(mapping(g))
            w.record(*vals)
    with open(base + ".prj", "w", encoding="utf-8") as fh:
        fh.write(rasterio.crs.CRS.from_epsg(epsg).to_wkt(version="WKT1_ESRI"))
    with open(base + ".cpg", "w", encoding="utf-8") as fh:
        fh.write("UTF-8")


def polygons_of(arr, mask, gt):
    """{value: shapely polygon} for the masked cells of an integer grid."""
    parts = {}
    for g, v in rasterio.features.shapes(arr.astype("uint8"), mask=mask, connectivity=4, transform=Affine.from_gdal(*gt)):
        parts.setdefault(int(v), []).append(shape(g))
    return {v: unary_union(p) for v, p in parts.items()}


def flow_directions(dem, cell):
    """Filled DEM and ESRI D8 codes."""
    filled, flood = pyflwdir.dem.fill_depressions(dem.astype("float32"), nodata=NODATA)
    valid = dem != NODATA
    z = np.pad(np.where(valid, filled, np.nan).astype("float32"), 1, constant_values=np.nan)
    c = z[1:-1, 1:-1]
    best = np.zeros(dem.shape, "float32")
    code = np.zeros(dem.shape, "uint8")
    for dr, dc, k in STEPS:
        nb = z[1 + dr:1 + dr + dem.shape[0], 1 + dc:1 + dc + dem.shape[1]]
        drop = (c - nb) / np.float32(cell * (math.sqrt(2.0) if dr and dc else 1.0))
        better = drop > best  # False for NaN
        best[better] = drop[better]
        code[better] = k
    d8 = np.where(best > 0, code, flood).astype("uint8")
    d8[~valid] = 247
    return filled, d8


def stream_links(stream, order, d8, outlet):
    """[(Strahler order, [(row, col), ...])] from each stream head or junction down to the next junction or the outlet."""
    inflow = {}
    down = {}
    for r, c in zip(*np.where(stream)):
        r, c = int(r), int(c)
        if (r, c) == outlet:
            continue
        dr, dc = D8_STEP[int(d8[r, c])]
        t = (r + dr, c + dc)
        down[(r, c)] = t
        inflow[t] = inflow.get(t, 0) + 1
    links = []
    for start in down:
        if inflow.get(start, 0) == 1:
            continue  # inside a link
        path = [start]
        while path[-1] in down:
            path.append(down[path[-1]])
            if inflow.get(path[-1], 0) > 1:
                break
        links.append((int(order[start]), path))
    return links


def run_delineate(work_dir, snap_m):
    in_dir = os.path.join(work_dir, "Input_Data")
    with open(os.path.join(in_dir, "outlet_info.json"), encoding="utf-8") as fh:
        info = json.load(fh)
    epsg = int(info["utm_epsg"])
    ox, oy = geo.transform_points([(info["outlet_wgs84"]["lon"], info["outlet_wgs84"]["lat"])], 4326, epsg)[0]
    write_shp(os.path.join(in_dir, "Outlet_Raw.shp"), epsg, "point", [("Id", "N", 9)], [((ox, oy), [1])])

    dem, gt = geo.read_tif(os.path.join(in_dir, "DEM_Copernicus30m_UTM.tif"))
    dem = np.where(np.isfinite(dem) & (dem > -9000), dem, NODATA).astype("float32")
    cell, (nr, nc) = float(gt[1]), dem.shape
    print("Filling depressions and routing flow (open engine)...", flush=True)
    filled, d8 = flow_directions(dem, cell)
    flw = pyflwdir.from_array(d8, ftype="d8", transform=Affine.from_gdal(*gt), latlon=False)
    acc = flw.upstream_area("cell").astype("float64")
    acc[acc < 0] = 0

    r0, c0 = int((gt[3] - oy) / cell), int((ox - gt[0]) / cell)
    if not (0 <= r0 < nr and 0 <= c0 < nc):
        raise RuntimeError("The outlet lies outside the downloaded DEM.")

    def best_within(radius):
        k = int(math.ceil(radius / cell))
        r1, r2, c1, c2 = max(r0 - k, 0), min(r0 + k + 1, nr), max(c0 - k, 0), min(c0 + k + 1, nc)
        rr, cc = np.ogrid[r1:r2, c1:c2]
        win = np.where(np.hypot(rr - r0, cc - c0) * cell <= radius + 1e-6, acc[r1:r2, c1:c2], -1)
        i, j = np.unravel_index(int(win.argmax()), win.shape)
        return r1 + i, c1 + j, float(win[i, j])

    opts = {str(int(q)): round(best_within(q)[2] * cell * cell / 1e6, 3) for q in sorted(set(SNAP_TESTS_M) | ({float(snap_m)} if snap_m != "auto" else set()))}
    print("SNAP_OPTIONS_KM2=" + json.dumps(opts), flush=True)
    auto = snap_m == "auto"
    snap_m = choose_snap(opts) if auto else float(snap_m)
    print("SNAP_USED=" + json.dumps({"m": snap_m, "auto": auto, "area_km2": opts[str(int(snap_m))]}), flush=True)
    rs, cs, _ = best_within(snap_m)
    sx, sy = gt[0] + (cs + 0.5) * cell, gt[3] - (rs + 0.5) * cell
    write_shp(os.path.join(in_dir, "Outlet_Snapped.shp"), epsg, "point", [("Id", "N", 9)], [((sx, sy), [1])])

    basin = flw.basins(idxs=np.array([rs * nc + cs])) > 0
    rows, cols = np.where(basin)
    edge = 1000.0 / cell
    hit = {"w": cols.min() < edge, "e": nc - 1 - cols.max() < edge, "n": rows.min() < edge, "s": nr - 1 - rows.max() < edge}
    if any(hit.values()):
        b = info["dem_bbox_wgs84"]
        print("EDGE_HIT_EXPAND_BBOX=" + json.dumps([b["xmin"] - 0.45 * hit["w"], b["ymin"] - 0.45 * hit["s"], b["xmax"] + 0.45 * hit["e"], b["ymax"] + 0.45 * hit["n"]]), flush=True)
        return

    poly = polygons_of(basin.astype("uint8"), basin, gt)[1]
    write_shp(os.path.join(in_dir, "Catchment.shp"), epsg, "polygon", [("Id", "N", 9), ("Area_km2", "F", 18, 6)], [(poly, [1, poly.area / 1e6])])
    r1, r2, c1, c2 = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
    zc = np.where(basin, filled, np.nan)[r1:r2, c1:c2]
    geo.write_tif(os.path.join(in_dir, "DEM_Catchment_Clipped_UTM.tif"), np.where(np.isnan(zc), NODATA, zc).astype("float32"),
                  [gt[0] + c1 * cell, cell, 0.0, gt[3] - r1 * cell, 0.0, -cell], epsg, NODATA)

    area_m2 = float(basin.sum()) * cell * cell
    area_km2, perim_km = area_m2 / 1e6, poly.length / 1000.0
    ring = [p for g in (poly.geoms if poly.geom_type == "MultiPolygon" else [poly]) for p in g.exterior.coords]
    wgs = np.array(geo.transform_points(ring, epsg, 4326))
    cent = geo.transform_points([(poly.centroid.x, poly.centroid.y)], epsg, 4326)[0]
    h_min, h_max, h_mean = float(np.nanmin(zc)), float(np.nanmax(zc)), float(np.nanmean(zc, dtype="float64"))
    relief = h_max - h_min
    slp = geo.slope_percent(zc, cell, edge="centre")
    slope_mean = float(np.nanmean(np.where(np.isnan(zc), np.nan, slp)))

    # Longest flow path: the basin cell farthest from the outlet along D8 steps
    dist = np.where(basin, flw.stream_distance(unit="m"), -1.0)
    r, c = (int(v) for v in np.unravel_index(int(dist.argmax()), dist.shape))
    xy, dd, zz, cum = [], [], [], 0.0
    while True:
        xy.append([gt[0] + (c + 0.5) * cell, gt[3] - (r + 0.5) * cell])
        dd.append(cum)
        zz.append(float(filled[r, c]))
        if (r, c) == (rs, cs) or int(d8[r, c]) not in D8_STEP:
            break
        dr, dc = D8_STEP[int(d8[r, c])]
        cum += cell * (math.sqrt(2.0) if dr and dc else 1.0)
        r, c = r + dr, c + dc
    traced = dd[-1]
    L = traced + cell  # one cell more, to the edge of the outlet cell, as in the ArcGIS script
    Lk = L / 1000.0
    write_shp(os.path.join(in_dir, "Longest_Flow_Path.shp"), epsg, "line", [("Length_km", "F", 18, 4)], [(xy if len(xy) > 1 else xy * 2, [round(Lk, 4)])])

    s_rel = max(relief / L, 0.0001)
    s_lfp = max((zz[0] - zz[-1]) / max(traced, 1.0), 0.0001)
    z85, z10 = float(np.interp(0.15 * traced, dd, zz)), float(np.interp(0.90 * traced, dd, zz))
    s1085 = max((z85 - z10) / max(0.75 * traced, 1.0), 0.0001)
    kirpich = lambda s: 0.0195 * L ** 0.77 * s ** -0.385 / 60.0
    tc_k = kirpich(s_rel)

    cells = area_m2 / cell ** 2
    thr = int(max(150, min(2500, round(cells * 0.0005))))
    stream = basin & (acc - 1 >= thr)
    lengths, recs = {}, []
    if stream.any():
        order = flw.stream_order("strahler", mask=stream)
        for k, path in stream_links(stream, order, d8, (rs, cs)):
            pts = [[gt[0] + (q + 0.5) * cell, gt[3] - (p + 0.5) * cell] for p, q in path]
            ln = float(np.hypot(*np.diff(np.array(pts), axis=0).T).sum())
            lengths[k] = lengths.get(k, 0.0) + ln / 1000.0
            recs.append((pts, [k, round(ln / 1000.0, 4)]))
    if not recs:  # very small basin: keep the main path so that the maps still work
        recs, lengths = [(xy if len(xy) > 1 else xy * 2, [1, round(traced / 1000.0, 4)])], {1: traced / 1000.0}
    write_shp(os.path.join(in_dir, "Streams_Strahler.shp"), epsg, "line", [("grid_code", "N", 9), ("Length_km", "F", 18, 4)], recs)

    step = max(1, len(dd) // 400)
    pd_, pz = [round(v / 1000.0, 4) for v in dd[::step]], [round(v, 2) for v in zz[::step]]
    if pd_[-1] != round(traced / 1000.0, 4):
        pd_.append(round(traced / 1000.0, 4))
        pz.append(round(zz[-1], 2))
    morph = {
        "area_km2": round(area_km2, 4), "area_m2": round(area_m2, 1), "perimeter_km": round(perim_km, 3),
        "elev_min_m": round(h_min, 2), "elev_max_m": round(h_max, 2), "elev_mean_m": round(h_mean, 2), "relief_m": round(relief, 2),
        "mean_basin_slope_pct": round(slope_mean, 2), "longest_flow_path_m": round(L, 1), "longest_flow_path_km": round(Lk, 3),
        "channel_slope_mm": round(s_rel, 6), "channel_slope_pct": round(s_rel * 100.0, 4),
        "tc_kirpich_min": round(tc_k * 60.0, 2), "tc_kirpich_hr": round(tc_k, 4),
        "tc_usbr_hr": round((0.87075 * Lk ** 3 / max(relief, 1.0)) ** 0.385, 4),
        "tc_kirpich_lfp_hr": round(kirpich(s_lfp), 4), "tc_kirpich_1085_hr": round(kirpich(s1085), 4),
        "tc_giandotti_hr": round((4.0 * math.sqrt(area_km2) + 1.5 * Lk) / (0.8 * math.sqrt(max(h_mean - h_min, 1.0))), 4),
    }
    out = {
        "engine": "open", "basin_display_name": info["basin_display_name"], "basin_slug": info["basin_slug"], "utm_epsg": epsg,
        "utm_crs_name": info["utm_crs_name"], "outlet_wgs84": info["outlet_wgs84"], "outlet_raw_utm": {"x": round(ox, 2), "y": round(oy, 2)},
        "outlet_snapped_utm": {"x": round(sx, 2), "y": round(sy, 2), "snap_shift_m": round(math.hypot(sx - ox, sy - oy), 2)},
        "centroid_wgs84": {"lon": round(cent[0], 6), "lat": round(cent[1], 6)},
        "catchment_bbox_wgs84": {"xmin": round(float(wgs[:, 0].min()), 5), "ymin": round(float(wgs[:, 1].min()), 5),
                                 "xmax": round(float(wgs[:, 0].max()), 5), "ymax": round(float(wgs[:, 1].max()), 5)},
        "morphometry": morph,
    }
    with open(os.path.join(in_dir, "catchment_morphometry.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    lengths = {str(k): round(v, 3) for k, v in sorted(lengths.items())}
    with open(os.path.join(in_dir, "lfp_and_streams_summary.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "traced_length_m": round(traced, 1), "traced_length_km": round(traced / 1000.0, 3), "n_vertices": len(xy),
            "divide_elev_m": round(zz[0], 2), "outlet_elev_m": round(zz[-1], 2), "lfp_overall_slope_mm": round(s_lfp, 6),
            "lfp_overall_slope_pct": round(s_lfp * 100.0, 4), "z_85_m": round(z85, 2), "z_10_m": round(z10, 2), "slope_10_85_mm": round(s1085, 6),
            "slope_10_85_pct": round(s1085 * 100.0, 4), "stream_threshold_cells": thr, "stream_threshold_km2": round(thr * cell * cell / 1e6, 3),
            "strahler_lengths_km": lengths, "total_stream_length_km": round(sum(lengths.values()), 3), "profile_dist_km": pd_, "profile_elev_m": pz}, fh, indent=2)
    print("DELINEATION_SUCCESS=" + json.dumps(morph), flush=True)


def run_vectorize(work_dir):
    """Land-use and soil polygons, and the area of every land-use / soil combination on the DEM grid."""
    in_dir = os.path.join(work_dir, "Input_Data")
    mp = os.path.join(in_dir, "catchment_morphometry.json")
    with open(mp, encoding="utf-8") as fh:
        meta = json.load(fh)
    epsg = int(meta["utm_epsg"])
    z, gt = geo.read_tif(os.path.join(in_dir, "DEM_Catchment_Clipped_UTM.tif"))
    basin, cell, (h, w) = z > -9000, float(gt[1]), z.shape
    box = [gt[0], gt[3] - h * cell, gt[0] + w * cell, gt[3]]
    lu = geo.warp(os.path.join(in_dir, "LULC_WorldCover_UTM.tif"), epsg, box, size=(w, h), method="nearest", dtype="uint8", nodata=0)[0]
    so = geo.warp(os.path.join(in_dir, "Soil_HSG_250m_UTM.tif"), epsg, box, size=(w, h), method="nearest", dtype="uint8", nodata=0)[0]
    names = list(CN_TABLE)
    cls = np.full(lu.shape, names.index("Bare soil / desert") + 1, "uint8")
    for code, nm in WC_TO_NRCS_LU.items():
        cls[lu == code] = names.index(nm) + 1
    grp = np.where((so >= 1) & (so <= 4), so, 4).astype("uint8")
    unit = cell * cell / 1e6
    lu_km2 = {names[v - 1]: round(float((cls[basin] == v).sum()) * unit, 4) for v in np.unique(cls[basin])}
    so_km2 = {HSG_CODE_MAP[int(v)]: round(float((grp[basin] == v).sum()) * unit, 4) for v in np.unique(grp[basin])}
    combos = []
    for a in np.unique(cls[basin]):
        for b in np.unique(grp[basin]):
            n = int(((cls == a) & (grp == b) & basin).sum())
            if n:
                combos.append({"LU": names[a - 1], "HSG": HSG_CODE_MAP[int(b)], "area_m2": n * cell * cell})
    with open(os.path.join(in_dir, "cn_overlay.json"), "w", encoding="utf-8") as fh:
        json.dump(combos, fh, indent=2)
    write_shp(os.path.join(in_dir, "LandUse.shp"), epsg, "polygon", [("LU", "C", 40)], [(g, [names[v - 1]]) for v, g in polygons_of(cls, basin, gt).items()])
    write_shp(os.path.join(in_dir, "Soil.shp"), epsg, "polygon", [("HSG", "C", 10)], [(g, [HSG_CODE_MAP[v]]) for v, g in polygons_of(grp, basin, gt).items()])
    meta["land_use_km2"], meta["soil_hsg_km2"] = lu_km2, so_km2
    with open(mp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    print("VECTORIZE_SUCCESS=" + json.dumps({"land_use_km2": lu_km2, "soil_hsg_km2": so_km2}), flush=True)


def main():
    ap = argparse.ArgumentParser(description="Delineate the catchment and map land use and soil without ArcGIS.")
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--stage", choices=["delineate", "vectorize"], required=True)
    ap.add_argument("--snap-m", default="auto", help="Snapping distance in metres, or auto")
    a = ap.parse_args()
    run_delineate(a.work_dir, a.snap_m) if a.stage == "delineate" else run_vectorize(a.work_dir)


if __name__ == "__main__":
    main()
