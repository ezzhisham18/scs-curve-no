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
- **Bell / WMO Depth-Duration-Frequency Scaling ($n = 0.28$ for convective arid/semi-arid storms; adjust $n \in [0.25, 0.35]$ if local gauge ratios are supplied):**
  $$P(D,T) = P_{24,T}\left(\frac{D}{24}\right)^{0.28}, \qquad i(D,T) = \frac{P(D,T)}{D}\;\text{(mm/hr)}$$

### 1.5 SCS Direct Runoff & Peak Discharge
$$Q = \frac{(P - I_a)^2}{P - I_a + S}\;\text{(for }P > I_a\text{, else }0\text{)}, \qquad V = \frac{Q}{1000}\cdot A_{\text{m}^2}, \qquad q_p = \frac{0.208 \cdot A_{\text{km}^2} \cdot Q_{\text{mm}}}{T_p}$$

---

## 2. The Two Engines

Both use the same data, land-use and soil classes, equations, rainfall analysis, figures and reports. They differ in the map processing:

| Step | `arcgis` (`step2_delineate_and_vectorize.py`) | `open` (`step2_open.py`) |
|---|---|---|
| Depressions | Spatial Analyst Fill | Priority-flood filling (Wang and Liu, 2006) in `pyflwdir` |
| Flow direction | D8, steepest descent | D8, steepest descent on the filled surface; across flats, the flooding order |
| Land use and soil overlay | Smoothed polygons | Exact 30 m cells |
| Vector output | Geodatabase and shapefiles | Shapefiles |

Comparison on two wadi basins in Egypt, both from the same DEM and at a 250 m snap: areas of 771.97 and 841.70 km² in both engines, longest flow path within 0.06%, Kirpich $T_c$ within 0.07%, $CN$ within 0.02 and 0.01 units. Mapped stream length is about 2.5% longer in the open engine because ArcGIS smooths the lines. Basins with large flats or many depressions can differ more.

**Automatic snapping** (`classes.choose_snap`): 90 m is kept unless it reaches less than 1 km² while a channel at least 20 times larger lies within 400 m. Then the smallest of 150, 250 and 400 m that reaches half of the 400 m area is used.

---

## 3. Troubleshooting

1. **`arcpy` and `osgeo` in one process** crash on Windows at exit. The scripts keep them in separate processes; do the same in any new code.
2. **ArcGIS Pro is installed but not used:** run `run_study.py --check`. The `arcgis` entry gives the reason, usually a Spatial Analyst licence that is unavailable or signed out.
3. **`RAINFALL_FAILED`:** a rainfall archive refused or broke the download. Open-Meteo's free service has minute, hour and day limits, and one outlet uses a large share of the hourly limit. Wait and use `--resume`; finished downloads are kept in `Rainfall_IDF/_download_*.json`.
4. **`Cannot reach the data server`:** no internet access, or the site is blocked. See the list of sites in `SKILL.md`.
5. **`EDGE_HIT_EXPAND_BBOX`:** the catchment touched the DEM edge. `run_study.py` enlarges the DEM by itself, up to eight times. Very large rivers are outside the scope of a lumped model.
6. **PDF missing:** install Chrome, Edge, Chromium or LibreOffice, set `SCS_BROWSER` to a browser's path, or print the HTML file to PDF.
7. **OneDrive or other synced folders** can lock geodatabases while they sync. Use a local folder if ArcGIS reports lock errors.
