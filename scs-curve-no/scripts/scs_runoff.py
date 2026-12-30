# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
scs_runoff.py — SCS Curve Number runoff and NRCS unit hydrograph for one catchment.
Written from the published NRCS methods: National Engineering Handbook Part 630, Chapters 9, 10 and 16, and TR-55.

The equations need only the standard library. arcpy is imported inside weighted_cn() and save_results(), so the
other functions also work without ArcGIS Pro.
"""
import csv
import os

# Runoff curve numbers, AMC II, for hydrologic soil groups A, B, C, D
CN_TABLE = {
    "Residential": (61, 75, 83, 87),
    "Commercial": (89, 92, 94, 95),
    "Industrial": (81, 88, 91, 93),
    "Roads / paved": (98, 98, 98, 98),
    "Open space / parks": (39, 61, 74, 80),
    "Agricultural": (67, 78, 85, 89),
    "Bare soil / desert": (77, 86, 91, 94),
    "Water": (100, 100, 100, 100),
    "Tree cover": (36, 60, 73, 79),
    "Shrubland": (55, 72, 81, 86),
    "Grassland": (49, 69, 79, 84),
}

# NRCS dimensionless unit hydrograph (NEH 630, Table 16-1): t/Tp and q/qp
UH_T = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0,
        2.2, 2.4, 2.6, 2.8, 3.0, 3.2, 3.4, 3.6, 3.8, 4.0, 4.5, 5.0]
UH_Q = [0.0, 0.030, 0.100, 0.190, 0.310, 0.470, 0.660, 0.820, 0.930, 0.990, 1.0, 0.990, 0.930, 0.860, 0.780, 0.680, 0.560,
        0.460, 0.390, 0.330, 0.280, 0.207, 0.147, 0.107, 0.077, 0.055, 0.040, 0.029, 0.021, 0.015, 0.011, 0.005, 0.0]
IA_RATIO = 0.2
MIN_TC_HR = 0.05


def retention_mm(cn):
    """Potential maximum retention S (mm)."""
    return 25400.0 / cn - 254.0


def runoff_depth_mm(p_mm, cn, ia_ratio=IA_RATIO):
    """Runoff depth Q (mm) from a storm depth P (mm)."""
    s = retention_mm(cn)
    excess = p_mm - ia_ratio * s
    return excess * excess / (excess + s) if excess > 0 else 0.0


def time_to_peak_hr(tc_hr):
    """Tp = D/2 + 0.6 Tc with unit duration D = 0.133 Tc."""
    tc = max(tc_hr, MIN_TC_HR)
    return 0.133 * tc / 2.0 + 0.6 * tc


def peak_cms(area_km2, q_mm, tc_hr):
    """Peak discharge (m3/s), qp = 0.208 A Q / Tp."""
    return 0.208 * area_km2 * q_mm / time_to_peak_hr(tc_hr)


def weighted_cn(land_use_fc, soil_fc, lu_field="LU", hsg_field="HSG", out_fc=None):
    """Area-weighted CN from the overlay of land use and soil polygons that are already clipped to the catchment."""
    import arcpy
    target = out_fc or r"memory\cn_overlay"
    if arcpy.Exists(target):
        arcpy.management.Delete(target)
    arcpy.analysis.PairwiseIntersect([land_use_fc, soil_fc], target, "ALL")
    if out_fc:
        arcpy.management.AddField(target, "CN", "DOUBLE")
    total = weighted = 0.0
    unknown = {}
    with arcpy.da.UpdateCursor(target, [lu_field, hsg_field, "SHAPE@AREA"] + (["CN"] if out_fc else [])) as rows:
        for row in rows:
            cls, grp, area = str(row[0]).strip(), str(row[1]).strip().upper()[:1], row[2] or 0.0
            if cls not in CN_TABLE or grp not in "ABCD" or not grp:
                unknown[(cls, grp)] = unknown.get((cls, grp), 0.0) + area
                continue
            cn = CN_TABLE[cls]["ABCD".index(grp)]
            total += area
            weighted += cn * area
            if out_fc:
                row[3] = cn
                rows.updateRow(row)
    if total <= 0:
        raise RuntimeError("Land use and soil polygons do not overlap, or their classes are not in CN_TABLE.")
    if unknown:
        print("CN_CLASSES_SKIPPED:", {f"{k[0]} / {k[1]}": round(v / 1e6, 4) for k, v in unknown.items()}, "km2", flush=True)
    return weighted / total, total


def cn_from_overlay(path):
    """Area-weighted CN from the land-use / soil areas written by step2_open.py."""
    import json
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)
    total = sum(r["area_m2"] for r in rows)
    return sum(CN_TABLE[r["LU"]]["ABCD".index(r["HSG"])] * r["area_m2"] for r in rows) / total, total


def compute(area_m2, cn, tc_hr, storms_mm):
    """storms_mm: {return period in years: 24-hour depth in mm}. Returns the result dict used by the reports."""
    res = {"AREA_M2": round(area_m2, 1), "CN": round(cn, 4), "S_MM": round(retention_mm(cn), 4), "TC_HR": round(tc_hr, 4)}
    for T, p in storms_mm.items():
        q = runoff_depth_mm(p, cn)
        res[f"Q_{T}YEAR_MM"] = round(q, 4)
        res[f"VOL_{T}YEAR_M3"] = round(q / 1000.0 * area_m2, 4)
        res[f"QP_{T}YEAR_CMS"] = round(peak_cms(area_m2 / 1e6, q, tc_hr), 4)
    return res


def hydrographs(res, periods, points=250):
    """Time (hr) and discharge (m3/s) for each return period on one common time axis."""
    tp = time_to_peak_hr(res["TC_HR"])
    table = []
    for k in range(points + 1):
        x = UH_T[-1] * k / points
        j = max(i for i, t in enumerate(UH_T) if t <= x + 1e-12)
        if j == len(UH_T) - 1:
            u = UH_Q[-1]
        else:
            u = UH_Q[j] + (UH_Q[j + 1] - UH_Q[j]) * (x - UH_T[j]) / (UH_T[j + 1] - UH_T[j])
        table.append([round(x * tp, 4)] + [round(u * res[f"QP_{T}YEAR_CMS"], 4) for T in periods])
    return table


def save_results(out_dir, slug, res, storms_mm, catchment_fc=None):
    """Hydrograph CSV, summary workbook and, with arcpy, a catchment feature class that carries the results."""
    periods = list(storms_mm)
    with open(os.path.join(out_dir, f"{slug}_Runoff_hydrographs.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Time_hr"] + [f"{T}-year" for T in periods])
        w.writerows(hydrographs(res, periods))
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = "Runoff summary"
        for name, val in (("Drainage area (km2)", res["AREA_M2"] / 1e6), ("Composite CN (AMC II)", res["CN"]), ("Retention S (mm)", res["S_MM"]),
                          ("Time of concentration (hr)", res["TC_HR"]), ("Time to peak (hr)", round(time_to_peak_hr(res["TC_HR"]), 4))):
            ws.append([name, val])
        ws.append([])
        ws.append(["Return period (yr)", "P24 (mm)", "Runoff Q (mm)", "Volume (m3)", "Peak (m3/s)"])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for T in periods:
            ws.append([T, storms_mm[T], res[f"Q_{T}YEAR_MM"], res[f"VOL_{T}YEAR_M3"], res[f"QP_{T}YEAR_CMS"]])
        for col, width in zip("ABCDE", (30, 14, 16, 18, 14)):
            ws.column_dimensions[col].width = width
        wb.save(os.path.join(out_dir, f"{slug}_Runoff_summary.xlsx"))
    except ImportError:
        print("SUMMARY_XLSX_SKIPPED: openpyxl is not installed", flush=True)
    if catchment_fc:
        import arcpy
        gdb = os.path.join(out_dir, f"{slug}_Runoff.gdb")
        if not arcpy.Exists(gdb):
            arcpy.management.CreateFileGDB(out_dir, f"{slug}_Runoff.gdb")
        fc = os.path.join(gdb, f"{slug}_Runoff_catchments")
        if arcpy.Exists(fc):
            arcpy.management.Delete(fc)
        arcpy.management.CopyFeatures(catchment_fc, fc)
        have = {f.name.upper() for f in arcpy.ListFields(fc)}
        for name in res:
            if name.upper() not in have:
                arcpy.management.AddField(fc, name, "DOUBLE")
        with arcpy.da.UpdateCursor(fc, list(res)) as rows:
            for _ in rows:
                rows.updateRow(list(res.values()))


if __name__ == "__main__":
    # Self-test: hand-checked runoff depth, and the hydrograph volume against the runoff volume
    assert abs(retention_mm(80) - 63.5) < 1e-9
    assert abs(runoff_depth_mm(100, 80) - (100 - 12.7) ** 2 / (100 + 50.8)) < 1e-9 and runoff_depth_mm(10, 80) == 0.0
    r = compute(50e6, 80, 3.0, {100: 100.0})
    h = hydrographs(r, [100], 2000)
    vol = sum((h[i + 1][0] - h[i][0]) * (h[i + 1][1] + h[i][1]) / 2 for i in range(len(h) - 1)) * 3600
    assert abs(vol / r["VOL_100YEAR_M3"] - 1) < 0.01, vol / r["VOL_100YEAR_M3"]
    print("RUNOFF_SELFTEST_OK")
