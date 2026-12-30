# scs-curve-no

**Author:** Dr. Hesham Ezz

**Terms:** free for academic work, and free to try. Consulting or other commercial use requires one payment of USD 100, not per project. Contact ezz.hisham@gmail.com to buy. See [LICENSE.md](LICENSE.md).

A Claude skill that turns one or more catchment outlet points into a hydrological study: watershed delineation, time of concentration, rainfall frequency and IDF curves, SCS Curve Number runoff, flood hydrographs, maps and a report in Word, HTML and PDF.

## What it does

1. Reads outlets from KML, KMZ, shapefile, GeoJSON or coordinates.
2. Downloads the Copernicus GLO-30 DEM and delineates each catchment in ArcGIS Pro.
3. Maps ESA WorldCover land cover and SoilGrids-based Hydrologic Soil Groups to a composite curve number.
4. Collects daily rainfall since 1981 from Open-Meteo and NASA POWER, fits Gumbel EV1 and Log-Pearson III, and adopts Log-Pearson III only if it lowers the standard error of fit by at least 20%.
5. Computes runoff volumes, peaks and hydrographs for 2- to 100-year storms.
6. Writes one report. Several outlets give one combined report with a satellite map of all catchments.

## Requirements

- ArcGIS Pro 3.x with Spatial Analyst (tested on 3.5, Windows)
- A Python 3 with `python-docx` for the Word report
- Internet access for the data downloads

Without ArcGIS Pro, `scs-curve-no/references/methodology_and_troubleshooting.md` describes a pure-Python route. It is a guide for Claude, not a finished script.

## Install

Zip the `scs-curve-no` folder, rename the file to `scs-curve-no.skill`, and add it to Claude as a skill. Then give Claude an outlet file and ask for the study.

## Limits

Results are for screening. They are not a substitute for engineering judgement.

- Rainfall comes from gridded products, not gauges. Check the largest storms against local records.
- The basin is lumped, with no channel routing, transmission losses or areal reduction.
- The NRCS peak equation, as used here, places the 24-hour runoff in one unit duration, which raises the peak. Combined reports include an SCS Type II convolution for comparison.
- Outlets on wide, flat channels may need a larger snapping distance. Check each one.

## Data sources

Copernicus DEM, ESA WorldCover, ISRIC SoilGrids, Open-Meteo, NASA POWER and Esri World Imagery. Each has its own terms and attribution rules, separate from the terms of this skill. Check them before publishing results or using them in paid work.
