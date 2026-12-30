# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
r"""
run_study.py — One command for the whole study, with or without ArcGIS Pro.

    python run_study.py --check                                     what this computer can use
    python run_study.py --outlet outlets.kml --work-dir MyStudy     full study; one report, combined for several outlets

Engine: ArcGIS Pro is used when it is installed with an available Spatial Analyst licence; otherwise the free Python
libraries are used. Force one with --engine arcgis or --engine open.
Needs only the standard library to start. Install the free libraries with --install, or with the pip command it prints.
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OPEN_LIBS = {"numpy": "numpy", "scipy": "scipy", "matplotlib": "matplotlib", "PIL": "pillow", "requests": "requests", "openpyxl": "openpyxl",
             "rasterio": "rasterio", "shapely": "shapely", "shapefile": "pyshp", "pyflwdir": "pyflwdir"}
REPORT_LIBS = {"docx": "python-docx"}
MIN_PY = (3, 10)


def clean_env():
    """Environment without variables that would mix two Python installations."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP")}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", MPLBACKEND="Agg")
    return env


def missing(libs):
    return [pip for mod, pip in libs.items() if importlib.util.find_spec(mod) is None]


def find_arcgis():
    """(python path or None, reason)"""
    if os.name != "nt":
        return None, "ArcGIS Pro runs only on Windows"
    roots = []
    try:
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\ESRI\ArcGISPro", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                    for name, sub in (("PythonCondaRoot", ""), ("InstallDir", r"bin\Python")):
                        try:
                            roots.append(os.path.join(winreg.QueryValueEx(key, name)[0], sub))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    roots.append(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"ArcGIS\Pro\bin\Python"))
    exe = next((p for p in (os.path.join(r, r"envs\arcgispro-py3\python.exe") for r in roots) if os.path.exists(p)), None)
    if not exe:
        return None, "ArcGIS Pro is not installed"
    try:
        r = subprocess.run([exe, "-c", "import arcpy; print('SA=' + arcpy.CheckExtension('Spatial'))"], capture_output=True, text=True, timeout=240, env=clean_env())
    except subprocess.TimeoutExpired:
        return None, "ArcGIS Pro did not answer within 4 minutes"
    state = re.search(r"SA=(\w+)", r.stdout or "")
    if state and state.group(1) == "Available":
        return exe, "ArcGIS Pro with Spatial Analyst"
    return None, "Spatial Analyst is " + (state.group(1) if state else "not usable: " + (r.stderr or "no answer").strip().splitlines()[-1][:150])


def report_python(arc):
    """A Python that can write the Word report: this one first, then others on this computer."""
    if not missing(REPORT_LIBS):
        return sys.executable
    cands = [arc] if arc else []
    if os.name == "nt":
        try:
            out = subprocess.run(["py", "-0p"], capture_output=True, text=True, timeout=30).stdout
            cands += re.findall(r"([A-Za-z]:\\.*?python\.exe)", out)
        except (OSError, subprocess.TimeoutExpired):
            pass
    for exe in cands:
        try:
            if subprocess.run([exe, "-c", "import docx"], capture_output=True, timeout=60, env=clean_env()).returncode == 0:
                return exe
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def choose_engine(want):
    arc, why = (None, "not checked") if want == "open" else find_arcgis()
    lack = missing(OPEN_LIBS)
    old = sys.version_info < MIN_PY
    engine = "arcgis" if arc else ("open" if want != "arcgis" and not lack and not old else None)
    rep = report_python(arc)
    info = {"engine": engine, "arcgis": why, "open_engine_missing": lack, "python": sys.executable, "python_version": sys.version.split()[0],
            "word_report_python": rep, "word_report_missing": [] if rep else missing(REPORT_LIBS)}
    if old:
        info["python_too_old"] = f"The open engine needs Python {MIN_PY[0]}.{MIN_PY[1]} or newer"
    need = ([] if engine == "arcgis" else lack) + info["word_report_missing"]
    if need:
        info["install_command"] = f'"{sys.executable}" -m pip install ' + " ".join(need)
    return info, arc


class Stop(Exception):
    pass


def run(py, script, args, quiet=False):
    print(f"\n>> {script} {' '.join(args)}", flush=True)
    p = subprocess.Popen([py, os.path.join(HERE, script)] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", env=clean_env())
    lines = []
    for ln in p.stdout:
        lines.append(ln)
        if not quiet:
            print("   " + ln.rstrip(), flush=True)
    if p.wait() != 0:
        raise Stop(f"{script} failed:\n" + "".join(lines[-15:]))
    return "".join(lines)


def study(folder, name, engine, py, snap, dist, one_archive=False, resume=False):
    """Steps 2-5.1 for one outlet."""
    w = ["--work-dir", folder]
    step2 = "step2_open.py" if engine == "open" else "step2_delineate_and_vectorize.py"
    state = os.path.join(folder, "Input_Data", "gis_done.json")
    if resume and os.path.exists(state):
        with open(state, encoding="utf-8") as fh:
            old = json.load(fh)
        if old["engine"] == engine and old["snap"] == str(snap):
            print("   GIS steps already done; continuing with the rainfall", flush=True)
            return finish(folder, py, dist, one_archive, old["used"], old["options"], old["notes"])
    if os.path.exists(state):
        os.remove(state)
    run(py, "step1_fetch_rasters.py", w + ["--stage", "dem"])
    for attempt in range(9):
        out = run(py, step2, w + ["--stage", "delineate", "--snap-m", str(snap)])
        if "DELINEATION_SUCCESS=" in out:
            break
        hit = re.search(r"EDGE_HIT_EXPAND_BBOX=(\[.*?\])", out)
        if not hit or attempt == 8:
            raise Stop(f"{name}: the catchment could not be closed inside the DEM. It may be very large; check the outlet position.")
        run(py, "step1_fetch_rasters.py", w + ["--stage", "dem", "--bbox"] + [str(v) for v in json.loads(hit.group(1))])
    used = json.loads(re.search(r"SNAP_USED=(\{.*?\})", out).group(1))
    options = json.loads(re.search(r"SNAP_OPTIONS_KM2=(\{.*?\})", out).group(1))
    run(py, "step1_fetch_rasters.py", w + ["--stage", "lulc_soil"])
    notes = []
    try:
        run(py, "step1_fetch_rasters.py", w + ["--stage", "imagery"])
    except Stop as ex:
        notes.append("Satellite image not available: " + str(ex).strip().splitlines()[-1][:150])
    run(py, step2, w + ["--stage", "vectorize"])
    if used["auto"] and used["m"] != 90.0:
        notes.append(f"Snapping distance raised automatically to {used['m']:.0f} m, because 90 m reached only {options['90']} km2. Confirm that this is the intended channel.")
    with open(state, "w", encoding="utf-8") as fh:
        json.dump({"engine": engine, "snap": str(snap), "used": used, "options": options, "notes": notes}, fh)
    return finish(folder, py, dist, one_archive, used, options, notes)


def finish(folder, py, dist, one_archive, used, options, notes):
    w = ["--work-dir", folder]
    run(py, "step3_rainfall_idf_and_scs.py", w + ["--dist", dist] + (["--allow-one-archive"] if one_archive else []))
    run(py, "step4_figures.py", w)
    return used, options, notes


def main():
    ap = argparse.ArgumentParser(description="Full SCS Curve Number study, with or without ArcGIS Pro.")
    ap.add_argument("--check", action="store_true", help="Only report which engine this computer can use")
    ap.add_argument("--install", action="store_true", help="Install the missing free libraries into this Python")
    ap.add_argument("--engine", choices=["auto", "arcgis", "open"], default="auto")
    ap.add_argument("--outlet")
    ap.add_argument("--lat", nargs="+")
    ap.add_argument("--lon", nargs="+")
    ap.add_argument("--work-dir")
    ap.add_argument("--name", default="", help="Basin name, or project name for several outlets")
    ap.add_argument("--snap-m", default="auto", help="auto, or metres for every outlet")
    ap.add_argument("--snap", nargs="*", default=[], metavar="FOLDER=METRES", help="Snapping distance for single outlets")
    ap.add_argument("--dist", choices=["auto", "gumbel", "lp3"], default="auto")
    ap.add_argument("--allow-one-archive", action="store_true", help="Go on if only one rainfall archive can be downloaded")
    ap.add_argument("--resume", action="store_true", help="Keep finished map steps, for example after a rainfall download limit")
    ap.add_argument("--separate-reports", action="store_true", help="With several outlets, also write one report per outlet")
    a = ap.parse_args()

    info, arc = choose_engine(a.engine)
    if a.install and info.get("install_command"):
        need = ([] if info["engine"] == "arcgis" else info["open_engine_missing"]) + info["word_report_missing"]
        subprocess.run([sys.executable, "-m", "pip", "install"] + need, check=True)
        importlib.invalidate_caches()
        info, arc = choose_engine(a.engine)
    print("ENGINE_CHECK=" + json.dumps(info, indent=2), flush=True)
    if a.check or (a.install and not a.work_dir):
        return 0
    if not info["engine"]:
        print("STUDY_FAILED: no usable engine. " + ("ArcGIS Pro: " + info["arcgis"] + ". " if a.engine != "open" else "") +
              ("Install the free libraries: " + info["install_command"] if info.get("install_command") else info.get("python_too_old", "")), flush=True)
        return 1
    if not a.work_dir or not (a.outlet or (a.lat and a.lon)):
        ap.error("--work-dir and either --outlet or --lat/--lon are required")
    engine, py = info["engine"], arc if info["engine"] == "arcgis" else sys.executable
    rep = info["word_report_python"] or py
    snaps = dict(v.rsplit("=", 1) for v in a.snap)
    W = os.path.abspath(a.work_dir)
    try:
        src = ["--outlet", os.path.abspath(a.outlet)] if a.outlet else ["--lat"] + a.lat + ["--lon"] + a.lon
        run(py, "parse_outlet.py", src + ["--work-dir", W] + (["--basin-name", a.name] if a.name else []), quiet=True)
        man = os.path.join(W, "outlets.json")
        multi = os.path.exists(man) and not os.path.exists(os.path.join(W, "Input_Data", "outlet_info.json"))
        if multi:
            with open(man, encoding="utf-8") as fh:
                items = [(o["name"], os.path.join(W, o["folder"]), o["folder"]) for o in json.load(fh)["outlets"]]
        else:
            with open(os.path.join(W, "Input_Data", "outlet_info.json"), encoding="utf-8") as fh:
                o = json.load(fh)
            items = [(o["basin_display_name"], W, o["basin_slug"])]
        print(f"{len(items)} outlet(s); engine: {engine}", flush=True)
        summary = []
        for name, folder, slug in items:
            print(f"\n===== {name} =====", flush=True)
            used, options, notes = study(folder, name, engine, py, snaps.get(slug, a.snap_m), a.dist, a.allow_one_archive, a.resume)
            run(py, "sensitivity.py", ["--work-dir", folder])
            with open(os.path.join(folder, "Analysis_Complete_Summary.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            with open(os.path.join(folder, "Runoff_Results", "Sensitivity_100yr.json"), encoding="utf-8") as fh:
                rows = json.load(fh)["rows"]
            peaks, type2 = [r["peak_nrcs"] for r in rows], rows[0]["peak_type2"]
            with open(os.path.join(folder, "Rainfall_IDF", "Frequency_Analysis.json"), encoding="utf-8") as fh:
                notes += json.load(fh)["notes"]
            if peaks[0] > 0 and type2 < 0.6 * peaks[0]:
                notes.append(f"Quick basin: the NRCS equation ({peaks[0]:,.1f} m3/s) overstates the 100-year peak. The distributed-storm value ({type2:,.1f} m3/s) is more realistic.")
            summary.append({"outlet": name, "snap_m": used["m"], "snap_options_km2": options, "area_km2": d["morphometry"]["area_km2"],
                            "tc_hr": d["morphometry"]["tc_kirpich_hr"], "CN": d["scs_runoff_results"]["CN"], "distribution": d["rainfall_frequency"]["distribution"],
                            "P100_mm": d["rainfall_frequency"]["design_storms_24h_mm"]["100-year"], "peak100_m3s": d["scs_runoff_results"]["QP_100YEAR_CMS"],
                            "peak100_type2_m3s": type2, "peak100_range_m3s": [min(peaks), max(peaks)], "notes": notes})
        if multi:
            run(py, "overview_map.py", ["--project-dir", W])
            run(rep, "step6_combined_report.py", ["--project-dir", W])
        if not multi or a.separate_reports:
            for _, folder, _ in items:
                run(rep, "step5_reports.py", ["--work-dir", folder])
    except Stop as ex:
        print(f"\nSTUDY_FAILED: {ex}\nRun the same command again with --resume to keep the finished steps.", flush=True)
        return 1
    with open(os.path.join(W, "Study_Summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"engine": engine, "outlets": summary}, fh, indent=2, ensure_ascii=False)
    print("\nSTUDY_SUMMARY=" + json.dumps({"engine": engine, "outlets": summary}, indent=2, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
