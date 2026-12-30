# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
frequency.py — Rainfall frequency analysis for "SCS Curve no": Gumbel EV1 vs. Log-Pearson III
Pure numpy + scipy (no arcpy, no GDAL). Used by step3; also runs alone as a self-test.

Fits both distributions by the method of moments to the annual maximum series and adopts the better one.
Selection criterion: Kite's standard error of fit,
    SE = sqrt( sum (x_i - x_hat_i)^2 / (N - m) ),   m = number of fitted parameters (Gumbel 2, LP3 3),
with x_hat_i at the Cunnane plotting position F_i = (i - 0.4)/(N + 0.2). LP3 is adopted only when
it lowers SE by at least 20% (LP3_MARGIN); otherwise the simpler Gumbel is kept. Reason: in simulated 45-year samples
drawn from a Gumbel distribution (Cv = 0.25), "lowest SE wins" chose LP3 81% of the time because of its extra
parameter; the 20% margin cuts that to 27% and still finds LP3 in 62-80% of strongly skewed (arid-type) LP3 samples. The probability-plot correlation coefficient (PPCC) and an approximate 90% bootstrap interval for the
100-year depth are reported as support; they do not decide the selection.

Zero annual maxima (hyper-arid sites): LP3 is fitted to the non-zero values and corrected by conditional probability,
    F' = (F - P0)/(1 - P0),  P0 = share of zero years.
"""
import math
import numpy as np
from scipy import stats

EULER = 0.5772156649
RPS = [2, 5, 10, 25, 50, 100]
NAMES = {"gumbel": "Gumbel EV1", "lp3": "Log-Pearson III"}
MIN_NONZERO = 10
LP3_MARGIN = 0.20


def fit_gumbel(x):
    x = np.asarray(x, float)
    return {"mean": float(x.mean()), "std": float(x.std(ddof=1))}


def gumbel_k(F):
    F = np.asarray(F, float)
    return -(math.sqrt(6.0) / math.pi) * (EULER + np.log(-np.log(F)))


def q_gumbel(par, F):
    return par["mean"] + gumbel_k(F) * par["std"]


def fit_lp3(x):
    x = np.asarray(x, float)
    nz = x[x > 0]
    if len(nz) < MIN_NONZERO:
        raise ValueError(f"only {len(nz)} non-zero annual maxima (need {MIN_NONZERO})")
    y = np.log10(nz)
    if float(y.std(ddof=1)) <= 0:
        raise ValueError("annual maxima do not vary")
    return {"mean_log10": float(y.mean()), "std_log10": float(y.std(ddof=1)),
            "skew_log10": float(stats.skew(y, bias=False)), "p_zero": float(1.0 - len(nz) / len(x))}


def lp3_k(par, F):
    """Pearson III frequency factor for the station log-skew (after the zero-year adjustment)."""
    p0 = par["p_zero"]
    Fa = np.clip((np.asarray(F, float) - p0) / (1.0 - p0), 1e-9, 1 - 1e-12)
    g = par["skew_log10"]
    return stats.norm.ppf(Fa) if abs(g) < 1e-4 else stats.pearson3.ppf(Fa, g)


def q_lp3(par, F):
    F = np.asarray(F, float)
    return np.where(F <= par["p_zero"], 0.0, 10.0 ** (par["mean_log10"] + par["std_log10"] * lp3_k(par, F)))


FIT = {"gumbel": (fit_gumbel, q_gumbel, 2), "lp3": (fit_lp3, q_lp3, 3)}


def _boot_p100(x, key, n=1000, seed=1):
    fit, q, _ = FIT[key]
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        try:
            v = float(q(fit(rng.choice(x, len(x))), 0.99))
            if math.isfinite(v):
                out.append(v)
        except ValueError:
            pass
    return [round(float(v), 1) for v in np.percentile(out, [5, 95])] if out else None


def analyse(ams, force="auto"):
    """Fit both, select, and return a JSON-ready dict. force: 'auto' | 'gumbel' | 'lp3'."""
    x = np.asarray(ams, float)
    N = len(x)
    xs = np.sort(x)
    F = (np.arange(1, N + 1) - 0.4) / (N + 0.2)
    F_T = 1.0 - 1.0 / np.array(RPS, float)
    T_curve = np.logspace(math.log10(1.05), math.log10(150), 160)
    cand, notes = {}, []
    for key, (fit, q, m) in FIT.items():
        try:
            par = fit(x)
        except ValueError as ex:
            notes.append(f"{NAMES[key]} not fitted: {ex}.")
            continue
        xh = q(par, F)
        k = gumbel_k(F_T) if key == "gumbel" else lp3_k(par, F_T)
        cand[key] = {
            "name": NAMES[key], "n_parameters": m, "parameters": {a: round(b, 5) for a, b in par.items()},
            "standard_error_mm": round(float(np.sqrt(((xs - xh) ** 2).sum() / (N - m))), 3),
            "ppcc": round(float(np.corrcoef(xs, xh)[0, 1]), 4),
            "negative_fitted_values": int((xh < 0).sum()),
            "p100_boot90_mm": _boot_p100(x, key),
            "depths_24h_mm": {f"{T}-year": round(max(0.0, float(v)), 2) for T, v in zip(RPS, q(par, F_T))},
            "frequency_factors": {f"{T}-year": round(float(v), 4) for T, v in zip(RPS, k)},
            "curve_T": [round(float(t), 4) for t in T_curve],
            "curve_mm": [round(float(v), 3) for v in q(par, 1.0 - 1.0 / T_curve)],
        }
    se = {k: c["standard_error_mm"] for k, c in cand.items()}
    best = "gumbel" if "lp3" not in cand or se["lp3"] > (1.0 - LP3_MARGIN) * se["gumbel"] else "lp3"
    if force != "auto" and force not in cand:
        raise ValueError(f"{NAMES[force]} was requested but could not be fitted. " + " ".join(notes))
    sel = best if force == "auto" else force
    if len(cand) == 2:
        if (1.0 - LP3_MARGIN) * se["gumbel"] < se["lp3"] < se["gumbel"]:
            notes.append("Log-Pearson III has the lower standard error, but by less than the 20% needed to justify its third parameter, so Gumbel is preferred. The choice is weak.")
        o = "lp3" if best == "gumbel" else "gumbel"
        if best == "lp3" and cand[best]["ppcc"] < cand[o]["ppcc"]:
            notes.append("PPCC favours the other distribution; inspect the frequency plot.")
        r = cand["lp3"]["depths_24h_mm"]["100-year"] / max(cand["gumbel"]["depths_24h_mm"]["100-year"], 1e-6)
        if not 0.8 <= r <= 1.25:
            notes.append(f"The 100-year depths differ widely (LP3 / Gumbel = {r:.2f}); report both.")
    med = float(np.median(xs))
    if N > 2 and xs[-1] > 1.5 * xs[-2] and xs[-1] > 5 * med:
        notes.append(f"Largest value ({xs[-1]:.1f} mm) exceeds 1.5 times the second ({xs[-2]:.1f} mm). Check that storm against gauge data; it controls the upper tail.")
    return {"adopted": sel, "adopted_name": NAMES[sel], "best_fit": best,
            "selection_mode": "automatic (standard error, 20% margin)" if force == "auto" else "set by user",
            "criterion": "Kite standard error of fit, SE = sqrt(SSE/(N - m)), Cunnane plotting positions; LP3 needs SE at least 20% below Gumbel",
            "candidates": cand, "notes": notes}


if __name__ == "__main__":
    rng = np.random.default_rng(7)
    _boot_p100 = lambda *a, **k: None  # not needed for the self-test
    pick = lambda gen: np.mean([analyse(np.maximum(gen(), 0.05))["adopted"] == "lp3" for _ in range(300)])
    f_g, f_l = pick(lambda: rng.gumbel(40, 10, 45)), pick(lambda: 10 ** rng.normal(0.65, 0.45, 45))
    assert f_g < 0.35 and f_l > 0.65, (f_g, f_l)
    assert abs(float(q_gumbel(fit_gumbel(rng.gumbel(40, 10, 20000)), 0.99)) - 86.0) < 2
    assert abs(float(q_lp3(fit_lp3(10 ** rng.normal(0.65, 0.45, 20000)), 0.99)) / 10 ** (0.65 + 0.45 * 2.3263) - 1) < 0.08
    z = 10 ** rng.normal(0.7, 0.4, 45); z[:6] = 0.0
    assert analyse(z)["candidates"]["lp3"]["parameters"]["p_zero"] > 0.13
    print("FREQUENCY_SELFTEST_OK")
