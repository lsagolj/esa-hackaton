import io
import os
import json
import base64
from flask import Flask, jsonify, render_template, request, abort, send_from_directory
import requests
import numpy as np
from shapely.geometry import Point, shape
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from PIL import Image
from scipy.interpolate import griddata
from scipy.ndimage import gaussian_filter
from matplotlib.path import Path as MplPath

import config
from data.sentinelhub_client import get_ndvi_raster, ndvi_fill_nan

app = Flask(__name__)

MODELS_DIR = "models"

EUROPEAN_COUNTRIES = [
    {"name": "Albania",                "code": "AL"},
    {"name": "Andorra",                "code": "AD"},
    {"name": "Austria",                "code": "AT"},
    {"name": "Belarus",                "code": "BY"},
    {"name": "Belgium",                "code": "BE"},
    {"name": "Bosnia and Herzegovina", "code": "BA"},
    {"name": "Bulgaria",               "code": "BG"},
    {"name": "Croatia",                "code": "HR"},
    {"name": "Cyprus",                 "code": "CY"},
    {"name": "Czech Republic",         "code": "CZ"},
    {"name": "Denmark",                "code": "DK"},
    {"name": "Estonia",                "code": "EE"},
    {"name": "Finland",                "code": "FI"},
    {"name": "France",                 "code": "FR"},
    {"name": "Germany",                "code": "DE"},
    {"name": "Greece",                 "code": "GR"},
    {"name": "Hungary",                "code": "HU"},
    {"name": "Iceland",                "code": "IS"},
    {"name": "Ireland",                "code": "IE"},
    {"name": "Italy",                  "code": "IT"},
    {"name": "Kosovo",                 "code": "XK"},
    {"name": "Latvia",                 "code": "LV"},
    {"name": "Liechtenstein",          "code": "LI"},
    {"name": "Lithuania",              "code": "LT"},
    {"name": "Luxembourg",             "code": "LU"},
    {"name": "Malta",                  "code": "MT"},
    {"name": "Moldova",                "code": "MD"},
    {"name": "Montenegro",             "code": "ME"},
    {"name": "Netherlands",            "code": "NL"},
    {"name": "North Macedonia",        "code": "MK"},
    {"name": "Norway",                 "code": "NO"},
    {"name": "Poland",                 "code": "PL"},
    {"name": "Portugal",               "code": "PT"},
    {"name": "Romania",                "code": "RO"},
    {"name": "San Marino",             "code": "SM"},
    {"name": "Serbia",                 "code": "RS"},
    {"name": "Slovakia",               "code": "SK"},
    {"name": "Slovenia",               "code": "SI"},
    {"name": "Spain",                  "code": "ES"},
    {"name": "Sweden",                 "code": "SE"},
    {"name": "Switzerland",            "code": "CH"},
    {"name": "Ukraine",                "code": "UA"},
    {"name": "United Kingdom",         "code": "GB"},
]

# RGB tuples (0-255) for each colorscale stop (position, (r,g,b))
COLOR_SCALES = {
    "thermal": [
        (0.00, (33,  102, 172)),
        (0.25, (67,  147, 195)),
        (0.50, (253, 219, 199)),
        (0.75, (214, 96,  77 )),
        (1.00, (178, 24,  43 )),
    ],
    "vegetation": [
        (0.00, (215, 48,  39 )),
        (0.35, (252, 141, 89 )),
        (0.50, (255, 255, 191)),
        (0.70, (145, 207, 96 )),
        (1.00, (26,  152, 80 )),
    ],
    "earth": [
        (0.00, (140, 81,  10 )),
        (0.25, (191, 129, 45 )),
        (0.50, (246, 232, 195)),
        (0.75, (128, 205, 193)),
        (1.00, (1,   102, 94 )),
    ],
    "price": [
        (0.00, (255, 255, 220)),
        (0.33, (255, 200,  50)),
        (0.67, (200, 120,  20)),
        (1.00, (120,  50,   5)),
    ],
}

_boundary_cache = {}
_heatmap_cache  = {}
_ml_cache       = {}    # { code: npz data }
_eurostat_cache = {}    # { dataset_key: raw json }
_nuts_centroid_cache = {}  # { geo_code: (lat, lon) or None }
_land_price_cache = {}  # { "CODE_YEAR": result }

# Persistent SoilGrids cache — survives server restarts
_SOIL_CACHE_PATH = os.path.join(MODELS_DIR, "soilgrids_cache.json")
_soilgrids_cache: dict = {}   # { "lat,lon": {props} or null }

def _load_soil_cache():
    global _soilgrids_cache
    try:
        if os.path.exists(_SOIL_CACHE_PATH):
            with open(_SOIL_CACHE_PATH) as f:
                _soilgrids_cache = json.load(f)
    except Exception:
        _soilgrids_cache = {}

def _save_soil_cache():
    try:
        os.makedirs(MODELS_DIR, exist_ok=True)
        with open(_SOIL_CACHE_PATH, "w") as f:
            json.dump(_soilgrids_cache, f)
    except Exception:
        pass

_load_soil_cache()

EUROSTAT_API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"

# ISO-3166 alpha-2 → Eurostat geo prefix (differ for UK and Greece)
_EUROSTAT_GEO_PREFIX = {
    "GB": "UK",   # United Kingdom: ISO=GB, Eurostat=UK
    "GR": "EL",   # Greece: ISO=GR, Eurostat=EL
}


# ═══════════════════════════ ML helpers ═══════════════════════════════════════

def ml_data(code):
    """Load (and cache) the precomputed prediction .npz for a country."""
    if code in _ml_cache:
        return _ml_cache[code]
    path = os.path.join(MODELS_DIR, f"{code}.npz")
    if not os.path.exists(path):
        return None
    data = np.load(path, allow_pickle=True)
    _ml_cache[code] = data
    return data


def ml_points(code, layer_type, target_date):
    """
    Return heatmap points from precomputed ML predictions.
    target_date: datetime.date  — must be within 2000-01 to 2050-12.
    Returns list of {lat, lon, value, raw} or None if models not trained.
    """
    data = ml_data(code)
    if data is None:
        return None, False

    date_key = target_date.strftime("%Y-%m")
    dates    = list(data["dates"])
    if date_key not in dates:
        return None, False

    idx    = dates.index(date_key)
    lats   = data["lats"].tolist()
    lons   = data["lons"].tolist()
    values = data[layer_type][:, idx]

    def _raw_for(layer, v):
        """Convert normalised 0-1 ML value back to human-readable units."""
        if layer == "atmospheric":
            temp_c = v * 65.0 - 20.0          # inverse of (temp+20)/65
            return {"Temperature max (°C)": round(temp_c, 1),
                    "Note": "ML forecast 2026–2050"}
        if layer == "environmental":
            wb = v * 20.0 - 10.0               # inverse of (wb+10)/20
            return {"Water balance (mm/day)": round(wb, 2),
                    "Note": "ML forecast 2026–2050"}
        # soil: composite 0-1 score — no simple inverse
        return {"Soil Quality Score": round(v, 3),
                "Note": "ML forecast 2026–2050"}

    points = [
        {
            "lat":   float(lats[i]),
            "lon":   float(lons[i]),
            "value": float(np.clip(values[i], 0.0, 1.0)),
            "raw":   _raw_for(layer_type, float(values[i])),
        }
        for i in range(len(lats))
    ]
    return points, True


# ═══════════════════════════ Geometry / grid ══════════════════════════════════

def get_country_name(code):
    for c in EUROPEAN_COUNTRIES:
        if c["code"] == code:
            return c["name"]
    return None


def fetch_boundary(country_name, code=None):
    # Check training-script disk cache first (avoids Nominatim hit after train.py ran)
    if code:
        bnd_path = os.path.join(MODELS_DIR, f"{code}_boundary.json")
        if os.path.exists(bnd_path):
            with open(bnd_path) as f:
                return json.load(f)

    headers = {"User-Agent": "ESA-AgriAdvisor/1.0"}
    params  = {"q": country_name, "polygon_geojson": 1,
                "format": "json", "limit": 3, "featuretype": "country"}
    try:
        r = requests.get("https://nominatim.openstreetmap.org/search",
                         params=params, headers=headers, timeout=30)
        for item in r.json():
            gj = item.get("geojson", {})
            if gj.get("type") in ("Polygon", "MultiPolygon"):
                return gj
    except Exception as e:
        print(f"Nominatim error for {country_name}: {e}")
    return None


def _main_bbox(geojson):
    """
    Return the bounding box of the largest polygon in the geometry.
    For countries with overseas territories (France, Spain, Portugal, Norway …)
    this prevents the bounding box from spanning half the globe, which would
    create near-empty grids and broken heatmaps.
    Returns (minlon, minlat, maxlon, maxlat).
    """
    geom = shape(geojson)
    if geom.geom_type == "Polygon":
        return geom.bounds
    # MultiPolygon: pick the polygon with the largest area
    largest = max(geom.geoms, key=lambda p: p.area)
    return largest.bounds


def generate_grid(geojson, target_points=120):
    try:
        geom = shape(geojson)
    except Exception as e:
        print(f"Shape error: {e}")
        return []
    # Use the largest polygon's bbox so that overseas territories don't
    # spread the grid across the ocean and leave mainland with no points.
    minlon, minlat, maxlon, maxlat = _main_bbox(geojson)
    lon_r, lat_r = maxlon - minlon, maxlat - minlat
    if lat_r == 0 or lon_r == 0:
        return []
    aspect = lon_r / lat_r
    n_lat  = max(5, int(np.sqrt(target_points / aspect)))
    n_lon  = max(5, int(target_points / n_lat))
    buf    = geom.buffer(0.05)
    pts    = []
    for lat in np.linspace(minlat, maxlat, n_lat):
        for lon in np.linspace(minlon, maxlon, n_lon):
            try:
                if buf.contains(Point(lon, lat)):
                    pts.append((float(lat), float(lon)))
            except Exception:
                pass
    return pts


# ═══════════════════════════ Image generation ═════════════════════════════════

def values_to_rgba(flat_vals, mask_flat, scale_name, alpha=210):
    stops = COLOR_SCALES.get(scale_name, COLOR_SCALES["thermal"])
    r = np.full(len(flat_vals), float(stops[-1][1][0]))
    g = np.full(len(flat_vals), float(stops[-1][1][1]))
    b = np.full(len(flat_vals), float(stops[-1][1][2]))
    for i in range(len(stops) - 1):
        p0, c0 = stops[i];  p1, c1 = stops[i + 1]
        in_r = (flat_vals >= p0) & (flat_vals <= p1)
        denom = (p1 - p0) if p1 > p0 else 1.0
        t = np.where(in_r, (flat_vals - p0) / denom, 0.0)
        r = np.where(in_r, c0[0] + (c1[0] - c0[0]) * t, r)
        g = np.where(in_r, c0[1] + (c1[1] - c0[1]) * t, g)
        b = np.where(in_r, c0[2] + (c1[2] - c0[2]) * t, b)
    rgba = np.zeros((len(flat_vals), 4), dtype=np.uint8)
    rgba[:, 0] = r.clip(0, 255).astype(np.uint8)
    rgba[:, 1] = g.clip(0, 255).astype(np.uint8)
    rgba[:, 2] = b.clip(0, 255).astype(np.uint8)
    rgba[:, 3] = np.where(mask_flat, alpha, 0).astype(np.uint8)
    return rgba


def build_country_mask(geojson, grid_lon, grid_lat):
    geom   = shape(geojson).simplify(0.01, preserve_topology=True)
    height, width = len(grid_lat), len(grid_lon)
    glon, glat = np.meshgrid(grid_lon, grid_lat)
    pts    = np.column_stack([glon.ravel(), glat.ravel()])
    mask   = np.zeros(len(pts), dtype=bool)

    # Image extent (the grid's bounding box)
    img_minlon, img_maxlon = grid_lon[0], grid_lon[-1]
    img_minlat, img_maxlat = grid_lat[0], grid_lat[-1]

    all_polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    for poly in all_polys:
        # Skip polygons that don't overlap the image extent at all
        # (drops overseas territories when the image covers only mainland)
        p_lon0, p_lat0, p_lon1, p_lat1 = poly.bounds
        if p_lon1 < img_minlon or p_lon0 > img_maxlon:
            continue
        if p_lat1 < img_minlat or p_lat0 > img_maxlat:
            continue
        ext  = np.array(poly.exterior.coords)
        ins  = MplPath(ext).contains_points(pts)
        holes = np.zeros(len(pts), dtype=bool)
        for interior in poly.interiors:
            holes |= MplPath(np.array(interior.coords)).contains_points(pts)
        mask |= ins & ~holes
    return mask.reshape(height, width)


def generate_heatmap_png(points, geojson, colorscale_name, fixed_scale=False):
    """
    Returns (png_bytes, v_lo, v_hi) where v_lo/v_hi are the raw data values
    that map to the colorscale endpoints.

    By default uses percentile stretching (5th–95th) so regional variation is
    always visible regardless of absolute range (e.g. 5–12 °C in winter).

    When fixed_scale=True the raw 0-1 values are used directly with no
    stretching — the colorscale always means the same thing regardless of
    which country or date is shown (used for soil quality so regions can be
    compared absolutely: 0 = sterile rock, 1 = maximally fertile).
    """
    minlon, minlat, maxlon, maxlat = _main_bbox(geojson)
    aspect = (maxlon - minlon) / max(maxlat - minlat, 0.001)
    base   = 500
    width  = int(np.clip(base * min(aspect, 3.0), 150, 800))
    height = int(np.clip(base / max(aspect, 0.33), 150, 800))

    grid_lon = np.linspace(minlon, maxlon, width)
    grid_lat = np.linspace(minlat, maxlat, height)
    glon, glat = np.meshgrid(grid_lon, grid_lat)

    src_lons = np.array([p["lon"]   for p in points])
    src_lats = np.array([p["lat"]   for p in points])
    src_vals = np.array([p["value"] for p in points], dtype=float)

    # ── Scale selection ──────────────────────────────────────────────────────
    if fixed_scale:
        # Absolute scale: 0.0 = worst, 1.0 = best — no stretching so every
        # country is measured on the same ruler.
        v_lo, v_hi = 0.0, 1.0
        src_vals_stretched = np.clip(src_vals, 0.0, 1.0)
    else:
        # Percentile stretch: fills the full colorscale so regional variation
        # is visible even when the absolute range is narrow.
        v_lo = float(np.nanpercentile(src_vals, 5))
        v_hi = float(np.nanpercentile(src_vals, 95))
        if v_hi - v_lo < 1e-6:      # all values identical — flat field
            v_lo = max(0.0, v_lo - 0.1)
            v_hi = min(1.0, v_hi + 0.1)
        src_vals_stretched = np.clip((src_vals - v_lo) / (v_hi - v_lo), 0.0, 1.0)

    # ── Interpolate on stretched values ─────────────────────────────────────
    # cubic needs ≥4 non-collinear points; linear needs ≥3; nearest works with ≥1.
    n_pts = len(src_lons)
    if n_pts >= 4:
        try:
            gv = griddata((src_lons, src_lats), src_vals_stretched, (glon, glat), method="cubic")
        except Exception:
            gv = np.full(glon.shape, np.nan)
    else:
        gv = np.full(glon.shape, np.nan)
    nans = np.isnan(gv)
    if nans.any() and n_pts >= 3:
        try:
            gv[nans] = griddata((src_lons, src_lats), src_vals_stretched,
                                (glon[nans], glat[nans]), method="linear")
        except Exception:
            pass
    nans = np.isnan(gv)
    if nans.any():
        gv[nans] = griddata((src_lons, src_lats), src_vals_stretched,
                            (glon[nans], glat[nans]), method="nearest")

    gv   = np.clip(gaussian_filter(np.clip(gv, 0, 1), sigma=1.5), 0, 1)
    mask = build_country_mask(geojson, grid_lon, grid_lat)

    rgba = values_to_rgba(gv[::-1].ravel(), mask[::-1].ravel(), colorscale_name)
    img  = Image.fromarray(rgba.reshape(height, width, 4), "RGBA")
    buf  = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.getvalue(), v_lo, v_hi


# ═══════════════════════════ Live data fetchers ═══════════════════════════════

def fetch_openmeteo(lats, lons, variables, archive_date=None, forecast_days=1):
    if archive_date:
        url    = "https://archive-api.open-meteo.com/v1/archive"
        params = {"latitude": lats, "longitude": lons, "daily": variables,
                  "start_date": archive_date, "end_date": archive_date, "timezone": "auto"}
    else:
        url    = "https://api.open-meteo.com/v1/forecast"
        params = {"latitude": lats, "longitude": lons, "daily": variables,
                  "forecast_days": forecast_days, "timezone": "auto"}
    try:
        r    = requests.get(url, params=params, timeout=30)
        data = r.json()
        return data if isinstance(data, list) else [data]
    except Exception as e:
        print(f"Open-Meteo error: {e}")
    return [None] * len(lats)


def fetch_openmeteo_aq(lats, lons):
    url    = "https://air-quality-api.open-meteo.com/v1/air-quality"
    params = {"latitude": lats, "longitude": lons,
              "hourly": ["pm2_5", "european_aqi", "carbon_monoxide", "nitrogen_dioxide"], "forecast_days": 1}
    try:
        r    = requests.get(url, params=params, timeout=20)
        data = r.json()
        return data if isinstance(data, list) else [data]
    except Exception as e:
        print(f"AQ error: {e}")
    return [None] * len(lats)


def fetch_soilgrids(lat, lon):
    import time as _time
    key = f"{round(lat, 4)},{round(lon, 4)}"

    # Return cached result immediately (None means confirmed no-data, not a miss)
    if key in _soilgrids_cache:
        return _soilgrids_cache[key]

    params = {"lon": round(lon, 4), "lat": round(lat, 4),
              "property": ["phh2o", "soc", "nitrogen"],
              "depth": "0-5cm", "value": "mean"}

    for attempt in range(3):
        try:
            r = requests.get("https://rest.isric.org/soilgrids/v2.0/properties/query",
                             params=params, timeout=30)
            if r.status_code == 200:
                result = r.json()
                _soilgrids_cache[key] = result
                _save_soil_cache()
                return result
            # Non-200 — cache as None so we don't retry forever
            _soilgrids_cache[key] = None
            _save_soil_cache()
            return None
        except Exception as e:
            wait = 2 ** attempt  # 1s, 2s, 4s
            print(f"SoilGrids error ({lat},{lon}) attempt {attempt+1}/3: {e} — retrying in {wait}s")
            if attempt < 2:
                _time.sleep(wait)

    # All retries exhausted — cache None to avoid hammering a slow endpoint
    _soilgrids_cache[key] = None
    _save_soil_cache()
    return None


def parse_soilgrids(raw):
    props = {}
    if not raw:
        return props
    try:
        for layer in raw.get("properties", {}).get("layers", []):
            v = layer["depths"][0]["values"]["mean"]
            if v is not None:
                props[layer["name"]] = v
    except (KeyError, IndexError, TypeError):
        pass
    return props


def soil_score(metrics):
    scores = []
    if "phh2o" in metrics:
        ph = metrics["phh2o"]
        scores.append(1.0 if 60 <= ph <= 70
                       else 0.0 if ph < 40 or ph > 90
                       else max(0.0, 1.0 - abs(ph - 65) / 30.0))
    if "soc"      in metrics: scores.append(min(1.0, metrics["soc"]      / 300.0))
    if "nitrogen" in metrics: scores.append(min(1.0, metrics["nitrogen"] / 400.0))
    return float(np.mean(scores)) if scores else 0.5


# ═══════════════════════════ Live layer builders ══════════════════════════════

def build_atmospheric_live(grid, target_date, today):
    lats  = [p[0] for p in grid]
    lons  = [p[1] for p in grid]
    vars_ = ["temperature_2m_max", "relative_humidity_2m_max", "precipitation_sum", "shortwave_radiation_sum"]
    is_arc = target_date and target_date < today
    dl = fetch_openmeteo(lats, lons, vars_,
                         archive_date=target_date.isoformat() if is_arc else None,
                         forecast_days=1)
    pts = []
    for i, (lat, lon) in enumerate(grid):
        d    = dl[i] if i < len(dl) else None
        temp = hum = prec = rad = None
        if d and "daily" in d:
            tl = d["daily"].get("temperature_2m_max",         [])
            hl = d["daily"].get("relative_humidity_2m_max",   [])
            pl = d["daily"].get("precipitation_sum",           [])
            rl = d["daily"].get("shortwave_radiation_sum",     [])
            temp = tl[0] if tl else None
            hum  = hl[0] if hl else None
            prec = pl[0] if pl else None
            rad  = rl[0] if rl else None
        
        # Comprehensive atmospheric score (0-1)
        # Temp (40%): ideal 20-25C
        s_temp = max(0.0, 1.0 - abs((temp if temp is not None else 22) - 22) / 30.0)
        # Hum (30%): ideal 50-70%
        s_hum  = max(0.0, 1.0 - abs((hum if hum is not None else 60) - 60) / 50.0)
        # Rad (30%): ideal > 15 MJ/m2
        s_rad  = min(1.0, (rad if rad is not None else 15) / 25.0)
        
        value = float(np.clip(0.4 * s_temp + 0.3 * s_hum + 0.3 * s_rad, 0, 1))
        
        pts.append({
            "lat": lat, "lon": lon, "value": value,
            "raw": {
                "Temperature max (°C)":     round(temp, 1) if temp is not None else "N/A",
                "Humidity max (%)":         round(hum, 1) if hum is not None else "N/A",
                "Precipitation (mm)":        round(prec, 1) if prec is not None else "N/A",
                "Solar radiation (MJ/m²)":   round(rad,  1) if rad  is not None else "N/A",
            },
        })
    return pts


def build_environmental_live(grid, geojson, target_date, today):
    """
    Returns (points, override_png_bytes_or_None).
    """
    lats, lons = [p[0] for p in grid], [p[1] for p in grid]
    
    # Fetch AQ/Emissions for all (used in both Sentinel and Fallback paths)
    aq_data = []
    for i in range(0, len(grid), 20):
        aq_data.extend(fetch_openmeteo_aq(lats[i:i+20], lons[i:i+20]))

    date_str = (target_date or today).isoformat()

    # ── Path A: real Sentinel-2 NDVI ─────────────────────────────────────────
    if config.has_sentinelhub():
        minlon, minlat, maxlon, maxlat = _main_bbox(geojson)
        aspect = (maxlon - minlon) / max(maxlat - minlat, 0.001)
        w = int(np.clip(500 * min(aspect, 3.0), 150, 800))
        h = int(np.clip(500 / max(aspect, 0.33), 150, 800))

        ndvi = get_ndvi_raster(
            bbox_wgs84=(minlon, minlat, maxlon, maxlat),
            date_str=date_str,
            width=w, height=h,
            client_id=config.SH_CLIENT_ID,
            client_secret=config.SH_CLIENT_SECRET,
        )

        if ndvi is not None:
            ndvi_clean = ndvi_fill_nan(ndvi)
            grid_lon = np.linspace(minlon, maxlon, w)
            grid_lat = np.linspace(minlat, maxlat, h)
            mask     = build_country_mask(geojson, grid_lon, grid_lat)

            ndvi_norm = np.clip((ndvi_clean + 1.0) / 2.0, 0, 1)
            rgba = values_to_rgba(ndvi_norm[::-1].ravel(), mask[::-1].ravel(), "vegetation", alpha=210)
            img  = Image.fromarray(rgba.reshape(h, w, 4), "RGBA")
            buf  = io.BytesIO(); img.save(buf, format="PNG"); buf.seek(0)
            png_bytes = buf.read()

            pts = []
            for i, (lat, lon) in enumerate(grid):
                xi = int(np.clip((lon - minlon) / (maxlon - minlon) * (w - 1), 0, w - 1))
                yi = int(np.clip((lat - minlat) / (maxlat - minlat) * (h - 1), 0, h - 1))
                ndvi_val = float(ndvi_clean[yi, xi]) if not np.isnan(ndvi_clean[yi, xi]) else 0.5
                
                # Merge with AQ data
                pm25 = aqi = co = no2 = None
                if i < len(aq_data) and aq_data[i]:
                    h_ = aq_data[i].get("hourly", {})
                    pm25 = float(np.mean([v for v in h_.get("pm2_5", []) if v is not None])) if h_.get("pm2_5") else None
                    aqi  = float(np.mean([v for v in h_.get("european_aqi", []) if v is not None])) if h_.get("european_aqi") else None
                    co   = float(np.mean([v for v in h_.get("carbon_monoxide", []) if v is not None])) if h_.get("carbon_monoxide") else None
                    no2  = float(np.mean([v for v in h_.get("nitrogen_dioxide", []) if v is not None])) if h_.get("nitrogen_dioxide") else None

                pts.append({
                    "lat": lat, "lon": lon,
                    "value": float(np.clip((ndvi_val + 1.0) / 2.0, 0, 1)),
                    "raw": {
                        "NDVI (Sentinel-2)": round(ndvi_val, 3),
                        "Air Quality (AQI)": int(round(aqi)) if aqi is not None else "N/A",
                        "Emissions NO2 (μg/m³)": round(no2, 1) if no2 is not None else "N/A",
                        "Emissions CO (μg/m³)": round(co, 1) if co is not None else "N/A",
                    },
                })
            return pts, png_bytes

    # ── Path B: ERA5 water balance + CAMS AQ (no Sentinel Hub) ───────────────
    vars_  = ["et0_fao_evapotranspiration", "precipitation_sum"]
    is_arc = target_date and target_date < today
    dl = fetch_openmeteo(lats, lons, vars_,
                         archive_date=target_date.isoformat() if is_arc else None,
                         forecast_days=1)

    pts = []
    for i, (lat, lon) in enumerate(grid):
        d   = dl[i] if i < len(dl) else None
        et0 = prec = None
        if d and "daily" in d:
            el = d["daily"].get("et0_fao_evapotranspiration", [])
            pl = d["daily"].get("precipitation_sum",           [])
            et0  = el[0] if el else None
            prec = pl[0] if pl else None

        wb    = (prec or 0) - (et0 or 0)
        env_v = float(np.clip((wb + 10) / 20.0, 0, 1))

        pm25 = aqi = co = no2 = None
        if i < len(aq_data) and aq_data[i]:
            h_ = aq_data[i].get("hourly", {})
            pm25 = float(np.mean([v for v in h_.get("pm2_5", []) if v is not None])) if h_.get("pm2_5") else None
            aqi  = float(np.mean([v for v in h_.get("european_aqi", []) if v is not None])) if h_.get("european_aqi") else None
            co   = float(np.mean([v for v in h_.get("carbon_monoxide", []) if v is not None])) if h_.get("carbon_monoxide") else None
            no2  = float(np.mean([v for v in h_.get("nitrogen_dioxide", []) if v is not None])) if h_.get("nitrogen_dioxide") else None
        
        aq_score = max(0.0, 1.0 - (aqi if aqi is not None else 30) / 100.0)
        # Emissions score (simple penalty for high NO2/CO)
        emi_penalty = (max(0, (no2 or 0) - 40) / 100.0) + (max(0, (co or 0) - 500) / 2000.0)
        aq_score = max(0.0, aq_score - emi_penalty)

        value = float(np.clip(0.6 * env_v + 0.4 * aq_score, 0, 1))
        pts.append({
            "lat": lat, "lon": lon, "value": value,
            "raw": {
                "NDVI (Water Balance Proxy)": round(env_v, 2),
                "PM2.5 (μg/m³)":         round(pm25, 1) if pm25 is not None else "N/A",
                "European AQI":           int(round(aqi)) if aqi is not None else "N/A",
                "Emissions NO2 (μg/m³)": round(no2, 1) if no2 is not None else "N/A",
                "Emissions CO (μg/m³)":  round(co, 1) if co is not None else "N/A",
            },
        })
    return pts, None


def build_soil_live(grid, target_date, today):
    lats = [p[0] for p in grid]; lons = [p[1] for p in grid]
    
    # Fetch moisture/NDVI proxy for soil context
    vars_  = ["et0_fao_evapotranspiration", "precipitation_sum"]
    is_arc = target_date and target_date < today
    dl = fetch_openmeteo(lats, lons, vars_,
                         archive_date=target_date.isoformat() if is_arc else None,
                         forecast_days=1)

    results = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(fetch_soilgrids, lat, lon): (lat, lon) for lat, lon in grid}
        for f in as_completed(futs):
            pt = futs[f]; results[pt] = f.result()

    pts = []
    for i, (lat, lon) in enumerate(grid):
        m     = parse_soilgrids(results.get((lat, lon)))
        score = soil_score(m)
        
        # Add moisture proxy as "Vegetation Health (NDVI)"
        d   = dl[i] if i < len(dl) else None
        et0 = prec = 0
        if d and "daily" in d:
            et0 = d["daily"].get("et0_fao_evapotranspiration", [0])[0]
            prec = d["daily"].get("precipitation_sum", [0])[0]
        wb_proxy = float(np.clip((prec - et0 + 10) / 20.0, 0, 1))

        raw   = {}
        if "phh2o"    in m: raw["Soil pH"]            = round(m["phh2o"]    / 10.0, 1)
        if "soc"      in m: raw["Org. Carbon (g/kg)"] = round(m["soc"]      / 10.0, 2)
        if "nitrogen" in m: raw["Nitrogen (mg/kg)"]   = round(m["nitrogen"] / 100.0, 1)
        raw["NDVI (Moisture Proxy)"] = round(wb_proxy, 2)
        
        pts.append({"lat": lat, "lon": lon, "value": score, "raw": raw})
    return pts


def _legend_labels(layer_type, v_lo, v_hi, ml=False):
    """
    Convert the raw 0-1 percentile bounds back to human-readable strings
    for the map legend, using the same normalisation formula as the builder.
    """
    if layer_type == "atmospheric":
        # value = (temp_°C + 20) / 65  →  temp = value * 65 - 20
        lo_c = round(v_lo * 65 - 20, 1)
        hi_c = round(v_hi * 65 - 20, 1)
        return f"{lo_c} °C", f"{hi_c} °C"

    if layer_type == "environmental":
        if ml:
            # value = (water_balance + 10) / 20
            lo_wb = round(v_lo * 20 - 10, 1)
            hi_wb = round(v_hi * 20 - 10, 1)
            return f"{lo_wb} mm/d", f"{hi_wb} mm/d"
        # live: composite 0-1 index
        return f"{v_lo:.2f}", f"{v_hi:.2f}"

    if layer_type == "soil":
        # Fixed absolute scale: 0 = sterile rock, 10 = maximally fertile
        # v_lo/v_hi are always 0.0/1.0 when fixed_scale=True
        return f"{round(v_lo * 10)} – Sterile", f"{round(v_hi * 10)} – Fertile"

    return "Low", "High"


# ═══════════════════════════ Land prices (Eurostat) ═══════════════════════════

def fetch_eurostat_apri_lprc():
    """Fetch and memory-cache the Eurostat farmland purchase price dataset."""
    key = "apri_lprc"
    if key in _eurostat_cache:
        return _eurostat_cache[key]
    url    = f"{EUROSTAT_API}/apri_lprc"
    params = {"format": "JSON", "lang": "EN"}
    try:
        r = requests.get(url, params=params, timeout=40)
        if r.status_code == 200:
            data = r.json()
            _eurostat_cache[key] = data
            return data
        print(f"Eurostat HTTP {r.status_code}")
    except Exception as e:
        print(f"Eurostat fetch error: {e}")
    return None


def parse_eurostat_land_prices(country_code, year):
    """
    Extract arable land purchase price (EUR/ha) for a country from apri_lprc.
    Dataset dims: freq × unit × agriprod × geo × time
    Returns ({geo_code: {label, eur_ha, eur_m2}}, actual_year_str).
    """
    data = fetch_eurostat_apri_lprc()
    if not data:
        return {}, str(year)
    try:
        dim_ids = data["id"]   # e.g. ['freq', 'unit', 'agriprod', 'geo', 'time']
        sizes   = data["size"]
        raw_values = data.get("value", {})
        if isinstance(raw_values, list):
            values = {str(i): v for i, v in enumerate(raw_values) if v is not None}
        else:
            values = {k: v for k, v in raw_values.items() if v is not None}

        dim = data["dimension"]
        geo_cat    = dim["geo"]["category"]
        time_cat   = dim["time"]["category"]
        geo_index  = geo_cat["index"]
        geo_labels = geo_cat.get("label", {})
        time_index = time_cat["index"]

        # Closest available year ≤ requested
        avail = sorted(time_index.keys(), key=int)
        yr    = str(year)
        if yr not in time_index:
            past = [y for y in avail if int(y) <= year]
            yr   = past[-1] if past else avail[-1]

        # Build strides: rightmost dim varies fastest (C row-major)
        strides = {}
        s = 1
        for dim_id in reversed(dim_ids):
            strides[dim_id] = s
            s *= sizes[dim_ids.index(dim_id)]

        # Pick dimension values:  freq=A(0), unit=EUR_HA, agriprod=ARA
        def pick_idx(dim_name, preferred, fallback=0):
            if dim_name not in dim:
                return 0
            cat = dim[dim_name]["category"]["index"]
            return cat.get(preferred, fallback)

        freq_idx  = pick_idx("freq",      "A",       0)
        unit_idx  = pick_idx("unit",      "EUR_HA",  0)
        agri_idx  = pick_idx("agriprod",  "ARA",     0)
        time_idx  = time_index[yr]

        eurostat_prefix = _EUROSTAT_GEO_PREFIX.get(country_code.upper(), country_code.upper())
        result = {}
        for geo_code, geo_idx in geo_index.items():
            if not geo_code.upper().startswith(eurostat_prefix):
                continue
            flat = (freq_idx * strides.get("freq",     0)
                    + unit_idx  * strides.get("unit",     0)
                    + agri_idx  * strides.get("agriprod", 0)
                    + geo_idx   * strides.get("geo",      1)
                    + time_idx  * strides.get("time",     1))
            val = values.get(str(flat))
            if val is not None:
                eur_ha = float(val)
                result[geo_code] = {
                    "label":  geo_labels.get(geo_code, geo_code),
                    "eur_ha": eur_ha,
                    "eur_m2": round(eur_ha / 10000.0, 4),
                }
        return result, yr
    except Exception as e:
        print(f"Eurostat parse error: {e}")
        return {}, str(year)


def get_nuts_centroid(geo_code, geo_label, country_name):
    """
    Resolve a NUTS geo code to (lat, lon).
    Country-level (2-char) → boundary centroid.
    Sub-national → Nominatim lookup, cached.
    """
    if geo_code in _nuts_centroid_cache:
        return _nuts_centroid_cache[geo_code]

    if len(geo_code) == 2:
        bnd = _boundary_cache.get(geo_code)
        if bnd:
            c = shape(bnd).centroid
            _nuts_centroid_cache[geo_code] = (c.y, c.x)
            return (c.y, c.x)

    headers = {"User-Agent": "ESA-AgriAdvisor/1.0"}
    params  = {"q": f"{geo_label}, {country_name}", "format": "json", "limit": 1}
    try:
        import time as _time
        _time.sleep(1.1)   # Nominatim policy: max 1 req/s
        r = requests.get("https://nominatim.openstreetmap.org/search",
                         params=params, headers=headers, timeout=15)
        if r.status_code == 200 and r.content:
            hits = r.json()
            if hits:
                pt = (float(hits[0]["lat"]), float(hits[0]["lon"]))
                _nuts_centroid_cache[geo_code] = pt
                return pt
    except Exception as e:
        print(f"Nominatim NUTS error for {geo_code}: {e}")

    _nuts_centroid_cache[geo_code] = None
    return None


@app.route("/api/land-prices/<code>")
def api_land_prices(code):
    """
    Eurostat farmland purchase price heatmap.
    Query params: ?year=YYYY  (defaults to current year; snaps to latest available)
    """
    try:
        year = int(request.args.get("year", datetime.now().year))
    except ValueError:
        year = datetime.now().year

    cache_key = f"{code}_{year}"
    if cache_key in _land_price_cache:
        return jsonify(_land_price_cache[cache_key])

    name = get_country_name(code)
    if not name:
        abort(404)

    if code not in _boundary_cache:
        geojson = fetch_boundary(name, code)
        if not geojson:
            abort(500)
        _boundary_cache[code] = geojson
    geojson = _boundary_cache[code]

    prices, actual_year = parse_eurostat_land_prices(code, year)
    if not prices:
        return jsonify({
            "error":   "no_data",
            "message": f"No Eurostat land price data for {name}. "
                       "Dataset: apri_lprc (Arable land (ARA))",
        }), 404

    # Resolve each NUTS region to a lat/lon centroid
    points = []
    for geo_code, info in prices.items():
        centroid = get_nuts_centroid(geo_code, info["label"], name)
        if centroid:
            lat, lon = centroid
            points.append({
                "lat": lat, "lon": lon,
                "value":  info["eur_ha"],
                "eur_ha": info["eur_ha"],
                "eur_m2": info["eur_m2"],
                "raw": {
                    "Region":       info["label"],
                    "Price (€/ha)": f"{info['eur_ha']:,.0f}",
                    "Price (€/m²)": f"{info['eur_m2']:.2f}",
                    "Year":         actual_year,
                },
            })

    if not points:
        return jsonify({"error": "no_data", "message": f"Could not resolve regions for {name}"}), 404

    # Percentile-stretch for colourscale
    prices_arr = np.array([p["value"] for p in points])
    p_lo = float(np.nanpercentile(prices_arr, 5))
    p_hi = float(np.nanpercentile(prices_arr, 95))
    if p_hi - p_lo < 1:
        p_lo = max(0, p_lo * 0.9)
        p_hi = p_hi * 1.1 + 1

    norm_points = [
        {
            "lat":   p["lat"],
            "lon":   p["lon"],
            "value": float(np.clip((p["value"] - p_lo) / (p_hi - p_lo), 0, 1)),
            "raw":   p["raw"],
        }
        for p in points
    ]

    png_bytes, _, _ = generate_heatmap_png(norm_points, geojson, "price")
    image_b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode()

    minlon, minlat, maxlon, maxlat = _main_bbox(geojson)

    result = {
        "image":       image_b64,
        "bounds":      [[minlat, minlon], [maxlat, maxlon]],
        "points":      norm_points,
        "colorscale":  "price",
        "label":       f"Land Price ({actual_year})",
        "description": "Agricultural land purchase price — Eurostat apri_lprc (Arable land (ARA))",
        "sources":     ["Eurostat", "apri_lprc"],
        "legend_lo":   f"€{p_lo:,.0f}/ha",
        "legend_hi":   f"€{p_hi:,.0f}/ha",
        "year":        actual_year,
    }
    _land_price_cache[cache_key] = result
    return jsonify(result)


# ═══════════════════════════ Crop Planning ════════════════════════════════════

CROP_DATABASE = [
    {
        "id": "wheat", "name": "Wheat", "icon": "🌾",
        "reqs": {"ph": [6.0, 7.5], "temp": [15, 25], "water": [0, 5]},
        "desc": "Hardy cereal, prefers temperate climates and neutral soil."
    },
    {
        "id": "corn", "name": "Corn (Maize)", "icon": "🌽",
        "reqs": {"ph": [5.8, 7.0], "temp": [20, 30], "water": [2, 8]},
        "desc": "Requires warmth and consistent moisture during growth."
    },
    {
        "id": "grapes", "name": "Grapes", "icon": "🍇",
        "reqs": {"ph": [5.5, 7.0], "temp": [15, 30], "water": [-2, 3]},
        "desc": "Drought tolerant, thrives in well-drained soil and sunny slopes."
    },
    {
        "id": "potatoes", "name": "Potatoes", "icon": "🥔",
        "reqs": {"ph": [5.0, 6.5], "temp": [15, 20], "water": [1, 6]},
        "desc": "Prefers slightly acidic soil and cooler temperatures."
    },
    {
        "id": "olives", "name": "Olives", "icon": "🫒",
        "reqs": {"ph": [6.0, 8.5], "temp": [20, 35], "water": [-5, 1]},
        "desc": "Mediterranean staple, highly drought resistant, likes alkaline soil."
    },
    {
        "id": "sunflower", "name": "Sunflower", "icon": "🌻",
        "reqs": {"ph": [6.0, 7.5], "temp": [20, 28], "water": [0, 4]},
        "desc": "Deep roots, heat tolerant, needs good solar irradiance."
    }
]

def calculate_crop_sustainability(crop, soil_data, atm_data, env_data):
    """
    Score 0-100 based on how well the environment matches crop requirements.
    """
    ph = soil_data.get("phh2o", 65) / 10.0
    temp = atm_data.get("temp", 20)
    water = env_data.get("wb", 0)
    
    # 1. Soil Score (30%)
    ph_min, ph_max = crop["reqs"]["ph"]
    if ph_min <= ph <= ph_max: s_soil = 1.0
    else: s_soil = max(0, 1.0 - (min(abs(ph - ph_min), abs(ph - ph_max)) / 2.0))
    
    # 2. Climate Score (40%)
    t_min, t_max = crop["reqs"]["temp"]
    if t_min <= temp <= t_max: s_atm = 1.0
    else: s_atm = max(0, 1.0 - (min(abs(temp - t_min), abs(temp - t_max)) / 10.0))
    
    # 3. Environment Score (30%)
    w_min, w_max = crop["reqs"]["water"]
    if w_min <= water <= w_max: s_env = 1.0
    else: s_env = max(0, 1.0 - (min(abs(water - w_min), abs(water - w_max)) / 5.0))
    
    total = (s_soil * 0.3 + s_atm * 0.4 + s_env * 0.3) * 100
    return round(total)

@app.route("/api/crop-planning/<code>")
def api_crop_planning(code):
    lat = float(request.args.get("lat"))
    lon = float(request.args.get("lon"))
    date_str = request.args.get("date")
    
    # 1. Get Soil Data
    soil_raw = fetch_soilgrids(lat, lon)
    soil_props = parse_soilgrids(soil_raw)
    
    # 2. Get Atm & Env Data
    today = datetime.now().date()
    target_date = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else today
    
    dl = fetch_openmeteo([lat], [lon], ["temperature_2m_max"], 
                         archive_date=target_date.isoformat() if target_date < today else None)
    d = dl[0] if dl else None
    temp = d.get("daily", {}).get("temperature_2m_max", [20])[0] if d and "daily" in d else 20
    
    dl_env = fetch_openmeteo([lat], [lon], ["et0_fao_evapotranspiration", "precipitation_sum"],
                             archive_date=target_date.isoformat() if target_date < today else None)
    de = dl_env[0] if dl_env else None
    prec = de.get("daily", {}).get("precipitation_sum", [0])[0] if de and "daily" in de else 0
    et0 = de.get("daily", {}).get("et0_fao_evapotranspiration", [0])[0] if de and "daily" in de else 0
    wb = prec - et0

    results = []
    for crop in CROP_DATABASE:
        score = calculate_crop_sustainability(crop, soil_props, {"temp": temp}, {"wb": wb})
        results.append({
            "name": crop["name"],
            "icon": crop["icon"],
            "score": score,
            "desc": crop["desc"],
            "analysis": f"Matches soil pH ({round(soil_props.get('phh2o',65)/10,1)}) and climate."
        })
    
    results.sort(key=lambda x: x["score"], reverse=True)
    return jsonify(results)

# ═══════════════════════════ Flask routes ════════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/about")
def about():
    return send_from_directory("website", "index.html")


@app.route("/api/countries")
def api_countries():
    return jsonify(EUROPEAN_COUNTRIES)


@app.route("/api/boundary/<code>")
def api_boundary(code):
    if code in _boundary_cache:
        return jsonify(_boundary_cache[code])
    name = get_country_name(code)
    if not name:
        abort(404)
    geojson = fetch_boundary(name, code)
    if not geojson:
        abort(500)
    _boundary_cache[code] = geojson
    return jsonify(geojson)


@app.route("/api/ml-status")
def api_ml_status():
    """Tell the frontend which countries have trained models."""
    trained = []
    for c in EUROPEAN_COUNTRIES:
        if os.path.exists(os.path.join(MODELS_DIR, f"{c['code']}.npz")):
            trained.append(c["code"])
    return jsonify({"trained": trained, "total": len(EUROPEAN_COUNTRIES)})


@app.route("/api/heatmap/<code>/<layer_type>")
def api_heatmap(code, layer_type):
    if layer_type not in ("atmospheric", "environmental", "soil"):
        abort(400)

    date_str  = request.args.get("date")
    cache_key = f"{code}_{layer_type}_{date_str}"
    if cache_key in _heatmap_cache:
        return jsonify(_heatmap_cache[cache_key])

    name = get_country_name(code)
    if not name:
        abort(404)

    # Ensure boundary is cached
    if code not in _boundary_cache:
        geojson = fetch_boundary(name, code)
        if not geojson:
            abort(500)
        _boundary_cache[code] = geojson
    geojson = _boundary_cache[code]

    today       = datetime.now().date()
    target_date = None
    if date_str:
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            pass

    # ── Route: ML models for 2026+ (actual ERA5 data covers 2000–2025) ────────
    # Dates from 2000–2025 use the ERA5 archive (real measurements).
    # Dates from 2026–2050 use the pre-trained trend+seasonal ML models.
    far_future = target_date and target_date.year >= 2026
    use_ml     = False
    png_override = None   # may be overwritten by Sentinel Hub path

    if far_future:
        points, use_ml = ml_points(code, layer_type, target_date)
        if not use_ml:
            # No trained model — fall back to live forecast for near-future dates
            # (Open-Meteo provides reliable data ~14 days ahead)
            days_ahead = (target_date - today).days
            if days_ahead <= 14:
                far_future = False   # handled by live data block below
            else:
                return jsonify({
                    "error":   "ml_not_trained",
                    "message": f"ML models not available for {code}. Run: python train.py --countries {code}",
                }), 202

        if use_ml:
            # Filter points to the mainland bounding box.
            # Old model files (trained before the generate_grid overseas-territory fix)
            # contain points in French Guiana, Canary Islands, Svalbard etc.  Those
            # distant points corrupt cubic interpolation over the mainland, producing
            # a blank or garbage heatmap.  Drop anything outside the main polygon bbox.
            minlon, minlat, maxlon, maxlat = _main_bbox(geojson)
            margin = 1.5  # small buffer so border points aren't clipped
            points = [p for p in points
                      if minlat - margin <= p["lat"] <= maxlat + margin
                      and minlon - margin <= p["lon"] <= maxlon + margin]
            if not points:
                return jsonify({
                    "error":   "ml_not_trained",
                    "message": (f"ML model for {code} contains no mainland data points. "
                                f"Retrain with the fixed grid: python train.py --countries {code}"),
                }), 202

    # ── Route: live ERA5 / SoilGrids for present & past ──────────────────────
    if not use_ml:
        grid = generate_grid(geojson)
        if not grid:
            abort(500)

        if layer_type == "atmospheric":
            points  = build_atmospheric_live(grid, target_date, today)
            colorsc = "thermal"
            label   = "Temperature (°C)"
            desc    = "Max daily temperature — ERA5 reanalysis via Open-Meteo"
            sources = ["ERA5 (CDS)", "Open-Meteo"]

        elif layer_type == "environmental":
            points, png_override = build_environmental_live(grid, geojson, target_date, today)
            colorsc = "vegetation"
            if png_override is not None:
                label   = "NDVI — Sentinel-2 (real)"
                desc    = "Normalised Difference Vegetation Index from Sentinel-2 L2A, cloud-masked, ±15-day mosaic"
                sources = ["Sentinel-2 L2A", "Sentinel Hub"]
            else:
                label   = "Environmental Health Index"
                desc    = "ERA5 water balance (precip − ET₀) proxy + CAMS air quality. Add Sentinel Hub credentials for real NDVI."
                sources = ["ERA5-Land", "CAMS", "Open-Meteo AQ"]

        else:  # soil
            points  = build_soil_live(grid, target_date, today)
            colorsc = "earth"
            label   = "Soil Quality (0–10 fixed scale)"
            desc    = "Absolute quality score: 0 = sterile rock, 10 = maximally fertile. Composite of pH, organic carbon and nitrogen from SoilGrids (ISRIC) 0–5 cm depth. Scale is fixed so regions can be compared directly."
            sources = ["SoilGrids (ISRIC)", "Sentinel-1"]
    else:
        # ML metadata
        layer_meta = {
            "atmospheric":   ("thermal",    "Temperature (°C)",            "ML forecast 2026–2050 — trend+seasonal model trained on ERA5 actual data 2000–2025"),
            "environmental": ("vegetation", "Environmental Health Index",  "ML forecast 2026–2050 — water balance (precip−ET₀) trend trained on ERA5 actual data 2000–2025"),
            "soil":          ("earth",      "Soil Quality (0–10 fixed scale)", "ML forecast 2026–2050 — absolute 0–10 scale (0=sterile, 10=fertile). SoilGrids baseline modulated by ERA5 moisture trend."),
        }
        colorsc, label, desc = layer_meta[layer_type]
        sources = ["ERA5 trend model", "SoilGrids baseline", "Open-Meteo (training data)"]

    # ── Generate heatmap PNG (or use Sentinel Hub raster directly) ───────────
    if png_override is not None:
        png_bytes = png_override
        v_lo, v_hi = 0.0, 1.0
    else:
        png_bytes, v_lo, v_hi = generate_heatmap_png(
            points, geojson, colorsc, fixed_scale=(layer_type == "soil")
        )
    image_b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode()

    # Convert raw 0-1 values back to human-readable units for the legend
    legend_lo, legend_hi = _legend_labels(layer_type, v_lo, v_hi, use_ml)

    minlon, minlat, maxlon, maxlat = _main_bbox(geojson)

    result = {
        "image":       image_b64,
        "bounds":      [[minlat, minlon], [maxlat, maxlon]],
        "points":      points,
        "colorscale":  colorsc,
        "label":       label,
        "description": desc,
        "sources":     sources,
        "ml_forecast": use_ml,
        "legend_lo":   legend_lo,
        "legend_hi":   legend_hi,
    }
    _heatmap_cache[cache_key] = result
    return jsonify(result)


if __name__ == "__main__":
    app.run(debug=True, port=5000, threaded=True)
