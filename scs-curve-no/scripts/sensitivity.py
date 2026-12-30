# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
sensitivity.py — 100-year peak sensitivity and SCS Type II convolution check for one outlet (numpy + scipy only).
Run after step3. Writes Runoff_Results/Sensitivity_100yr.json, which step6_combined_report.py reads.
Changes one input at a time: the other frequency distribution, the largest storm (replaced by the other archive's
maximum for that year), ERA5 only, NASA POWER only, and the other Tc methods.
"""
import argparse
import json
import os
import sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frequency as fq
import scs_runoff as sr

UX, UY = np.array(sr.UH_T), np.array(sr.UH_Q)
UA = float((np.diff(UX) * (UY[1:] + UY[:-1]) / 2).sum())
# NRCS Type II 24-hour cumulative distribution
T2T = [0, 2, 4, 6, 7, 8, 8.5, 9, 9.5, 9.75, 10, 10.5, 11, 11.5, 11.75, 12, 12.5, 13, 13.5, 14, 16, 20, 24]
T2P = [0, .022, .048, .080, .098, .120, .133, .147, .163, .172, .181, .204, .235, .283, .357, .663, .735, .772, .799, .820, .880, .952, 1]


def runoff(P, CN):
    S = 25400.0 / CN - 254.0
    x = np.maximum(np.asarray(P, float) - 0.2 * S, 0.0)
    return x * x / (x + S) if S > 0 else np.asarray(P, float)


def peak_single(A, P, CN, tc):
    """NRCS peak equation: the whole 24-hour runoff in one unit duration."""
    return sr.peak_cms(A, float(runoff(P, CN)), tc)


def peak_type2(A, P, CN, tc):
    """Incremental Type II excess convolved with the same dimensionless unit hydrograph (volume-conserving)."""
    tc = max(tc, 0.05)
    D, tp = 0.133 * tc, 0.6665 * tc
    tb = np.minimum(np.arange(int(np.ceil(24 / D)) + 1) * D, 24.0)
    ex = np.diff(runoff(P * np.interp(tb, T2T, T2P), CN))
    dt = D / max(1, int(np.ceil(D / 0.1)))
    t = np.arange(0, 24 + 5 * tp + dt, dt)
    Q = np.zeros_like(t)
    qu = 1000.0 * A / (UA * tp * 3600.0)  # m3/s per mm of excess
    for j, e in enumerate(ex):
        if e > 0:
            Q += e * qu * np.interp(t - tb[j], UX * tp, UY, left=0, right=0)
    return float(Q.max())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", required=True)
    W = ap.parse_args().work_dir

    def J(*p):
        with open(os.path.join(W, *p), encoding="utf-8") as fh:
            return json.load(fh)

    d, fr = J("Analysis_Complete_Summary.json"), J("Rainfall_IDF", "Frequency_Analysis.json")
    rec = J("Rainfall_IDF", "Collected_Rainfall_Summary.json")["annual_records"]
    m, H, key = d["morphometry"], 1.13, fr["adopted"]
    A, CN, tc = m["area_km2"], d["scs_runoff_results"]["CN"], m["tc_kirpich_hr"]
    P0 = d["rainfall_frequency"]["design_storms_24h_mm"]["100-year"]

    def p100(series, k=key):
        fit, q, _ = fq.FIT[k]
        return max(1.0, float(q(fit(series), 0.99)))

    cases = [("Adopted inputs", "adopted", P0, CN, tc)]
    for k, c in fr["candidates"].items():
        if k != key:
            cases.append((f"{c['name']} instead of {fr['adopted_name']}", "distribution", max(1.0, c["depths_24h_mm"]["100-year"]), CN, tc))
    top = max(rec, key=lambda r: r["true_24h_max_mm"])
    other = top["nasa_max_mm"] if top["source"].startswith("ERA5") else top["era5_max_mm"]
    other_name = "NASA POWER" if top["source"].startswith("ERA5") else "ERA5"
    series = {
        ("Largest storm replaced by the other archive", "storm"): [H * other if r is top else r["true_24h_max_mm"] for r in rec],
        ("ERA5 series only", "era5"): [H * r["era5_max_mm"] for r in rec],
        ("NASA POWER series only", "nasa"): [H * r["nasa_max_mm"] for r in rec],
    }
    for (nm, code), x in series.items():
        try:
            cases.append((nm, code, p100(x), CN, tc))
        except ValueError as ex:
            print(f"SENSITIVITY_SKIPPED: {nm}: {ex}", flush=True)
    cases.append(("Tc from traced flow-path slope", "tc_lfp", P0, CN, m["tc_kirpich_lfp_hr"]))
    cases.append(("Tc from Giandotti", "tc_giandotti", P0, CN, m["tc_giandotti_hr"]))
    out = {
        "rows": [{"case": n, "code": c, "P24_mm": round(P, 2), "CN": round(cn, 2), "Tc_hr": round(t, 3),
                  "peak_nrcs": round(peak_single(A, P, cn, t), 2), "peak_type2": round(peak_type2(A, P, cn, t), 2)}
                 for n, c, P, cn, t in cases],
        "by_return_period": {str(T): {"P24_mm": P, "peak_nrcs": round(peak_single(A, P, CN, tc), 2), "peak_type2": round(peak_type2(A, P, CN, tc), 2)}
                             for T in fq.RPS for P in [d["rainfall_frequency"]["design_storms_24h_mm"][f"{T}-year"]]},
        "largest_storm": {"date": top["peak_date"], "year": top["year"], "source": top["source"], "daily_mm": top["selected_daily_max_mm"],
                          "other_archive": other_name, "other_archive_year_max_mm": other},
    }
    chk = d["scs_runoff_results"]["QP_100YEAR_CMS"]
    if abs(out["rows"][0]["peak_nrcs"] - chk) > 0.01 * max(chk, 1.0):
        raise RuntimeError(f"Sensitivity base case {out['rows'][0]['peak_nrcs']} does not reproduce step 3 {chk}")
    with open(os.path.join(W, "Runoff_Results", "Sensitivity_100yr.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    pk = [r["peak_nrcs"] for r in out["rows"]] + [r["peak_type2"] for r in out["rows"]]
    print("SENSITIVITY_SUCCESS=" + json.dumps({"outlet": d["basin_slug"], "peak100_range_cms": [min(pk), max(pk)]}), flush=True)


if __name__ == "__main__":
    main()
