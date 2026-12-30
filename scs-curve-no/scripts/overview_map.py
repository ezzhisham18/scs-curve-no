# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
overview_map.py — One satellite map with every catchment, plus an overlap check (GDAL/OGR + Matplotlib, NO arcpy).
Reads <project>/outlets.json. Writes <project>/Combined_Figures/Fig1_All_Catchments_on_Satellite_Image.jpg and
<project>/catchment_overlaps.json (nested outlets matter: their volumes and peaks must not be added).
"""
import argparse
import json
import os
import numpy as np
from osgeo import gdal, ogr
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe

gdal.UseExceptions()
plt.rcParams["font.sans-serif"] = ["Segoe UI", "Arial", "DejaVu Sans"]
COLS = ["#ffe600", "#22e0ff", "#ff7ad9", "#7CFF6B", "#ff9d2e", "#c9a2ff", "#ffffff", "#ff5a4d"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-dir", required=True)
    R = ap.parse_args().project_dir
    with open(os.path.join(R, "outlets.json"), encoding="utf-8") as fh:
        man = json.load(fh)
    epsg, B = int(man["utm_epsg"]), []
    for it in man["outlets"]:
        with open(os.path.join(R, it["folder"], "Input_Data", "catchment_morphometry.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        ds = ogr.Open(os.path.join(R, it["folder"], "Input_Data", "Catchment.shp"))
        geom, rings = None, []
        for ft in ds.GetLayer(0):
            g = ft.GetGeometryRef()
            geom = g.Clone() if geom is None else geom.Union(g)
            for p in ([g] if g.GetGeometryName() == "POLYGON" else [g.GetGeometryRef(k) for k in range(g.GetGeometryCount())]):
                rings.append(np.array(p.GetGeometryRef(0).GetPoints())[:, :2] / 1000.0)
        c = geom.PointOnSurface()
        B.append(dict(name=it["name"], geom=geom, rings=rings, area=d["morphometry"]["area_km2"], label=(c.GetX() / 1000.0, c.GetY() / 1000.0),
                      out=(d["outlet_snapped_utm"]["x"] / 1000.0, d["outlet_snapped_utm"]["y"] / 1000.0)))
        ds = None

    ov = []
    for i in range(len(B)):
        for j in range(i + 1, len(B)):
            x = B[i]["geom"].Intersection(B[j]["geom"])
            a = (x.GetArea() if x is not None else 0.0) / 1e6
            small, big = (B[i], B[j]) if B[i]["area"] <= B[j]["area"] else (B[j], B[i])
            if a > 0.01 * small["area"]:
                ov.append({"smaller": small["name"], "larger": big["name"], "overlap_km2": round(a, 3), "share_of_smaller": round(a / small["area"], 4)})
    with open(os.path.join(R, "catchment_overlaps.json"), "w", encoding="utf-8") as fh:
        json.dump(ov, fh, indent=2, ensure_ascii=False)
    print("OVERLAPS=" + json.dumps(ov, ensure_ascii=False), flush=True)

    P = np.vstack([r for b in B for r in b["rings"]])
    (x0, y0), (x1, y1) = P.min(0), P.max(0)
    pad = 0.08 * max(x1 - x0, y1 - y0)
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    if (x1 - x0) < 0.6 * (y1 - y0):  # keep room for the legend and labels on tall layouts
        e = (0.6 * (y1 - y0) - (x1 - x0)) / 2
        x0, x1 = x0 - e, x1 + e
    if (y1 - y0) < 0.5 * (x1 - x0):
        e = (0.5 * (x1 - x0) - (y1 - y0)) / 2
        y0, y1 = y0 - e, y1 + e
    res = max(x1 - x0, y1 - y0) / 3000
    w, h = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    x1, y0 = x0 + w * res, y1 - h * res
    dx, dy = x1 - x0, y1 - y0
    fig, ax = plt.subplots(figsize=(8.6, min(9.6, 1 + 7.6 * dy / dx)), dpi=300)
    halo = [pe.withStroke(linewidth=3, foreground="black")]
    credit = "Imagery: Esri World Imagery (Esri, Maxar, Earthstar Geographics, and the GIS User Community)"
    try:
        import requests
        r = requests.get("https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/export", timeout=120,
                         params={"bbox": f"{x0 * 1e3},{y0 * 1e3},{x1 * 1e3},{y1 * 1e3}", "bboxSR": epsg, "imageSR": epsg,
                                 "size": f"{w},{h}", "format": "jpg", "f": "image"})
        r.raise_for_status()
        gdal.FileFromMemBuffer("/vsimem/o.jpg", r.content)
        a = np.moveaxis(gdal.Open("/vsimem/o.jpg").ReadAsArray(), 0, 2)
        if a.shape[:2] != (h, w) or float(a.std()) < 3:
            raise RuntimeError("blank or wrong-size picture")
        ax.imshow(a, extent=[x0, x1, y0, y1], interpolation="lanczos")
        sat = True
    except Exception as ex:
        print("OVERVIEW_IMAGERY_FAILED: plain background used:", ex, flush=True)
        ax.set_facecolor("#6b7280")
        credit, sat = "Satellite background not available", False
    hs = []
    for k, b in enumerate(B):
        col = COLS[k % len(COLS)]
        ls = "-" if k < len(COLS) else "--"
        for p in b["rings"]:
            ax.plot(p[:, 0], p[:, 1], color="black", lw=3.4, alpha=0.75, zorder=3)
            ax.plot(p[:, 0], p[:, 1], color=col, lw=1.7, ls=ls, zorder=4 + 0.01 * k)
        ax.scatter(*b["out"], s=70, color="#dc2626", edgecolor="white", lw=1.2, zorder=8)
        left = b["out"][0] > x0 + 0.82 * dx  # keep the label inside the frame
        ax.annotate(b["name"], b["out"], xytext=(-9 if left else 9, 8), textcoords="offset points", ha="right" if left else "left",
                    color="white", fontsize=9.5, fontweight="bold", path_effects=halo, zorder=9)
        if len(B) <= 6:
            ax.text(*b["label"], f"{b['area']:,.1f} km²", color="white", fontsize=10.5, fontweight="bold", ha="center", va="center", path_effects=halo, zorder=9)
        hs.append(plt.Line2D([], [], color=col, lw=2.2, ls=ls, path_effects=[pe.withStroke(linewidth=4, foreground="black")], label=f"{b['name']} catchment ({b['area']:,.1f} km²)"))
    hs.append(plt.Line2D([], [], marker="o", ls="", color="#dc2626", markeredgecolor="white", ms=8, label="Outlet"))
    ax.legend(handles=hs, loc="lower left", fontsize=8, framealpha=0.92)
    nx, ny = x0 + 0.055 * dx, y1 - 0.1 * dy
    ax.annotate("", xy=(nx, ny + 0.075 * dy), xytext=(nx, ny + 0.018 * dy), zorder=9, arrowprops=dict(facecolor="white", edgecolor="black", width=4, headwidth=12, headlength=11))
    ax.text(nx, ny, "N", color="white", fontsize=13, fontweight="bold", ha="center", va="center", path_effects=halo, zorder=9)
    bar = next((v for v in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200) if v >= 0.14 * dx), 500)
    b1, by = x1 - 0.04 * dx, y0 + 0.035 * dy
    ax.plot([b1 - bar, b1], [by, by], color="black", lw=6, solid_capstyle="butt", zorder=9)
    ax.plot([b1 - bar, b1], [by, by], color="white", lw=3.2, solid_capstyle="butt", zorder=10)
    ax.text(b1 - bar / 2, by + 0.012 * dy, f"{bar:g} km", color="white", ha="center", va="bottom", fontsize=10, fontweight="bold", path_effects=halo, zorder=10)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.tick_params(labelsize=8)
    crs = man["utm_crs_name"].replace("WGS 1984 / ", "")
    ax.set_xlabel(f"{crs} Easting (km)", fontsize=9, fontweight="bold")
    ax.set_ylabel(f"{crs} Northing (km)", fontsize=9, fontweight="bold")
    ax.set_title("Catchment Boundaries on Satellite Image" if sat else "Catchment Boundaries", fontsize=11, fontweight="bold", color="#0f2740")
    ax.text(1, -0.075, credit, transform=ax.transAxes, ha="right", va="top", fontsize=6.5, color="#475569")
    fig.tight_layout()
    fd = os.path.join(R, "Combined_Figures")
    os.makedirs(fd, exist_ok=True)
    fig.savefig(os.path.join(fd, "Fig1_All_Catchments_on_Satellite_Image.jpg"), dpi=300, pil_kwargs={"quality": 90})
    print(f"OVERVIEW_SUCCESS=satellite:{sat} | {len(B)} catchments", flush=True)


if __name__ == "__main__":
    main()
