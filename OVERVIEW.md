# ESA Agriculture Advisor — Full Project Overview

---

## Table of Contents

1. [What We Are Building](#1-what-we-are-building)
2. [Why It Matters — The Pitch](#2-why-it-matters--the-pitch)
3. [Who It Is For](#3-who-it-is-for)
4. [Application Flow — User Experience](#4-application-flow--user-experience)
5. [Data Sources](#5-data-sources)
6. [Technical Architecture](#6-technical-architecture)
7. [Machine Learning Pipeline](#7-machine-learning-pipeline)
8. [API Reference](#8-api-reference)
9. [Frontend Architecture](#9-frontend-architecture)
10. [Credentials and Configuration](#10-credentials-and-configuration)
11. [Running the Application](#11-running-the-application)
12. [File Structure](#12-file-structure)

---

## 1. What We Are Building

**ESA Agriculture Advisor** is a full-stack web application that turns raw satellite and reanalysis data into actionable agricultural intelligence — rendered as interactive heatmaps over any European country, across a timeline that spans from the year 2000 all the way to 2050.

The user selects a country, picks which layers to analyse, and is presented with an interactive map showing colour-coded heatmaps for:

- **Atmospheric State** — temperature, precipitation, solar radiation
- **Environmental Health** — vegetation index (NDVI), air quality, water balance
- **Soil Quality** — pH, organic carbon, nitrogen content, scored on a fixed absolute 0–10 scale
- **Land Prices** — Eurostat farmland purchase prices by region, always toggleable as an overlay

A timeline slider at the bottom covers the full range from historical ERA5 measurements (2000–2025) through to machine-learning forecasts (2026–2050). Clicking anywhere on a heatmap reveals per-quadrant scores and the raw parameter values for that grid cell.

---

## 2. Why It Matters — The Pitch

### The problem

Agricultural land decisions — whether buying farmland, selecting a region for a new crop, evaluating a food-supply investment, or understanding climate risk — require synthesising data from dozens of sources: soil surveys, climate archives, satellite imagery, air quality reports, and price registries. Today that data is either locked behind specialist GIS software, spread across academic portals that require domain expertise to navigate, or simply inaccessible to the average farmer or investor.

There is no single place where you can point at a region of Europe and instantly see: *how good is the soil here, what is the climate doing, how has vegetation health trended over twenty years, and what will conditions likely look like by 2040?*

### What we provide

ESA Agriculture Advisor answers all of those questions in three clicks:

1. Pick your country.
2. Choose your analysis layers.
3. Explore the map — scrub the timeline from 2000 to 2050.

Every data point on the map comes from authoritative scientific sources — ESA Sentinel satellites, the Copernicus ERA5 reanalysis, ISRIC SoilGrids, and Eurostat — fused together, rendered server-side, and presented through a clean browser interface that requires no GIS knowledge.

### Why this is valuable

| Stakeholder | Value delivered |
|---|---|
| **Farmer / landowner** | Compare soil quality between fields or regions on a fixed 0–10 scale. See how local water balance and temperature trended over the past 25 years. |
| **Agricultural investor** | Overlay land prices (€/ha) directly on the soil quality map to spot undervalued fertile land across Europe. |
| **Agronomist / researcher** | Access ERA5-backed climate history from 2000 with monthly granularity. Cross-reference NDVI vegetation health with atmospheric conditions. |
| **Policy analyst** | See ML-projected conditions for 2026–2050 at the regional level, grounded in trend and seasonality models trained on 25 years of real data. |
| **Agri-tech startup** | A working, extensible backend and map UI to build on, with documented APIs and open data sources. |

### Why satellite data specifically

Traditional soil surveys cover a fraction of European land and are updated every decade at best. ESA's Sentinel constellation observes the entire European continent every few days at resolutions from 10 m (Sentinel-2) to 1 km (Sentinel-3). The Copernicus ERA5 reanalysis fuses satellite observations with weather station data and physical atmosphere models to produce a continuous, globally consistent record back to 1940. This is not modelled guesswork — it is the same dataset used by meteorological agencies worldwide.

---

## 3. Who It Is For

- **Farmers and landowners** evaluating soil and climate potential for their region
- **Agricultural investors and land buyers** comparing regions and overlaying prices
- **Agronomists and environmental researchers** needing quick regional context
- **Policy makers and planners** assessing long-term climate trends affecting food production
- **Developers and data teams** building on top of the API layer

---

## 4. Application Flow — User Experience

The application is a single-page app (SPA) with three screens.

### Screen 1 — Country Selection

A minimal dark landing screen. The user types or selects from a list of 43 European countries (all of Europe, not just EU members). An autocomplete dropdown with country flags filters in real time. Pressing Enter or clicking "Analyse country" proceeds.

### Screen 2 — Layer Selection

The user picks which heatmap layers to generate. Each layer is a card with a description and the data sources it draws from:

| Layer | Measures | Sources |
|---|---|---|
| Atmospheric State | Max temperature, precipitation, solar irradiance | ERA5 via Open-Meteo, Sentinel-3 |
| Environmental Health | NDVI vegetation index, water balance, PM2.5, European AQI | Sentinel-2 (with Sentinel Hub), ERA5-Land, CAMS |
| Soil Quality | pH, organic carbon (SOC), nitrogen — fixed 0–10 scale | SoilGrids (ISRIC), Sentinel-1 |

Only selected layers are loaded, avoiding unnecessary API calls.

### Screen 3 — Interactive Map

A full-screen Leaflet.js map with:

- **Heatmap overlays** as server-rendered PNG image overlays, one per selected layer
- **Visible grid quadrants** — the map is divided into clickable rectangles. Clicking one shows its score and raw parameters in the sidebar.
- **Left sidebar** — layer switcher buttons, legend with real-unit labels, data source tags, Selected Quadrant panel, Land Prices toggle
- **Timeline slider** — covers January 2000 to December 2050 in monthly steps. Past dates use ERA5 archive data; future dates (2026+) use the pre-trained ML models.
- **Land Prices overlay** — always-available toggle showing Eurostat farmland prices (€/ha) by NUTS region, independent of the main layer selection.

#### Selected Quadrant panel

Clicking any grid rectangle in the heatmap opens the **Selected Quadrant** panel in the sidebar, showing:

- A **1–10 score** in a colour-coded circle (green ≥7, amber 4–6, red ≤3)
- All raw parameter values for that cell (e.g., Soil pH: 6.2, Organic Carbon: 14.3 g/kg)
- Parameters beyond 4 fold into a collapsible "N more…" section

---

## 5. Data Sources

### 5.1 Atmospheric State — ERA5 via Open-Meteo

**ERA5** is the European Centre for Medium-Range Weather Forecasts (ECMWF) fifth-generation atmospheric reanalysis. It covers the globe at 31 km resolution from 1940 to near-present, assimilating observations from satellites, weather balloons, ships, and surface stations into a physically consistent model.

Variables used:
- `temperature_2m_max` — daily maximum near-surface air temperature (°C)
- `precipitation_sum` — total daily precipitation (mm)
- `shortwave_radiation_sum` — total downward solar radiation (MJ/m²)

**Access**: The [Open-Meteo archive API](https://archive-api.open-meteo.com/) serves ERA5 data for free with no authentication. The app sends all ~120 grid points in a single batched request. For training, the official CDS API is supported as an alternative.

**Normalisation**: `value = (temp_°C + 20) / 65` maps the range −20 °C to 45 °C to 0–1.

### 5.2 Environmental Health

#### Path A — Sentinel-2 NDVI (with Sentinel Hub credentials)

**Sentinel-2** is an ESA optical satellite constellation providing 10 m resolution imagery every 5 days across Europe. The **Normalised Difference Vegetation Index** is computed from near-infrared and red bands:

```
NDVI = (B08_NIR - B04_Red) / (B08_NIR + B04_Red)
```

Values range from −1 to +1. Dense healthy vegetation scores above 0.6; bare soil around 0.1; water negative.

The app requests a ±15-day mosaic using the `leastCC` (least cloud cover) mosaicking strategy, with pixels masked by the Scene Classification Layer (SCL) to exclude clouds, shadows, and saturated pixels. Cloud gaps are filled using nearest-neighbour interpolation (`ndvi_fill_nan`).

**Access**: [Sentinel Hub Copernicus Data Space](https://shapps.dataspace.copernicus.eu) — free tier provides 30,000 processing units/month. Credentials (`SH_CLIENT_ID`, `SH_CLIENT_SECRET`) are set in `.env`.

#### Path B — ERA5 Water Balance + Open-Meteo Air Quality (fallback)

Without Sentinel Hub, the app computes a proxy environmental health score from:

- **Water balance** = precipitation − reference evapotranspiration (ET₀), from Open-Meteo ERA5-Land. Positive values indicate lush vegetation conditions; negative values indicate drought stress.
- **Air quality score** from Open-Meteo's CAMS-backed air quality API: PM2.5 concentration (μg/m³) and European AQI. Score = `max(0, 1 - AQI / 100)`.

Combined: `env_score = 0.6 × water_balance_score + 0.4 × air_quality_score`.

### 5.3 Soil Quality — SoilGrids (ISRIC)

**SoilGrids** is ISRIC's global digital soil mapping system, providing 250 m resolution predictions of soil properties derived from soil profile observations and environmental covariates.

Properties fetched per grid point (0–5 cm depth):

| Property | SoilGrids unit | Conversion | Use |
|---|---|---|---|
| `phh2o` | pH × 10 | ÷ 10 | Soil pH |
| `soc` | dg/kg × 10 | ÷ 10 → g/kg | Organic Carbon |
| `nitrogen` | cg/kg × 100 | ÷ 100 → mg/kg | Total Nitrogen |

**Scoring formula** (produces 0–1, displayed as 0–10 fixed scale):
- pH: scored on an agronomic optimum curve — 1.0 at pH 6.0–7.0, linearly decreasing toward 0 at pH <4.0 or >9.0
- SOC: `min(1.0, soc / 300)` — saturates at 300 dg/kg (30 g/kg, very rich)
- Nitrogen: `min(1.0, nitrogen / 400)` — saturates at 400 cg/kg
- Final score: mean of available components

**Important**: soil quality uses a **fixed absolute scale** (no percentile stretching). A score of 5/10 in Croatia and 5/10 in Poland means the same thing. This makes cross-region comparison meaningful.

**Access**: Free REST API at `rest.isric.org`. Requests are parallelised across 8 threads.

### 5.4 Land Prices — Eurostat

**Dataset**: `apri_lprc` — Agricultural land prices. Arable land (`ARA`), annual frequency, unit EUR/ha.

Coverage: EU member states and some candidate countries. Germany (DE) and Ukraine (UA) have no data in this dataset — this is a known data gap in Eurostat, not an application bug.

**NUTS regions**: Eurostat reports prices at NUTS2 level (e.g., Croatia has HR02, HR03, HR06). Region centroids are resolved via Nominatim geocoding (rate-limited to 1 req/s, cached in memory).

**Code mapping**: ISO-3166 codes differ from Eurostat codes for two countries:
- United Kingdom: ISO `GB` → Eurostat `UK`
- Greece: ISO `GR` → Eurostat `EL`

**Access**: Free JSON-stat API, no authentication required.

### 5.5 Country Boundaries — Nominatim / OpenStreetMap

Country outlines are fetched from the Nominatim search API as GeoJSON `Polygon` or `MultiPolygon`. Boundaries are cached to disk at `models/{CODE}_boundary.json` after `train.py` runs, otherwise cached in memory for the session.

**Overseas territory handling**: Countries like France, Spain, Portugal, and Norway have overseas territories that span extreme longitudes. The `_main_bbox()` function selects only the **largest polygon** (the mainland) for bounding box calculations. This prevents French Guiana from expanding the image grid across the Atlantic.

---

## 6. Technical Architecture

### 6.1 Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, Flask |
| Heatmap rendering | NumPy, SciPy (`griddata`), Pillow, Matplotlib |
| Geospatial | Shapely, GeoJSON |
| ML training | NumPy least-squares (`numpy.linalg.lstsq`) |
| Satellite data | `sentinelhub` SDK, `cdsapi`, `xarray` |
| Frontend | Vanilla JavaScript (ES2020), Leaflet.js 1.9.4 |
| Styling | Custom CSS, dark theme |

### 6.2 Heatmap Generation Pipeline

All heatmaps are generated server-side and sent to the browser as base64-encoded PNG image overlays. The pipeline for each request:

```
1. fetch_boundary(country)         → GeoJSON polygon
2. generate_grid(geojson)          → ~120 (lat, lon) sample points
                                     (within largest polygon bbox)
3. fetch data for each point       → list of {lat, lon, value, raw}
4. generate_heatmap_png(points)    → PNG bytes + legend bounds
5. base64-encode                   → JSON response to browser
```

#### Grid generation

Points are placed on a regular lat/lon grid within the country's largest polygon (mainland). Grid density adjusts to the country's aspect ratio to maintain roughly equal point spacing. A 0.05° buffer on the polygon allows points near the border to be included.

Target: ~120 points for display, ~25 points for ML training (coarser grid is sufficient for the monthly model).

#### Image generation (`generate_heatmap_png`)

1. **Bounding box**: computed from the mainland polygon only
2. **Output image size**: 150–800 px, aspect-ratio matched to the country
3. **Interpolation**: scipy `griddata` — cubic → linear → nearest fallback chain. Cubic requires ≥4 non-collinear points; graceful fallback handles sparse data (e.g., tiny countries, failed API calls)
4. **Scale**:
   - *Percentile stretch* (atmospheric, environmental, land prices): 5th–95th percentile of source values mapped to 0–1, making local variation visible regardless of absolute range
   - *Fixed scale* (soil quality): raw 0–1 composite score used directly, enabling cross-region comparison
5. **Gaussian blur**: σ=1.5 smooths interpolation artefacts
6. **Country mask**: `matplotlib.path.Path.contains_points` applied per polygon ring (including holes). Overseas territories outside the image extent are skipped automatically.
7. **Colorscale**: piecewise linear RGB interpolation from one of four named scales (thermal / vegetation / earth / price), applied per pixel
8. **Alpha**: masked pixels → α=0 (transparent), data pixels → α=210

### 6.3 Colorscales

Defined identically in Python (`COLOR_SCALES`) and JavaScript (`COLOR_SCALES`) so the legend gradient matches the PNG:

| Scale | Use | Range |
|---|---|---|
| `thermal` | Atmospheric temperature | Blue (cold) → Red (hot) |
| `vegetation` | NDVI / environmental health | Red (bare/stressed) → Green (lush) |
| `earth` | Soil quality | Brown (poor) → Teal (excellent) |
| `price` | Land prices | Cream (cheap) → Dark amber (expensive) |

### 6.4 Caching

All expensive results are cached in module-level Python dicts for the lifetime of the server process:

| Cache | Key | Contents |
|---|---|---|
| `_boundary_cache` | country code | GeoJSON boundary |
| `_heatmap_cache` | `{code}_{layer}_{date}` | Full heatmap JSON response |
| `_ml_cache` | country code | Loaded `.npz` model file |
| `_eurostat_cache` | `apri_lprc` | Raw Eurostat dataset JSON |
| `_nuts_centroid_cache` | NUTS geo code | `(lat, lon)` or `None` |
| `_land_price_cache` | `{code}_{year}` | Land price heatmap response |

---

## 7. Machine Learning Pipeline

### 7.1 Why ML

The ERA5 archive provides real measurements up to near-present (used for 2000–2025). For dates from 2026 onward the app uses pre-trained trend+seasonal models to extrapolate conditions to 2050.

Open-Meteo's live forecast only extends ~14 days ahead; for any future date beyond that, ML is the only option. Dates within 14 days of today fall back to the live forecast if no model has been trained.

### 7.2 Training Script (`train.py`)

```bash
python train.py                        # all 43 countries
python train.py --countries HR,DE,FR   # specific countries
python train.py --resume               # skip already-trained
```

**Per country pipeline**:
1. Fetch or load cached GeoJSON boundary
2. Generate ~25-point grid using `_main_bbox` (mainland only — critical for France, Spain, etc.)
3. Fetch daily ERA5 data for all grid points, 2000-01-01 to 2024-12-31, via Open-Meteo archive (or CDS API if credentials are configured)
4. Aggregate daily → monthly means per variable per grid point
5. Fit a least-squares trend+seasonal model per point per layer
6. Fetch SoilGrids baseline scores per point (static; soil doesn't change year-to-year)
7. Generate soil predictions by modulating the static baseline with the ERA5 moisture trend
8. Save `models/{CODE}.npz` with arrays of shape `(n_points, 612_months)`

### 7.3 Model Architecture

A 7-feature least-squares regression fitted independently for each grid point and each variable:

```
y = β₀ + β₁·t + β₂·(t²/300) + β₃·sin(2πm/12) + β₄·cos(2πm/12) + β₅·sin(4πm/12) + β₆·cos(4πm/12)
```

Where `t = year - 2000 + (month-1)/12` (fractional years since 2000) and `m` is the calendar month.

| Feature | Captures |
|---|---|
| Intercept | Baseline level |
| Linear trend (`t`) | Long-term climate change |
| Quadratic term (`t²/300`) | Accelerating trend (damped to avoid overfitting) |
| Annual sine/cosine | Seasonal cycle (summer/winter) |
| Semi-annual sine/cosine | Bimodal seasonality (spring/autumn peaks) |

Fitted on ERA5 monthly means 2000–2024 (300 months). Predictions generated for all 612 months 2000-01 through 2050-12 using the same design matrix.

### 7.4 Per-Layer Normalisation

| Layer | Training variable | Normalisation |
|---|---|---|
| Atmospheric | ERA5 `temperature_2m_max` | `(T + 20) / 65` → 0–1 |
| Environmental | ERA5 water balance (precip − ET₀) | `(WB + 10) / 20` → 0–1 |
| Soil | SoilGrids baseline × moisture trend | baseline + 0.25 × (moisture_dev − 0.5) |

### 7.5 Model Files

Saved as compressed NumPy archives (`npz`):

| Key | Shape | Description |
|---|---|---|
| `lats` | `(n_pts,)` | Grid point latitudes |
| `lons` | `(n_pts,)` | Grid point longitudes |
| `dates` | `(612,)` | Month strings "2000-01" … "2050-12" |
| `atmospheric` | `(n_pts, 612)` | Normalised temperature forecasts |
| `environmental` | `(n_pts, 612)` | Water balance forecasts |
| `soil` | `(n_pts, 612)` | Soil quality forecasts |

Typical file size: 0.2–0.5 MB per country.

### 7.6 Serving ML Predictions

When a request comes in for a date ≥ 2026:
1. Load `.npz` for the country (cached after first load)
2. Find the month index for the requested date
3. Extract the `(n_pts,)` value slice
4. Filter points to the mainland bounding box (removes overseas-territory training points from old model files — those points would corrupt the cubic interpolation over the mainland)
5. Pass filtered points to `generate_heatmap_png` with the same pipeline as live data

---

## 8. API Reference

All endpoints return JSON. The app runs on `http://localhost:5000` by default.

### `GET /`
Serves `index.html` (the SPA).

### `GET /api/countries`
Returns the list of 43 European countries.
```json
[{"name": "Croatia", "code": "HR"}, ...]
```

### `GET /api/boundary/<code>`
Returns the GeoJSON boundary (`Polygon` or `MultiPolygon`) for the given country code.

### `GET /api/heatmap/<code>/<layer_type>?date=YYYY-MM-DD`

Main heatmap endpoint. `layer_type` is one of `atmospheric`, `environmental`, `soil`.

- No `date` param → today (live data)
- Date 2000–2025 → ERA5 archive
- Date 2026–2050 → ML model (returns `202` with `ml_not_trained` if not trained)
- Date within 14 days of today → live forecast even if year ≥ 2026

**Response**:
```json
{
  "image":       "data:image/png;base64,...",
  "bounds":      [[minlat, minlon], [maxlat, maxlon]],
  "points":      [{"lat": 45.1, "lon": 16.2, "value": 0.63, "raw": {"Soil pH": 6.2}}],
  "colorscale":  "earth",
  "label":       "Soil Quality (0-10 fixed scale)",
  "description": "...",
  "sources":     ["SoilGrids (ISRIC)"],
  "ml_forecast": false,
  "legend_lo":   "0 - Sterile",
  "legend_hi":   "10 - Fertile"
}
```

### `GET /api/land-prices/<code>?year=YYYY`
Returns a land price heatmap from Eurostat. Snaps to the closest available year ≤ requested. Returns `404` for countries without data (Germany, Ukraine, non-EU states).

### `GET /api/ml-status`
Returns which countries have trained `.npz` model files.
```json
{"trained": ["HR", "AT", "FR"], "total": 43}
```

---

## 9. Frontend Architecture

The entire frontend is `static/js/app.js` — vanilla JavaScript with no framework. Leaflet.js handles the map.

### State

A single `state` object holds all application state: selected country, active layers, map instance, overlays, popup groups, land price data, and timeline position.

### Key Functions

| Function | Purpose |
|---|---|
| `initScreen1()` | Country search/autocomplete, keyboard navigation |
| `initScreen2()` | Layer selection checkboxes |
| `initMap()` | Creates Leaflet map, resets state, triggers data load |
| `loadBoundaryAndData()` | Fetches boundary GeoJSON + all layer heatmaps sequentially |
| `loadLayerData(key, dateStr)` | Fetches one heatmap, handles `ml_not_trained`, calls `renderLayer` |
| `renderLayer(key, data)` | Creates `L.imageOverlay` + visible rectangle quadrant grid |
| `computeHalfCellSizes(points)` | Computes median point spacing to size quadrant rectangles |
| `updateQuadrantInfo(key, pt)` | Populates the Selected Quadrant sidebar panel on click |
| `switchLayer(key)` | Shows/hides overlays and popup groups; updates sidebar info |
| `updateSidebarInfo(key, data)` | Updates legend gradient, real-unit labels, ML badge |
| `loadLandPriceLayer(year)` | Fetches Eurostat overlay, renders price rectangles with popups |
| `toggleLandPrice(year)` | Shows/hides the land price overlay |
| `initTimeline()` | Sets slider range (2000–2050 in monthly steps), drives reloads |

### Quadrant Grid

Heatmap layers render ~120 invisible image pixels overlaid with visible `L.rectangle` grid cells. Each rectangle:
- Has a subtle white border (`rgba(255,255,255,0.3)`)
- Highlights on hover (`fillOpacity: 0.12`)
- On click: updates the Selected Quadrant sidebar with score + raw parameters

The cell size is computed from the median gap between adjacent grid point latitudes/longitudes (`computeHalfCellSizes`), so the rectangles tile the country coverage regardless of grid density.

### Timeline

The slider covers January 2000 (`min`) to December 2050 (`max`), measured in whole months from today. On change (700 ms debounce):
- Soil layer is skipped for non-today dates (SoilGrids data is static)
- All other layers reload with the new date
- Land price overlay reloads only if the calendar year changed
- After all loads complete, `switchLayer` refreshes the active view

---

## 10. Credentials and Configuration

All credentials are optional. The app runs fully without any keys using free public APIs.

Copy `.env.example` to `.env` and fill in what you have:

```env
# Copernicus Climate Data Store (ERA5) — used by train.py for official source
CDS_UID=
CDS_API_KEY=

# Copernicus Atmosphere Data Store (CAMS) — used by train.py
ADS_UID=
ADS_API_KEY=

# Sentinel Hub — enables real Sentinel-2 NDVI in the environmental layer
# Without this, the app falls back to ERA5 water balance as a vegetation proxy
SH_CLIENT_ID=
SH_CLIENT_SECRET=
```

### What works without credentials

| Feature | No credentials | With credentials |
|---|---|---|
| Atmospheric heatmap | Open-Meteo ERA5 (free) | CDS API (official) |
| Environmental heatmap | ERA5 water balance proxy | Real Sentinel-2 NDVI |
| Soil quality heatmap | SoilGrids REST (free) | SoilGrids REST (free) |
| Land prices | Eurostat REST (free) | Eurostat REST (free) |
| ML training data | Open-Meteo archive (free) | CDS/ADS API (official) |

---

## 11. Running the Application

### Install dependencies

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### Start the app

```bash
python app.py
# → http://localhost:5000
```

### (Optional) Train ML models

Without trained models, future dates (2026–2050) return a "not trained" notice. Train once, reuse indefinitely:

```bash
# All 43 European countries (~hours depending on API speed)
python train.py --resume

# Specific countries only
python train.py --countries HR,AT,DE,FR,PL

# Check which are trained
curl http://localhost:5000/api/ml-status
```

Model files are saved to `models/` and loaded on demand. Re-running with `--resume` skips already-trained countries.

---

## 12. File Structure

```
esa/
├── app.py                      # Flask backend — all routes, heatmap generation, ML serving
├── train.py                    # ML training pipeline — ERA5 fetch, model fit, npz save
├── config.py                   # Credential loading from .env
├── requirements.txt
├── .env.example                # Template for credentials
│
├── templates/
│   └── index.html              # 3-screen SPA shell
│
├── static/
│   ├── css/style.css           # Dark theme, all screen layouts
│   └── js/app.js               # All frontend logic (Leaflet, timeline, quadrants)
│
├── data/
│   ├── sentinelhub_client.py   # Sentinel-2 NDVI + Soil Water Index via Sentinel Hub
│   └── cds_client.py           # ERA5 + CAMS via official CDS/ADS API (used by train.py)
│
├── models/                     # Created by train.py
│   ├── HR.npz                  # ML predictions for Croatia (n_pts × 612 months)
│   ├── HR_boundary.json        # Cached Nominatim boundary for Croatia
│   └── ...
│
└── features/                   # Feature specs and bug tracking
    └── bugs.md
```

---

## Appendix — Known Limitations

| Limitation | Details |
|---|---|
| Germany / Ukraine land prices | Not in Eurostat `apri_lprc` — real data gap, returns 404 |
| ML models must be pre-trained | Future dates show "not trained" notice without `python train.py`. Near-future dates (≤14 days) fall back to live forecast automatically. |
| SoilGrids rate limiting | Fetched in parallel (8 workers) but ISRIC may throttle heavy requests; retry is not implemented |
| Soil data is static | SoilGrids does not provide time series — soil layer does not change when the timeline is moved |
| ERA5 archive lag | Open-Meteo's ERA5 archive has a ~5-day delay; very recent dates may return no data |
| Overseas territory models | Model files trained before the mainland-bbox fix will be automatically filtered on load; a warning message suggests retraining |
