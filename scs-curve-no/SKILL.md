---
name: scs-curve-no
description: Automated end-to-end GIS watershed delineation, morphometric and Time of Concentration (Tc) analysis, 45-year historical rainfall (P vs. Years) and best-fit (Gumbel EV1 or Log-Pearson III) IDF frequency modeling, USDA-NRCS (SCS) Curve Number surface runoff and flood hydrograph simulation (with ArcGIS Pro if installed, otherwise with free Python libraries on Windows, macOS or Linux), 300-DPI engineering maps and charts, and consulting-grade report generation (.docx, .html, .pdf), with one combined report when several outlets are given. Activate whenever the user provides or attaches a .kml, .kmz, .shp, or .geojson catchment outlet file with one or more outlets (or outlet coordinates) for hydrological, watershed, IDF, or SCS Curve Number runoff analysis. By Dr. Hesham Ezz. Free for academic work; consulting or commercial use requires a one-time USD 100 payment, contact ezz.hisham@gmail.com.
license: Free for academic use. Consulting or commercial use requires a one-time USD 100 payment. See LICENSE.md.
---

# SCS Curve no — Watershed, IDF and SCS-CN Flood Study

**Author:** Dr. Hesham Ezz. **Terms:** free for academic work and for trying out. Consulting or other commercial use requires one payment of USD 100, not per project; contact ezz.hisham@gmail.com. Full terms are in [LICENSE.md](./LICENSE.md).

From one or more outlet points, this skill delineates each catchment, computes morphometry and time of concentration, builds rainfall frequency and IDF curves from daily records since 1981, computes SCS Curve Number runoff and NRCS hydrographs, draws the maps and charts, and writes one report in Word, HTML and PDF. Several outlets give one combined report.

It works anywhere on land that the data cover, with either engine:

| Engine | Needs | Used when |
|---|---|---|
| `arcgis` | Windows, ArcGIS Pro 3.x, Spatial Analyst licence | It is installed and the licence is available |
| `open` | Python 3.10+ and free libraries from pip | Otherwise |

Both engines use the same data and the same runoff and rainfall code. On two test basins of 772 and 842 km² (Egypt) their areas were equal, Tc agreed within 0.1% and 100-year peaks within 0.3%.

## Workflow

Resolve `<SKILL_DIR>` to the directory containing this `SKILL.md`. Use the Python on the computer that will do the work: the user's own computer when Claude can run commands there, otherwise the workspace.

### 1. Check the computer

```bash
python "<SKILL_DIR>/scripts/run_study.py" --check
```

- `engine` shows what will be used. If it is `null`, the free libraries are missing. Show the user `install_command`, get their agreement, then run it, or run `run_study.py --install`. A virtual environment keeps their Python unchanged.
- If `word_report_missing` is not empty, the Word file needs `python-docx`.
- Respect a request for a certain engine with `--engine arcgis` or `--engine open`.

### 2. Get the outlets

Accept `.kml`, `.kmz`, `.shp`, `.geojson`, or coordinates. Every point in the file is an outlet. Ask only if no outlet was given.

### 3. Run the study

```bash
python "<SKILL_DIR>/scripts/run_study.py" --outlet "<OUTLET_FILE>" --work-dir "<WORK_DIR>" --name "<PROJECT NAME>"
```

With coordinates: `--lat 25.46 25.71 --lon 34.62 34.52`. Allow 2–5 minutes per outlet with the open engine and 5–15 with ArcGIS Pro, so run it in the background or with a long timeout.

| Option | Use |
|---|---|
| `--snap-m 250`, `--snap Outlet_1=250 Outlet_2=90` | Set the snapping distance for all outlets, or for one folder |
| `--dist gumbel` or `--dist lp3` | Only when the user or the reviewing authority names a distribution |
| `--resume` | Continue after a failed download without repeating the map steps. Repeat the same other options |
| `--allow-one-archive` | Only if the user agrees to rely on one rainfall archive |
| `--separate-reports` | Several outlets: also write one report per outlet |

### 4. Check before reporting

Read `STUDY_SUMMARY` at the end (also saved as `Study_Summary.json`).

- **Snapping.** `snap_options_km2` lists the drainage area reached at each distance. `auto` keeps 90 m unless that reaches under 1 km² beside a far larger channel. A small tributary next to a main channel looks the same, so tell the user the area and ask them to confirm it on Figure 1. Rerun with `--snap-m` if it is wrong.
- **Rainfall.** `RAINFALL_FAILED` means an archive did not download. The free Open-Meteo service allows only a few outlets per hour. Wait, then use `--resume`. Never fill the gap with invented data.
- **Overlap.** If `OVERLAPS` is not empty, the outlets share ground. Their volumes and peaks must not be added.
- **Notes.** Pass on every entry in `notes`.

### 5. Tell the user

Give the engine used, and for each outlet the area, Tc, CN, adopted distribution, 100-year rainfall and peak, the distributed-storm peak `peak100_type2_m3s` and the range `peak100_range_m3s`, not only the adopted value. For quick basins (short Tc) the NRCS equation can overstate the peak several times; lead with the distributed-storm value there. Say that gridded rainfall needs checking against local gauges before design.

## Outputs in `<WORK_DIR>`

- `Combined_Hydrological_Study_Report` (several outlets) or `<Name>_Hydrological_Study_Report` (one), as `.docx`, `.html` and `.pdf`.
- For each outlet: `Report_Figures/` (8 figures; the first is the catchment on a satellite image), `Rainfall_IDF/` (daily and annual rainfall, `IDF_and_Design_Storms.xlsx`), `Runoff_Results/` (hydrographs, summary workbook, sensitivity) and `Input_Data/` (rasters and shapefiles). The ArcGIS engine also writes geodatabases.

PDF needs Chrome, Edge, Chromium or LibreOffice. Without one, give the user the Word and HTML files.

## Network access

The study downloads from `copernicus-dem-30m.s3.amazonaws.com`, `esa-worldcover.s3.eu-central-1.amazonaws.com`, `files.isric.org`, `archive-api.open-meteo.com`, `power.larc.nasa.gov` and `services.arcgisonline.com`. In a cloud workspace these may be blocked. If a run reports `Cannot reach the data server`, say so and offer two routes: allow these sites in the network settings, or run on the user's own computer. Do not look for ways around a block.

## Scripts

`run_study.py` runs the others in order. Run them one by one only to repair a step; each has `--help`.

| Script | Role |
|---|---|
| `parse_outlet.py` | Reads outlets, picks the UTM zone, makes one folder per outlet |
| `step1_fetch_rasters.py` | DEM, land cover, soil, satellite image |
| `step2_delineate_and_vectorize.py` / `step2_open.py` | Delineation, streams, Tc, land-use and soil polygons: ArcGIS Pro / free libraries |
| `step3_rainfall_idf_and_scs.py` | Rainfall, frequency, IDF, runoff |
| `step4_figures.py`, `overview_map.py` | Figures; map of all catchments and overlap check |
| `sensitivity.py` | 100-year sensitivity and SCS Type II convolution |
| `step5_reports.py`, `step6_combined_report.py` | Report for one outlet; combined report |
| `geo.py`, `classes.py`, `frequency.py`, `scs_runoff.py` | Shared code. `frequency.py` and `scs_runoff.py` run a self-test when called alone |

Never import `arcpy` and `osgeo` in one process. Equations and troubleshooting: [methodology_and_troubleshooting.md](./references/methodology_and_troubleshooting.md).
