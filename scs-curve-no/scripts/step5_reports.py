# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
step5_reports.py — Consulting-Grade Report Builder (Word .docx + standalone HTML + PDF)
Builds ONE shared content model from the JSON outputs of steps 2-3 and renders it to:
  <work_dir>/<Slug>_Hydrological_Study_Report.docx   (editable; requires python-docx)
  <work_dir>/<Slug>_Hydrological_Study_Report.html   (self-contained, base64 figures)
  <work_dir>/<Slug>_Hydrological_Study_Report.pdf    (headless Chrome/Edge; use --no-pdf to skip)
Pure-Python (no arcpy / no GDAL). Run with any Python that has python-docx installed.
"""
import argparse
import base64
import html
import json
import math
import os
import shutil
import subprocess
import tempfile

RPS = [2, 5, 10, 25, 50, 100]
CN_TABLE = {"Bare soil / desert": (77, 86, 91, 94), "Grassland": (49, 69, 79, 84), "Agricultural": (67, 78, 85, 89),
            "Water": (100, 100, 100, 100), "Shrubland": (55, 72, 81, 86), "Tree cover": (36, 60, 73, 79),
            "Commercial": (89, 92, 94, 95)}


# ----------------------------------------------------------------------------
# Content model
# ----------------------------------------------------------------------------
def build_blocks(wd):
    in_dir = os.path.join(wd, "Input_Data")
    with open(os.path.join(wd, "Analysis_Complete_Summary.json"), encoding="utf-8") as f:
        meta = json.load(f)
    oi_p = os.path.join(in_dir, "outlet_info.json")
    if os.path.exists(oi_p) and not meta.get("source_outlet_file"):
        meta["source_outlet_file"] = json.load(open(oi_p, encoding="utf-8")).get("source_outlet_file", "")
    with open(os.path.join(in_dir, "lfp_and_streams_summary.json"), encoding="utf-8") as f:
        lfp = json.load(f)
    with open(os.path.join(wd, "Rainfall_IDF", "Collected_Rainfall_Summary.json"), encoding="utf-8") as f:
        rain = json.load(f)
    with open(os.path.join(wd, "Rainfall_IDF", "Frequency_Analysis.json"), encoding="utf-8") as f:
        freq = json.load(f)
    stats_p = os.path.join(in_dir, "raster_fetch_stats.json")
    soil_stats = json.load(open(stats_p, encoding="utf-8")) if os.path.exists(stats_p) else {}

    m, rf, res = meta["morphometry"], meta["rainfall_frequency"], meta["scs_runoff_results"]
    A, L, P = m["area_km2"], m["longest_flow_path_km"], m["perimeter_km"]
    tc = m["tc_kirpich_hr"]
    D, Tlag = 0.133 * tc, 0.6 * tc
    Tp = D / 2 + Tlag
    cn = res["CN"]
    cn1 = 4.2 * cn / (10 - 0.058 * cn)
    cn3 = 23 * cn / (10 + 0.13 * cn)
    s1, s3 = 25400 / cn1 - 254, 25400 / cn3 - 254
    Rf, Rc, Re = A / L ** 2, 4 * math.pi * A / P ** 2, 2 * math.sqrt(A / math.pi) / L
    Dd = lfp["total_stream_length_km"] / A
    o = meta["outlet_wgs84"]
    bname = meta["basin_display_name"]
    n_exp = rain.get("bell_exponent", 0.28)

    B = []
    add = B.append
    add(("title", {
        "tag": "TECHNICAL HYDROLOGICAL & DRAINAGE ENGINEERING REPORT",
        "title": "Watershed Delineation, Morphometric Analysis, Historical Rainfall & IDF Frequency Modeling, and SCS-CN Flood Assessment",
        "sub": f"{bname} — Catchment Outlet at {latlon(o)}",
        "meta": [("OUTLET (WGS 84)", f"{o['lat']:.6f}°, {o['lon']:.6f}°"),
                 ("PROJECTED CRS", f"{meta['utm_crs_name']} (EPSG:{meta['utm_epsg']})"),
                 ("PLATFORM", platform_label(meta))]}))
    add(("h1", "Executive Summary"))
    add(("p", f"This report documents a complete GIS-based hydrological and surface runoff study for the catchment draining to the "
              f"specified outlet ({latlon(o)}). The upstream basin was delineated from the 30 m Copernicus GLO-30 DEM, "
              f"parameterized for morphometry and Time of Concentration (Tc), intersected with ESA WorldCover land cover and ISRIC SoilGrids-derived "
              f"Hydrologic Soil Groups to derive an area-weighted USDA-NRCS Curve Number, and evaluated under 2- to 100-year design storms calibrated "
              f"from a collected {rain['n_years']}-year ({rain['period']}) daily rainfall archive using the {freq['adopted_name']} distribution, the "
              f"{'better fit of' if freq['adopted'] == freq['best_fit'] else 'distribution set by the user from'} Gumbel EV1 and Log-Pearson III."))
    sens_p = os.path.join(wd, "Runoff_Results", "Sensitivity_100yr.json")
    sens = None
    if os.path.exists(sens_p):
        with open(sens_p, encoding="utf-8") as f:
            sens = json.load(f)
        b0, pk = sens["rows"][0], [r["peak_nrcs"] for r in sens["rows"]]
        msg = (f"The 100-year peak is a screening value and needs local gauge data before design use. The NRCS equation gives {b0['peak_nrcs']:,.1f} m³/s and a distributed SCS Type II storm gives {b0['peak_type2']:,.1f} m³/s. "
               f"Changing one input at a time moves the NRCS peak from {min(pk):,.1f} to {max(pk):,.1f} m³/s (Section 6.2).")
        if b0["peak_nrcs"] > 0 and b0["peak_type2"] < 0.6 * b0["peak_nrcs"]:
            msg += f" The basin responds quickly (Tc = {tc:.2f} hr), so placing 24 hours of runoff in one short unit duration overstates the peak. The Type II value is the more realistic one here."
        add(("note", msg))
    add(("kpi", [
        ("DRAINAGE AREA", f"{A:,.2f} km²", f"Perimeter {P:,.2f} km | Relief {m['relief_m']:,.1f} m"),
        ("LONGEST FLOW PATH", f"{L:.2f} km", f"Slope S = {m['channel_slope_pct']:.3f}%"),
        ("TIME OF CONCENTRATION", f"{tc:.2f} hr", f"Kirpich ({m['tc_kirpich_min']:.1f} min) | Tp = {Tp:.2f} hr"),
        ("COMPOSITE CN (AMC II)", f"{cn:.2f}", f"S = {res['S_MM']:.2f} mm | Ia = {0.2 * res['S_MM']:.2f} mm"),
        ("100-YR DESIGN STORM", f"{rf['design_storms_24h_mm']['100-year']:.2f} mm", f"Net runoff Q = {res['Q_100YEAR_MM']:.2f} mm"),
        ("100-YR PEAK FLOW", f"{res['QP_100YEAR_CMS']:,.1f} m³/s", f"Volume {res['VOL_100YEAR_M3'] / 1e6:.2f} million m³"),
    ]))

    has_sat = os.path.exists(os.path.join(wd, "Report_Figures", "Fig1_Catchment_on_Satellite_Image.jpg"))
    if has_sat:
        add(("fig", ("Fig1_Catchment_on_Satellite_Image.jpg", f"Catchment boundary ({A:,.2f} km²) and outlet on satellite imagery (Esri World Imagery).")))

    add(("h1", "1. Geospatial & Hydrometeorological Data Sources"))
    add(("p", f"All datasets were projected to {meta['utm_crs_name']} (EPSG:{meta['utm_epsg']}) before area, length, slope and volume calculations."))
    add(("table", {"head": ["Dataset", "Source & Product", "Resolution", "Processing & Role"], "widths": [30, 44, 26, 78], "rows": [
        ["Catchment outlet", f"Client file ({os.path.basename(meta.get('source_outlet_file', 'KML/KMZ/SHP')) if meta.get('source_outlet_file') else 'KML/KMZ/SHP'})", "Point",
         f"Projected to UTM ({meta['outlet_raw_utm']['x']:,.1f} E, {meta['outlet_raw_utm']['y']:,.1f} N) and snapped {meta['outlet_snapped_utm']['snap_shift_m']:.1f} m to the D8 channel."],
        ["DEM", "Copernicus DEM GLO-30 (ESA / Airbus)", "30 m", "Mosaicked, projected (bilinear), depression-filled; used for delineation, streams and Tc."],
        ["Land use / cover", "ESA WorldCover v200 (2021)", f"10 m → {soil_stats.get('lulc_res_m', 30):.0f} m mode", "Clipped, vectorized and mapped to NRCS TR-55 classes (field LU)."],
        ["Soil / HSG", "ISRIC SoilGrids v2.0 + DEM slope", "250 m", "Depth-weighted clay/sand (0–30 cm) + NEH-630 Ch.7 shallow-bedrock slope rules → HSG A/B/C/D."],
        *([["Satellite image", "Esri World Imagery", "Mosaic, dates vary", "Background of the location map (Figure 1); not used in the calculations."]] if has_sat else []),
        ["Rainfall", "Open-Meteo ERA5-Land (5-node grid) & NASA POWER", f"Daily ({rain['period']})", f"{rain['total_daily_records']:,} days; annual maxima × 1.13 Hershfield; {freq['adopted_name']}."],
    ]}))

    add(("h1", "2. Watershed Delineation, Topography & Stream Network"))
    add(("h2", "2.1 D8 Hydrological Conditioning & Outlet Verification"))
    add(("bullets", [
        "Boundary check: the catchment lies more than 1 km inside the DEM window, so it is not clipped.",
        "Depression filling (Fill) followed by D8 flow direction and accumulation" + (" (open-source: priority-flood filling, pyflwdir)." if meta.get("engine") == "open" else " in ArcGIS Pro Spatial Analyst."),
        f"Pour-point snapping: the client outlet was snapped {meta['outlet_snapped_utm']['snap_shift_m']:.1f} m to the highest-accumulation channel cell "
        f"({meta['outlet_snapped_utm']['x']:,.1f} E, {meta['outlet_snapped_utm']['y']:,.1f} N), yielding a drainage area of {A:,.2f} km².",
    ]))
    add(("fig", ("Fig2_DEM_Elevation_and_Catchment.png", f"Shaded-relief Copernicus GLO-30 DEM of the delineated catchment ({A:,.2f} km²) with the snapped outlet.")))
    add(("h2", "2.2 Basin Morphometry & Strahler Stream Network"))
    add(("table", {"head": ["Parameter", "Symbol / Formula", "Value"], "widths": [70, 50, 58], "rows": [
        ["Drainage area", "A", f"{A:,.2f} km²"],
        ["Basin perimeter", "P", f"{P:,.2f} km"],
        ["Min / max / mean elevation", "Hmin / Hmax / Hmean", f"{m['elev_min_m']:,.2f} / {m['elev_max_m']:,.2f} / {m['elev_mean_m']:,.2f} m"],
        ["Total relief", "ΔH = Hmax − Hmin", f"{m['relief_m']:,.2f} m"],
        ["Longest hydraulic flow path", "L", f"{L:.3f} km ({m['longest_flow_path_m']:,.1f} m)"],
        ["Relief slope", "S = ΔH / L", f"{m['channel_slope_pct']:.3f}% ({m['channel_slope_mm']:.5f} m/m)"],
        ["Traced LFP slope / USGS 10–85 slope", "S_LFP / S10–85", f"{lfp['lfp_overall_slope_pct']:.3f}% / {lfp['slope_10_85_pct']:.3f}%"],
        ["Mean basin terrain slope", "S_basin", f"{m['mean_basin_slope_pct']:.2f}%"],
        ["Horton form factor", "Rf = A / L²", f"{Rf:.3f}"],
        ["Schumm elongation ratio", "Re = 2√(A/π) / L", f"{Re:.3f}"],
        ["Miller circularity ratio", "Rc = 4πA / P²", f"{Rc:.3f}"],
        ["Drainage density (mapped)", "Dd = ΣL / A", f"{Dd:.3f} km/km²"],
    ]}))
    add(("p", f"Streams were initiated at a threshold of {lfp['stream_threshold_cells']:,} cells ({lfp['stream_threshold_km2']} km²) and classified with StreamOrder (STRAHLER), "
              f"totalling {lfp['total_stream_length_km']:,.2f} km of channels."))
    add(("fig", ("Fig3_Stream_Network_and_Longest_Flow_Path.png", f"Strahler stream network and the traced {L:.2f} km D8 longest flow path from the divide ({lfp['divide_elev_m']:,.1f} m) to the outlet ({lfp['outlet_elev_m']:,.1f} m).")))
    tot = lfp["total_stream_length_km"] or 1
    srows = [[f"Order {k}", f"{v:,.2f}", f"{v / tot * 100:.1f}%"] for k, v in lfp["strahler_lengths_km"].items()]
    srows.append(["Total", f"{tot:,.2f}", "100.0%"])
    add(("table", {"head": ["Strahler order", "Channel length (km)", "Share (%)"], "widths": [60, 60, 58], "rows": srows, "tot_last": True}))

    add(("h1", "3. Detailed Derivation of Time of Concentration (Tc)"))
    add(("p", f"FlowLength (DOWNSTREAM) identified the maximum hydraulic path L = {m['longest_flow_path_m']:,.1f} m, traced over {lfp['n_vertices']:,} D8 cells to extract the longitudinal profile."))
    add(("h2", "3.1 Kirpich (1940) — Adopted"))
    add(("eq", [
        "Tc (min) = 0.0195 · L^0.77 · S^−0.385 ,   Tc (hr) = Tc (min) / 60",
        f"L^0.77 = ({m['longest_flow_path_m']:,.1f})^0.77 = {m['longest_flow_path_m'] ** 0.77:,.2f}",
        f"S^−0.385 = ({m['channel_slope_mm']:.6f})^−0.385 = {m['channel_slope_mm'] ** -0.385:.4f}",
        f"Tc = 0.0195 × {m['longest_flow_path_m'] ** 0.77:,.2f} × {m['channel_slope_mm'] ** -0.385:.4f} = {m['tc_kirpich_min']:.2f} min = {tc:.4f} hr",
    ]))
    add(("h2", "3.2 Multi-Method Cross-Validation & Hydrograph Timing"))
    add(("table", {"head": ["Method", "Formula", "Tc (hr)"], "widths": [62, 80, 36], "hl_first": True, "rows": [
        ["Kirpich — relief slope (adopted)", "0.0195·L^0.77·S^−0.385 / 60", f"{tc:.2f}"],
        ["USBR / California Culverts", "(0.87075·L_km³ / ΔH)^0.385", f"{m['tc_usbr_hr']:.2f}"],
        ["Kirpich — traced LFP slope", "0.0195·L^0.77·S_LFP^−0.385 / 60", f"{m['tc_kirpich_lfp_hr']:.2f}"],
        ["Kirpich — USGS 10–85% slope", "0.0195·L^0.77·S10–85^−0.385 / 60", f"{m['tc_kirpich_1085_hr']:.2f}"],
        ["Giandotti (1934)", "(4√A + 1.5L) / (0.8√(Hmean − Hmin))", f"{m['tc_giandotti_hr']:.2f}"],
    ]}))
    add(("p", f"SCS unit-hydrograph timing from the adopted Tc: D = 0.133·Tc = {D:.2f} hr, Tlag = 0.6·Tc = {Tlag:.2f} hr, Tp = D/2 + Tlag = {Tp:.2f} hr."))
    add(("fig", ("Fig4_Longitudinal_Profile_and_Tc.png", "(a) Longitudinal profile along the longest flow path with slope definitions; (b) comparison of Tc methods and SCS timing parameters.")))

    add(("h1", "4. Land Cover, Hydrologic Soil Groups & Composite Curve Number"))
    hsg = meta.get("soil_hsg_km2", {})
    hsg_tot = sum(hsg.values()) or 1
    hsg_txt = ", ".join(f"HSG {k}: {v / hsg_tot * 100:.2f}% ({v * A / hsg_tot:,.2f} km²)" for k, v in sorted(hsg.items()))
    add(("p", "HSGs were derived from ISRIC SoilGrids v2.0 depth-weighted clay and sand fractions"
              + (f" (mean clay {soil_stats['mean_clay_pct']}%, mean sand {soil_stats['mean_sand_pct']}%)" if soil_stats.get("mean_clay_pct") else "")
              + f" combined with NEH-630 Ch.7 slope rules (≥18% at least HSG C; ≥30% HSG D). Distribution: {hsg_txt}."))
    add(("fig", ("Fig5_LULC_Soil_HSG_and_Composite_CN.png", f"(a) ESA WorldCover land cover, (b) Hydrologic Soil Groups, (c) composite CN map (area-weighted CN_II = {cn:.2f}).")))
    lu = meta.get("land_use_km2", {})
    lu_tot = sum(lu.values()) or 1
    lrows = []
    for k, v in sorted(lu.items(), key=lambda x: -x[1]):
        a_s = v * A / lu_tot
        c = CN_TABLE.get(k, (77, 86, 91, 94))
        lrows.append([k, "< 0.01" if a_s < 0.005 else f"{a_s:,.2f}", f"{a_s / A * 100:.3f}%", *[str(x) for x in c]])
    lrows.append(["Total", f"{A:,.2f}", "100.000%", "—", "—", "CN_II =", f"{cn:.2f}"])
    add(("table", {"head": ["Land cover (LU)", "Area (km²)", "Share", "CN A", "CN B", "CN C", "CN D"],
                   "widths": [46, 26, 26, 20, 20, 20, 20], "rows": lrows, "tot_last": True}))
    add(("note", f"Composite CN_II = ΣAi·CNi / ΣAi = {cn:.4f}; S = 25400/CN − 254 = {res['S_MM']:.2f} mm; Ia = 0.2S = {0.2 * res['S_MM']:.2f} mm. "
                 f"AMC sensitivity: dry AMC I → CN = {cn1:.2f} (S = {s1:.1f} mm); wet AMC III → CN = {cn3:.2f} (S = {s3:.1f} mm). "
                 "Every land-use and soil fragment is weighted by its area."))

    add(("h1", f"5. Collected Historical Rainfall, Frequency Analysis & IDF Curves ({rain['period']})"))
    add(("h2", f"5.1 Collected {rain['n_years']}-Year Precipitation Record"))
    add(("p", f"A continuous daily archive ({rain['total_daily_records']:,} days) was collected from a 5-node Open-Meteo ERA5-Land grid spanning the basin and cross-checked "
              f"with NASA POWER. For each year the controlling daily maximum ({rain['era5_controlling_years']} years ERA5-Land, {rain['nasa_controlling_years']} years NASA POWER) "
              f"was multiplied by the WMO Hershfield factor 1.13. AMS statistics: mean P24 = {rain['mean_24h_max_mm']:.2f} mm, σ = {rain['std_24h_max_mm']:.2f} mm, "
              f"Cv = {rain['cv_24h']:.3f}, min {rain['min_24h_mm']:.2f} mm ({rain['min_24h_year']}), max {rain['max_24h_mm']:.2f} mm ({rain['max_24h_year']}); "
              f"mean annual total {rain['mean_annual_total_mm']:.1f} mm/yr."))
    add(("fig", ("Fig6_Collected_Historical_Rainfall.png", f"Collected rainfall P vs. years ({rain['period']}): (a) annual maximum storms against {freq['adopted_name']} design depths; (b) ERA5-Land vs. NASA POWER daily maxima and annual totals.")))
    rrows, hl = [], set()
    for i, r in enumerate(rain["annual_records"]):
        if r["rank"] <= 6:
            hl.add(i)
        rrows.append([str(r["year"]), r["peak_date"], r["source"], f"{r['era5_max_mm']:.2f}", f"{r['nasa_max_mm']:.2f}",
                      f"{r['selected_daily_max_mm']:.2f}", f"{r['true_24h_max_mm']:.2f}", f"{r['annual_envelope_mm']:.1f}",
                      str(r["wet_days_ge_1mm"]), str(r["rank"]), f"{r['weibull_T_yr']:.2f}"])
    rrows.append([rain["period"], f"N = {rain['n_years']}", "", "", "", f"μ {rain['mean_daily_max_mm']:.2f}", f"μ {rain['mean_24h_max_mm']:.2f}",
                  f"μ {rain['mean_annual_total_mm']:.1f}", "", "", ""])
    add(("table", {"head": ["Year", "Peak date", "Source", "ERA5 max", "NASA max", "P_daily", "P24", "Annual", "Wet days", "Rank", "Tw (yr)"],
                   "widths": [13, 20, 21, 15, 15, 15, 15, 16, 14, 12, 16], "rows": rrows, "hl_rows": hl, "tot_last": True, "small": True}))
    add(("h2", "5.2 Frequency Distribution & IDF Curves"))
    g_, l_ = freq["candidates"].get("gumbel"), freq["candidates"].get("lp3")
    add(("p", f"Gumbel EV1 and Log-Pearson III were both fitted to the annual maximum series by the method of moments. {freq['adopted_name']} was adopted; selection: {freq['selection_mode']}. "
              "The criterion is the standard error of fit, SE = √(SSE / (N − m)), at Cunnane plotting positions, where m is the number of fitted parameters (2 for Gumbel, 3 for Log-Pearson III). "
              "Log-Pearson III is preferred only when it lowers SE by at least 20%, because a third parameter improves the fit even where Gumbel is the true distribution."))
    add(("table", {"head": ["Distribution", "SE (mm)", "PPCC"] + [f"{T}-yr" for T in RPS] + ["100-yr, 90% range"], "widths": [36, 15, 15] + [14] * 6 + [28],
                   "hl_rows": {list(freq["candidates"]).index(freq["adopted"])},
                   "rows": [[c["name"], f"{c['standard_error_mm']:.2f}", f"{c['ppcc']:.3f}"] + [f"{c['depths_24h_mm'][f'{T}-year']:.1f}" for T in RPS] +
                            ["–".join(f"{v:.0f}" for v in c["p100_boot90_mm"]) if c["p100_boot90_mm"] else "—"] for c in freq["candidates"].values()]}))
    add(("p", "Depths are P24 in mm. The 90% range is an approximate bootstrap interval and covers sampling error only."))
    if freq["notes"]:
        add(("note", " ".join(freq["notes"])))
    eqs = []
    if g_:
        eqs.append("Gumbel EV1:  P24,T = P̄24 + KT·σ ,   KT = −(√6/π)·[0.5772 + ln(−ln(1 − 1/T))]")
    if l_:
        q_ = l_["parameters"]
        eqs.append("Log-Pearson III:  log10(P24,T) = ȳ + KT(g, T)·s ,   y = log10(P24)")
        eqs.append(f"ȳ = {q_['mean_log10']:.4f} ,   s = {q_['std_log10']:.4f} ,   g = {q_['skew_log10']:.3f}" + (f" ,   share of zero years = {q_['p_zero']:.3f}" if q_["p_zero"] > 0 else ""))
    add(("eq", eqs + [f"P(D,T) = P24,T·(D/24)^{n_exp} ,   i(D,T) = P(D,T) / D   (mm/hr, D in hours)"]))
    add(("fig", ("Fig7_Rainfall_Frequency_and_IDF_Curves.png", f"(a) Gumbel EV1 and Log-Pearson III fits vs. Weibull plotting positions ({freq['adopted_name']} adopted); (b) IDF curves with intensities at D = Tc = {tc:.2f} hr.")))
    irows, ihl = [], set()
    durs = sorted([5, 10, 15, 30, 60, 120, 180, 360, 720, 1440, round(tc * 60, 2)])
    for i, dm in enumerate(durs):
        dh = dm / 60
        is_tc = abs(dm - round(tc * 60, 2)) < 0.01
        if is_tc:
            ihl.add(i)
        lab = f"Tc = {dh:.2f} hr" if is_tc else (f"{int(dm)} min" if dm < 60 else f"{dm / 60:g} hr")
        row = [lab]
        for T in RPS:
            p = rf["design_storms_24h_mm"][f"{T}-year"] * (dh / 24) ** n_exp
            row.append(f"{p / dh:.2f} ({p:.1f})")
        irows.append(row)
    add(("table", {"head": ["Duration"] + [f"{T}-yr i (P) mm/hr (mm)" for T in RPS], "widths": [28] + [25] * 6, "rows": irows, "hl_rows": ihl}))

    add(("h1", "6. SCS-CN Surface Runoff & Flood Hydrograph Results"))
    add(("eq", [f"Q = (P − Ia)² / (P − Ia + S)  for P > Ia = {0.2 * res['S_MM']:.2f} mm",
                "V = (Q / 1000) · A_m² ,   qp = 0.208 · A_km² · Q_mm / Tp"]))
    frows = []
    for T in RPS:
        KT = freq["candidates"][freq["adopted"]]["frequency_factors"][f"{T}-year"]
        p24 = rf["design_storms_24h_mm"][f"{T}-year"]
        q = res[f"Q_{T}YEAR_MM"]
        frows.append([f"{T}-yr", f"{100 / T:.1f}%", f"{KT:+.3f}", f"{p24:.2f}", f"{rf['intensities_at_Tc_mm_hr'][f'{T}-year']:.2f}",
                      f"{q:.2f}", f"{q / p24 * 100:.1f}%", f"{res[f'VOL_{T}YEAR_M3'] / 1e6:.3f}", f"{res[f'QP_{T}YEAR_CMS']:,.2f}",
                      f"{res[f'QP_{T}YEAR_CMS'] / A:.3f}"])
    add(("table", {"head": ["Return period", "AEP", "KT", "P24 (mm)", "i@Tc (mm/hr)", "Q (mm)", "Q/P", "Volume (10⁶ m³)", "qp (m³/s)", "q spec. (m³/s/km²)"],
                   "widths": [17, 13, 14, 16, 18, 15, 14, 24, 22, 25], "rows": frows}))
    add(("fig", ("Fig8_SCS_Flood_Hydrographs_and_Peaks.png", f"(a) SCS dimensionless unit flood hydrographs (Tp = {Tp:.2f} hr); (b) runoff volume and peak discharge by return period.")))

    if sens:
        add(("h2", "6.2 Distributed-Storm Check & Sensitivity of the 100-Year Peak"))
        add(("p", f"The NRCS peak equation, as used above, places the whole 24-hour runoff in one unit duration (D = {D:.2f} hr). As a check, incremental runoff from an SCS Type II 24-hour storm was convolved "
                  "with the same unit hydrograph. Volumes are unchanged. Type II is itself an assumption and should be replaced where a regional storm pattern exists."))
        add(("table", {"head": ["Return period", "P24 (mm)", "NRCS equation (m³/s)", "Type II convolved (m³/s)", "Ratio"], "widths": [32, 30, 42, 46, 28],
                       "rows": [[f"{T}-yr", f"{v['P24_mm']:.2f}", f"{v['peak_nrcs']:,.1f}", f"{v['peak_type2']:,.1f}", f"{v['peak_type2'] / v['peak_nrcs']:.2f}" if v["peak_nrcs"] > 0 else "—"]
                                for T in RPS for v in [sens["by_return_period"][str(T)]]]}))
        add(("p", "Each row below changes one input for the 100-year storm and keeps the others at their adopted values."))
        add(("table", {"head": ["100-year case", "P24 (mm)", "Tc (hr)", "NRCS equation (m³/s)", "Type II convolved (m³/s)"], "widths": [70, 22, 20, 32, 34], "hl_first": True,
                       "rows": [[r["case"], f"{r['P24_mm']:.1f}", f"{r['Tc_hr']:.2f}", f"{r['peak_nrcs']:,.1f}", f"{r['peak_type2']:,.1f}"] for r in sens["rows"]]}))

    add(("h1", "7. Assumptions, Limitations & Recommendations"))
    add(("bullets", [
        "Lumped basin: the model treats the catchment as one unit without channel routing or transmission losses. For large basins (> ~100 km²) sub-divide and route (e.g., Muskingum-Cunge) in HEC-HMS for final design.",
        f"Unit hydrograph scaling assumes excess rainfall within D = {D:.2f} hr, which overstates the peak, most of all where Tc is short. Compare the distributed-storm values (Section 6.2) and use a regional design hyetograph for final design.",
        "Gridded reanalysis rainfall represents areal averages; verify against local rain-gauge records and apply appropriate Areal Reduction Factors before construction sign-off.",
        f"Depth–duration exponent n = {n_exp} (Bell/WMO convective default) should be replaced with a locally derived ratio when gauge data are available.",
    ]))
    return meta, B


# ----------------------------------------------------------------------------
# HTML renderer
# ----------------------------------------------------------------------------
CSS = """
@page{size:A4;margin:14mm}*{box-sizing:border-box}
body{font-family:"Segoe UI",Arial,sans-serif;color:#1f2937;font-size:10pt;line-height:1.5;margin:0;background:#e5e7eb;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.page{max-width:210mm;margin:18px auto;background:#fff;padding:18mm 16mm;box-shadow:0 4px 20px rgba(0,0,0,.12)}
@media print{body{background:#fff}.page{margin:0;padding:0;box-shadow:none;max-width:100%}
figure,table,.eq,.note,.kpi{break-inside:avoid}h1,h2{break-after:avoid}}
.banner{background:linear-gradient(135deg,#0b1f3a,#163a66);color:#fff;padding:22px 24px;border-radius:8px;border-bottom:5px solid #d97706}
.tag{display:inline-block;background:#d97706;font-size:8pt;font-weight:700;padding:3px 10px;border-radius:4px;letter-spacing:.6px}
.banner h1{font-size:17pt;margin:8px 0 6px;border:0;color:#fff}.banner .sub{color:#cbd5e1;margin:0 0 12px}
.meta{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;border-top:1px solid rgba(255,255,255,.2);padding-top:10px;font-size:8.5pt}
.meta b{display:block;font-size:7.5pt;opacity:.8}
.kpi{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:12px 0 16px}
.kpi>div{background:#f8fafc;border:1px solid #cbd5e1;border-left:4px solid #1d4ed8;border-radius:6px;padding:9px 11px}
.kpi .l{font-size:7.6pt;font-weight:700;color:#64748b}.kpi .v{font-size:14pt;font-weight:800;color:#0f172a}.kpi .n{font-size:7.8pt;color:#475569}
h1{font-size:13pt;color:#0b1f3a;border-bottom:2px solid #0b1f3a;padding-bottom:3px;margin:20px 0 9px}
h2{font-size:10.8pt;color:#1e3a8a;margin:13px 0 6px}p{text-align:justify;margin:6px 0 9px}
table{width:100%;border-collapse:collapse;margin:8px 0 12px;font-size:8.5pt}th,td{border:1px solid #cbd5e1;padding:4px 6px;text-align:center}
th{background:#0f2740;color:#fff}tr:nth-child(even) td{background:#f8fafc}tr.tot td{background:#e2e8f0!important;font-weight:700}
tr.hl td{background:#fef3c7!important;font-weight:700;color:#92400e}table.small{font-size:7.3pt}table.small td{padding:2px 4px}
figure{margin:10px 0 14px;border:1px solid #e2e8f0;border-radius:6px;padding:8px;text-align:center}figure img{max-width:100%}
figcaption{font-size:8.5pt;text-align:left;color:#334155;margin-top:5px}
.eq{background:#f8fafc;border:1px solid #cbd5e1;border-left:4px solid #0f2740;border-radius:5px;padding:9px 14px;margin:9px 0;font-family:"Cambria Math","Times New Roman",serif}
.eq div{margin:3px 0}.note{background:#eff6ff;border:1px solid #93c5fd;border-left:4px solid #2563eb;border-radius:5px;padding:9px 12px;font-size:9pt;margin:10px 0}
"""


def render_html(wd, meta, B):
    fig_dir = os.path.join(wd, "Report_Figures")
    e = html.escape
    out = []
    fig_no = 0
    for kind, d in B:
        if kind == "title":
            out.append(f"<div class='banner'><span class='tag'>{e(d['tag'])}</span><h1>{e(d['title'])}</h1><p class='sub'>{e(d['sub'])}</p>"
                       f"<div class='meta'>{''.join(f'<div><b>{e(a)}</b>{e(b)}</div>' for a, b in d['meta'])}</div></div>")
        elif kind == "h1":
            out.append(f"<h1>{e(d)}</h1>")
        elif kind == "h2":
            out.append(f"<h2>{e(d)}</h2>")
        elif kind == "p":
            out.append(f"<p>{e(d)}</p>")
        elif kind == "bullets":
            out.append("<ul>" + "".join(f"<li>{e(x)}</li>" for x in d) + "</ul>")
        elif kind == "kpi":
            out.append("<div class='kpi'>" + "".join(f"<div><div class='l'>{e(a)}</div><div class='v'>{e(b)}</div><div class='n'>{e(c)}</div></div>" for a, b, c in d) + "</div>")
        elif kind == "eq":
            out.append("<div class='eq'>" + "".join(f"<div>{e(x)}</div>" for x in d) + "</div>")
        elif kind == "note":
            out.append(f"<div class='note'>{e(d)}</div>")
        elif kind == "fig":
            fig_no += 1
            fn, cap = d
            with open(os.path.join(fig_dir, fn), "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            mime = "jpeg" if fn.lower().endswith(".jpg") else "png"
            out.append(f"<figure><img src='data:image/{mime};base64,{b64}'><figcaption><b>Figure {fig_no}:</b> {e(cap)}</figcaption></figure>")
        elif kind == "table":
            hl = d.get("hl_rows", set()) | ({0} if d.get("hl_first") else set())
            rows = []
            for i, r in enumerate(d["rows"]):
                cls = "tot" if (d.get("tot_last") and i == len(d["rows"]) - 1) else ("hl" if i in hl else "")
                rows.append(f"<tr class='{cls}'>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>")
            out.append(f"<table class='{'small' if d.get('small') else ''}'><thead><tr>" + "".join(f"<th>{e(h)}</th>" for h in d["head"]) +
                       "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>")
    doc = (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{e(meta['basin_display_name'])} — Hydrological Study</title>"
           f"<style>{CSS}</style></head><body><div class='page'>{''.join(out)}</div></body></html>")
    return doc


# ----------------------------------------------------------------------------
# DOCX renderer
# ----------------------------------------------------------------------------
def render_docx(wd, meta, B, out_path):
    from docx import Document
    from docx.shared import Mm, Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement, parse_xml
    from docx.oxml.ns import qn, nsdecls

    NAVY = RGBColor(0x0B, 0x1F, 0x3A)
    fig_dir = os.path.join(wd, "Report_Figures")

    def shade(cell, hexc):
        cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hexc}"/>'))

    def borders(tbl, color="CBD5E1"):
        tbl._tbl.tblPr.append(parse_xml(
            f'<w:tblBorders {nsdecls("w")}>' + "".join(
                f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="{color}"/>' for s in ["top", "left", "bottom", "right", "insideH", "insideV"]) +
            "</w:tblBorders>"))

    def header_row(row):
        row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))

    def field(p, code):
        r = p.add_run()
        r.font.size = Pt(8)
        for x in [f'<w:fldChar {nsdecls("w")} w:fldCharType="begin"/>',
                  f'<w:instrText {nsdecls("w")} xml:space="preserve"> {code} </w:instrText>',
                  f'<w:fldChar {nsdecls("w")} w:fldCharType="end"/>']:
            r._r.append(parse_xml(x))

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    for side in ["top_margin", "bottom_margin", "left_margin", "right_margin"]:
        setattr(sec, side, Mm(16))
    st = doc.styles["Normal"]
    st.font.name = "Segoe UI"
    st.font.size = Pt(10)
    for nm, sz, col in [("Heading 1", 13, NAVY), ("Heading 2", 10.8, RGBColor(0x1E, 0x3A, 0x8A))]:
        s = doc.styles[nm]
        s.font.name, s.font.size, s.font.color.rgb, s.font.bold = "Segoe UI", Pt(sz), col, True
    hp = sec.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hr = hp.add_run(f"Hydrological & SCS-CN Runoff Study — {meta['basin_display_name']}")
    hr.font.size = Pt(8)
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.add_run("Page ").font.size = Pt(8)
    field(fp, "PAGE")
    fp.add_run(" of ").font.size = Pt(8)
    field(fp, "NUMPAGES")

    def table(head, rows, widths=None, font=8.2, hl=(), tot_last=False):
        t = doc.add_table(rows=1 + len(rows), cols=len(head))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        borders(t)
        header_row(t.rows[0])
        for j, h in enumerate(head):
            c = t.rows[0].cells[j]
            shade(c, "0F2740")
            r = c.paragraphs[0].add_run(h)
            r.bold, r.font.size, r.font.color.rgb = True, Pt(font), RGBColor(255, 255, 255)
            c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        for i, row in enumerate(rows):
            is_tot = tot_last and i == len(rows) - 1
            bg = "E2E8F0" if is_tot else ("FEF3C7" if i in hl else ("F8FAFC" if i % 2 else "FFFFFF"))
            for j, val in enumerate(row):
                c = t.rows[i + 1].cells[j]
                shade(c, bg)
                p = c.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j == 0 else WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_after = Pt(0)
                r = p.add_run(str(val))
                r.font.size = Pt(font)
                r.bold = is_tot or i in hl
        if widths:
            for j, w in enumerate(widths):
                t.columns[j].width = Mm(w)
            for row in t.rows:
                for j, w in enumerate(widths):
                    row.cells[j].width = Mm(w)
        doc.add_paragraph()

    def box(lines, fill, edge, mathy=False):
        t = doc.add_table(rows=1, cols=1)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        borders(t, edge)
        c = t.cell(0, 0)
        shade(c, fill)
        for k, ln in enumerate(lines):
            p = c.paragraphs[0] if k == 0 else c.add_paragraph()
            r = p.add_run(ln)
            r.font.size = Pt(10 if mathy else 9)
            if mathy:
                r.font.name = "Cambria Math"
        doc.add_paragraph()

    fig_no = 0
    for kind, d in B:
        if kind == "title":
            t = doc.add_table(rows=2, cols=3)
            borders(t, "0B1F3A")
            top = t.cell(0, 0).merge(t.cell(0, 2))
            shade(top, "0B1F3A")
            r = top.paragraphs[0].add_run(d["tag"])
            r.bold, r.font.size, r.font.color.rgb = True, Pt(8.5), RGBColor(0xFB, 0xBF, 0x24)
            r = top.add_paragraph().add_run(d["title"])
            r.bold, r.font.size, r.font.color.rgb = True, Pt(15), RGBColor(255, 255, 255)
            r = top.add_paragraph().add_run(d["sub"])
            r.font.size, r.font.color.rgb = Pt(10), RGBColor(0xCB, 0xD5, 0xE1)
            for j, (a, b) in enumerate(d["meta"]):
                c = t.cell(1, j)
                shade(c, "163A66")
                r = c.paragraphs[0].add_run(a + "\n")
                r.bold, r.font.size, r.font.color.rgb = True, Pt(7.5), RGBColor(0x93, 0xC5, 0xFD)
                r = c.paragraphs[0].add_run(b)
                r.font.size, r.font.color.rgb = Pt(8.5), RGBColor(255, 255, 255)
        elif kind == "h1":
            doc.add_heading(d, level=1)
        elif kind == "h2":
            doc.add_heading(d, level=2)
        elif kind == "p":
            doc.add_paragraph(d).alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        elif kind == "bullets":
            for x in d:
                doc.add_paragraph(x, style="List Bullet")
        elif kind == "kpi":
            t = doc.add_table(rows=2, cols=3)
            borders(t)
            for i, (a, b, c_) in enumerate(d):
                c = t.cell(i // 3, i % 3)
                shade(c, "F8FAFC")
                p = c.paragraphs[0]
                r = p.add_run(a + "\n")
                r.bold, r.font.size = True, Pt(7.5)
                r = p.add_run(b + "\n")
                r.bold, r.font.size, r.font.color.rgb = True, Pt(13), NAVY
                p.add_run(c_).font.size = Pt(7.8)
            doc.add_paragraph()
        elif kind == "eq":
            box(d, "F8FAFC", "0F2740", mathy=True)
        elif kind == "note":
            box([d], "EFF6FF", "2563EB")
        elif kind == "fig":
            fig_no += 1
            fn, cap = d
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_with_next = True
            p.add_run().add_picture(os.path.join(fig_dir, fn), width=Mm(176))
            cp = doc.add_paragraph()
            r = cp.add_run(f"Figure {fig_no}: ")
            r.bold, r.font.size, r.font.color.rgb = True, Pt(8.8), NAVY
            cp.add_run(cap).font.size = Pt(8.8)
        elif kind == "table":
            hl = set(d.get("hl_rows", set())) | ({0} if d.get("hl_first") else set())
            table(d["head"], d["rows"], d.get("widths"), 7.0 if d.get("small") else 8.2, hl, d.get("tot_last", False))
    doc.save(out_path)


# ----------------------------------------------------------------------------
# PDF via headless Chrome / Edge
# ----------------------------------------------------------------------------
def latlon(o, d=6):
    """'25.467518° N, 34.622716° E' with the right hemisphere letters."""
    return f"{abs(o['lat']):.{d}f}° {'N' if o['lat'] >= 0 else 'S'}, {abs(o['lon']):.{d}f}° {'E' if o['lon'] >= 0 else 'W'}"


def platform_label(meta):
    return ("Open-source Python (pyflwdir, rasterio)" if meta.get("engine") == "open" else "Esri ArcGIS Pro (Spatial Analyst)") + " & SCS Curve Number method"


def render_pdf(html_path, pdf_path):
    browsers = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or ""]
    tmp = tempfile.mkdtemp(prefix="scs_pdf_")
    stage_html = os.path.join(tmp, "report.html")
    stage_pdf = os.path.join(tmp, "report.pdf")
    shutil.copy2(html_path, stage_html)
    url = "file:///" + stage_html.replace("\\", "/").lstrip("/")
    browsers += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 shutil.which("microsoft-edge") or "", shutil.which("chrome") or "", os.environ.get("SCS_BROWSER", "")]
    root = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
    for exe in [b for b in browsers if b and os.path.exists(b)]:
        for mode in ["--headless=new", "--headless"]:
            cmd = [exe, mode, *root, "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--no-pdf-header-footer",
                   f"--user-data-dir={os.path.join(tmp, 'profile')}", f"--print-to-pdf={stage_pdf}", url]
            try:
                subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            except Exception as ex:
                print("PDF attempt failed:", ex, flush=True)
            if os.path.exists(stage_pdf) and os.path.getsize(stage_pdf) > 1000:
                shutil.copy2(stage_pdf, pdf_path)
                shutil.rmtree(tmp, ignore_errors=True)
                return True
    office = shutil.which("soffice") or shutil.which("libreoffice")  # no browser: convert the Word report
    docx = os.path.splitext(pdf_path)[0] + ".docx"
    if office and os.path.exists(docx):
        try:
            subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", os.path.dirname(pdf_path) or ".", docx], capture_output=True, timeout=240)
        except Exception as ex:
            print("PDF attempt failed:", ex, flush=True)
        if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 1000:
            shutil.rmtree(tmp, ignore_errors=True)
            return True
    shutil.rmtree(tmp, ignore_errors=True)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--no-docx", action="store_true")
    args = ap.parse_args()
    wd = args.work_dir
    meta, B = build_blocks(wd)
    base = os.path.join(wd, f"{meta['basin_slug']}_Hydrological_Study_Report")

    html_doc = render_html(wd, meta, B)
    with open(base + ".html", "w", encoding="utf-8") as f:
        f.write(html_doc)
    print("HTML_SAVED=" + base + ".html", flush=True)

    if not args.no_docx:
        try:
            render_docx(wd, meta, B, base + ".docx")
            print("DOCX_SAVED=" + base + ".docx", flush=True)
        except ImportError:
            print("DOCX_SKIPPED: python-docx not installed in this Python (pip install python-docx) — rerun with that interpreter.", flush=True)

    if not args.no_pdf:
        ok = render_pdf(base + ".html", base + ".pdf")
        print(("PDF_SAVED=" + base + ".pdf") if ok else "PDF_FAILED: run again outside the sandbox or open the HTML and print to PDF.", flush=True)


if __name__ == "__main__":
    main()
