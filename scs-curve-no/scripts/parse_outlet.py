# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
parse_outlet.py — Universal Outlet Parser for "SCS Curve no" Skill
Supports:
  - .kml (Google Earth KML Point/Placemark)
  - .kmz (Zipped Google Earth KMZ archive)
  - .shp (Esri Point/Multipoint/Polygon Shapefile, reprojecting via .prj if needed)
  - .geojson / .json (GeoJSON Point/Feature)
  - Raw coordinates via --lat / --lon

One outlet  -> <work_dir>/Input_Data/outlet_info.json (as before)
Two or more -> one sub-folder per outlet (<work_dir>/<slug>/Input_Data/outlet_info.json) plus the manifest
               <work_dir>/outlets.json, which overview_map.py and step6_combined_report.py read.

Outputs:
  <work_dir>/Input_Data/outlet_info.json
"""
import argparse
import json
import math
import os
import re
import struct
import zipfile
import xml.etree.ElementTree as ET


def auto_utm_epsg(lon: float, lat: float):
    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    zone = max(1, min(60, zone))
    if lat >= 0:
        return 32600 + zone, f"WGS 1984 / UTM Zone {zone}N"
    return 32700 + zone, f"WGS 1984 / UTM Zone {zone}S"


def parse_kml_bytes(xml_bytes: bytes):
    root = ET.fromstring(xml_bytes)
    name_val = "Catchment"
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "Placemark":
            for ch in el.iter():
                ctag = ch.tag.split("}")[-1]
                if ctag == "name" and ch.text and ch.text.strip():
                    name_val = ch.text.strip()
                if ctag == "coordinates" and ch.text and ch.text.strip():
                    first_tuple = ch.text.strip().split()[0]
                    parts = [float(x) for x in first_tuple.split(",")]
                    lon, lat = parts[0], parts[1]
                    alt = parts[2] if len(parts) > 2 else 0.0
                    return lon, lat, alt, name_val
    # Fallback: any <coordinates> tag
    for el in root.iter():
        if el.tag.split("}")[-1] == "coordinates" and el.text and el.text.strip():
            first_tuple = el.text.strip().split()[0]
            parts = [float(x) for x in first_tuple.split(",")]
            return parts[0], parts[1], (parts[2] if len(parts) > 2 else 0.0), name_val
    raise ValueError("No <coordinates> found in KML/KMZ file.")


def parse_shapefile(shp_path: str):
    base_name = os.path.splitext(os.path.basename(shp_path))[0]
    # Try GDAL/OGR first (handles any projection in .prj automatically)
    try:
        from osgeo import ogr, osr
        ds = ogr.Open(shp_path)
        if ds is not None:
            lyr = ds.GetLayer(0)
            feat = lyr.GetNextFeature()
            if feat is not None:
                geom = feat.GetGeometryRef().Clone()
                src_srs = lyr.GetSpatialRef()
                if src_srs is not None:
                    src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
                    dst_srs = osr.SpatialReference()
                    dst_srs.ImportFromEPSG(4326)
                    dst_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
                    if not src_srs.IsSame(dst_srs):
                        geom.Transform(osr.CoordinateTransformation(src_srs, dst_srs))
                pt = geom if geom.GetGeometryCount() == 0 and geom.GetPointCount() == 1 else geom.Centroid()
                lon, lat = pt.GetX(), pt.GetY()
                feat = None
                ds = None
                return lon, lat, 0.0, base_name
    except Exception:
        pass

    # Try ArcPy fallback
    try:
        import arcpy
        sr_wgs = arcpy.SpatialReference(4326)
        with arcpy.da.SearchCursor(shp_path, ["SHAPE@"]) as cur:
            for (geom,) in cur:
                g_wgs = geom.projectAs(sr_wgs)
                pt = g_wgs.centroid if g_wgs.type != "point" else g_wgs.firstPoint
                return float(pt.X), float(pt.Y), 0.0, base_name
    except Exception:
        pass

    # Pure-Python binary .shp reader fallback (for WGS84 point shapefiles)
    with open(shp_path, "rb") as f:
        header = f.read(100)
        shape_type = struct.unpack("<i", header[32:36])[0]
        rec_hdr = f.read(8)
        if not rec_hdr:
            raise ValueError("Shapefile contains no features.")
        rec_type = struct.unpack("<i", f.read(4))[0]
        if rec_type in (1, 11, 21):  # Point / PointZ / PointM
            x, y = struct.unpack("<2d", f.read(16))
            if -180.0 <= x <= 180.0 and -90.0 <= y <= 90.0:
                return x, y, 0.0, base_name
            raise ValueError(f"Projected shapefile coordinates ({x}, {y}) require GDAL/OGR or ArcPy to reproject.")
        raise ValueError(f"Unsupported pure-Python shapefile geometry type {shape_type}; run with ArcGIS Pro Python.")


def parse_outlet_input(outlet_path: str):
    ext = os.path.splitext(outlet_path)[1].lower()
    if ext == ".kml":
        with open(outlet_path, "rb") as f:
            return parse_kml_bytes(f.read())
    elif ext == ".kmz":
        with zipfile.ZipFile(outlet_path, "r") as zf:
            kml_names = [n for n in zf.namelist() if n.lower().endswith(".kml")]
            if not kml_names:
                raise ValueError("KMZ archive contains no .kml file.")
            preferred = next((n for n in kml_names if os.path.basename(n).lower() == "doc.kml"), kml_names[0])
            return parse_kml_bytes(zf.read(preferred))
    elif ext == ".shp":
        return parse_shapefile(outlet_path)
    elif ext in (".geojson", ".json"):
        with open(outlet_path, "r", encoding="utf-8") as f:
            gj = json.load(f)
        if gj.get("type") == "FeatureCollection":
            feat = gj["features"][0]
            props = feat.get("properties") or {}
            nm = props.get("name") or props.get("Name") or "Catchment"
            coords = feat["geometry"]["coordinates"]
        elif gj.get("type") == "Feature":
            coords = gj["geometry"]["coordinates"]
            nm = (gj.get("properties") or {}).get("name", "Catchment")
        else:
            coords = gj["coordinates"]
            nm = "Catchment"
        return float(coords[0]), float(coords[1]), 0.0, str(nm)
    else:
        raise ValueError(f"Unsupported outlet file extension: {ext}. Provide .kml, .kmz, .shp, or .geojson.")


def _kml_points(xml_bytes: bytes):
    """Every Point placemark as (lon, lat, alt, name)."""
    pts = []
    for pm in ET.fromstring(xml_bytes).iter():
        if pm.tag.split("}")[-1] != "Placemark":
            continue
        name = next((c.text.strip() for c in pm if c.tag.split("}")[-1] == "name" and c.text and c.text.strip()), "")
        for g in pm.iter():
            if g.tag.split("}")[-1] != "Point":
                continue
            for c in g.iter():
                if c.tag.split("}")[-1] == "coordinates" and c.text and c.text.strip():
                    v = [float(x) for x in c.text.strip().split()[0].split(",")]
                    pts.append((v[0], v[1], v[2] if len(v) > 2 else 0.0, name))
    return pts


def _shp_points(path: str):
    """Every feature of a shapefile (point, or centroid of other geometry) via OGR, else ArcPy."""
    try:
        from osgeo import ogr, osr
    except ImportError:
        ogr = None
    pts = []
    if ogr is not None:
        ds = ogr.Open(path)
        lyr = ds.GetLayer(0)
        dfn = lyr.GetLayerDefn()
        fields = [dfn.GetFieldDefn(k).GetName() for k in range(dfn.GetFieldCount())]
        nf = next((f for f in fields if f.lower() in ("name", "outlet", "label")), None)
        src, ct = lyr.GetSpatialRef(), None
        if src is not None:
            src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            dst = osr.SpatialReference()
            dst.ImportFromEPSG(4326)
            dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            ct = osr.CoordinateTransformation(src, dst)
        for ft in lyr:
            g0 = ft.GetGeometryRef()
            if g0 is None:
                continue
            nm = str(ft.GetField(nf) or "") if nf else ""
            parts = [g0.GetGeometryRef(k) for k in range(g0.GetGeometryCount())] if g0.GetGeometryName().startswith("MULTIPOINT") else [g0]
            for q in parts:
                g = q.Clone()
                if ct is not None:
                    g.Transform(ct)
                c = g if g.GetGeometryName().startswith("POINT") else g.Centroid()
                pts.append((c.GetX(), c.GetY(), 0.0, nm))
        return pts
    try:
        import rasterio.warp
        import shapefile
        with shapefile.Reader(path) as sf:
            prj = os.path.splitext(path)[0] + ".prj"
            crs = "EPSG:4326"
            if os.path.exists(prj):
                with open(prj, encoding="utf-8", errors="replace") as fh:
                    crs = rasterio.crs.CRS.from_wkt(fh.read())
            nf = next((f[0] for f in sf.fields if f[0].lower() in ("name", "outlet", "label")), None)
            for sr in sf.iterShapeRecords():
                q = sr.shape.points
                if not q:
                    continue
                if sf.shapeType not in (1, 8, 11, 18, 21, 28):  # not points: use the middle of the extent
                    q = [((min(v[0] for v in q) + max(v[0] for v in q)) / 2, (min(v[1] for v in q) + max(v[1] for v in q)) / 2)]
                xs, ys = rasterio.warp.transform(crs, "EPSG:4326", [v[0] for v in q], [v[1] for v in q])
                pts += [(x, y, 0.0, str(sr.record[nf] or "") if nf else "") for x, y in zip(xs, ys)]
        return pts
    except ImportError:
        pass
    try:
        import arcpy
    except ImportError:
        raise SystemExit("Reading a shapefile needs rasterio and pyshp: pip install rasterio pyshp")
    names = [f.name for f in arcpy.ListFields(path)]
    nf = next((f for f in names if f.lower() in ("name", "outlet", "label")), None)
    with arcpy.da.SearchCursor(path, ["SHAPE@"] + ([nf] if nf else [])) as cur:
        for row in cur:
            g = row[0].projectAs(arcpy.SpatialReference(4326))
            for c in ([g.centroid] if g.type not in ("point", "multipoint") else ([g.firstPoint] if g.type == "point" else list(g))):
                pts.append((float(c.X), float(c.Y), 0.0, str(row[1] or "") if nf else ""))
    return pts


def parse_all_outlets(path: str):
    """All outlets in the file. Falls back to the single-outlet parser when no separate points are found."""
    ext = os.path.splitext(path)[1].lower()
    pts = []
    if ext == ".kml":
        with open(path, "rb") as f:
            pts = _kml_points(f.read())
    elif ext == ".kmz":
        with zipfile.ZipFile(path) as zf:
            kml = [n for n in zf.namelist() if n.lower().endswith(".kml")]
            pts = _kml_points(zf.read(next((n for n in kml if os.path.basename(n).lower() == "doc.kml"), kml[0]))) if kml else []
    elif ext == ".shp":
        pts = _shp_points(path)
    elif ext in (".geojson", ".json"):
        with open(path, "r", encoding="utf-8") as f:
            gj = json.load(f)
        for ft in (gj.get("features") or []):
            g = ft.get("geometry") or {}
            nm = str((ft.get("properties") or {}).get("name") or (ft.get("properties") or {}).get("Name") or "")
            for c in ([g["coordinates"]] if g.get("type") == "Point" else (g["coordinates"] if g.get("type") == "MultiPoint" else [])):
                pts.append((float(c[0]), float(c[1]), 0.0, nm))
    uniq = []
    for q in pts:
        if not any(abs(q[0] - u[0]) < 1e-6 and abs(q[1] - u[1]) < 1e-6 for u in uniq):
            uniq.append(q)
    return uniq if len(uniq) > 1 or (uniq and ext == ".shp") else [parse_outlet_input(path)]


def _slug(txt: str):
    return re.sub(r"[^A-Za-z0-9_]+", "_", txt).strip("_")


def write_workspace(folder, lon, lat, alt, label, src_file, epsg, crs_name):
    in_dir = os.path.join(folder, "Input_Data")
    os.makedirs(in_dir, exist_ok=True)
    payload = {
        "basin_display_name": label.replace("_", " "),
        "basin_slug": _slug(label) or "Study_Catchment",
        "source_outlet_file": src_file,
        "outlet_wgs84": {"lon": round(lon, 8), "lat": round(lat, 8), "alt_m": round(alt, 2)},
        "utm_epsg": epsg,
        "utm_crs_name": crs_name,
    }
    with open(os.path.join(in_dir, "outlet_info.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    return payload


def main():
    ap = argparse.ArgumentParser(description="Parse one or more outlets and initialize the SCS Curve no workspace.")
    ap.add_argument("--outlet", help="Path to .kml, .kmz, .shp, or .geojson outlet file (every point in it is used)")
    ap.add_argument("--lat", type=float, nargs="+", help="WGS84 latitude(s) if no file is used")
    ap.add_argument("--lon", type=float, nargs="+", help="WGS84 longitude(s), same order as --lat")
    ap.add_argument("--work-dir", required=True, help="Target working folder for all GIS & report deliverables")
    ap.add_argument("--basin-name", default="", help="One outlet: basin name. Several outlets: project name for the combined report")
    args = ap.parse_args()

    if args.outlet:
        outlets = parse_all_outlets(args.outlet)
        src_file = os.path.abspath(args.outlet)
    elif args.lat and args.lon:
        if len(args.lat) != len(args.lon):
            raise SystemExit("--lat and --lon need the same number of values.")
        outlets = [(lo, la, 0.0, "Catchment" if len(args.lat) == 1 else "") for la, lo in zip(args.lat, args.lon)]
        src_file = "Coordinates " + "; ".join(f"({la:.6f}, {lo:.6f})" for la, lo in zip(args.lat, args.lon))
    else:
        raise SystemExit("Provide either --outlet <path> or both --lat and --lon.")
    os.makedirs(args.work_dir, exist_ok=True)
    generic = ("", "outlet", "untitled", "placemark", "point", "untitled placemark")

    if len(outlets) == 1:
        lon, lat, alt, detected = outlets[0]
        label = args.basin_name.strip() or detected.strip()
        if label.lower() in generic:
            label = "Study_Catchment"
        print(json.dumps(write_workspace(args.work_dir, lon, lat, alt, label, src_file, *auto_utm_epsg(lon, lat)), indent=2), flush=True)
        return

    # Several outlets: one shared UTM zone (from the mean position), so that all maps and areas line up
    n = len(outlets)
    epsg, crs_name = auto_utm_epsg(sum(o[0] for o in outlets) / n, sum(o[1] for o in outlets) / n)
    cm = ((epsg % 100) - 1) * 6 - 180 + 3
    far = max(abs(o[0] - cm) for o in outlets)
    used, items = set(), []
    for k, (lon, lat, alt, nm) in enumerate(outlets, start=1):
        nm = nm.strip()
        label = f"Outlet {k}" if nm.lower() in generic else (f"Outlet {nm}" if re.fullmatch(r"[\d.\-]+", nm) else nm)
        slug = base = _slug(label) or f"Outlet_{k}"
        j = 2
        while slug.lower() in used:
            slug, label, j = f"{base}_{j}", f"{label} ({j})", j + 1
        used.add(slug.lower())
        p = write_workspace(os.path.join(args.work_dir, slug), lon, lat, alt, label, src_file, epsg, crs_name)
        p["basin_slug"] = slug
        with open(os.path.join(args.work_dir, slug, "Input_Data", "outlet_info.json"), "w", encoding="utf-8") as fh:
            json.dump(p, fh, indent=2)
        items.append({"name": p["basin_display_name"], "slug": slug, "folder": slug, "lon": p["outlet_wgs84"]["lon"], "lat": p["outlet_wgs84"]["lat"]})
    man = {"project_name": args.basin_name.strip(), "source_outlet_file": src_file, "utm_epsg": epsg, "utm_crs_name": crs_name, "outlets": items}
    with open(os.path.join(args.work_dir, "outlets.json"), "w", encoding="utf-8") as fh:
        json.dump(man, fh, indent=2, ensure_ascii=False)
    print("MULTI_OUTLET=" + json.dumps({"count": n, "folders": [i["folder"] for i in items]}), flush=True)
    if far > 4.0:
        print(f"UTM_WARNING: an outlet lies {far:.1f} degrees from the central meridian of {crs_name}; areas are slightly distorted. Consider separate runs.", flush=True)
    print(json.dumps(man, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
