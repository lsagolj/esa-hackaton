# ESA Agriculture Advisor — Project Brief

## Purpose

A full-stack web application that provides satellite-based soil quality and agricultural potential analysis for any European country. The user selects a country, picks which analysis layers to display, then explores an interactive map with heatmap overlays and a 2000–2050 timeline slider.

The app is meant to help farmers, investors, and researchers quickly assess land quality, environmental conditions, and land prices across Europe using real satellite and reanalysis data.

---

## Tech Stack

- **Backend**: Python / Flask (`app.py`)
- **Frontend**: Vanilla JS + Leaflet.js (no framework, SPA with 3 screens)
- **Data processing**: NumPy, SciPy, Pillow, Shapely, Matplotlib
- **ML predictions**: NumPy least-squares trend+seasonal model (trained via `train.py`)
- **Credentials**: loaded from `.env` via `python-dotenv` (`config.py`)

---

## Application Flow — 3 Screens

### Screen 1 — Country Selection
- Search/autocomplete from a list of 43 European countries (all of Europe including non-EU)
- Selecting a country proceeds to Screen 2

### Screen 2 — Layer Selection
- User picks one or more of three analysis layer types (checkboxes):
  1. **Atmospheric State** — temperature, precipitation, solar irradiance
  2. **Environmental Health** — NDVI vegetation index, air quality (PM2.5), water balance
  3. **Soil Quality** — soil pH, organic carbon (SOC), nitrogen content
- Proceeds to Screen 3

### Screen 3 — Interactive Map
- Leaflet map with dark OSM tile layer
- Heatmap overlays as PNG `L.imageOverlay` (server-rendered, not canvas)
- Left sidebar: layer switcher buttons, legend with real units, data source tags, **Selected Quadrant** panel, **Land Prices** toggle
- Bottom: timeline slider from -730 days (past) to +180 days (future)
- Far future dates (>14 days ahead) use ML model predictions if trained; otherwise shows error

---

## Heatmap Generation (server-side)

All heatmaps are generated in Python and sent as base64-encoded PNGs:

1. `generate_grid(geojson)` — creates ~120 sample points within the country boundary using the **largest polygon's bounding box** (to avoid overseas territories spanning half the globe — important for France, Spain, Portugal, Norway etc.)
2. Data is fetched for each grid point from real APIs
3. `generate_heatmap_png(points, geojson, colorscale)` — uses `scipy.griddata` cubic interpolation + Gaussian blur, percentile stretching (5th–95th), PIL RGBA image, country polygon masking via `matplotlib.path.Path`
4. Returns `(png_bytes, v_lo, v_hi)` — the real-unit bounds for legend labeling

**Color scales** (defined identically in Python and JS):
- `thermal` — blue → red (atmospheric/temperature)
- `vegetation` — red → green (environmental/NDVI)
- `earth` — brown → teal (soil quality)
- `price` — cream → dark amber (land prices)

**Key fix**: `_main_bbox(geojson)` selects the largest polygon for bounding box calculations. Countries like France have 92 sub-polygons spanning -178° to +172° longitude. Without this fix, France would fail entirely.

---

## Data Sources

### Atmospheric State
- **Primary**: Open-Meteo ERA5 archive API (free, no auth) — `temperature_2m_max`, `precipitation_sum`, `shortwave_radiation_sum`
- **Training**: CDS API (`cdsapi`) if credentials configured, else Open-Meteo fallback
- Heatmap value = normalized temperature: `(temp_°C + 20) / 65`

### Environmental Health
- **Path A (if Sentinel Hub credentials)**: Real Sentinel-2 L2A NDVI via `data/sentinelhub_client.py` — cloud-masked with SCL layer, ±15-day mosaic with `leastCC`
- **Path B (fallback)**: ERA5 water balance (precip − ET₀) + Open-Meteo AQ (PM2.5, European AQI)
- `ndvi_fill_nan()` does nearest-neighbour gap filling for cloud pixels

### Soil Quality
- **SoilGrids REST API** (ISRIC, free, no auth) — properties: `phh2o`, `soc`, `nitrogen` at 0–5 cm depth
- Fetched in parallel via `ThreadPoolExecutor`
- Score formula: pH scored on 4.0–9.0 scale (optimal 6.0–7.0), SOC/nitrogen normalized to 0–1
- Result: composite 0–1 quality score

### Land Prices
- **Eurostat REST API** — dataset `apri_lprc`, `agriprod=ARA` (Arable land), `unit=EUR_HA`
- Dataset dimensions: `freq × unit × agriprod × geo × time`
- Returns NUTS2-level data (e.g. Croatia has HR02, HR03, HR06)
- NUTS region centroids resolved via Nominatim geocoding (cached in `_nuts_centroid_cache`)
- Timeline: year-based (2011–2024 available); snaps to closest available year
- **Note**: Germany (DE) and Ukraine (UA) have no data in this Eurostat dataset — this is a real data gap, not a bug
- Price shown as €/ha and €/m²

### Country Boundaries
- **Nominatim** (OpenStreetMap) — cached to disk at `models/{CODE}_boundary.json` after `train.py` runs, otherwise fetched live and cached in memory

---

## ML Predictions (Future Dates)

Dates more than 14 days in the future use pre-trained ML models.

### Training Script: `train.py`
- Run: `python train.py --resume` (skips already-trained countries)
- Run subset: `python train.py --countries HR,DE,FR`
- Saves `models/{CODE}.npz` with keys: `lats`, `lons`, `dates` (612 months 2000–2050), `atmospheric`, `environmental`, `soil`

### Model Architecture (per grid point per layer)
- 7-feature least-squares regression: `[1, t, t²/300, sin(2πt/12), cos(2πt/12), sin(4πt/12), cos(4πt/12)]`
- Intercept + linear trend + quadratic dampening + annual + semi-annual seasonality
- Fit on ERA5 monthly means 2000–2024, predict to 2050

### Training Data per Layer
- **Atmospheric**: ERA5 monthly temperature via CDS API (or Open-Meteo fallback), normalized to 0–1
- **Environmental**: ERA5 water balance (precip − ET₀), normalized to 0–1
- **Soil**: SoilGrids static baseline × ERA5 moisture trend (soil doesn't change much year-to-year)

### Loading
- `ml_data(code)` — loads/caches `.npz`
- `ml_points(code, layer_type, target_date)` — finds the month index and returns points list

---

## API Endpoints

| Route | Description |
|-------|-------------|
| `GET /` | Serves `index.html` |
| `GET /api/countries` | Returns list of 43 European countries with `name` + `code` |
| `GET /api/boundary/<code>` | Returns GeoJSON MultiPolygon/Polygon for the country |
| `GET /api/heatmap/<code>/<layer_type>?date=YYYY-MM-DD` | Main heatmap endpoint — returns PNG (base64), bounds, points, legend labels, colorscale, ML flag |
| `GET /api/land-prices/<code>?year=YYYY` | Eurostat farmland price heatmap |
| `GET /api/ml-status` | Lists which countries have trained `.npz` models |

### Heatmap Response JSON
```json
{
  "image": "data:image/png;base64,...",
  "bounds": [[minlat, minlon], [maxlat, maxlon]],
  "points": [{"lat": 45.1, "lon": 16.2, "value": 0.63, "raw": {"Soil pH": 6.2, ...}}],
  "colorscale": "earth",
  "label": "Soil Quality Index",
  "description": "...",
  "sources": ["SoilGrids (ISRIC)", "Sentinel-1"],
  "ml_forecast": false,
  "legend_lo": "0.42",
  "legend_hi": "0.81"
}
```

---

## Frontend (app.js) Key Functions

| Function | Purpose |
|----------|---------|
| `renderLayer(key, data)` | Creates `L.imageOverlay` + invisible click markers |
| `updateQuadrantInfo(key, pt)` | Updates sidebar "Selected Quadrant" panel on marker click — shows 1–10 score + raw params |
| `switchLayer(key)` | Shows/hides overlays, brings boundary to front |
| `updateSidebarInfo(key, data)` | Updates legend gradient, real-unit labels, ML badge |
| `loadLandPriceLayer(year)` | Fetches and renders Eurostat land price overlay |
| `toggleLandPrice(year)` | Shows/hides land price overlay (independent of main layer selection) |
| `initTimeline()` | Timeline slider: reloads all layers on change; also reloads land prices if year changes |

---

## Sidebar Features (Screen 3)

### Active Layer buttons
- One button per selected layer (atmospheric / environmental / soil)
- Clicking switches the active heatmap

### Legend
- Gradient bar matching the active layer's colorscale
- Real unit labels: e.g. "7.2 °C" to "14.8 °C" (not just "Low"/"High")

### Selected Quadrant panel (GRID_SCORE feature)
- Appears when user clicks anywhere on the heatmap
- Shows a **1–10 score** in a colour-coded circle (green ≥7, amber 4–6, red ≤3)
- Shows all raw parameters for that grid cell (e.g. Soil pH: 6.2, Org. Carbon: 14.3 g/kg)
- Parameters >4 fold into a collapsible "N more…" section

### Land Prices toggle (HEAT_MAP_FOR_LAND_PRICES feature)
- Always visible toggle button (not tied to Screen 2 layer selection)
- When active: overlays a `price` colorscale PNG showing Eurostat farmland prices
- Clicking a point shows region name, €/ha, €/m², and data year
- Reloads automatically when timeline year changes

### ML badge
- Yellow badge in the header when showing ML forecast data
- Hidden for live/historical data

---

## File Structure

```
esa/
├── app.py                    # Flask backend (main file)
├── train.py                  # ML training script
├── config.py                 # Credential loading from .env
├── requirements.txt
├── .env.example              # Credential template
├── templates/
│   └── index.html            # 3-screen SPA HTML
├── static/
│   ├── css/style.css         # Dark theme styles
│   └── js/app.js             # All frontend logic
├── data/
│   ├── sentinelhub_client.py # Sentinel-2 NDVI + SWI via Sentinel Hub API
│   └── cds_client.py         # ERA5 + CAMS via CDS/ADS API (used by train.py)
├── models/                   # Created by train.py
│   ├── HR.npz                # ML predictions for Croatia
│   ├── HR_boundary.json      # Cached Nominatim boundary
│   └── ...
└── features/
    ├── GRID_SCORE.md         # (implemented) Per-quadrant score + params in sidebar
    └── HEAT_MAP_FOR_LAND_PRICES.md  # (implemented) Eurostat land price overlay
```

---

## Credentials (.env)

```env
# Copernicus Climate Data Store — ERA5 (used by train.py)
CDS_UID=
CDS_API_KEY=

# Copernicus Atmosphere Data Store — CAMS air quality (used by train.py)
ADS_UID=
ADS_API_KEY=

# Sentinel Hub — real Sentinel-2 NDVI (optional; app falls back to ERA5 proxy without it)
SH_CLIENT_ID=
SH_CLIENT_SECRET=
```

All credentials are optional — the app runs without any credentials using:
- Open-Meteo ERA5 archive (free, atmospheric + environmental fallback)
- SoilGrids REST API (free, soil)
- Eurostat REST API (free, land prices)

---

## Known Issues / Limitations

- **Germany/Ukraine land prices**: Not in Eurostat `apri_lprc` dataset — expected, returns 404 with explanation
- **ML models**: Must be pre-trained with `python train.py`. Without training, future date requests return a 202 with "ml_not_trained" error and the UI shows a notice
- **Overseas territories**: Fixed — France, Spain, Portugal, Norway etc. use the largest polygon (mainland) for bounding box and grid. Overseas territories appear correctly masked but are not the focus of the analysis
- **SoilGrids rate limiting**: Fetched in parallel (8 workers) but ISRIC may throttle heavy requests
- **Open-Meteo batch size**: Sends all grid points (~120) in a single request; no batching needed as the API supports it

---

## Running the App

```bash
# Install dependencies
pip install -r requirements.txt

# (Optional) Configure credentials
cp .env.example .env
# edit .env with your API keys

# Run the app
python app.py
# → http://localhost:5000

# (Optional) Train ML models for all EU countries
python train.py --resume

# Train specific countries only
python train.py --countries HR,FR,DE,PL
```
