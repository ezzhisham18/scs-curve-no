# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
step4_figures.py — Generic 300-DPI Engineering Figures (GDAL/OGR + Matplotlib, NO arcpy)
Reads the JSON/shapefile/raster outputs of steps 1-3 inside <work_dir> and writes:
  Report_Figures/Fig1_Catchment_on_Satellite_Image.jpg   (needs step1 --stage imagery; skipped if missing)
  Report_Figures/Fig2_DEM_Elevation_and_Catchment.png
  Report_Figures/Fig3_Stream_Network_and_Longest_Flow_Path.png
  Report_Figures/Fig4_Longitudinal_Profile_and_Tc.png
  Report_Figures/Fig5_LULC_Soil_HSG_and_Composite_CN.png
  Report_Figures/Fig6_Collected_Historical_Rainfall.png   (P vs. Years)
  Report_Figures/Fig7_Rainfall_Frequency_and_IDF_Curves.png
  Report_Figures/Fig8_SCS_Flood_Hydrographs_and_Peaks.png
"""
import argparse
import csv
import json
import math
import os
import numpy as np
from osgeo import gdal, ogr
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.patheffects as pe_
from matplotlib.colors import LightSource

gdal.UseExceptions()
plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Segoe UI", "Arial", "DejaVu Sans"],
    "axes.edgecolor": "#374151",
    "axes.linewidth": 0.8,
    "grid.color": "#d1d5db",
    "grid.linestyle": "--",
    "grid.linewidth": 0.5,
})
NAVY = "#0f2740"
RPS = [2, 5, 10, 25, 50, 100]
RP_COLS = ["#2563eb", "#0891b2", "#16a34a", "#d97706", "#9333ea", "#dc2626"]

WC_CODE_TO_CLASS = {10: "Tree cover", 20: "Shrubland", 30: "Grassland", 40: "Agricultural",
                    50: "Commercial", 60: "Bare soil / desert", 70: "Bare soil / desert",
                    80: "Water", 90: "Grassland", 95: "Tree cover", 100: "Bare soil / desert"}
CLASS_COLORS = {"Tree cover": "#166534", "Shrubland": "#f59e0b", "Grassland": "#84cc16",
                "Agricultural": "#e879f9", "Commercial": "#dc2626", "Bare soil / desert": "#d6c7a1",
                "Water": "#2563eb"}
CN_TABLE = {"Tree cover": (36, 60, 73, 79), "Shrubland": (55, 72, 81, 86), "Grassland": (49, 69, 79, 84),
            "Agricultural": (67, 78, 85, 89), "Commercial": (89, 92, 94, 95),
            "Bare soil / desert": (77, 86, 91, 94), "Water": (100, 100, 100, 100)}
HSG_COLS = {1: ("#bbf7d0", "HSG A — High infiltration"), 2: ("#fde68a", "HSG B — Moderate infiltration"),
            3: ("#fdba74", "HSG C — Slow infiltration"), 4: ("#dc2626", "HSG D — Very slow / rocky")}


def read_vector_km(shp_path, attr_names=()):
    ds = ogr.Open(shp_path)
    lyr = ds.GetLayer(0)
    feats = []
    for feat in lyr:
        attrs = {a: feat.GetField(a) for a in attr_names}
        geom = feat.GetGeometryRef()
        parts = []
        if geom is not None:
            gname = geom.GetGeometryName()
            if gname == "POLYGON":
                parts.append(np.array(geom.GetGeometryRef(0).GetPoints())[:, :2] / 1000.0)
            elif gname == "MULTIPOLYGON":
                for j in range(geom.GetGeometryCount()):
                    parts.append(np.array(geom.GetGeometryRef(j).GetGeometryRef(0).GetPoints())[:, :2] / 1000.0)
            elif gname == "LINESTRING":
                parts.append(np.array(geom.GetPoints())[:, :2] / 1000.0)
            elif gname == "MULTILINESTRING":
                for j in range(geom.GetGeometryCount()):
                    parts.append(np.array(geom.GetGeometryRef(j).GetPoints())[:, :2] / 1000.0)
        feats.append((attrs, parts))
    ext = lyr.GetExtent()
    ds = None
    return feats, [e / 1000.0 for e in ext]


def nice_bar_km(span_km):
    for v in [0.5, 1, 2, 5, 10, 20, 50, 100]:
        if v >= span_km * 0.18:
            return v
    return 100


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", required=True)
    args = ap.parse_args()

    wd = args.work_dir
    in_dir = os.path.join(wd, "Input_Data")
    rain_dir = os.path.join(wd, "Rainfall_IDF")
    run_dir = os.path.join(wd, "Runoff_Results")
    fig_dir = os.path.join(wd, "Report_Figures")
    os.makedirs(fig_dir, exist_ok=True)

    with open(os.path.join(wd, "Analysis_Complete_Summary.json"), "r", encoding="utf-8") as fh:
        meta = json.load(fh)
    with open(os.path.join(in_dir, "lfp_and_streams_summary.json"), "r", encoding="utf-8") as fh:
        lfp = json.load(fh)
    with open(os.path.join(rain_dir, "Collected_Rainfall_Summary.json"), "r", encoding="utf-8") as fh:
        rain = json.load(fh)
    with open(os.path.join(rain_dir, "Frequency_Analysis.json"), "r", encoding="utf-8") as fh:
        freq = json.load(fh)

    m = meta["morphometry"]
    rf = meta["rainfall_frequency"]
    res = meta["scs_runoff_results"]
    slug = meta["basin_slug"]
    bname = meta["basin_display_name"]
    crs = meta["utm_crs_name"].replace("WGS 1984 / ", "")

    catch_feats, ext_km = read_vector_km(os.path.join(in_dir, "Catchment.shp"))
    stream_feats, _ = read_vector_km(os.path.join(in_dir, "Streams_Strahler.shp"), ("grid_code",))
    lfp_feats, _ = read_vector_km(os.path.join(in_dir, "Longest_Flow_Path.shp"))

    xmin, xmax, ymin, ymax = ext_km
    span = max(xmax - xmin, ymax - ymin)
    pad = 0.06 * span
    xlim = (xmin - pad, xmax + pad)
    ylim = (ymin - pad, ymax + pad)
    bounds_m = [xlim[0] * 1000, ylim[0] * 1000, xlim[1] * 1000, ylim[1] * 1000]
    GW = 900
    GH = int(round(GW * (ylim[1] - ylim[0]) / (xlim[1] - xlim[0])))
    extent = [xlim[0], xlim[1], ylim[0], ylim[1]]

    # Catchment mask
    mds = gdal.GetDriverByName("MEM").Create("", GW, GH, 1, gdal.GDT_Byte)
    mds.SetGeoTransform([bounds_m[0], (bounds_m[2] - bounds_m[0]) / GW, 0, bounds_m[3], 0, -(bounds_m[3] - bounds_m[1]) / GH])
    ds_c = ogr.Open(os.path.join(in_dir, "Catchment.shp"))
    lyr_c = ds_c.GetLayer(0)
    mds.SetProjection(lyr_c.GetSpatialRef().ExportToWkt())
    gdal.RasterizeLayer(mds, [1], lyr_c, burn_values=[1])
    mask = mds.GetRasterBand(1).ReadAsArray() > 0
    mds = None
    ds_c = None

    def grid(tif, alg, dtype, nod):
        ds = gdal.Warp("", tif, options=gdal.WarpOptions(format="MEM", outputBounds=bounds_m, width=GW, height=GH,
                                                          resampleAlg=alg, outputType=dtype, dstNodata=nod))
        a = ds.GetRasterBand(1).ReadAsArray().astype(float)
        ds = None
        return a

    dem = grid(os.path.join(in_dir, "DEM_Catchment_Clipped_UTM.tif"), "bilinear", gdal.GDT_Float32, -9999)
    lulc = grid(os.path.join(in_dir, "LULC_WorldCover_UTM.tif"), "near", gdal.GDT_Byte, 0)
    hsg = grid(os.path.join(in_dir, "Soil_HSG_250m_UTM.tif"), "near", gdal.GDT_Byte, 0)
    dem[(dem < -1000) | (~mask)] = np.nan

    ox = meta["outlet_snapped_utm"]["x"] / 1000.0
    oy = meta["outlet_snapped_utm"]["y"] / 1000.0
    bar = nice_bar_km(xlim[1] - xlim[0])

    def decorate(ax, title):
        ax.set_xlim(xlim)
        ax.set_ylim(ylim)
        ax.set_aspect("equal")
        ax.grid(True, alpha=0.45)
        ax.set_xlabel(f"{crs} Easting (km)", fontsize=9, fontweight="bold")
        ax.set_ylabel(f"{crs} Northing (km)", fontsize=9, fontweight="bold")
        ax.tick_params(labelsize=8)
        for _, rings in catch_feats:
            for pts in rings:
                ax.plot(pts[:, 0], pts[:, 1], color=NAVY, lw=1.6, zorder=6)
        nx = xlim[0] + 0.07 * (xlim[1] - xlim[0])
        ny = ylim[1] - 0.13 * (ylim[1] - ylim[0])
        ax.annotate("N", xy=(nx, ny + 0.06 * (ylim[1] - ylim[0])), xytext=(nx, ny),
                    arrowprops=dict(facecolor=NAVY, edgecolor=NAVY, width=2.5, headwidth=8, headlength=8),
                    ha="center", va="center", fontsize=11, fontweight="bold", color=NAVY, zorder=10)
        bx1 = xlim[1] - 0.05 * (xlim[1] - xlim[0])
        bx0 = bx1 - bar
        by = ylim[0] + 0.05 * (ylim[1] - ylim[0])
        ax.plot([bx0, bx1], [by, by], color=NAVY, lw=3, zorder=10)
        ax.text((bx0 + bx1) / 2, by + 0.02 * (ylim[1] - ylim[0]), f"{bar:g} km", ha="center",
                fontsize=8, fontweight="bold", color=NAVY, zorder=10)
        ax.set_title(title, fontsize=11, fontweight="bold", color=NAVY)

    ls = LightSource(azdeg=315, altdeg=45)
    dem_fill = np.where(np.isnan(dem), np.nanmin(dem), dem)

    # ---- Fig 1: Catchment boundary on satellite image
    sat = os.path.join(in_dir, "Satellite_Imagery_UTM.tif")
    if os.path.exists(sat):
        ds = gdal.Open(sat)
        g = ds.GetGeoTransform()
        img = np.moveaxis(ds.ReadAsArray()[:3], 0, 2)
        sx = [g[0] / 1000.0, (g[0] + g[1] * ds.RasterXSize) / 1000.0]
        sy = [(g[3] + g[5] * ds.RasterYSize) / 1000.0, g[3] / 1000.0]
        ds = None
        dx, dy = sx[1] - sx[0], sy[1] - sy[0]
        fig, ax = plt.subplots(figsize=(8.6, min(9.4, 1.0 + 7.6 * dy / dx)), dpi=300)
        ax.imshow(img, extent=[sx[0], sx[1], sy[0], sy[1]], origin="upper", interpolation="lanczos", zorder=1)
        for _, rings in catch_feats:
            for pts in rings:
                ax.plot(pts[:, 0], pts[:, 1], color="black", lw=3.4, alpha=0.75, zorder=4)
                ax.plot(pts[:, 0], pts[:, 1], color="#ffe600", lw=1.7, zorder=5)
        ax.scatter([ox], [oy], s=85, color="#dc2626", edgecolor="white", lw=1.3, zorder=7)
        halo = [pe_.withStroke(linewidth=2.6, foreground="black")]
        o_w = meta["outlet_wgs84"]
        ax.legend(handles=[plt.Line2D([], [], color="#ffe600", lw=2.2, path_effects=[pe_.withStroke(linewidth=4, foreground="black")],
                                      label=f"Catchment boundary ({m['area_km2']:,.1f} km²)"),
                           plt.Line2D([], [], marker="o", ls="", color="#dc2626", markeredgecolor="white", ms=9,
                                      label=f"Outlet ({abs(o_w['lat']):.4f}° {'N' if o_w['lat'] >= 0 else 'S'}, {abs(o_w['lon']):.4f}° {'E' if o_w['lon'] >= 0 else 'W'})")],
                  loc="lower left", fontsize=8.5, framealpha=0.92)
        nx, ny = sx[0] + 0.055 * dx, sy[1] - 0.115 * dy
        ax.annotate("", xy=(nx, ny + 0.085 * dy), xytext=(nx, ny + 0.02 * dy), zorder=8,
                    arrowprops=dict(facecolor="white", edgecolor="black", width=4, headwidth=12, headlength=11))
        ax.text(nx, ny, "N", color="white", fontsize=13, fontweight="bold", ha="center", va="center", path_effects=halo, zorder=8)
        b1 = sx[1] - 0.04 * dx
        by = sy[0] + 0.045 * dy
        ax.plot([b1 - bar, b1], [by, by], color="black", lw=6, solid_capstyle="butt", zorder=7)
        ax.plot([b1 - bar, b1], [by, by], color="white", lw=3.2, solid_capstyle="butt", zorder=8)
        ax.text(b1 - bar / 2, by + 0.014 * dy, f"{bar:g} km", color="white", ha="center", va="bottom", fontsize=10, fontweight="bold", path_effects=halo, zorder=8)
        ax.set_xlim(sx)
        ax.set_ylim(sy)
        ax.set_aspect("equal")
        ax.tick_params(labelsize=8)
        ax.set_xlabel(f"{crs} Easting (km)", fontsize=9, fontweight="bold")
        ax.set_ylabel(f"{crs} Northing (km)", fontsize=9, fontweight="bold")
        ax.set_title(f"{bname} — Catchment Boundary on Satellite Image", fontsize=11, fontweight="bold", color=NAVY)
        ax.text(1.0, -0.085, "Imagery: Esri World Imagery (Esri, Maxar, Earthstar Geographics, and the GIS User Community)",
                transform=ax.transAxes, ha="right", va="top", fontsize=6.5, color="#475569")
        fig.tight_layout()
        fig.savefig(os.path.join(fig_dir, "Fig1_Catchment_on_Satellite_Image.jpg"), dpi=300, pil_kwargs={"quality": 90})
        plt.close(fig)
    else:
        print("SATELLITE_FIG_SKIPPED: run step1 --stage imagery first", flush=True)

    # ---- Fig 2: DEM
    fig, ax = plt.subplots(figsize=(8.6, 8.2), dpi=300)
    rgb = ls.shade(dem_fill, cmap=plt.get_cmap("terrain"), vert_exag=2.0, blend_mode="soft",
                   vmin=np.nanmin(dem), vmax=np.nanmax(dem))
    rgba = np.dstack([rgb[:, :, :3], np.where(mask, 1.0, 0.0)])
    ax.imshow(rgba, extent=extent, origin="upper", zorder=2)
    sm = plt.cm.ScalarMappable(cmap="terrain", norm=plt.Normalize(np.nanmin(dem), np.nanmax(dem)))
    cb = fig.colorbar(sm, ax=ax, fraction=0.04, pad=0.02, shrink=0.82)
    cb.set_label("Elevation (m a.m.s.l.)", fontsize=9, fontweight="bold")
    ax.scatter([ox], [oy], s=70, color="#dc2626", edgecolor="white", zorder=12, label="Snapped Outlet")
    ax.legend(loc="lower left", fontsize=8, framealpha=0.95)
    ax.text(0.02, 0.80, (f"Area: {m['area_km2']:,.2f} km²\nPerimeter: {m['perimeter_km']:,.2f} km\n"
                         f"Hmin / Hmax: {m['elev_min_m']:,.1f} / {m['elev_max_m']:,.1f} m\n"
                         f"Mean elev.: {m['elev_mean_m']:,.1f} m\nRelief ΔH: {m['relief_m']:,.1f} m\n"
                         f"Mean slope: {m['mean_basin_slope_pct']:.1f}%"),
            transform=ax.transAxes, fontsize=7.8, va="top",
            bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="#cbd5e1", alpha=0.94), zorder=11)
    decorate(ax, f"{bname} — Digital Elevation Model (Copernicus GLO-30, 30 m)")
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Fig2_DEM_Elevation_and_Catchment.png"), dpi=300)
    plt.close(fig)

    # ---- Fig 3: Streams & LFP
    fig, ax = plt.subplots(figsize=(8.6, 8.2), dpi=300)
    hs = ls.hillshade(dem_fill, vert_exag=2.0)
    ax.imshow(np.where(mask, hs, np.nan), cmap="Greys_r", extent=extent, origin="upper", alpha=0.55, zorder=1)
    max_order = max([int(a.get("grid_code") or 1) for a, _ in stream_feats] or [1])
    blues = plt.get_cmap("Blues")
    for attrs, parts in stream_feats:
        o = int(attrs.get("grid_code") or 1)
        for pts in parts:
            ax.plot(pts[:, 0], pts[:, 1], color=blues(0.35 + 0.6 * o / max_order), lw=0.4 + 0.45 * o, zorder=4)
    for _, parts in lfp_feats:
        for pts in parts:
            ax.plot(pts[:, 0], pts[:, 1], color="#dc2626", lw=2.0, zorder=7)
            ax.scatter([pts[0, 0]], [pts[0, 1]], marker="^", s=70, color="#f59e0b", edgecolor="black", zorder=12)
    ax.scatter([ox], [oy], s=60, color="#dc2626", edgecolor="white", zorder=12)
    handles = [plt.Line2D([], [], color=blues(0.35 + 0.6 * o / max_order), lw=0.4 + 0.45 * o,
                          label=f"Strahler Order {o} ({lfp['strahler_lengths_km'].get(str(o), 0):,.1f} km)")
               for o in range(1, max_order + 1)]
    handles += [plt.Line2D([], [], color="#dc2626", lw=2, label=f"Longest Flow Path ({m['longest_flow_path_km']:.2f} km)"),
                plt.Line2D([], [], marker="^", color="#f59e0b", ls="", markeredgecolor="black",
                           label=f"Upstream Divide ({lfp['divide_elev_m']:,.0f} m)"),
                plt.Line2D([], [], marker="o", color="#dc2626", ls="", label=f"Snapped Outlet ({lfp['outlet_elev_m']:,.1f} m)")]
    ax.legend(handles=handles, loc="lower left", fontsize=7.4, framealpha=0.95)
    decorate(ax, "Drainage Network (Strahler Orders) & Longest Hydraulic Flow Path")
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Fig3_Stream_Network_and_Longest_Flow_Path.png"), dpi=300)
    plt.close(fig)

    # ---- Fig 4: Profile & Tc
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(14, 5), dpi=300, gridspec_kw={"width_ratios": [1.5, 1]})
    d = np.array(lfp["profile_dist_km"])
    z = np.array(lfp["profile_elev_m"])
    a1.fill_between(d, z, z.min() - 20, color="#fef3c7", alpha=0.8)
    a1.plot(d, z, color=NAVY, lw=1.8, label="Longitudinal profile (DEM)")
    L = d[-1]
    a1.plot([0, L], [m["elev_max_m"], m["elev_min_m"]], "--", color="#dc2626", lw=1.3,
            label=f"Relief slope S = {m['channel_slope_pct']:.3f}%")
    a1.plot([0.15 * L, 0.90 * L], [lfp["z_85_m"], lfp["z_10_m"]], "-.", color="#059669", lw=1.4,
            label=f"10–85% slope = {lfp['slope_10_85_pct']:.3f}%")
    a1.text(0.02, 0.05, (f"Kirpich (1940):\nL = {m['longest_flow_path_m']:,.1f} m | S = {m['channel_slope_mm']:.5f}\n"
                         f"Tc = 0.0195·L^0.77·S^-0.385 = {m['tc_kirpich_min']:.1f} min = {m['tc_kirpich_hr']:.2f} hr"),
            transform=a1.transAxes, fontsize=8, family="monospace",
            bbox=dict(boxstyle="round", facecolor="#fffbeb", edgecolor="#f59e0b"))
    a1.set_xlabel("Distance from upstream divide (km)", fontweight="bold")
    a1.set_ylabel("Elevation (m a.m.s.l.)", fontweight="bold")
    a1.set_title(f"(a) Longitudinal Profile Along Longest Flow Path ({L:.2f} km)", fontweight="bold", color=NAVY)
    a1.grid(True, alpha=0.5)
    a1.legend(fontsize=8)
    tp = 0.6665 * m["tc_kirpich_hr"]
    labels = ["Kirpich (adopted)", "USBR / Calif. Culverts", "Kirpich (LFP slope)", "Kirpich (S10-85)", "Giandotti",
              "SCS lag (0.6 Tc)", "Time to peak Tp"]
    vals = [m["tc_kirpich_hr"], m["tc_usbr_hr"], m["tc_kirpich_lfp_hr"], m["tc_kirpich_1085_hr"],
            m["tc_giandotti_hr"], 0.6 * m["tc_kirpich_hr"], tp]
    cols = ["#1d4ed8", "#3b82f6", "#60a5fa", "#93c5fd", "#6366f1", "#f59e0b", "#dc2626"]
    bars = a2.barh(labels[::-1], vals[::-1], color=cols[::-1], edgecolor="black", lw=0.5)
    for b_, v in zip(bars, vals[::-1]):
        a2.text(v * 1.01, b_.get_y() + b_.get_height() / 2, f"{v:.2f} hr", va="center", fontsize=8, fontweight="bold")
    a2.set_xlim(0, max(vals) * 1.25)
    a2.set_xlabel("Time (hours)", fontweight="bold")
    a2.set_title("(b) Time of Concentration & Hydrograph Timing", fontweight="bold", color=NAVY)
    a2.tick_params(axis="y", labelsize=8)
    a2.grid(True, axis="x", alpha=0.5)
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Fig4_Longitudinal_Profile_and_Tc.png"), dpi=300)
    plt.close(fig)

    # ---- Fig 5: LULC, HSG, CN
    fig, axes = plt.subplots(1, 3, figsize=(17, 6), dpi=300)
    cls_grid = np.full(lulc.shape, "", dtype=object)
    lu_rgb = np.ones(lulc.shape + (4,))
    lu_rgb[..., 3] = 0
    present = {}
    for code, cname in WC_CODE_TO_CLASS.items():
        sel = mask & (lulc == code)
        if sel.any():
            cls_grid[sel] = cname
            c = matplotlib.colors.to_rgba(CLASS_COLORS[cname])
            lu_rgb[sel] = c
            present[cname] = present.get(cname, 0) + int(sel.sum())
    sel = mask & (cls_grid == "")
    cls_grid[sel] = "Bare soil / desert"
    lu_rgb[sel] = matplotlib.colors.to_rgba(CLASS_COLORS["Bare soil / desert"])
    axes[0].imshow(lu_rgb, extent=extent, origin="upper", zorder=2)
    tot_px = max(1, int(mask.sum()))
    axes[0].legend(handles=[mpatches.Patch(color=CLASS_COLORS[k], label=f"{k} ({v / tot_px * 100:.2f}%)")
                            for k, v in sorted(present.items(), key=lambda x: -x[1])],
                   loc="lower left", fontsize=7, framealpha=0.94)
    decorate(axes[0], "(a) Land Cover (ESA WorldCover)")

    hs_rgb = np.ones(hsg.shape + (4,))
    hs_rgb[..., 3] = 0
    hsg_present = []
    for k, (col, lab) in HSG_COLS.items():
        sel = mask & (hsg == k)
        if sel.any():
            hs_rgb[sel] = matplotlib.colors.to_rgba(col)
            hsg_present.append(mpatches.Patch(color=col, label=f"{lab} ({sel.sum() / tot_px * 100:.1f}%)"))
    axes[1].imshow(hs_rgb, extent=extent, origin="upper", zorder=2)
    axes[1].legend(handles=hsg_present, loc="lower left", fontsize=7, framealpha=0.94)
    decorate(axes[1], "(b) Hydrologic Soil Group (SoilGrids + Slope)")

    cn_grid = np.full(hsg.shape, np.nan)
    for cname, cns in CN_TABLE.items():
        for h in range(1, 5):
            cn_grid[mask & (cls_grid == cname) & (hsg == h)] = cns[h - 1]
    vmin = np.nanmin(cn_grid) if np.isfinite(np.nanmin(cn_grid)) else 60
    im = axes[2].imshow(cn_grid, cmap="YlOrRd", vmin=min(vmin, 70), vmax=100, extent=extent, origin="upper", zorder=2)
    cb = fig.colorbar(im, ax=axes[2], fraction=0.042, pad=0.02, shrink=0.8)
    cb.set_label("SCS Curve Number (AMC II)", fontsize=9, fontweight="bold")
    axes[2].text(0.03, 0.80, f"Area-weighted CN_II = {res['CN']:.2f}\nS = {res['S_MM']:.2f} mm\nIa = {0.2 * res['S_MM']:.2f} mm",
                 transform=axes[2].transAxes, fontsize=8, va="top",
                 bbox=dict(boxstyle="round", facecolor="white", edgecolor="#cbd5e1"), zorder=11)
    decorate(axes[2], f"(c) Composite Curve Number (CN = {res['CN']:.2f})")
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Fig5_LULC_Soil_HSG_and_Composite_CN.png"), dpi=300)
    plt.close(fig)

    # ---- Fig 6: Collected rainfall P vs Years
    recs = rain["annual_records"]
    yrs = np.array([r["year"] for r in recs])
    pdly = np.array([r["selected_daily_max_mm"] for r in recs])
    p24 = np.array([r["true_24h_max_mm"] for r in recs])
    pe = np.array([r["era5_max_mm"] for r in recs])
    pn = np.array([r["nasa_max_mm"] for r in recs])
    ann = np.array([r["annual_envelope_mm"] for r in recs])
    ds24 = rf["design_storms_24h_mm"]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(13.8, 8.0), dpi=300, gridspec_kw={"height_ratios": [1.28, 1]})
    a1.bar(yrs, pdly, width=0.68, color="#2563eb", edgecolor="#1e40af", lw=0.7, label="Observed daily max P_daily", zorder=3)
    a1.bar(yrs, p24 - pdly, bottom=pdly, width=0.68, color="#93c5fd", edgecolor="#1e40af", lw=0.7,
           label="Hershfield 24-hr adjustment (P24 = 1.13·P_daily)", zorder=3)
    a1.axhline(rain["mean_24h_max_mm"], color="#0f172a", ls="--", lw=1.4, label=f"Mean P24 = {rain['mean_24h_max_mm']:.2f} mm", zorder=4)
    x_lab = yrs[-1] + 0.8
    for T, col, lsty in [(5, "#16a34a", "-."), (10, "#d97706", "--"), (25, "#9333ea", "--"), (50, "#ea580c", ":"), (100, "#dc2626", "-")]:
        v = ds24[f"{T}-year"]
        a1.axhline(v, color=col, ls=lsty, lw=1.2, alpha=0.9, zorder=2)
        a1.text(x_lab, v, f"{T}-yr ({v:.1f} mm)", color=col, fontsize=7.8, fontweight="bold", va="center",
                bbox=dict(boxstyle="round,pad=0.15", facecolor="white", edgecolor="none", alpha=0.85))
    for r in sorted(recs, key=lambda x: -x["true_24h_max_mm"])[:6]:
        a1.annotate(f"{r['year']}\n{r['true_24h_max_mm']:.1f} mm", (r["year"], r["true_24h_max_mm"]), xytext=(0, 5),
                    textcoords="offset points", ha="center", fontsize=7.3, fontweight="bold", color=NAVY,
                    bbox=dict(boxstyle="round,pad=0.18", facecolor="#fef3c7", edgecolor="#f59e0b", lw=0.7), zorder=6)
    a1.set_xlim(yrs[0] - 1.2, yrs[-1] + 5.0)
    a1.set_ylim(0, max(ds24["100-year"], p24.max()) * 1.18)
    a1.set_xticks(yrs[::2])
    a1.tick_params(axis="x", labelsize=8)
    a1.set_ylabel("Maximum storm rainfall P (mm)", fontweight="bold")
    a1.set_title(f"(a) Collected Annual Maximum Storm Precipitation vs. Years ({rain['period']}) & {freq['adopted_name']} Design Depths",
                 fontsize=10.8, fontweight="bold", color=NAVY)
    a1.grid(True, axis="y", alpha=0.45)
    a1.legend(loc="upper left", fontsize=8, ncol=2, framealpha=0.95)
    a2r = a2.twinx()
    a2.bar(yrs, ann, width=0.66, color="#cbd5e1", edgecolor="#94a3b8", alpha=0.75,
           label=f"Annual total rainfall (mean {rain['mean_annual_total_mm']:.1f} mm/yr)")
    a2r.plot(yrs, pe, color="#0284c7", marker="o", ms=4, lw=1.5, label="ERA5-Land daily max (5-node grid)")
    a2r.plot(yrs, pn, color="#ea580c", marker="s", ms=4, lw=1.4, ls="--", label="NASA POWER daily max")
    a2.set_xlim(yrs[0] - 1.2, yrs[-1] + 5.0)
    a2.set_xticks(yrs[::2])
    a2.tick_params(axis="x", labelsize=8)
    a2.set_ylim(0, max(ann.max(), 1) * 1.25)
    a2r.set_ylim(0, max(pdly.max(), 1) * 1.3)
    a2.set_xlabel(f"Observation year ({rain['period']}, N = {rain['n_years']} yrs / {rain['total_daily_records']:,} daily records)", fontweight="bold")
    a2.set_ylabel("Annual total (mm/yr)", fontweight="bold")
    a2r.set_ylabel("Daily max storm (mm/day)", fontweight="bold")
    a2.set_title("(b) Dual-Archive Cross-Check (ERA5-Land vs. NASA POWER) & Annual Total Rainfall", fontsize=10.8, fontweight="bold", color=NAVY)
    a2.grid(True, axis="y", alpha=0.42)
    h1, l1 = a2.get_legend_handles_labels()
    h2, l2 = a2r.get_legend_handles_labels()
    a2r.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8, ncol=3, framealpha=0.95)
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Fig6_Collected_Historical_Rainfall.png"), dpi=300)
    plt.close(fig)

    # ---- Fig 7: Frequency fits & IDF
    n = rain["bell_exponent"]
    mean_p, std_p, N = rain["mean_24h_max_mm"], rain["std_24h_max_mm"], rain["n_years"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13.8, 5.1), dpi=300)
    sp = np.sort(p24)[::-1]
    a1.scatter((N + 1.0) / np.arange(1, N + 1), sp, color="#1e293b", s=30, alpha=0.85, label="Collected AMS (Weibull T=(N+1)/m)", zorder=4)
    for key, col in (("gumbel", "#2563eb"), ("lp3", "#dc2626")):
        c = freq["candidates"].get(key)
        if c:
            on = key == freq["adopted"]
            cv = np.array(c["curve_mm"])
            a1.plot(np.array(c["curve_T"])[cv >= 0], cv[cv >= 0], color=col, lw=2.4 if on else 1.4, ls="-" if on else "--", zorder=5 if on else 3,
                    label=f"{c['name']}{' (adopted)' if on else ''}: SE = {c['standard_error_mm']:.2f} mm")
    rv = [ds24[f"{T}-year"] for T in RPS]
    a1.scatter(RPS, rv, color="#f59e0b", edgecolor="#0f172a", s=65, zorder=6, label="Design return periods")
    for T, v in zip(RPS, rv):
        a1.annotate(f"{T}-yr: {v:.2f}", (T, v), xytext=(-20, 10), textcoords="offset points", fontsize=7.8, fontweight="bold",
                    bbox=dict(boxstyle="round,pad=0.18", facecolor="#fffbeb", edgecolor="#fcd34d", lw=0.7), zorder=7)
    a1.set_xscale("log")
    a1.set_xlim(1, 165)
    a1.set_ylim(0, max([sp.max()] + [c["depths_24h_mm"]["100-year"] for c in freq["candidates"].values()]) * 1.3)
    a1.set_xlabel("Return period T (years, log)", fontweight="bold")
    a1.set_ylabel("24-hour depth P24 (mm)", fontweight="bold")
    a1.set_title(f"(a) Frequency Fit: {freq['adopted_name']} Adopted", fontweight="bold", color=NAVY)
    a1.grid(True, which="both", alpha=0.45)
    a1.legend(fontsize=8, loc="upper left")
    dh = np.logspace(np.log10(5 / 60), np.log10(24), 150)
    tch = m["tc_kirpich_hr"]
    for c, T in zip(RP_COLS, RPS):
        p = ds24[f"{T}-year"]
        a2.plot(dh, p * (dh / 24) ** n / dh, color=c, lw=2, label=f"{T}-yr (i@Tc = {rf['intensities_at_Tc_mm_hr'][f'{T}-year']:.2f} mm/hr)")
        a2.scatter([tch], [rf["intensities_at_Tc_mm_hr"][f"{T}-year"]], color=c, edgecolor="black", s=30, zorder=6)
    a2.axvline(tch, color="#0f172a", ls="--", lw=1.5, label=f"Tc = {tch:.2f} hr")
    a2.set_xscale("log")
    a2.set_yscale("log")
    a2.set_xlabel("Duration D (hours, log)", fontweight="bold")
    a2.set_ylabel("Intensity i (mm/hr, log)", fontweight="bold")
    a2.set_title("(b) Intensity–Duration–Frequency Curves (5 min – 24 hr)", fontweight="bold", color=NAVY)
    a2.grid(True, which="both", alpha=0.45)
    a2.legend(fontsize=7.8, loc="upper right")
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Fig7_Rainfall_Frequency_and_IDF_Curves.png"), dpi=300)
    plt.close(fig)

    # ---- Fig 8: Hydrographs
    th, hy = [], {T: [] for T in RPS}
    with open(os.path.join(run_dir, f"{slug}_Runoff_hydrographs.csv"), "r", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            th.append(float(r["Time_hr"]))
            for T in RPS:
                hy[T].append(float(r[f"{T}-year"]))
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13.8, 5.2), dpi=300, gridspec_kw={"width_ratios": [1.45, 1]})
    for c, T in zip(RP_COLS, RPS):
        a1.plot(th, hy[T], color=c, lw=2.1, label=f"{T}-yr (qp = {res[f'QP_{T}YEAR_CMS']:,.1f} m³/s)")
    q100 = res["QP_100YEAR_CMS"]
    a1.axvline(tp, color="#6b7280", ls=":", lw=1.3)
    a1.set_xlim(0, max(th))
    a1.set_ylim(0, max(q100, 1e-3) * 1.12)
    a1.set_xlabel("Time from storm onset (hours)", fontweight="bold")
    a1.set_ylabel("Discharge Q (m³/s)", fontweight="bold")
    a1.set_title(f"(a) SCS Unit Flood Hydrographs (Tp = {tp:.2f} hr)", fontweight="bold", color=NAVY)
    a1.grid(True, alpha=0.5)
    a1.legend(fontsize=8)
    x = np.arange(len(RPS))
    vols = [res[f"VOL_{T}YEAR_M3"] / 1e6 for T in RPS]
    pks = [res[f"QP_{T}YEAR_CMS"] for T in RPS]
    b1 = a2.bar(x - 0.19, vols, width=0.38, color="#2563eb", label="Runoff volume (10⁶ m³)")
    a2r = a2.twinx()
    b2 = a2r.bar(x + 0.19, pks, width=0.38, color="#ea580c", label="Peak discharge (m³/s)")
    for b_ in b1:
        a2.text(b_.get_x() + b_.get_width() / 2, b_.get_height(), f"{b_.get_height():.2f}", ha="center", va="bottom", fontsize=7, color="#1e40af", fontweight="bold")
    for b_ in b2:
        a2r.text(b_.get_x() + b_.get_width() / 2, b_.get_height(), f"{b_.get_height():,.0f}", ha="center", va="bottom", fontsize=7, color="#9a3412", fontweight="bold")
    a2.set_xticks(x)
    a2.set_xticklabels([f"{T}-yr" for T in RPS])
    a2.set_ylim(0, max(max(vols), 1e-6) * 1.2)
    a2r.set_ylim(0, max(max(pks), 1e-6) * 1.2)
    a2.set_ylabel("Volume (10⁶ m³)", fontweight="bold", color="#1e40af")
    a2r.set_ylabel("Peak (m³/s)", fontweight="bold", color="#9a3412")
    a2.set_title("(b) Flood Volume & Peak by Return Period", fontweight="bold", color=NAVY)
    h1, l1 = a2.get_legend_handles_labels()
    h2, l2 = a2r.get_legend_handles_labels()
    a2.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "Fig8_SCS_Flood_Hydrographs_and_Peaks.png"), dpi=300)
    plt.close(fig)

    print("FIGURES_SUCCESS=" + fig_dir, flush=True)


if __name__ == "__main__":
    main()
