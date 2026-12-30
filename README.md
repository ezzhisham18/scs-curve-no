# scs-curve-no

**Author:** Dr. Hesham Ezz

**Terms:** free for academic work, and free to try. Consulting or other commercial use requires one payment of USD 100, not per project. Contact ezz.hisham@gmail.com to buy. See [LICENSE.md](LICENSE.md).

A Claude skill that turns one or more catchment outlet points into a hydrological study: watershed delineation, time of concentration, rainfall frequency and IDF curves, SCS Curve Number runoff, flood hydrographs, maps and a report in Word, HTML and PDF.

## What it does

1. Reads one or more outlets from KML, KMZ, shapefile, GeoJSON or coordinates.
2. Downloads the Copernicus 30 m DEM and delineates each catchment, its streams and its longest flow path.
3. Maps ESA WorldCover land cover and SoilGrids-based Hydrologic Soil Groups to a composite curve number.
4. Collects daily rainfall since 1981 from Open-Meteo and NASA POWER and fits Gumbel EV1 and Log-Pearson III. Log-Pearson III is adopted only if it lowers the standard error of fit by at least 20%.
5. Computes runoff volumes, peaks and hydrographs for 2- to 100-year storms.
6. Writes one report. Several outlets give one combined report with a satellite map of all catchments.

## With or without ArcGIS Pro

The skill checks the computer and chooses by itself:

- **ArcGIS Pro 3.x with Spatial Analyst (Windows):** used when available.
- **Free Python libraries (Windows, macOS, Linux):** used otherwise. Needs Python 3.10 or newer.

On two test basins of 772 and 842 km² in Egypt, both engines gave the same areas, and times of concentration within 0.1%.

## Install and use

In Claude: zip the `scs-curve-no` folder, rename the file to `scs-curve-no.skill`, and add it as a skill. Then give Claude an outlet file and ask for the study. Claude must be able to run programs and reach the data sites listed in `SKILL.md`.

Without Claude, from the `scs-curve-no` folder:

```bash
pip install -r requirements.txt          # not needed with ArcGIS Pro, except python-docx
python scripts/run_study.py --check
python scripts/run_study.py --outlet outlets.kml --work-dir MyStudy --name "My study"
```

PDF output needs Chrome, Edge, Chromium or LibreOffice.

## Limits

Results are for screening. They are not a substitute for engineering judgement.

- Rainfall comes from gridded products, not gauges. Check the largest storms against local records.
- The basin is lumped, with no channel routing, transmission losses or areal reduction.
- The NRCS peak equation, as used here, places the 24-hour runoff in one unit duration, which raises the peak. Combined reports include an SCS Type II convolution for comparison.
- The snapping distance is chosen automatically, and can pick the wrong channel where two run close together. Check each catchment on Figure 1.
- The free Open-Meteo service limits downloads to a few outlets per hour and, under its terms, may not cover commercial use.

## Data sources

Copernicus DEM, ESA WorldCover, ISRIC SoilGrids, Open-Meteo, NASA POWER and Esri World Imagery. Each has its own terms and attribution rules, separate from the terms of this skill. Check them before publishing results or using them in paid work.
