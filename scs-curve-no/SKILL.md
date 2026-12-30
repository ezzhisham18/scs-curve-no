---
name: scs-curve-no
description: Automated end-to-end GIS watershed delineation, morphometric and Time of Concentration (Tc) analysis, 45-year historical rainfall (P vs. Years) and best-fit (Gumbel EV1 or Log-Pearson III) IDF frequency modeling, USDA-NRCS (SCS) Curve Number surface runoff and flood hydrograph simulation (ArcGIS Pro, with a pure-Python fallback), 300-DPI engineering maps and charts, and consulting-grade report generation (.docx, .html, .pdf), with one combined report when several outlets are given. Activate whenever the user provides or attaches a .kml, .kmz, .shp, or .geojson catchment outlet file with one or more outlets (or outlet coordinates) for hydrological, watershed, IDF, or SCS Curve Number runoff analysis. By Dr. Hesham Ezz. Free for academic work; consulting or commercial use requires a one-time USD 100 payment, contact ezz.hisham@gmail.com.
license: Free for academic use. Consulting or commercial use requires a one-time USD 100 payment. See LICENSE.md.
---

# SCS Curve no — Automated Watershed, IDF & SCS-CN Flood Study

**Author:** Dr. Hesham Ezz. **Terms:** free for academic work and for trying out. Consulting or other commercial use requires one payment of USD 100, not per project; contact ezz.hisham@gmail.com. Full terms are in [LICENSE.md](./LICENSE.md).

End-to-end hydrological and drainage engineering workflow triggered from one or more catchment outlet points (`.kml`, `.kmz`, `.shp`, `.geojson`, or latitude/longitude coordinates). From each outlet, this skill automatically downloads global terrain, land-cover, soil, and 45-year historical rainfall datasets, delineates the upstream basin without boundary clipping, computes morphometry and multi-method Time of Concentration ($T_c$), fits Gumbel EV1 and Log-Pearson III, adopts the better fit, and builds Intensity-Duration-Frequency (IDF) curves (2- to 100-year return periods), computes SCS Curve Number runoff and NRCS unit hydrographs, renders eight 300-DPI figures (the first is the catchment boundary on a satellite image), and delivers a consulting-grade technical report in **editable Word (`.docx`)**, **standalone HTML (`.html`)**, and **print-ready PDF (`.pdf`)**.

## Bundled Skill Structure

- `scripts/scs_runoff.py` — Area-weighted composite Curve Number, runoff depth and volume, NRCS peak equation and dimensionless unit hydrograph (imported by step 3). Self-test: `python scripts/scs_runoff.py`.
- `scripts/parse_outlet.py` — Universal parser for `.kml`, `.kmz`, `.shp` (any CRS), `.geojson`, or `--lat`/`--lon`; auto-selects the metric WGS 84 UTM Zone (`EPSG:326xx` / `327xx`), writes `Input_Data/outlet_info.json`.
- `scripts/step1_fetch_rasters_gdal.py` — Pure GDAL/OSR downloader (`--stage dem` for 30 m Copernicus GLO-30 DEM via AWS `/vsicurl/`; `--stage imagery` for the Esri World Imagery background of `Fig1`; `--stage lulc_soil` for 10 m ESA WorldCover v200 tiles + 250 m ISRIC SoilGrids v2.0 clay/sand + DEM slope → NRCS Hydrologic Soil Groups A/B/C/D).
- `scripts/step2_delineate_and_vectorize.py` — Pure ArcPy Spatial Analyst script (`--stage delineate` for Fill, D8 FlowDirection/FlowAccumulation, pour-point snapping, boundary-safe watershed check, Strahler stream ordering, vertex-traced D8 Longest Flow Path, and Kirpich/USBR/Giandotti $T_c$; `--stage vectorize` for clipping and dissolving `LandUse` and `Soil` layers into `Inputs.gdb` and shapefiles).
- `scripts/step3_rainfall_idf_and_scs.py` — Collects 1981–present daily precipitation across a 5-node Open-Meteo ERA5-Land basin grid + NASA POWER archive, applies the WMO `1.13` Hershfield factor, exports the complete historical rainfall CSVs (`P vs. Years`) and `IDF_and_Design_Storms.xlsx`, runs `scs_runoff.py`, and writes `Analysis_Complete_Summary.json`.
- `scripts/frequency.py` — Gumbel EV1 and Log-Pearson III fitting and automatic selection (numpy + scipy; imported by step 3, and usable alone in the cloud fallback). Self-test: `python scripts/frequency.py`.
- `scripts/step4_figures.py` — Pure GDAL/OGR + Matplotlib 300-DPI figure suite (`Fig1` catchment boundary on a satellite image, then `Fig2` through `Fig8`).
- `scripts/step5_reports.py` — Pure-Python consulting report builder producing editable `.docx`, self-contained `.html`, and `.pdf`.
- [methodology_and_troubleshooting.md](./references/methodology_and_troubleshooting.md) — Full hydrological equations, Windows GDAL/ArcPy process-isolation rules, and pure-Python cloud fallback mode when ArcGIS Pro is unavailable.

- `scripts/sensitivity.py`, `scripts/overview_map.py`, `scripts/step6_combined_report.py` — used when there are two or more outlets: 100-year sensitivity and Type II convolution check per outlet, one satellite map of all catchments with an overlap check, and **one combined report**.

---

## One Outlet or Several?

`parse_outlet.py` reads **every** point in the file (or several values after `--lat` and `--lon`).

- **One outlet**: `<WORK_DIR>` holds everything. Follow Steps 1–5.
- **Two or more outlets**: it prints `MULTI_OUTLET={...}`, writes `<WORK_DIR>/outlets.json` and makes one sub-folder per outlet. Run Steps 2–4 and Step 5.1 for each sub-folder, using `<WORK_DIR>/<folder>` as `--work-dir`. Then run Step 6 once. **Deliver one combined report, not one report per outlet.** Skip Step 5.2 unless the user also asks for separate reports.

---

## Execution Workflow

Resolve `<SKILL_DIR>` to the directory containing this `SKILL.md`.

### Step 0: Detect Environment & Confirm Inputs
1. **Outlet input** (required): Path to the user's `.kml`, `.kmz`, `.shp`, or `.geojson` outlet file (or `--lat` and `--lon`). Ask only if no outlet file or coordinates were provided.
2. **Working directory (`<WORK_DIR>`)**: Use the folder requested by the user, or create a clean project subfolder next to the outlet file (or in the output workspace).
3. **Environment selection**:
   - **Local Windows + ArcGIS Pro (Claude Code / Desktop with local shell)**:
     - `ARCPY_PY`: `"C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe"`
     - `DOCX_PY`: Python interpreter with `python-docx` installed (e.g. `"C:\Program Files\Python312\python.exe"` or `python`).
     - *Critical Windows Rule*: Never import `osgeo.gdal` and `arcpy` in the same Python process. Run each script below as its own separate command invocation.
   - **Cloud Container / Linux / macOS without ArcGIS Pro (Claude.ai web / Desktop sandbox)**:
     - Run `scripts/parse_outlet.py` and `scripts/step5_reports.py` directly with `python3`, and follow **Section 3 (Pure-Python Cloud Fallback)** in [methodology_and_troubleshooting.md](./references/methodology_and_troubleshooting.md) (`pysheds` / `rasterio` / `scipy` + exact SCS-CN & NRCS unit-hydrograph equations in `scripts/scs_runoff.py`) to populate the JSON/CSV artifacts for Steps 1–4.

---

### Step 1: Parse Outlet & Initialize Workspace

```bash
python "<SKILL_DIR>/scripts/parse_outlet.py" --outlet "<OUTLET_PATH>" --work-dir "<WORK_DIR>" --basin-name "<BASIN_NAME>"
```

Inspect the printed JSON (`outlet_wgs84`, `utm_epsg`, `basin_slug`). With several outlets, `--basin-name` is the project name shown on the combined report; tell the user how many outlets were found. If `UTM_WARNING` appears, pass it on.

---

### Step 2: Download Copernicus 30 m DEM & Run Boundary-Safe Watershed Delineation

1. **Fetch initial DEM window** (default `±0.45°` around the outlet):
   ```powershell
   & "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\step1_fetch_rasters_gdal.py" --work-dir "<WORK_DIR>" --stage dem --pad-deg 0.45
   ```
2. **Delineate watershed, streams, Longest Flow Path, and $T_c$**:
   ```powershell
   & "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\step2_delineate_and_vectorize.py" --work-dir "<WORK_DIR>" --stage delineate --snap-m 90
   ```
3. **Check boundary safety & pour-point area**:
   - If stdout prints `EDGE_HIT_EXPAND_BBOX=[min_lon, min_lat, max_lon, max_lat]`, re-run `step1_fetch_rasters_gdal.py --stage dem --bbox <min_lon> <min_lat> <max_lon> <max_lat>` and re-run `step2_delineate_and_vectorize.py --stage delineate` until `DELINEATION_SUCCESS=...` is printed.
   - If `area_km2 < 0.2` on a major wadi/river channel, increase `--snap-m` to `250` or `400` so the pour point snaps onto the primary D8 flow-accumulation stem.
   - Delineation of a large basin can take 5 minutes or more. Run it in the background or allow at least 10 minutes, and do not start the next step before `DELINEATION_SUCCESS` appears.
   - With several outlets, check each one separately and never assume that one snap distance suits all. Tell the user which distances were used.

---

### Step 3: Fetch ESA WorldCover LULC & ISRIC SoilGrids HSG, Then Vectorize

```powershell
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\step1_fetch_rasters_gdal.py" --work-dir "<WORK_DIR>" --stage lulc_soil
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\step1_fetch_rasters_gdal.py" --work-dir "<WORK_DIR>" --stage imagery
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\step2_delineate_and_vectorize.py" --work-dir "<WORK_DIR>" --stage vectorize
```

`--stage imagery` prints `IMAGERY_SUCCESS=...`. If it fails, retry once; if it still fails, Step 5 leaves out `Fig1` and prints `SATELLITE_FIG_SKIPPED`, so tell the user the satellite map is missing. Keep the imagery credit line on the figure.

---

### Step 4: Collect 45-Year Historical Rainfall, Select Gumbel or Log-Pearson III, Build IDF & Compute Runoff

```powershell
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\step3_rainfall_idf_and_scs.py" --work-dir "<WORK_DIR>"
```

The script fits both distributions and keeps Gumbel unless Log-Pearson III lowers the standard error of fit by at least 20%. It prints `FREQUENCY_SELECTED={...}` and writes `Rainfall_IDF/Frequency_Analysis.json`. Add `--dist gumbel` or `--dist lp3` only when the user or the reviewing authority names a distribution.

**Always tell the user**: which distribution was adopted, both standard errors, both 100-year depths, and every entry in `notes` (close fits, widely different 100-year depths, or a doubtful largest storm). A better fit does not make a doubtful storm reliable.

Verify `SCS_RUNOFF_SUCCESS={"CN": ..., "QP_100YEAR_CMS": ...}` and `<WORK_DIR>/Analysis_Complete_Summary.json`.

---

### Step 5: Generate 300-DPI Engineering Figures & Consulting Reports (`.docx`, `.html`, `.pdf`)

1. **Render all 8 300-DPI figures (`Fig1`–`Fig8`, including `Fig1` catchment boundary on a satellite image and `Fig6` collected historical rainfall `P vs. Years`)**:
   ```powershell
   & "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\step4_figures.py" --work-dir "<WORK_DIR>"
   ```
2. **Build consulting reports** (editable `.docx`, standalone `.html`, and print-ready `.pdf`):
   ```powershell
   & "<DOCX_PY>" "<SKILL_DIR>\scripts\step5_reports.py" --work-dir "<WORK_DIR>"
   ```

---

### Step 6: Combined Report (two or more outlets only)

After Steps 2–4 and 5.1 are finished for every outlet folder:

```powershell
# once per outlet folder
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\sensitivity.py" --work-dir "<WORK_DIR>\<folder>"
# once for the project
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" "<SKILL_DIR>\scripts\overview_map.py" --project-dir "<WORK_DIR>"
& "<DOCX_PY>" "<SKILL_DIR>\scripts\step6_combined_report.py" --project-dir "<WORK_DIR>"
```

- Expect `SENSITIVITY_SUCCESS`, `OVERVIEW_SUCCESS`, then `HTML_SAVED`, `DOCX_SAVED` and `PDF_SAVED`. Any `FIG_MISSING` line means a figure was left out; rerun Step 5.1 for that outlet.
- If `OVERLAPS` is not empty, outlets are nested or share ground. Tell the user that their volumes and peaks must not be added.
- If one outlet cannot be processed, tell the user, remove its entry from `outlets.json`, and build the report for the rest.
- Tell the user, per outlet, the adopted distribution and the range of 100-year peaks in Section 7 of the report, not only the adopted value.

---

## Deliverable Checklist

With several outlets, the report is `Combined_Hydrological_Study_Report.docx`, `.html` and `.pdf` in `<WORK_DIR>`, and items 2–4 sit in each outlet folder.

Verify and deliver:
1. **Reports**: `<Slug>_Hydrological_Study_Report.docx`, `.html`, and `.pdf`
2. **Figures (`Report_Figures/`)**: All 8 300-DPI figures (`Fig1` as JPEG, the rest as PNG)
3. **Rainfall & IDF (`Rainfall_IDF/`)**: `Annual_Maximum_24hr_Series.csv`, `Frequency_Analysis.json`, `Historical_Daily_Rainfall_1981_<Yr>_*.csv`, and `IDF_and_Design_Storms.xlsx`
4. **GIS & SCS-CN Outputs**: `Inputs.gdb`, `Input_Data/*.shp` & `*.tif`, and `Runoff_Results/` (`<Slug>_Runoff.gdb`, `<Slug>_Runoff_summary.xlsx`, `<Slug>_Runoff_hydrographs.csv`)
