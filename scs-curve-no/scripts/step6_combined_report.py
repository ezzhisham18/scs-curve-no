# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
step6_combined_report.py — ONE combined report for two or more outlets (Word .docx + standalone HTML + PDF)
Reads <project>/outlets.json and the step 1-4 outputs of every outlet folder, plus Sensitivity_100yr.json (sensitivity.py)
and the overview map (overview_map.py). Methods are written once; results sit side by side.
Pure Python (no arcpy / GDAL / numpy). Run with the same Python as step5 (python-docx). Uses step5's renderers.
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import step5_reports as r5

RPS = r5.RPS
MAXC = 4  # outlets per table; more outlets continue in a further table


def jload(*p):
    with open(os.path.join(*p), encoding="utf-8") as fh:
        return json.load(fh)


def join(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def rng(vals, f="{:,.1f}"):
    a, b = f.format(min(vals)), f.format(max(vals))
    return a if a == b else f"{a} to {b}"


def load(R):
    man = jload(R, "outlets.json")
    O = []
    for it in man["outlets"]:
        w = os.path.join(R, it["folder"])
        d = jload(w, "Analysis_Complete_Summary.json")
        sp = jload(w, "Runoff_Results", "Sensitivity_100yr.json")
        O.append(dict(name=it["name"], w=w, d=d, m=d["morphometry"], rf=d["rainfall_frequency"], s=d["scs_runoff_results"],
                      lfp=jload(w, "Input_Data", "lfp_and_streams_summary.json"), rain=jload(w, "Rainfall_IDF", "Collected_Rainfall_Summary.json"),
                      fr=jload(w, "Rainfall_IDF", "Frequency_Analysis.json"), soil=jload(w, "Input_Data", "raster_fetch_stats.json"),
                      sp=sp, base=sp["rows"][0]))
    return man, O


def build(R, man, O):
    B = []
    add = B.append

    def table(head, rows, widths, **k):
        add(("table", dict(head=head, rows=rows, widths=widths, **k)))

    def chunks(n=MAXC):
        return [O[i:i + n] for i in range(0, len(O), n)]

    def side(first, items, hl=(), last=False):
        """Parameter rows x outlet columns. items: [(label, fn(outlet) -> str)]"""
        for g in chunks():
            lab = {1: 90, 2: 82, 3: 70, 4: 58}[len(g)]
            table([first] + [o["name"] for o in g], [[l] + [f(o) for o in g] for l, f in items],
                  [lab] + [round((178 - lab) / len(g), 1)] * len(g), hl_rows=set(hl), tot_last=last)

    def fig(o, fn, cap):
        p = os.path.join(o["w"], "Report_Figures", fn)
        if os.path.exists(p):
            add(("fig", (p, f"{o['name']}: {cap}")))
        else:
            print("FIG_MISSING:", p, flush=True)

    n = len(O)
    rain0 = O[0]["rain"]
    nx = rain0.get("bell_exponent", 0.28)
    title = man.get("project_name") or f"{n} Catchment Outlets"
    crs = f"{man['utm_crs_name']} (EPSG:{man['utm_epsg']})"
    ovp = os.path.join(R, "catchment_overlaps.json")
    overlaps = jload(ovp) if os.path.exists(ovp) else None
    dists = {o["fr"]["adopted_name"] for o in O}
    top_pk = max(O, key=lambda o: o["base"]["peak_nrcs"])
    top_v = max(O, key=lambda o: o["s"]["VOL_100YEAR_M3"])

    # ---------------------------------------------------------------- title & summary
    ll = [f"{o['name']}: {r5.latlon(o['d']['outlet_wgs84'], 5)}" for o in O]
    add(("title", {"tag": "TECHNICAL HYDROLOGICAL & DRAINAGE ENGINEERING REPORT",
                   "title": "Watershed Delineation, Rainfall Frequency and SCS-CN Flood Assessment", "sub": title.replace("_", " "),
                   "meta": [("OUTLETS (WGS 84)", "; ".join(ll) if n <= 4 else f"{n} outlets, listed in Section 2"), ("PROJECTED CRS", crs),
                            ("PLATFORM", r5.platform_label(O[0]["d"]))]}))
    add(("h1", "Executive Summary"))
    words = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight", 9: "Nine"}
    add(("p", f"{words.get(n, n)} catchments, {join(o['name'] for o in O) if n <= 6 else 'listed below'}, were delineated and assessed for 2- to 100-year storms. "
              f"Drainage areas are {rng([o['m']['area_km2'] for o in O])} km², curve numbers {rng([o['s']['CN'] for o in O])} and times of concentration {rng([o['m']['tc_kirpich_hr'] for o in O])} hours. "
              f"{top_pk['name']} has the highest 100-year peak ({top_pk['base']['peak_nrcs']:,.0f} m³/s)"
              + (" and the largest runoff volume" if top_v is top_pk else f"; {top_v['name']} has the largest runoff volume") + f" ({top_v['s']['VOL_100YEAR_M3'] / 1e6:,.2f} million m³)."))
    side("Parameter", [
        ("Drainage area (km²)", lambda o: f"{o['m']['area_km2']:,.2f}"),
        ("Longest flow path (km)", lambda o: f"{o['m']['longest_flow_path_km']:.2f}"),
        ("Time of concentration, Kirpich (hr)", lambda o: f"{o['m']['tc_kirpich_hr']:.2f}"),
        ("Composite curve number, AMC II", lambda o: f"{o['s']['CN']:.2f}"),
        ("Adopted rainfall distribution", lambda o: o["fr"]["adopted_name"]),
        ("100-year 24-hour rainfall (mm)", lambda o: f"{o['base']['P24_mm']:.1f}"),
        ("100-year runoff volume (10⁶ m³)", lambda o: f"{o['s']['VOL_100YEAR_M3'] / 1e6:,.3f}"),
        ("100-year peak, NRCS equation (m³/s)", lambda o: f"{o['base']['peak_nrcs']:,.1f}"),
        ("100-year peak, SCS Type II convolution (m³/s)", lambda o: f"{o['base']['peak_type2']:,.1f}")], hl={7})

    def spread(o):
        v = [r["peak_nrcs"] for r in o["sp"]["rows"]]
        return f"{min(v):,.0f} to {max(v):,.0f} m³/s ({o['name']})" if max(v) >= 10 else f"{min(v):,.1f} to {max(v):,.1f} m³/s ({o['name']})"
    fast = [o for o in O if o["base"]["peak_nrcs"] > 0 and o["base"]["peak_type2"] < 0.6 * o["base"]["peak_nrcs"]]
    if fast:
        msg += (f"At {join(o['name'] for o in fast)} the response is quick, so the NRCS equation, which places 24 hours of runoff in one short unit duration, overstates the peak. The Type II value is the more realistic one there. ")
    storm = [o for o in O if any("Check that storm" in t for t in o["fr"]["notes"])]
    msg = "The 100-year peaks are screening values and need local gauge data before design use. "
    msg += ("Changing one input at a time moves the NRCS peak over " + join(spread(o) for o in O) + " (Section 7). ") if n <= 4 else "Section 7 shows how far each peak moves when one input changes. "
    if storm:
        seen = {}
        for o in storm:
            L = o["sp"]["largest_storm"]
            seen.setdefault((L["date"], L["daily_mm"], L["source"], L["other_archive"]), []).append((o["name"], L["other_archive_year_max_mm"]))
        for (dt, mm, src, oth), who in seen.items():
            msg += f"One storm controls the upper tail at {join(w for w, _ in who)}: {dt} is {mm:.1f} mm/day in {src.replace("NASA-POWER", "NASA POWER")}, while the {oth} maximum for that whole year is {rng([v for _, v in who])} mm. "
    add(("note", msg.strip()))
    ov_fig = os.path.join(R, "Combined_Figures", "Fig1_All_Catchments_on_Satellite_Image.jpg")
    if os.path.exists(ov_fig):
        add(("fig", (ov_fig, f"Boundaries and outlets of the {n} catchments on satellite imagery (Esri World Imagery).")))

    # ---------------------------------------------------------------- 1 data
    add(("h1", "1. Data Sources"))
    src = man.get("source_outlet_file", "")
    src = src if src.startswith("Coordinates") else "Client file (" + src.replace("\\", "/").split("/")[-1] + ")"
    table(["Dataset", "Source & product", "Resolution", "Use"], [
        ["Outlets", src if len(src) < 90 else f"{n} client coordinates", "Points", "Projected to UTM and snapped to the D8 channel"],
        ["DEM", "Copernicus DEM GLO-30", "30 m", "Delineation, streams, flow path and Tc"],
        ["Land cover", "ESA WorldCover v200 (2021)", f"10 m, resampled to {join(sorted({str(int(o['soil'].get('lulc_res_m', 30))) for o in O}))} m", "Mapped to NRCS land-use classes"],
        ["Soil", "ISRIC SoilGrids v2.0 and DEM slope", "250 m", "Hydrologic Soil Groups (HSG)"],
        ["Satellite image", "Esri World Imagery", "Mosaic, dates vary", "Background of Figure 1 only"],
        ["Rainfall", "Open-Meteo ERA5-Land (5 nodes per basin) and NASA POWER", f"Daily, {rain0['period']}", f"{rain0['total_daily_records']:,} days; annual maxima × 1.13"]], [26, 58, 38, 56])

    # ---------------------------------------------------------------- 2 morphometry
    add(("h1", "2. Watershed Delineation & Morphometry"))
    t = ("The DEM was filled and routed with D8 flow direction and accumulation, and each outlet was snapped to the highest-accumulation channel cell nearby. "
         "Every catchment lies more than 1 km inside its DEM window, so none is clipped. ")
    if overlaps is not None:
        if overlaps:
            t += " ".join(f"{x['share_of_smaller'] * 100:.0f}% of the {x['smaller']} catchment lies inside the {x['larger']} catchment." for x in overlaps)
            t += " Results for these outlets include the same ground, so their volumes and peaks must not be added."
        else:
            t += "The catchments do not overlap, so each outlet is independent of the others."
    add(("p", t))
    side("Parameter", [
        ("Outlet position (WGS 84)", lambda o: r5.latlon(o["d"]["outlet_wgs84"], 4)),
        ("Snapping distance (m)", lambda o: f"{o['d']['outlet_snapped_utm']['snap_shift_m']:.0f}"),
        ("Drainage area A (km²)", lambda o: f"{o['m']['area_km2']:,.2f}"), ("Perimeter P (km)", lambda o: f"{o['m']['perimeter_km']:,.2f}"),
        ("Elevation min / max (m)", lambda o: f"{o['m']['elev_min_m']:,.1f} / {o['m']['elev_max_m']:,.1f}"), ("Mean elevation (m)", lambda o: f"{o['m']['elev_mean_m']:,.1f}"),
        ("Relief ΔH (m)", lambda o: f"{o['m']['relief_m']:,.1f}"), ("Longest flow path L (km)", lambda o: f"{o['m']['longest_flow_path_km']:.2f}"),
        ("Relief slope ΔH/L (%)", lambda o: f"{o['m']['channel_slope_pct']:.3f}"),
        ("Traced path / 10–85 slope (%)", lambda o: f"{o['lfp']['lfp_overall_slope_pct']:.3f} / {o['lfp']['slope_10_85_pct']:.3f}"),
        ("Mean terrain slope (%)", lambda o: f"{o['m']['mean_basin_slope_pct']:.2f}"),
        ("Form factor A/L²", lambda o: f"{o['m']['area_km2'] / o['m']['longest_flow_path_km'] ** 2:.3f}"),
        ("Elongation ratio 2√(A/π)/L", lambda o: f"{2 * math.sqrt(o['m']['area_km2'] / math.pi) / o['m']['longest_flow_path_km']:.3f}"),
        ("Circularity ratio 4πA/P²", lambda o: f"{4 * math.pi * o['m']['area_km2'] / o['m']['perimeter_km'] ** 2:.3f}"),
        ("Mapped stream length (km)", lambda o: f"{o['lfp']['total_stream_length_km']:,.1f}"),
        ("Drainage density (km/km²)", lambda o: f"{o['lfp']['total_stream_length_km'] / o['m']['area_km2']:.3f}")])
    for o in O:
        fig(o, "Fig2_DEM_Elevation_and_Catchment.png", f"elevation and catchment boundary ({o['m']['area_km2']:,.1f} km²).")
    for o in O:
        fig(o, "Fig3_Stream_Network_and_Longest_Flow_Path.png", f"Strahler stream network and longest flow path ({o['m']['longest_flow_path_km']:.2f} km).")
    ks = sorted({k for o in O for k in o["lfp"]["strahler_lengths_km"]}, key=int)
    side("Stream length (km)", [(f"Strahler order {k}", lambda o, k=k: f"{o['lfp']['strahler_lengths_km'][k]:,.1f}" if k in o["lfp"]["strahler_lengths_km"] else "—") for k in ks] +
         [("Total", lambda o: f"{o['lfp']['total_stream_length_km']:,.1f}")], last=True)

    # ---------------------------------------------------------------- 3 Tc
    add(("h1", "3. Time of Concentration"))
    add(("eq", ["Kirpich (1940):  Tc (min) = 0.0195 · L^0.77 · S^−0.385 ,  L in m, S = ΔH / L"] +
         [f"{o['name']}:  0.0195 × ({o['m']['longest_flow_path_m']:,.1f})^0.77 × ({o['m']['channel_slope_mm']:.6f})^−0.385 = {o['m']['tc_kirpich_min']:.1f} min = {o['m']['tc_kirpich_hr']:.2f} hr" for o in O]))
    side("Tc by method (hr)", [(nm, lambda o, k=k: f"{o['m'][k]:.2f}") for nm, k in [
        ("Kirpich, relief slope (adopted)", "tc_kirpich_hr"), ("USBR / California Culverts", "tc_usbr_hr"), ("Kirpich, traced path slope", "tc_kirpich_lfp_hr"),
        ("Kirpich, 10–85% slope", "tc_kirpich_1085_hr"), ("Giandotti (1934)", "tc_giandotti_hr")]] +
         [("Unit duration D = 0.133·Tc", lambda o: f"{0.133 * o['m']['tc_kirpich_hr']:.2f}"), ("Time to peak Tp = D/2 + 0.6·Tc", lambda o: f"{0.6665 * o['m']['tc_kirpich_hr']:.2f}")], hl={0})
    add(("p", "The relief slope uses the highest point of the basin, which may not lie on the longest flow path. The traced path slope is shown for comparison and tested in Section 7."))
    for o in O:
        fig(o, "Fig4_Longitudinal_Profile_and_Tc.png", "longitudinal profile and Tc comparison.")

    # ---------------------------------------------------------------- 4 CN
    add(("h1", "4. Land Cover, Soil Groups & Curve Number"))

    def share(o, key, k):
        tot = sum(o["d"][key].values()) or 1
        v = o["d"][key].get(k, 0) / tot * 100
        return "—" if v == 0 else ("< 0.01%" if v < 0.005 else f"{v:.2f}%")
    lus = sorted({k for o in O for k in o["d"]["land_use_km2"]}, key=lambda k: -sum(o["d"]["land_use_km2"].get(k, 0) for o in O))
    hs = sorted({k for o in O for k in o["d"]["soil_hsg_km2"]})
    side("Component", [(k, lambda o, k=k: share(o, "land_use_km2", k)) for k in lus] + [(f"HSG {k}", lambda o, k=k: share(o, "soil_hsg_km2", k)) for k in hs] + [
        ("Mean clay / sand, 0–30 cm (%)", lambda o: f"{o['soil'].get('mean_clay_pct')} / {o['soil'].get('mean_sand_pct')}"),
        ("Potential retention S (mm)", lambda o: f"{o['s']['S_MM']:.2f}"), ("Initial abstraction Ia = 0.2S (mm)", lambda o: f"{0.2 * o['s']['S_MM']:.2f}"),
        ("CN, AMC I (dry)", lambda o: f"{4.2 * o['s']['CN'] / (10 - 0.058 * o['s']['CN']):.2f}"), ("CN, AMC III (wet)", lambda o: f"{23 * o['s']['CN'] / (10 + 0.13 * o['s']['CN']):.2f}"),
        ("Composite CN, AMC II (adopted)", lambda o: f"{o['s']['CN']:.2f}")], last=True)
    table(["Curve number by class", "HSG A", "HSG B", "HSG C", "HSG D"], [[k] + [str(v) for v in r5.CN_TABLE.get(k, (77, 86, 91, 94))] for k in lus], [66, 28, 28, 28, 28])
    near = [o["name"] for o in O if o["soil"].get("mean_sand_pct") is not None and abs(o["soil"]["mean_sand_pct"] - 50) <= 3]
    add(("p", "Soil group comes from clay and sand content, raised to at least C on slopes of 18% or more and to D from 30%." +
         (f" At {join(near)} the mean sand content is within 3 points of the 50% cutoff that separates HSG B from C, so the soil group there is a borderline call and should be confirmed." if near else "")))
    for o in O:
        fig(o, "Fig5_LULC_Soil_HSG_and_Composite_CN.png", f"land cover, soil groups and curve number (CN = {o['s']['CN']:.2f}).")

    # ---------------------------------------------------------------- 5 rainfall
    add(("h1", f"5. Rainfall Frequency & IDF Curves ({rain0['period']})"))
    add(("p", "For each year the larger of the ERA5-Land and NASA POWER daily maxima was multiplied by 1.13 to approximate an unconstrained 24-hour depth. The annual series is listed in Appendix A."))
    side("Annual maximum P24", [("Mean (mm)", lambda o: f"{o['rain']['mean_24h_max_mm']:.2f}"), ("Standard deviation (mm)", lambda o: f"{o['rain']['std_24h_max_mm']:.2f}"),
                               ("Coefficient of variation", lambda o: f"{o['rain']['cv_24h']:.3f}"), ("Largest value (mm, year)", lambda o: f"{o['rain']['max_24h_mm']:.2f} ({o['rain']['max_24h_year']})"),
                               ("Years from ERA5-Land / NASA POWER", lambda o: f"{o['rain']['era5_controlling_years']} / {o['rain']['nasa_controlling_years']}")])
    for o in O:
        fig(o, "Fig6_Collected_Historical_Rainfall.png", "annual maximum storms and comparison of the two archives.")
    add(("h2", "5.1 Choice of distribution"))
    forced = [o["name"] for o in O if o["fr"]["selection_mode"].startswith("set by")]
    add(("p", "Gumbel EV1 and Log-Pearson III were fitted to each series by the method of moments and compared by the standard error of fit, SE = √(SSE / (N − m)), at Cunnane plotting positions, with m = 2 parameters for Gumbel and 3 for Log-Pearson III. "
              "Log-Pearson III is adopted only when it lowers SE by at least 20%, because a third parameter improves the fit even where Gumbel is the true distribution. "
              + (f"{next(iter(dists))} is adopted for every outlet." if len(dists) == 1 else "Adopted: " + join(f"{o['name']}, {o['fr']['adopted_name']}" for o in O) + ".")
              + (f" The distribution was set by the user at {join(forced)}." if forced else "")))
    rows, hl = [], set()
    for o in O:
        for k, c in o["fr"]["candidates"].items():
            if k == o["fr"]["adopted"]:
                hl.add(len(rows))
            rows.append([f"{o['name']}: {c['name']}", f"{c['standard_error_mm']:.2f}", f"{c['ppcc']:.3f}"] + [f"{c['depths_24h_mm'][f'{T}-year']:.1f}" for T in RPS] +
                        ["–".join(f"{v:.0f}" for v in c["p100_boot90_mm"]) if c["p100_boot90_mm"] else "—"])
    table(["Outlet and distribution", "SE (mm)", "PPCC"] + [f"{T}-yr" for T in RPS] + ["100-yr, 90% range"], rows, [50, 14, 14] + [13] * 6 + [22], hl_rows=hl)
    add(("p", "Depths are P24 in mm and adopted rows are highlighted. The 90% range is an approximate bootstrap interval and covers sampling error only."))
    notes = {}
    for o in O:
        for x in o["fr"]["notes"]:
            notes.setdefault(x, []).append(o["name"])
    if notes:
        add(("note", " ".join(f"{join(w)}: {x}" for x, w in notes.items())))
    eq = []
    if any(o["fr"]["adopted"] == "gumbel" for o in O):
        eq.append("Gumbel EV1:  P24,T = mean + KT·σ ,   KT = −(√6/π)·[0.5772 + ln(−ln(1 − 1/T))]")
    lp = [o for o in O if o["fr"]["adopted"] == "lp3"]
    if lp:
        eq.append("Log-Pearson III:  log10(P24,T) = ȳ + KT(g, T)·s ,   y = log10(P24)")
        for o in lp:
            q = o["fr"]["candidates"]["lp3"]["parameters"]
            eq.append(f"{o['name']}:  ȳ = {q['mean_log10']:.4f} ,  s = {q['std_log10']:.4f} ,  g = {q['skew_log10']:.3f}" + (f" ,  share of zero years = {q['p_zero']:.3f}" if q["p_zero"] > 0 else ""))
    add(("eq", eq + [f"P(D,T) = P24,T·(D/24)^{nx} ,   i = P(D,T) / D   (D in hours)"]))
    add(("h2", "5.2 IDF tables: intensity in mm/hr (depth in mm)"))
    for o in O:
        tc = o["m"]["tc_kirpich_hr"]
        ds = sorted([(x / 60, 0) for x in (5, 10, 15, 30, 60, 120, 180, 360, 720, 1440)] + [(tc, 1)])
        rows, hl = [], set()
        for k, (h, is_tc) in enumerate(ds):
            if is_tc:
                hl.add(k)
            ps = [o["rf"]["design_storms_24h_mm"][f"{T}-year"] * (h / 24) ** nx for T in RPS]
            rows.append([f"Tc = {h:.2f} hr" if is_tc else (f"{round(h * 60)} min" if h < 1 else f"{h:g} hr")] + [f"{p / h:.2f} ({p:.1f})" for p in ps])
        table([o["name"]] + [f"{T}-yr" for T in RPS], rows, [34] + [24] * 6, hl_rows=hl)
    for o in O:
        fig(o, "Fig7_Rainfall_Frequency_and_IDF_Curves.png", f"frequency fits, and IDF curves from the adopted {o['fr']['adopted_name']} depths.")

    # ---------------------------------------------------------------- 6 runoff
    add(("h1", "6. Runoff & Flood Hydrographs"))
    add(("eq", ["Q = (P − 0.2S)² / (P + 0.8S)  for P > 0.2S ,   S = 25400/CN − 254   (mm)", "V = Q·A ,   qp = 0.208·A·Q / Tp   (A in km², Q in mm, Tp in hr)"]))
    for g in chunks(2):
        nm = [o["name"] for o in g]
        rows = [[f"{T}-yr"] + [v for o in g for v in (f"{o['rf']['design_storms_24h_mm'][f'{T}-year']:.2f}", f"{o['s'][f'Q_{T}YEAR_MM']:.2f}",
                                                      f"{o['s'][f'VOL_{T}YEAR_M3'] / 1e6:,.3f}", f"{o['s'][f'QP_{T}YEAR_CMS']:,.1f}")] for T in RPS]
        c = 160 / (4 * len(g))
        table(["Return period"] + [f"{x}: {y}" for x in nm for y in ("P24 (mm)", "Q (mm)", "V (10⁶ m³)", "qp (m³/s)")], rows, [18] + [c] * (4 * len(g)))
    for o in O:
        fig(o, "Fig8_SCS_Flood_Hydrographs_and_Peaks.png", "flood hydrographs, volumes and peaks.")

    # ---------------------------------------------------------------- 7 sensitivity
    add(("h1", "7. Convolution Check & Sensitivity"))
    add(("p", "The NRCS peak equation, as used here, places the full 24-hour runoff in one unit duration. As a check, incremental runoff from an SCS Type II 24-hour storm was convolved with the same unit hydrograph. "
              "Volumes are unchanged. Type II is itself an assumption and should be replaced where a regional storm pattern exists. Peaks below are NRCS equation / convolved, in m³/s."))
    side("Peak (m³/s)", [(f"{T}-year", lambda o, T=T: f"{o['sp']['by_return_period'][str(T)]['peak_nrcs']:,.1f} / {o['sp']['by_return_period'][str(T)]['peak_type2']:,.1f}") for T in RPS])
    add(("p", "The next table changes one input at a time for the 100-year storm. The last column is the change in the NRCS peak."))
    rows, hl = [], set()
    for o in O:
        for k, r in enumerate(o["sp"]["rows"]):
            if k == 0:
                hl.add(len(rows))
            p0 = o["base"]["peak_nrcs"]
            rows.append([o["name"], r["case"], f"{r['P24_mm']:.1f}", f"{r['Tc_hr']:.2f}", f"{r['peak_nrcs']:,.1f}", f"{r['peak_type2']:,.1f}",
                         "—" if k == 0 or p0 <= 0 else f"{(r['peak_nrcs'] / p0 - 1) * 100:+.0f}%"])
    table(["Outlet", "Case", "P24 (mm)", "Tc (hr)", "NRCS equation (m³/s)", "Convolved (m³/s)", "Change"], rows, [30, 58, 16, 15, 21, 21, 17], hl_rows=hl)
    bl = []
    for o in O:
        ch = [r for r in o["sp"]["rows"][1:]]
        if ch and o["base"]["peak_nrcs"] > 0:
            w = max(ch, key=lambda r: abs(r["peak_nrcs"] - o["base"]["peak_nrcs"]))
            up = [r for r in ch if r["peak_nrcs"] > 1.005 * o["base"]["peak_nrcs"]]
            bl.append(f"{o['name']}: the largest change is {(w['peak_nrcs'] / o['base']['peak_nrcs'] - 1) * 100:+.0f}% ({w['case'][0].lower() + w['case'][1:] if not w['case'][:4].isupper() and not w['case'].startswith(('Gumbel', 'Log', 'ERA', 'NASA', 'Tc')) else w['case']}). "
                      + (f"{len(up)} of {len(ch)} alternatives raise the peak." if up else "No alternative tested raises the peak."))
    if bl:
        add(("bullets", bl + ["These cases do not bound the true value, because gridded rainfall can miss convective storms."]))

    # ---------------------------------------------------------------- 8 limits
    add(("h1", "8. Limitations & Recommendations"))
    big = [o["name"] for o in O if o["m"]["area_km2"] > 100]
    lim = ["Obtain daily or sub-daily gauge records from nearby stations and check the largest storms before adopting any design rainfall.",
           "Confirm the soil groups with a geological map or infiltration tests."]
    if big:
        lim.append(f"Sub-divide the catchments larger than 100 km² ({join(big)}) and route the flows, for example in HEC-HMS. The present model is lumped and has no channel routing or transmission losses.")
        lim.append("Apply an areal reduction factor to the larger catchments. None is included.")
    else:
        lim.append("The model is lumped and has no channel routing or transmission losses.")
    if overlaps:
        lim.append("Do not add volumes or peaks of overlapping catchments.")
    lim += ["The annual maxima take the larger of two archives and, for ERA5-Land, the highest of five nodes. The series is an envelope, not a basin average.",
            f"Replace the depth–duration exponent (n = {nx}) with a local value when short-duration data are available."]
    add(("bullets", lim))

    # ---------------------------------------------------------------- appendix
    add(("h1", "Appendix A. Annual Maximum Rainfall Series"))
    add(("p", "Depths are in mm. ERA5 and NASA columns are daily maxima before the 1.13 factor; P24 includes it. Years ranked 1 to 3 at any outlet in the table are highlighted."))
    for g in chunks(2):
        years = sorted({r["year"] for o in g for r in o["rain"]["annual_records"]})
        idx = [{r["year"]: r for r in o["rain"]["annual_records"]} for o in g]
        rows, hl = [], set()
        for k, y in enumerate(years):
            rr = [d.get(y) for d in idx]
            if min(r["rank"] for r in rr if r) <= 3:
                hl.add(k)
            row = [str(y)]
            for r in rr:
                row += [r["peak_date"][5:], f"{r['era5_max_mm']:.2f}", f"{r['nasa_max_mm']:.2f}", f"{r['true_24h_max_mm']:.2f}", str(r["rank"])] if r else ["—"] * 5
            rows.append(row)
        c = 82 / 1.0 if len(g) == 2 else 120
        w = [0.25 * c, 0.21 * c, 0.21 * c, 0.19 * c, 0.14 * c]
        table(["Year"] + [f"{o['name']}: {x}" for o in g for x in ("peak (mm-dd)", "ERA5 max", "NASA max", "P24", "rank")], rows, [14] + w * len(g), hl_rows=hl, small=True)
    return {"basin_display_name": title.replace("_", " ")}, B


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-dir", required=True, help="Folder that holds outlets.json")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--no-docx", action="store_true")
    a = ap.parse_args()
    R = os.path.abspath(a.project_dir)
    man, O = load(R)
    if len(O) < 2:
        raise SystemExit("Only one outlet: use step5_reports.py.")
    meta, B = build(R, man, O)
    base = os.path.join(R, "Combined_Hydrological_Study_Report")
    with open(base + ".html", "w", encoding="utf-8") as f:
        f.write(r5.render_html(R, meta, B))
    print("HTML_SAVED=" + base + ".html", flush=True)
    if not a.no_docx:
        try:
            r5.render_docx(R, meta, B, base + ".docx")
            print("DOCX_SAVED=" + base + ".docx", flush=True)
        except ImportError:
            print("DOCX_SKIPPED: python-docx not installed in this Python (pip install python-docx) — rerun with that interpreter.", flush=True)
    if not a.no_pdf:
        ok = r5.render_pdf(base + ".html", base + ".pdf")
        print(("PDF_SAVED=" + base + ".pdf") if ok else "PDF_FAILED: run again outside the sandbox or open the HTML and print to PDF.", flush=True)


if __name__ == "__main__":
    main()
