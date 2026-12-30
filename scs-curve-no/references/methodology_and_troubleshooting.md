# Methodology, Governing Equations & Platform Troubleshooting

## 1. Hydrological Governing Equations

### 1.1 Morphometric Indices
- **Drainage Area ($A$):** Planar area in auto-detected metric UTM Zone (`EPSG:326xx` North / `EPSG:327xx` South).
- **Horton Form Factor:** $R_f = A / L^2$
- **Schumm Elongation Ratio:** $R_e = \dfrac{2\sqrt{A/\pi}}{L}$
- **Miller Circularity Ratio:** $R_c = \dfrac{4\pi A}{P^2}$
- **Mapped Drainage Density:** $D_d = \dfrac{\sum L_{\text{streams}}}{A}$

### 1.2 Time of Concentration ($T_c$) & Unit Hydrograph Timing
- **Kirpich (1940) — Adopted Primary Formula:**
  $$T_c\text{ (min)} = 0.0195 \cdot L_m^{0.77} \cdot S^{-0.385}, \qquad T_c\text{ (hr)} = \frac{T_c\text{ (min)}}{60}$$
  where $L_m$ is the D8 longest hydraulic flow length (m) and $S = \Delta H / L_m$ (m/m) is overall relief slope (cross-checked against traced LFP divide-to-outlet slope $S_{\text{LFP}}$ and USGS main-channel $S_{10\text{–}85}$).
- **USBR / California Culverts Practice (1942):** $T_c\text{ (hr)} = \left(\dfrac{0.87075 \cdot L_{\text{km}}^3}{\Delta H_m}\right)^{0.385}$
- **Giandotti (1934) — Large/Mountainous Basins:** $T_c\text{ (hr)} = \dfrac{4\sqrt{A_{\text{km}^2}} + 1.5\,L_{\text{km}}}{0.8\sqrt{H_{\text{mean}} - H_{\min}}}$
- **SCS Dimensionless Unit Hydrograph Timing:**
  $$D = 0.133\,T_c, \qquad T_{\text{lag}} = 0.6\,T_c, \qquad T_p = \frac{D}{2} + T_{\text{lag}} = 0.6665\,T_c$$

### 1.3 Composite Curve Number ($CN_{II}$)
- **Area-Weighted Composite $CN_{II}$:**
  $$CN_{II} = \frac{\sum A_i \cdot CN_i}{\sum A_i}, \qquad S = \frac{25400}{CN_{II}} - 254\;\text{(mm)}, \qquad I_a = 0.2\,S\;\text{(mm)}$$
- **AMC I / AMC III Sensitivity:**
  $$CN_I = \frac{4.2\,CN_{II}}{10 - 0.058\,CN_{II}}, \qquad CN_{III} = \frac{23\,CN_{II}}{10 + 0.13\,CN_{II}}$$
- **Implementation:** `scripts/scs_runoff.py` overlays land use and soil polygons and weights each fragment's CN by its area.

### 1.4 Rainfall Frequency (Gumbel EV1 or Log-Pearson III) & IDF Curves
- **WMO Hershfield Unconstrained 24-Hour Factor:** $P_{24} = 1.13 \cdot P_{\text{daily}}$
- **Weibull Empirical Return Period:** $T_w = \dfrac{N + 1}{m}$ ($m = 1 \dots N$ descending rank)
- **Gumbel Extreme Value Type I (EV1):**
  $$P_{24,T} = \bar{P}_{24} + K_T\,\sigma, \qquad K_T = -\frac{\sqrt{6}}{\pi}\left[0.577216 + \ln\left(-\ln\left(1 - \frac{1}{T}\right)\right)\right]$$
- **Log-Pearson Type III (LP3):** with $y = \log_{10} P_{24}$, station mean $\bar{y}$, standard deviation $s$ and skew $g$:
  $$\log_{10} P_{24,T} = \bar{y} + K_T(g)\,s$$
  Zero annual maxima are handled by conditional probability, $F' = (F - P_0)/(1 - P_0)$. No regional skew weighting is applied.
- **Automatic selection:** both are fitted by moments, and compared by the standard error of fit: $SE = \sqrt{\sum (x_i - \hat{x}_i)^2/(N - m)}$, with Cunnane positions $F_i = (i - 0.4)/(N + 0.2)$ and $m = 2$ (Gumbel) or $3$ (LP3). LP3 is adopted only if its $SE$ is at least 20% below Gumbel's; the extra parameter otherwise wins too often on samples that are truly Gumbel (81% against 27% in simulated 45-year samples, $C_v = 0.25$). PPCC and a bootstrap 90% range of $P_{100}$ are reported but do not decide.
- **Cloud fallback:** call `frequency.analyse(p24_values)` from `scripts/frequency.py` and use `candidates[adopted]["depths_24h_mm"]`. Save the returned dict as `Rainfall_IDF/Frequency_Analysis.json`, because steps 4 and 5 read it.
- **Bell / WMO Depth-Duration-Frequency Scaling ($n = 0.28$ for convective arid/semi-arid storms; adjust $n \in [0.25, 0.35]$ if local gauge ratios are supplied):**
  $$P(D,T) = P_{24,T}\left(\frac{D}{24}\right)^{0.28}, \qquad i(D,T) = \frac{P(D,T)}{D}\;\text{(mm/hr)}$$

### 1.5 SCS Direct Runoff & Peak Discharge
$$Q = \frac{(P - I_a)^2}{P - I_a + S}\;\text{(for }P > I_a\text{, else }0\text{)}, \qquad V = \frac{Q}{1000}\cdot A_{\text{m}^2}, \qquad q_p = \frac{0.208 \cdot A_{\text{km}^2} \cdot Q_{\text{mm}}}{T_p}$$

---

## 2. Windows ArcGIS Pro & Sandbox Troubleshooting Rules

1. **Never import `osgeo.gdal` and `arcpy` in the same Python process:** Mixing GDAL C++ bindings and `arcpy` causes a DLL teardown crash on Windows (`exit code != 0` after script completion). Keep GDAL raster fetching (`step1_fetch_rasters_gdal.py`) and ArcPy geoprocessing (`step2_delineate_and_vectorize.py`) in separate Python invocations.
2. **Do not call `arcpy.CheckInExtension("Spatial")` right before process exit:** Let the Python interpreter release the Spatial Analyst license automatically on exit to prevent teardown crashes.
3. **OGR Geometry Garbage-Collection Trap:** Never chain `lyr.GetNextFeature().GetGeometryRef().Centroid()` in one expression; assign `feat = lyr.GetNextFeature()` to a local variable until geometry extraction finishes.
4. **ArcPy License & Network Access:**
   - Scripts downloading external rasters/APIs (`step1_fetch_rasters_gdal.py`, `step3_rainfall_idf_and_scs.py`) or checking Esri registry licenses (`arcpy`) require network/registry access outside strict sandboxes.
   - Pure local file processing, matplotlib figure rendering, HTML generation, and `python-docx` Word generation run cleanly inside standard sandboxes.
5. **Headless Chrome/Edge PDF Rendering on Windows:**
   - Stage HTML to a path **without spaces** (or pass `file:///...` via Python `subprocess.run` list arguments) with `--headless=new --disable-gpu --no-first-run --no-default-browser-check --no-pdf-header-footer --user-data-dir=<temp_profile_dir> --print-to-pdf=<temp_pdf_path>`, then copy the generated PDF to the final destination folder.

---

## 3. Cloud / Non-ArcGIS Fallback Mode (e.g., Claude.ai Container Without Local ArcGIS Pro)

If `C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe` (or `arcpy`) is not available in the execution environment:
1. Run `parse_outlet.py` to extract WGS84 `(lon, lat)` and UTM `EPSG`.
2. Use `rasterio` / `gdal` + `pysheds` (or `scipy.ndimage` / `whitebox` D8 flow routing) on the Copernicus GLO-30 DEM (`https://copernicus-dem-30m.s3.amazonaws.com/...`) to perform depression filling, D8 flow direction/accumulation, pour-point snapping, watershed masking, Strahler stream extraction, and D8 longest flow path tracing.
3. Intersect the raster masks of `Catchment`, `ESA WorldCover`, and `ISRIC SoilGrids + Slope HSG` directly in `numpy` using `CN_TABLE` in `scripts/scs_runoff.py` to compute the area-weighted $CN_{II}$, $S$, $I_a$, runoff depths $Q_T$, volumes $V_T$, peak discharges $q_{p,T}$, and flood hydrographs (`compute()` and `hydrographs()` in the same file).
4. Run `step4_figures_and_reports.py` (which depends only on `numpy`, `matplotlib`, `PIL`/`osgeo` or `rasterio`, and `python-docx`) to generate the identical 8 300-DPI figures, editable `.docx` report, standalone `.html` report, and `.pdf` report.
5. For several outlets, run items 2–4 per folder listed in `outlets.json`, then `sensitivity.py`, `overview_map.py` (needs GDAL and internet access for the imagery) and `step6_combined_report.py`.
