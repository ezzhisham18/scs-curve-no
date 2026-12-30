# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
step3_rainfall_idf_and_scs.py — 45+ Year Rainfall Collection, Best-Fit (Gumbel EV1 / Log-Pearson III) IDF & SCS-CN Execution
1. Downloads continuous daily precipitation (1981 through last complete calendar year) across a
   5-node distributed basin grid from Open-Meteo ERA5-Land cross-checked with NASA POWER.
2. Compiles Historical_Daily_Rainfall.csv, Annual_Maximum_24hr_Series.csv (applying WMO 1.13
   Hershfield unconstrained 24-hr factor), Collected_Rainfall_Summary.json, and formatted Excel
   workbook IDF_and_Design_Storms.xlsx.
3. Runs scs_runoff.py (area-weighted Curve Number, runoff, NRCS unit hydrograph) to produce:
   - Runoff_Results/<Slug>_Runoff.gdb
   - Runoff_Results/<Slug>_Runoff_summary.xlsx
   - Runoff_Results/<Slug>_Runoff_hydrographs.csv
   - Analysis_Complete_Summary.json
"""
import argparse
import csv
import datetime
import json
import math
import os
import sys
import time
from collections import defaultdict
import numpy as np
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frequency
import scs_runoff



def get_json(url, cache, name):
    """Download JSON, waiting out rate limits. A copy is kept, so that a second run does not ask the server again."""
    key = cache + ".json"
    if os.path.exists(key):
        with open(key, encoding="utf-8") as fh:
            old = json.load(fh)
        if old.get("url") == url:
            print(f"Using the saved {name} download", flush=True)
            return old["data"]
    why = ""
    for n in range(5):
        try:
            r = requests.get(url, timeout=180)
            if r.status_code == 200:
                data = r.json()
                with open(key, "w", encoding="utf-8") as fh:
                    json.dump({"url": url, "data": data}, fh)
                return data
            why = f"HTTP {r.status_code} {r.text[:150]}"
            if r.status_code == 429 and ("hourly" in r.text.lower() or "daily" in r.text.lower()):
                break  # waiting minutes would not help
            if r.status_code in (400, 401, 403, 404):
                break
            wait = 65 if r.status_code == 429 else 10 * (n + 1)
        except (requests.RequestException, ValueError) as ex:
            why, wait = f"{type(ex).__name__}: {str(ex)[:150]}", 10 * (n + 1)
        if n < 4:
            print(f"DOWNLOAD_RETRY: {name}: {why}; waiting {wait} s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"{name}: {why}")


def main():
    ap = argparse.ArgumentParser(description="Fetch historical rainfall, fit Gumbel EV1 and Log-Pearson III, build the IDF from the better fit, and compute SCS Curve Number runoff.")
    ap.add_argument("--work-dir", required=True)
    today = datetime.date.today()
    ap.add_argument("--end-year", type=int, default=today.year - (1 if (today.month, today.day) > (1, 20) else 2), help="Last complete year of rainfall")
    ap.add_argument("--bell-exp", type=float, default=0.28, help="Bell/WMO depth-duration exponent (default 0.28)")
    ap.add_argument("--dist", choices=["auto", "gumbel", "lp3"], default="auto",
                    help="Frequency distribution: auto keeps Gumbel EV1 unless Log-Pearson III lowers the standard error of fit by 20%% or more")
    ap.add_argument("--allow-one-archive", action="store_true", help="Go on if only one rainfall archive can be downloaded")
    args = ap.parse_args()

    work_dir = args.work_dir
    in_dir = os.path.join(work_dir, "Input_Data")
    gdb = os.path.join(in_dir, "Inputs.gdb")
    rain_dir = os.path.join(work_dir, "Rainfall_IDF")
    run_dir = os.path.join(work_dir, "Runoff_Results")
    os.makedirs(rain_dir, exist_ok=True)
    os.makedirs(run_dir, exist_ok=True)

    with open(os.path.join(in_dir, "catchment_morphometry.json"), "r", encoding="utf-8") as fh:
        cmeta = json.load(fh)

    end_yr = max(2024, args.end_year)
    period_str = f"1981-{end_yr}"
    clat = cmeta["centroid_wgs84"]["lat"]
    clon = cmeta["centroid_wgs84"]["lon"]
    cb = cmeta["catchment_bbox_wgs84"]
    tc_hr = cmeta["morphometry"]["tc_kirpich_hr"]
    slug = cmeta["basin_slug"]

    # 5-node distributed basin grid (centroid + W, N, S, E interior points)
    sample_pts = [
        (clat, clon),
        (clat, cb["xmin"] + 0.25 * (cb["xmax"] - cb["xmin"])),
        (cb["ymin"] + 0.78 * (cb["ymax"] - cb["ymin"]), clon),
        (cb["ymin"] + 0.22 * (cb["ymax"] - cb["ymin"]), clon),
        (clat, cb["xmin"] + 0.75 * (cb["xmax"] - cb["xmin"])),
    ]

    era5_max_daily = {}
    try:
        lats_s = ",".join(f"{p[0]:.4f}" for p in sample_pts)
        lons_s = ",".join(f"{p[1]:.4f}" for p in sample_pts)
        om_url = (
            f"https://archive-api.open-meteo.com/v1/archive?"
            f"latitude={lats_s}&longitude={lons_s}"
            f"&start_date=1981-01-01&end_date={end_yr}-12-31"
            f"&daily=precipitation_sum&timezone=UTC"
        )
        js_list = get_json(om_url, os.path.join(rain_dir, "_download_open_meteo"), "Open-Meteo")
        if isinstance(js_list, dict):
            js_list = [js_list]
        dates = js_list[0]["daily"]["time"]
        for idx_d, dt in enumerate(dates):
            vals = [
                float(it["daily"]["precipitation_sum"][idx_d])
                for it in js_list
                if it["daily"]["precipitation_sum"][idx_d] is not None and it["daily"]["precipitation_sum"][idx_d] >= 0
            ]
            if vals:
                era5_max_daily[dt] = max(vals)
        print(f"Fetched Open-Meteo ERA5-Land (5-node grid): {len(era5_max_daily)} days", flush=True)
    except Exception as e:
        print("Open-Meteo warning:", e, flush=True)

    nasa_daily = {}
    try:
        np_url = (
            f"https://power.larc.nasa.gov/api/temporal/daily/point?"
            f"parameters=PRECTOTCORR&community=RE"
            f"&longitude={clon:.5f}&latitude={clat:.5f}"
            f"&start=19810101&end={end_yr}1231&format=JSON"
        )
        pdict = get_json(np_url, os.path.join(rain_dir, "_download_nasa_power"), "NASA POWER")["properties"]["parameter"]["PRECTOTCORR"]
        for k, val in pdict.items():
            if val is not None and 0.0 <= float(val) < 900.0:
                dt = f"{k[:4]}-{k[4:6]}-{k[6:8]}"
                nasa_daily[dt] = float(val)
        print(f"Fetched NASA POWER: {len(nasa_daily)} days", flush=True)
    except Exception as e:
        print("NASA POWER warning:", e, flush=True)

    # Both archives are needed: a missing one would count as zero rainfall and lower the design storms without notice
    n_days = (datetime.date(end_yr, 12, 31) - datetime.date(1981, 1, 1)).days + 1
    short = [f"{nm} ({len(d):,} of {n_days:,} days)" for nm, d in (("Open-Meteo", era5_max_daily), ("NASA POWER", nasa_daily)) if len(d) < 0.98 * n_days]
    if short:
        msg = "Incomplete rainfall download: " + ", ".join(short) + "."
        if not args.allow_one_archive or len(short) == 2:
            raise SystemExit("RAINFALL_FAILED: " + msg + " Try again later (rate limits usually clear within an hour), or use --allow-one-archive to go on with one source.")
        print("RAINFALL_WARNING: " + msg + " The results rest on one archive.", flush=True)

    all_dates = sorted(set(era5_max_daily.keys()) | set(nasa_daily.keys()))
    daily_csv = os.path.join(rain_dir, f"Historical_Daily_Rainfall_{period_str}.csv")
    ann_env_tot = defaultdict(float)
    ann_wet_days = defaultdict(int)

    with open(daily_csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "ERA5_Land_mm", "NASA_POWER_mm", "Max_Envelope_mm"])
        for dt in all_dates:
            v1 = era5_max_daily.get(dt)
            v2 = nasa_daily.get(dt)
            vmax = max([v for v in (v1, v2) if v is not None])
            yr = int(dt[:4])
            ann_env_tot[yr] += vmax
            if vmax >= 1.0:
                ann_wet_days[yr] += 1
            w.writerow([dt, "" if v1 is None else round(v1, 2), "" if v2 is None else round(v2, 2), round(vmax, 2)])

    HERSHFIELD = 1.13
    years = sorted(set(int(d[:4]) for d in all_dates if 1981 <= int(d[:4]) <= end_yr))
    records = []
    for yr in years:
        pfx = f"{yr}-"
        ev = [(era5_max_daily[d], d) for d in era5_max_daily if d.startswith(pfx)]
        nv = [(nasa_daily[d], d) for d in nasa_daily if d.startswith(pfx)]
        em, ed = max(ev) if ev else (0.0, f"{yr}-01-01")
        nm, nd = max(nv) if nv else (0.0, f"{yr}-01-01")
        if em >= nm:
            sel_m, sel_d, src = em, ed, "ERA5-Land"
        else:
            sel_m, sel_d, src = nm, nd, "NASA-POWER"
        p24 = round(sel_m * HERSHFIELD, 2)
        records.append({
            "year": yr,
            "era5_max_mm": round(em, 2),
            "era5_date": ed,
            "nasa_max_mm": round(nm, 2),
            "nasa_date": nd,
            "selected_daily_max_mm": round(sel_m, 2),
            "peak_date": sel_d,
            "source": src,
            "true_24h_max_mm": p24,
            "annual_envelope_mm": round(ann_env_tot[yr], 2),
            "wet_days_ge_1mm": ann_wet_days[yr],
        })

    N = len(records)
    for rk, rec in enumerate(sorted(records, key=lambda x: (-x["true_24h_max_mm"], x["year"])), start=1):
        rec["rank"] = rk
        rec["weibull_T_yr"] = round((N + 1.0) / rk, 2)
    records.sort(key=lambda x: x["year"])

    ams_csv = os.path.join(rain_dir, "Annual_Maximum_24hr_Series.csv")
    with open(ams_csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["year", "era5_max_mm", "era5_date", "nasa_max_mm", "nasa_date",
                    "selected_daily_max_mm", "peak_date", "source", "true_24h_max_mm",
                    "annual_envelope_mm", "wet_days_ge_1mm", "rank", "weibull_T_yr"])
        for r in records:
            w.writerow([r["year"], r["era5_max_mm"], r["era5_date"], r["nasa_max_mm"], r["nasa_date"],
                        r["selected_daily_max_mm"], r["peak_date"], r["source"], r["true_24h_max_mm"],
                        r["annual_envelope_mm"], r["wet_days_ge_1mm"], r["rank"], r["weibull_T_yr"]])

    p24_arr = np.array([r["true_24h_max_mm"] for r in records])
    pd_arr = np.array([r["selected_daily_max_mm"] for r in records])
    ann_arr = np.array([r["annual_envelope_mm"] for r in records])
    mean_p24 = float(np.mean(p24_arr))
    std_p24 = float(np.std(p24_arr, ddof=1))

    collected_summary = {
        "n_years": N,
        "period": period_str,
        "total_daily_records": len(all_dates),
        "mean_daily_max_mm": round(float(np.mean(pd_arr)), 2),
        "std_daily_max_mm": round(float(np.std(pd_arr, ddof=1)), 2),
        "mean_24h_max_mm": round(mean_p24, 2),
        "std_24h_max_mm": round(std_p24, 2),
        "cv_24h": round(std_p24 / max(mean_p24, 1e-6), 3),
        "max_24h_mm": round(float(np.max(p24_arr)), 2),
        "max_24h_year": records[int(np.argmax(p24_arr))]["year"],
        "min_24h_mm": round(float(np.min(p24_arr)), 2),
        "min_24h_year": records[int(np.argmin(p24_arr))]["year"],
        "mean_annual_total_mm": round(float(np.mean(ann_arr)), 2),
        "era5_controlling_years": sum(1 for r in records if r["source"] == "ERA5-Land"),
        "nasa_controlling_years": sum(1 for r in records if r["source"] == "NASA-POWER"),
        "bell_exponent": args.bell_exp,
        "annual_records": records,
    }
    with open(os.path.join(rain_dir, "Collected_Rainfall_Summary.json"), "w", encoding="utf-8") as fh:
        json.dump(collected_summary, fh, indent=2)

    # Fit Gumbel EV1 and Log-Pearson III; design storms & IDF use the adopted one
    freq = frequency.analyse(p24_arr, args.dist)
    if short:
        freq["notes"].insert(0, "Only one rainfall archive was available: " + ", ".join(short) + " could not be used in full.")
    adopted = freq["candidates"][freq["adopted"]]
    with open(os.path.join(rain_dir, "Frequency_Analysis.json"), "w", encoding="utf-8") as fh:
        json.dump(freq, fh, indent=2)
    print("FREQUENCY_SELECTED=" + json.dumps({
        "adopted": freq["adopted_name"], "mode": freq["selection_mode"],
        "standard_error_mm": {c["name"]: c["standard_error_mm"] for c in freq["candidates"].values()},
        "P100_mm": {c["name"]: c["depths_24h_mm"]["100-year"] for c in freq["candidates"].values()},
        "notes": freq["notes"]}), flush=True)
    rps = [2, 5, 10, 25, 50, 100]
    design_24h = {}
    i_at_tc = {}
    n_exp = args.bell_exp
    for T in rps:
        p24_T = round(max(1.0, adopted["depths_24h_mm"][f"{T}-year"]), 2)
        design_24h[f"{T}-year"] = p24_T
        p_tc = p24_T * ((tc_hr / 24.0) ** n_exp)
        i_at_tc[f"{T}-year"] = round(p_tc / tc_hr, 2)

    # Save IDF Excel Workbook
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "IDF_Table_mm_hr"
    hdr_fill = PatternFill("solid", fgColor="0F2740")
    hdr_font = Font(bold=True, color="FFFFFF")
    ws1.append(["Duration_min", "Duration_hr"] + [f"{T}-yr_i_mm_hr" for T in rps] + [f"{T}-yr_P_mm" for T in rps])
    for cell in ws1[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center")

    durs_min = sorted([5, 10, 15, 30, 60, 120, 180, 360, 720, round(tc_hr * 60.0, 2), 1440])
    for dm in durs_min:
        dhr = dm / 60.0
        ivs = [round(design_24h[f"{T}-year"] * ((dhr / 24.0) ** n_exp) / dhr, 2) for T in rps]
        pvs = [round(design_24h[f"{T}-year"] * ((dhr / 24.0) ** n_exp), 2) for T in rps]
        ws1.append([dm, round(dhr, 4)] + ivs + pvs)

    ws2 = wb.create_sheet("Collected_AMS_1981_Present")
    ws2.append(["Year", "Peak_Date", "Source", "ERA5_Max_mm", "NASA_Max_mm", "Daily_Max_mm", "True_24h_P24_mm", "Annual_Total_mm", "Wet_Days", "Rank", "Weibull_T_yr"])
    for cell in ws2[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font
    for r in records:
        ws2.append([r["year"], r["peak_date"], r["source"], r["era5_max_mm"], r["nasa_max_mm"],
                    r["selected_daily_max_mm"], r["true_24h_max_mm"], r["annual_envelope_mm"],
                    r["wet_days_ge_1mm"], r["rank"], r["weibull_T_yr"]])
    ws3 = wb.create_sheet("Frequency_Comparison")
    ws3.append(["Distribution", "Adopted", "Parameters", "Std_error_mm", "PPCC"] + [f"{T}-yr_P24_mm" for T in rps] + ["P100_90pct_low", "P100_90pct_high"])
    for cell in ws3[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font
    for k, c in freq["candidates"].items():
        ws3.append([c["name"], "YES" if k == freq["adopted"] else "", ", ".join(f"{a}={b}" for a, b in c["parameters"].items()),
                    c["standard_error_mm"], c["ppcc"]] + [c["depths_24h_mm"][f"{T}-year"] for T in rps] + (c["p100_boot90_mm"] or ["", ""]))
    for nt in freq["notes"]:
        ws3.append([nt])
    wb.save(os.path.join(rain_dir, "IDF_and_Design_Storms.xlsx"))

    # SCS Curve Number runoff and NRCS unit hydrograph
    storms = {T: float(design_24h[f"{T}-year"]) for T in rps}
    open_engine = cmeta.get("engine") == "open"
    if open_engine:
        cn, _ = scs_runoff.cn_from_overlay(os.path.join(in_dir, "cn_overlay.json"))
        area_m2, catchment = cmeta["morphometry"]["area_m2"], None
    else:
        import arcpy
        arcpy.env.overwriteOutput = True
        cn, _ = scs_runoff.weighted_cn(os.path.join(gdb, "LandUse"), os.path.join(gdb, "Soil"))
        catchment = os.path.join(gdb, "Catchment")
        with arcpy.da.SearchCursor(catchment, ["SHAPE@AREA"]) as cur:
            area_m2 = sum(r[0] for r in cur)
    scs_res = scs_runoff.compute(area_m2, cn, float(tc_hr), storms)
    scs_runoff.save_results(run_dir, slug, scs_res, storms, catchment)

    complete = {
        "engine": cmeta.get("engine", "arcgis"),
        "basin_display_name": cmeta["basin_display_name"],
        "basin_slug": slug,
        "utm_epsg": cmeta["utm_epsg"],
        "utm_crs_name": cmeta["utm_crs_name"],
        "outlet_wgs84": cmeta["outlet_wgs84"],
        "outlet_raw_utm": cmeta["outlet_raw_utm"],
        "outlet_snapped_utm": cmeta["outlet_snapped_utm"],
        "centroid_wgs84": cmeta["centroid_wgs84"],
        "catchment_bbox_wgs84": cmeta["catchment_bbox_wgs84"],
        "morphometry": cmeta["morphometry"],
        "land_use_km2": cmeta["land_use_km2"],
        "soil_hsg_km2": cmeta["soil_hsg_km2"],
        "rainfall_frequency": {
            "period": period_str,
            "n_years": N,
            "mean_24h_max_mm": round(mean_p24, 2),
            "std_24h_max_mm": round(std_p24, 2),
            "distribution": freq["adopted_name"],
            "design_storms_24h_mm": design_24h,
            "intensities_at_Tc_mm_hr": i_at_tc,
        },
        "scs_runoff_results": scs_res,
    }
    with open(os.path.join(work_dir, "Analysis_Complete_Summary.json"), "w", encoding="utf-8") as fh:
        json.dump(complete, fh, indent=2)

    print("SCS_RUNOFF_SUCCESS=" + json.dumps({"CN": scs_res.get("CN"), "QP_100YEAR_CMS": scs_res.get("QP_100YEAR_CMS")}), flush=True)


if __name__ == "__main__":
    main()
