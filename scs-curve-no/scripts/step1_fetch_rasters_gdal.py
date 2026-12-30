# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
step1_fetch_rasters_gdal.py — Pure GDAL/OSR Global Raster Downloader (No ArcPy DLL Conflict)
Stages:
  --stage dem       : Downloads & mosaics Copernicus GLO-30 (30 m) DEM tiles around outlet (or custom --bbox)
                      and projects to the auto-detected metric UTM CRS (30 m bilinear).
  --stage lulc_soil : Downloads & mosaics ESA WorldCover 10 m v200 tiles (3x3 deg tiles) + ISRIC SoilGrids v2.0
                      (250 m clay & sand 0-5cm & 15-30cm) + DEM terrain slope to classify NRCS Soil HSG (A/B/C/D)
                      over the delineated catchment bounding box.
  --stage imagery   : Downloads one Esri World Imagery satellite picture of the delineated catchment, already in the
                      project UTM CRS, for the location map (Fig1). Run after step2 --stage delineate.
"""
import argparse
import json
import math
import os
import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
gdal.SetConfigOption("GDAL_HTTP_MULTIPLEX", "YES")
gdal.SetConfigOption("CPL_VSIL_CURL_CACHE_SIZE", "200000000")


def wgs84_bbox_to_utm_bounds(min_lon, min_lat, max_lon, max_lat, utm_epsg, snap_m, pad_m=0.0):
    s_srs = osr.SpatialReference()
    s_srs.ImportFromEPSG(4326)
    s_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    t_srs = osr.SpatialReference()
    t_srs.ImportFromEPSG(utm_epsg)
    t_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    ct = osr.CoordinateTransformation(s_srs, t_srs)

    pts = [
        ct.TransformPoint(min_lon, min_lat),
        ct.TransformPoint(min_lon, max_lat),
        ct.TransformPoint(max_lon, min_lat),
        ct.TransformPoint(max_lon, max_lat),
    ]
    xmin = math.floor(min(p[0] for p in pts) / snap_m) * snap_m - pad_m
    ymin = math.floor(min(p[1] for p in pts) / snap_m) * snap_m - pad_m
    xmax = math.ceil(max(p[0] for p in pts) / snap_m) * snap_m + pad_m
    ymax = math.ceil(max(p[1] for p in pts) / snap_m) * snap_m + pad_m
    return [xmin, ymin, xmax, ymax]


def copernicus_tile_url(lat_floor: int, lon_floor: int) -> str:
    ns = "N" if lat_floor >= 0 else "S"
    ew = "E" if lon_floor >= 0 else "W"
    tname = f"Copernicus_DSM_COG_10_{ns}{abs(lat_floor):02d}_00_{ew}{abs(lon_floor):03d}_00_DEM"
    return f"/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/{tname}/{tname}.tif"


def worldcover_tile_url(lat_sw3: int, lon_sw3: int) -> str:
    ns = "N" if lat_sw3 >= 0 else "S"
    ew = "E" if lon_sw3 >= 0 else "W"
    return (
        f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
        f"ESA_WorldCover_10m_2021_v200_{ns}{abs(lat_sw3):02d}{ew}{abs(lon_sw3):03d}_Map.tif"
    )


def fetch_dem(in_dir: str, info: dict, bbox_wgs: list, res_m: float = 30.0):
    utm_epsg = int(info["utm_epsg"])
    min_lon, min_lat, max_lon, max_lat = bbox_wgs
    urls = []
    for la in range(int(math.floor(min_lat)), int(math.floor(max_lat)) + 1):
        for lo in range(int(math.floor(min_lon)), int(math.floor(max_lon)) + 1):
            u = copernicus_tile_url(la, lo)
            try:
                ds = gdal.Open(u)
                if ds is not None:
                    urls.append(u)
                    ds = None
            except Exception:
                pass
    if not urls:
        raise RuntimeError(f"No Copernicus GLO-30 DEM tiles found for bbox {bbox_wgs}")

    vrt_path = os.path.join(in_dir, "_tmp_dem.vrt")
    vrt = gdal.BuildVRT(vrt_path, urls)
    vrt = None

    bounds_utm = wgs84_bbox_to_utm_bounds(min_lon, min_lat, max_lon, max_lat, utm_epsg, res_m)
    out_tif = os.path.join(in_dir, "DEM_Copernicus30m_UTM.tif")
    ds_out = gdal.Warp(
        out_tif,
        vrt_path,
        options=gdal.WarpOptions(
            dstSRS=f"EPSG:{utm_epsg}",
            outputBounds=bounds_utm,
            xRes=res_m,
            yRes=res_m,
            resampleAlg="bilinear",
            dstNodata=-9999.0,
            outputType=gdal.GDT_Float32,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        ),
    )
    ds_out = None
    if os.path.exists(vrt_path):
        os.remove(vrt_path)

    info["dem_bbox_wgs84"] = {"xmin": min_lon, "ymin": min_lat, "xmax": max_lon, "ymax": max_lat}
    info["dem_bounds_utm"] = bounds_utm
    info["dem_tif"] = out_tif
    with open(os.path.join(in_dir, "outlet_info.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=2)
    print(f"Saved DEM ({len(urls)} tiles): {out_tif} | UTM bounds: {bounds_utm}", flush=True)


def fetch_lulc_and_soil(in_dir: str, info: dict):
    utm_epsg = int(info["utm_epsg"])
    with open(os.path.join(in_dir, "catchment_morphometry.json"), "r", encoding="utf-8") as fh:
        cmeta = json.load(fh)

    cb = cmeta["catchment_bbox_wgs84"]
    area_km2 = cmeta["morphometry"]["area_km2"]
    lulc_res = 30.0 if area_km2 <= 1000.0 else 60.0
    utm_bounds_lu = wgs84_bbox_to_utm_bounds(
        cb["xmin"], cb["ymin"], cb["xmax"], cb["ymax"], utm_epsg, lulc_res, pad_m=300.0
    )

    # 1. ESA WorldCover 10m v200 (mosaic all intersecting 3x3 deg tiles)
    lat_s = int(math.floor(cb["ymin"] / 3.0) * 3)
    lat_e = int(math.floor(cb["ymax"] / 3.0) * 3)
    lon_s = int(math.floor(cb["xmin"] / 3.0) * 3)
    lon_e = int(math.floor(cb["xmax"] / 3.0) * 3)
    wc_urls = []
    for la in range(lat_s, lat_e + 3, 3):
        for lo in range(lon_s, lon_e + 3, 3):
            u = worldcover_tile_url(la, lo)
            try:
                ds = gdal.Open(u)
                if ds is not None:
                    wc_urls.append(u)
                    ds = None
            except Exception:
                pass
    if not wc_urls:
        raise RuntimeError(f"No ESA WorldCover tiles found for catchment bbox {cb}")

    vrt_wc = os.path.join(in_dir, "_tmp_wc.vrt")
    v = gdal.BuildVRT(vrt_wc, wc_urls)
    v = None

    lulc_tif = os.path.join(in_dir, "LULC_WorldCover_UTM.tif")
    ds_wc = gdal.Warp(
        lulc_tif,
        vrt_wc,
        options=gdal.WarpOptions(
            dstSRS=f"EPSG:{utm_epsg}",
            outputBounds=utm_bounds_lu,
            xRes=lulc_res,
            yRes=lulc_res,
            resampleAlg="mode",
            outputType=gdal.GDT_Byte,
            dstNodata=0,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        ),
    )
    ds_wc = None
    if os.path.exists(vrt_wc):
        os.remove(vrt_wc)
    print(f"Saved ESA WorldCover LULC ({lulc_res:.0f}m): {lulc_tif}", flush=True)

    # 2. ISRIC SoilGrids v2.0 (250 m) clay & sand (0-5cm, 15-30cm) + DEM slope
    soil_bounds = [
        math.floor(utm_bounds_lu[0] / 250.0) * 250.0 - 500.0,
        math.floor(utm_bounds_lu[1] / 250.0) * 250.0 - 500.0,
        math.ceil(utm_bounds_lu[2] / 250.0) * 250.0 + 500.0,
        math.ceil(utm_bounds_lu[3] / 250.0) * 250.0 + 500.0,
    ]

    def fetch_sg(prop, depth, tmp_nm):
        url = f"/vsicurl/https://files.isric.org/soilgrids/latest/data/{prop}/{prop}_{depth}_mean.vrt"
        out_p = os.path.join(in_dir, tmp_nm)
        ds = gdal.Warp(
            out_p,
            url,
            options=gdal.WarpOptions(
                dstSRS=f"EPSG:{utm_epsg}",
                outputBounds=soil_bounds,
                xRes=250.0,
                yRes=250.0,
                resampleAlg="bilinear",
                outputType=gdal.GDT_Float32,
                dstNodata=-9999.0,
                creationOptions=["COMPRESS=LZW"],
            ),
        )
        arr = ds.GetRasterBand(1).ReadAsArray()
        gt = ds.GetGeoTransform()
        proj = ds.GetProjection()
        ds = None
        return arr, gt, proj, out_p

    c05, gt, proj, p1 = fetch_sg("clay", "0-5cm", "_tmp_c05.tif")
    c15, _, _, p2 = fetch_sg("clay", "15-30cm", "_tmp_c15.tif")
    s05, _, _, p3 = fetch_sg("sand", "0-5cm", "_tmp_s05.tif")
    s15, _, _, p4 = fetch_sg("sand", "15-30cm", "_tmp_s15.tif")

    dem_tif = os.path.join(in_dir, "DEM_Copernicus30m_UTM.tif")
    p_dem250 = os.path.join(in_dir, "_tmp_dem250.tif")
    p_slp250 = os.path.join(in_dir, "_tmp_slp250.tif")
    ds_d250 = gdal.Warp(
        p_dem250,
        dem_tif,
        options=gdal.WarpOptions(
            dstSRS=f"EPSG:{utm_epsg}",
            outputBounds=soil_bounds,
            xRes=250.0,
            yRes=250.0,
            resampleAlg="bilinear",
            outputType=gdal.GDT_Float32,
        ),
    )
    ds_d250 = None
    ds_s250 = gdal.DEMProcessing(p_slp250, p_dem250, "slope", slopeFormat="percent")
    slp_arr = ds_s250.GetRasterBand(1).ReadAsArray()
    ds_s250 = None

    valid = (c05 > 0) & (s05 > 0)
    clay_pct = np.where(valid, np.where(c15 > 0, 0.4 * c05 + 0.6 * c15, c05) / 10.0, -1.0)
    sand_pct = np.where(valid, np.where(s15 > 0, 0.4 * s05 + 0.6 * s15, s05) / 10.0, -1.0)

    hsg_arr = np.zeros_like(clay_pct, dtype=np.uint8)
    is_A = valid & (sand_pct > 85.0) & (clay_pct < 10.0) & (slp_arr < 15.0)
    is_B = valid & (~is_A) & (sand_pct >= 50.0) & (clay_pct < 20.0)
    is_C = valid & (~is_A) & (~is_B) & (clay_pct <= 35.0)
    is_D = valid & (clay_pct > 35.0)
    hsg_arr[is_A] = 1
    hsg_arr[is_B] = 2
    hsg_arr[is_C] = 3
    hsg_arr[is_D] = 4

    # USDA-NRCS NEH Part 630 Ch. 7 shallow mountain bedrock slope adjustment
    hsg_arr[(slp_arr >= 18.0) & (slp_arr < 30.0) & (hsg_arr < 3)] = 3
    hsg_arr[slp_arr >= 30.0] = 4

    nodata_mask = hsg_arr == 0
    hsg_arr[nodata_mask & (slp_arr < 12.0)] = 2
    hsg_arr[nodata_mask & (slp_arr >= 12.0) & (slp_arr < 25.0)] = 3
    hsg_arr[nodata_mask & (slp_arr >= 25.0)] = 4

    hsg_tif = os.path.join(in_dir, "Soil_HSG_250m_UTM.tif")
    drv = gdal.GetDriverByName("GTiff")
    out_ds = drv.Create(hsg_tif, hsg_arr.shape[1], hsg_arr.shape[0], 1, gdal.GDT_Byte, ["COMPRESS=LZW"])
    out_ds.SetGeoTransform(gt)
    out_ds.SetProjection(proj)
    b = out_ds.GetRasterBand(1)
    b.WriteArray(hsg_arr)
    b.SetNoDataValue(0)
    out_ds = None

    for tp in [p1, p2, p3, p4, p_dem250, p_slp250]:
        if os.path.exists(tp):
            os.remove(tp)

    soil_stats = {
        "lulc_res_m": lulc_res,
        "soilgrids_valid_fraction": round(float(np.mean(valid)), 4),
        "mean_clay_pct": round(float(np.mean(clay_pct[valid])), 2) if np.any(valid) else None,
        "mean_sand_pct": round(float(np.mean(sand_pct[valid])), 2) if np.any(valid) else None,
    }
    with open(os.path.join(in_dir, "raster_fetch_stats.json"), "w", encoding="utf-8") as fh:
        json.dump(soil_stats, fh, indent=2)
    print(f"Saved Soil HSG raster: {hsg_tif} | stats: {soil_stats}", flush=True)


def fetch_imagery(in_dir: str, info: dict, max_px: int = 3000):
    """Esri World Imagery export of the catchment extent + 10% margin, saved as a georeferenced RGB GeoTIFF."""
    import requests
    ds = ogr.Open(os.path.join(in_dir, "Catchment.shp"))
    lyr = ds.GetLayer(0)
    x0, x1, y0, y1 = lyr.GetExtent()
    srs = lyr.GetSpatialRef().ExportToWkt()
    ds = None
    pad = 0.10 * max(x1 - x0, y1 - y0)
    x0, x1, y0, y1 = x0 - pad, x1 + pad, y0 - pad, y1 + pad
    res = max(x1 - x0, y1 - y0) / max_px
    w, h = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    x1, y0 = x0 + w * res, y1 - h * res  # square pixels, so the server does not adjust the extent
    epsg = int(info["utm_epsg"])
    r = requests.get("https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/export",
                     params={"bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": epsg, "imageSR": epsg, "size": f"{w},{h}",
                             "format": "jpg", "f": "image"}, timeout=120)
    r.raise_for_status()
    if not r.headers.get("Content-Type", "").startswith("image"):
        raise RuntimeError("World Imagery did not return a picture: " + r.text[:200])
    gdal.FileFromMemBuffer("/vsimem/sat.jpg", r.content)
    src = gdal.Open("/vsimem/sat.jpg")
    arr = src.ReadAsArray()
    if src.RasterXSize != w or src.RasterYSize != h:
        raise RuntimeError(f"World Imagery returned {src.RasterXSize}x{src.RasterYSize}, expected {w}x{h}")
    if arr.ndim != 3 or float(arr.std()) < 3:
        raise RuntimeError("World Imagery returned a blank picture")
    out_tif = os.path.join(in_dir, "Satellite_Imagery_UTM.tif")
    out = gdal.GetDriverByName("GTiff").Create(out_tif, w, h, 3, gdal.GDT_Byte,
                                               ["COMPRESS=JPEG", "JPEG_QUALITY=90", "PHOTOMETRIC=YCBCR", "TILED=YES"])
    out.SetGeoTransform([x0, res, 0, y1, 0, -res])
    out.SetProjection(srs)
    for b in range(3):
        out.GetRasterBand(b + 1).WriteArray(arr[b])
    out = None
    src = None
    gdal.Unlink("/vsimem/sat.jpg")
    print(f"IMAGERY_SUCCESS={out_tif} | {w}x{h} px at {res:.1f} m", flush=True)


def main():
    ap = argparse.ArgumentParser(description="Fetch Copernicus DEM, ESA WorldCover LULC, and ISRIC SoilGrids HSG.")
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--stage", choices=["dem", "lulc_soil", "imagery"], required=True)
    ap.add_argument("--pad-deg", type=float, default=0.45, help="Initial degree padding around outlet for DEM")
    ap.add_argument("--bbox", nargs=4, type=float, metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"))
    args = ap.parse_args()

    in_dir = os.path.join(args.work_dir, "Input_Data")
    with open(os.path.join(in_dir, "outlet_info.json"), "r", encoding="utf-8") as fh:
        info = json.load(fh)

    if args.stage == "dem":
        if args.bbox:
            bbox = args.bbox
        else:
            lon = info["outlet_wgs84"]["lon"]
            lat = info["outlet_wgs84"]["lat"]
            p = args.pad_deg
            bbox = [lon - p, lat - p, lon + p, lat + p]
        fetch_dem(in_dir, info, bbox)
    elif args.stage == "imagery":
        fetch_imagery(in_dir, info)
    else:
        fetch_lulc_and_soil(in_dir, info)


if __name__ == "__main__":
    main()
