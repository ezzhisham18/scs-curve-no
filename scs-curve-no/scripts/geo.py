# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
geo.py — Map-data layer shared by both engines. Uses GDAL (osgeo) when it is installed, as in ArcGIS Pro's Python,
and otherwise rasterio + pyshp + shapely, which install with pip on Windows, macOS and Linux.
Never import this file in the same process as arcpy.
Rasters are (array, geotransform) pairs with the GDAL geotransform order [x0, dx, 0, y0, 0, -dy].
"""
import math
import os
import time
import numpy as np

try:
    from osgeo import gdal, ogr, osr
    gdal.UseExceptions()
    ogr.UseExceptions()
    gdal.SetConfigOption("GDAL_HTTP_MULTIPLEX", "YES")
    gdal.SetConfigOption("CPL_VSIL_CURL_CACHE_SIZE", "200000000")
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    BACKEND = "osgeo"
except ImportError:
    import rasterio
    import rasterio.features
    import rasterio.merge
    import rasterio.warp
    import shapefile
    from rasterio.enums import Resampling
    from rasterio.transform import Affine
    from shapely.geometry import shape as _shape
    from shapely.ops import unary_union
    BACKEND = "rasterio"
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

DTYPES = ("float32", "uint8")


# ------------------------------------------------------------------ coordinates
def transform_points(points, src_epsg, dst_epsg):
    """[(x, y), ...] from one EPSG code to another; longitude first for geographic systems."""
    if BACKEND == "osgeo":
        s, d = osr.SpatialReference(), osr.SpatialReference()
        for r, e in ((s, src_epsg), (d, dst_epsg)):
            r.ImportFromEPSG(int(e))
            r.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        ct = osr.CoordinateTransformation(s, d)
        return [ct.TransformPoint(float(x), float(y))[:2] for x, y in points]
    xs, ys = rasterio.warp.transform(f"EPSG:{src_epsg}", f"EPSG:{dst_epsg}", [p[0] for p in points], [p[1] for p in points])
    return list(zip(xs, ys))


# ------------------------------------------------------------------ rasters
class TileMissing(Exception):
    """The server answered that this tile does not exist (for example, an all-sea DEM tile)."""


def remote_exists(url):
    """True or False from the server's answer; raises when the server cannot be reached."""
    import requests
    last = None
    for _ in range(3):
        try:
            r = requests.head(url, timeout=30, allow_redirects=True)
            if r.status_code == 200:
                return True
            if r.status_code == 404:
                return False
            last = f"HTTP {r.status_code}"
        except requests.RequestException as ex:
            last = type(ex).__name__
    raise RuntimeError(f"Cannot reach the data server ({last}): {url}\nCheck the internet connection, or allow this site in the network settings.")


def _shape_of(bounds, res, size):
    if size:
        return size[0], size[1]
    return int(round((bounds[2] - bounds[0]) / res)), int(round((bounds[3] - bounds[1]) / res))


def _mosaic_into(opened, epsg, bounds, dst):
    s0 = opened[0]
    box = rasterio.warp.transform_bounds(f"EPSG:{epsg}", s0.crs, *bounds, densify_pts=41)
    ax, ay, ox, oy = s0.transform.a, -s0.transform.e, s0.transform.c, s0.transform.f
    m = 4 * max(ax, ay)
    box = (max(box[0] - m, min(d.bounds.left for d in opened)), max(box[1] - m, min(d.bounds.bottom for d in opened)),
           min(box[2] + m, max(d.bounds.right for d in opened)), min(box[3] + m, max(d.bounds.top for d in opened)))
    if box[2] - box[0] < ax or box[3] - box[1] < ay:
        return
    # keep the source pixel grid: a box that cuts pixels would shift the mosaic by up to half a cell
    box = (ox + math.floor((box[0] - ox) / ax + 1e-6) * ax, oy - math.ceil((oy - box[1]) / ay - 1e-6) * ay,
           ox + math.ceil((box[2] - ox) / ax - 1e-6) * ax, oy - math.floor((oy - box[3]) / ay + 1e-6) * ay)
    fill = s0.nodata if s0.nodata is not None else (0 if s0.dtypes[0] == "uint8" else -9999.0)
    mos, mt = rasterio.merge.merge(opened, bounds=box, nodata=fill, indexes=[1])
    rasterio.warp.reproject(source=mos[0], src_transform=mt, src_crs=s0.crs, src_nodata=fill, init_dest_nodata=True, **dst)


def warp(sources, epsg, bounds, res=None, size=None, method="bilinear", dtype="float32", nodata=-9999.0, out_tif=None):
    """Mosaic and reproject one or more rasters (paths or https URLs) to a grid. Returns (array, geotransform)."""
    sources = [sources] if isinstance(sources, str) else list(sources)
    w, h = _shape_of(bounds, res, size)
    gt = [bounds[0], (bounds[2] - bounds[0]) / w, 0.0, bounds[3], 0.0, -(bounds[3] - bounds[1]) / h]
    if BACKEND == "osgeo":
        src = [("/vsicurl/" + s if s.startswith("http") else s) for s in sources]
        alg = {"nearest": "near"}.get(method, method)
        ds = gdal.Warp("", src if len(src) > 1 else src[0], options=gdal.WarpOptions(
            format="MEM", dstSRS=f"EPSG:{epsg}", outputBounds=bounds, width=w, height=h, resampleAlg=alg,
            outputType=gdal.GDT_Float32 if dtype == "float32" else gdal.GDT_Byte, dstNodata=nodata))
        arr = ds.GetRasterBand(1).ReadAsArray()
        ds = None
    else:
        arr = np.full((h, w), nodata, dtype=dtype)
        dst = dict(destination=arr, dst_transform=Affine.from_gdal(*gt), dst_crs=f"EPSG:{epsg}", dst_nodata=nodata,
                   resampling=getattr(Resampling, method))
        opened = [rasterio.open(s) for s in sources]
        try:
            if len(opened) == 1:
                rasterio.warp.reproject(source=rasterio.band(opened[0], 1), init_dest_nodata=True, **dst)
            else:
                # tiles can differ in pixel width (Copernicus DEM above 50 degrees), so mosaic each pixel size by itself
                groups = {}
                for d in opened:
                    groups.setdefault((round(d.transform.a, 9), round(-d.transform.e, 9)), []).append(d)
                for g in sorted(groups):
                    part = np.full((h, w), nodata, dtype=dtype)
                    _mosaic_into(groups[g], epsg, bounds, dict(dst, destination=part))
                    hole = arr == nodata
                    arr[hole] = part[hole]
        finally:
            for d in opened:
                d.close()
    if out_tif:
        write_tif(out_tif, arr, gt, epsg, nodata)
    return arr, gt


def read_tif(path):
    """All bands as an array (2-D when there is one band) and the geotransform."""
    if BACKEND == "osgeo":
        ds = gdal.Open(path)
        arr, gt = ds.ReadAsArray(), list(ds.GetGeoTransform())
        ds = None
        return arr, gt
    with rasterio.open(path) as ds:
        arr = ds.read()
        return (arr[0] if ds.count == 1 else arr), list(ds.transform.to_gdal())


def write_tif(path, arr, gt, epsg, nodata=None, jpeg=False):
    bands = arr[None] if arr.ndim == 2 else arr
    n, h, w = bands.shape
    if os.path.exists(path):
        os.remove(path)
    if BACKEND == "osgeo":
        opt = ["COMPRESS=JPEG", "JPEG_QUALITY=90", "PHOTOMETRIC=YCBCR", "TILED=YES"] if jpeg else ["COMPRESS=LZW", "TILED=YES"]
        ds = gdal.GetDriverByName("GTiff").Create(path, w, h, n, gdal.GDT_Byte if bands.dtype == np.uint8 else gdal.GDT_Float32, opt)
        ds.SetGeoTransform(gt)
        sr = osr.SpatialReference()
        sr.ImportFromEPSG(int(epsg))
        ds.SetProjection(sr.ExportToWkt())
        for b in range(n):
            ds.GetRasterBand(b + 1).WriteArray(bands[b])
            if nodata is not None:
                ds.GetRasterBand(b + 1).SetNoDataValue(float(nodata))
        ds = None
        return
    opt = dict(compress="JPEG", jpeg_quality=90, photometric="YCBCR", tiled=True) if jpeg else dict(compress="LZW", tiled=True)
    with rasterio.open(path, "w", driver="GTiff", width=w, height=h, count=n, dtype="uint8" if bands.dtype == np.uint8 else "float32",
                       crs=f"EPSG:{epsg}", transform=Affine.from_gdal(*gt), nodata=nodata, **opt) as ds:
        ds.write(bands if bands.dtype == np.uint8 else bands.astype("float32"))


def slope_percent(z, cell, edge="nodata"):
    """Horn (1981) slope in percent. edge='nodata' marks incomplete windows -9999; edge='centre' fills them with the centre cell."""
    p = np.pad(z.astype("float64"), 1, constant_values=np.nan)
    c = p[1:-1, 1:-1]
    v = {}
    for name, dr, dc in (("a", 0, 0), ("b", 0, 1), ("c", 0, 2), ("d", 1, 0), ("f", 1, 2), ("g", 2, 0), ("h", 2, 1), ("i", 2, 2)):
        x = p[dr:dr + z.shape[0], dc:dc + z.shape[1]]
        v[name] = np.where(np.isnan(x), c, x) if edge == "centre" else x
    gx = ((v["c"] + 2 * v["f"] + v["i"]) - (v["a"] + 2 * v["d"] + v["g"])) / (8 * cell)
    gy = ((v["g"] + 2 * v["h"] + v["i"]) - (v["a"] + 2 * v["b"] + v["c"])) / (8 * cell)
    s = 100.0 * np.hypot(gx, gy)
    return s if edge == "centre" else np.where(np.isnan(s), -9999.0, s)


def world_imagery(bounds, epsg, max_px=3000):
    """Esri World Imagery picture for exactly these bounds (square pixels). Returns (h x w x 3 array, adjusted bounds, pixel size)."""
    import io
    import requests
    from PIL import Image
    x0, y0, x1, y1 = bounds
    res = max(x1 - x0, y1 - y0) / max_px
    w, h = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    x1, y0 = x0 + w * res, y1 - h * res
    for n in range(4):  # the image server sometimes answers 502 for a moment
        try:
            r = requests.get("https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/export", timeout=120,
                             params={"bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": epsg, "imageSR": epsg, "size": f"{w},{h}", "format": "jpg", "f": "image"})
            r.raise_for_status()
            break
        except requests.RequestException:
            if n == 3:
                raise
            time.sleep(6 * (n + 1))
    if not r.headers.get("Content-Type", "").startswith("image"):
        raise RuntimeError("World Imagery did not return a picture: " + r.text[:200])
    img = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"))
    if img.shape[:2] != (h, w) or float(img.std()) < 3:
        raise RuntimeError("World Imagery returned a blank or wrong-size picture")
    return img, [x0, y0, x1, y1], res


# ------------------------------------------------------------------ vectors
def _rings(points, parts):
    ends = list(parts[1:]) + [len(points)]
    return [np.asarray(points[a:b], float)[:, :2] for a, b in zip(parts, ends) if b - a > 1]


def _signed_area(r):
    x, y = r[:, 0], r[:, 1]
    return 0.5 * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))


def read_shp(path, fields=()):
    """[(attributes, [outer rings or lines as n x 2 arrays])] and [xmin, xmax, ymin, ymax], in map units."""
    feats = []
    if BACKEND == "osgeo":
        ds = ogr.Open(path)
        lyr = ds.GetLayer(0)
        for ft in lyr:
            g = ft.GetGeometryRef()
            parts = []
            if g is not None:
                nm = g.GetGeometryName()
                subs = [g] if not nm.startswith("MULTI") else [g.GetGeometryRef(k) for k in range(g.GetGeometryCount())]
                for q in subs:
                    parts.append(np.array((q.GetGeometryRef(0) if q.GetGeometryName() == "POLYGON" else q).GetPoints())[:, :2])
            feats.append(({a: ft.GetField(a) for a in fields}, parts))
        ext = list(lyr.GetExtent())
        ds = None
        return feats, ext
    with shapefile.Reader(path) as sf:
        poly = sf.shapeType in (5, 15, 25)
        for sr in sf.iterShapeRecords():
            rs = _rings(sr.shape.points, sr.shape.parts) if sr.shape.points else []
            if poly:
                rs = [r for r in rs if _signed_area(r) < 0] or rs  # outer rings run clockwise in shapefiles
            feats.append(({a: sr.record[a] for a in fields}, rs))
        b = sf.bbox
    return feats, [b[0], b[2], b[1], b[3]]


def rasterize_shp(path, bounds, size):
    """Boolean mask of a polygon shapefile on a w x h grid."""
    w, h = size
    gt = [bounds[0], (bounds[2] - bounds[0]) / w, 0.0, bounds[3], 0.0, -(bounds[3] - bounds[1]) / h]
    if BACKEND == "osgeo":
        ds = ogr.Open(path)
        lyr = ds.GetLayer(0)
        mds = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Byte)
        mds.SetGeoTransform(gt)
        mds.SetProjection(lyr.GetSpatialRef().ExportToWkt())
        gdal.RasterizeLayer(mds, [1], lyr, burn_values=[1])
        out = mds.GetRasterBand(1).ReadAsArray() > 0
        mds = ds = None
        return out
    return rasterio.features.rasterize([(g, 1) for g in _shapes(path)], out_shape=(h, w), transform=Affine.from_gdal(*gt), fill=0, dtype="uint8") > 0


def _shapes(path):
    with shapefile.Reader(path) as sf:
        return [_shape(s.__geo_interface__).buffer(0) for s in sf.iterShapes() if s.points]


def load_polygon(path):
    """One geometry for the whole layer (ogr or shapely object; use only with the functions below)."""
    if BACKEND == "osgeo":
        ds = ogr.Open(path)
        out = None
        for ft in ds.GetLayer(0):
            g = ft.GetGeometryRef()
            out = g.Clone() if out is None else out.Union(g)
        ds = None
        return out
    return unary_union(_shapes(path))


def overlap_area(a, b):
    if BACKEND == "osgeo":
        x = a.Intersection(b)
        return x.GetArea() if x is not None else 0.0
    return float(a.intersection(b).area)


def inner_point(g):
    if BACKEND == "osgeo":
        c = g.PointOnSurface()
        return c.GetX(), c.GetY()
    c = g.representative_point()
    return c.x, c.y
