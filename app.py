import io
import os
import json
import base64
from flask import Flask, jsonify, render_template, request, abort
import requests
import numpy as np
from shapely.geometry import Point, shape
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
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
}

_boundary_cache = {}
_heatmap_cache  = {}
_ml_cache       = {}    # { code: npz data }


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

    points = [
        {
            "lat":   float(lats[i]),
            "lon":   float(lons[i]),
            "value": float(np.clip(values[i], 0.0, 1.0)),
            "raw":   {"ML prediction": f"{float(values[i]*100):.0f}%"},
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

    import json as _json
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


def generate_grid(geojson, target_points=120):
    try:
        geom = shape(geojson)
    except Exception as e:
        print(f"Shape error: {e}")
        return []
    minlon, minlat, maxlon, maxlat = geom.bounds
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
    polys  = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    for poly in polys:
        ext  = np.array(poly.exterior.coords)
        ins  = MplPath(ext).contains_points(pts)
        holes = np.zeros(len(pts), dtype=bool)
        for interior in poly.interiors:
            holes |= MplPath(np.array(interior.coords)).contains_points(pts)
        mask |= ins & ~holes
    return mask.reshape(height, width)


def generate_heatmap_png(points, geojson, colorscale_name):
    geom = shape(geojson)
    minlon, minlat, maxlon, maxlat = geom.bounds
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

    gv = griddata((src_lons, src_lats), src_vals, (glon, glat), method="cubic")
    nans = np.isnan(gv)
    if nans.any():
        gv[nans] = griddata((src_lons, src_lats), src_vals, (glon[nans], glat[nans]), method="linear")
    nans = np.isnan(gv)
    if nans.any():
        gv[nans] = griddata((src_lons, src_lats), src_vals, (glon[nans], glat[nans]), method="nearest")

    gv   = np.clip(gaussian_filter(np.clip(gv, 0, 1), sigma=1.5), 0, 1)
    mask = build_country_mask(geojson, grid_lon, grid_lat)

    rgba = values_to_rgba(gv[::-1].ravel(), mask[::-1].ravel(), colorscale_name)
    img  = Image.fromarray(rgba.reshape(height, width, 4), "RGBA")
    buf  = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.getvalue()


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
              "hourly": ["pm2_5", "european_aqi"], "forecast_days": 1}
    try:
        r    = requests.get(url, params=params, timeout=20)
        data = r.json()
        return data if isinstance(data, list) else [data]
    except Exception as e:
        print(f"AQ error: {e}")
    return [None] * len(lats)


def fetch_soilgrids(lat, lon):
    params = {"lon": round(lon, 4), "lat": round(lat, 4),
              "property": ["phh2o", "soc", "nitrogen"],
              "depth": "0-5cm", "value": "mean"}
    try:
        r = requests.get("https://rest.isric.org/soilgrids/v2.0/properties/query",
                         params=params, timeout=15)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f"SoilGrids error ({lat},{lon}): {e}")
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
    vars_ = ["temperature_2m_max", "precipitation_sum", "shortwave_radiation_sum"]
    is_arc = target_date and target_date < today
    dl = fetch_openmeteo(lats, lons, vars_,
                         archive_date=target_date.isoformat() if is_arc else None,
                         forecast_days=1)
    pts = []
    for i, (lat, lon) in enumerate(grid):
        d    = dl[i] if i < len(dl) else None
        temp = prec = rad = None
        if d and "daily" in d:
            tl = d["daily"].get("temperature_2m_max",         [])
            pl = d["daily"].get("precipitation_sum",           [])
            rl = d["daily"].get("shortwave_radiation_sum",     [])
            temp = tl[0] if tl else None
            prec = pl[0] if pl else None
            rad  = rl[0] if rl else None
        value = max(0.0, min(1.0, ((temp if temp is not None else 15) + 20) / 65.0))
        pts.append({
            "lat": lat, "lon": lon, "value": value,
            "raw": {
                "Temperature max (°C)":     round(temp, 1) if temp is not None else "N/A",
                "Precipitation (mm)":        round(prec, 1) if prec is not None else "N/A",
                "Solar radiation (MJ/m²)":   round(rad,  1) if rad  is not None else "N/A",
            },
        })
    return pts


def build_environmental_live(grid, geojson, target_date, today):
    """
    Returns (points, override_png_bytes_or_None).

    If Sentinel Hub credentials are present we fetch a real Sentinel-2 NDVI
    raster and return it as pre-rendered PNG bytes (higher quality, full spatial
    coverage).  The point list is still populated by sampling the raster at grid
    locations so popups still work.

    Without credentials we fall back to the ERA5 water-balance proxy + CAMS AQ.
    """
    date_str = (target_date or today).isoformat()

    # ── Path A: real Sentinel-2 NDVI ─────────────────────────────────────────
    if config.has_sentinelhub():
        geom = shape(geojson)
        minlon, minlat, maxlon, maxlat = geom.bounds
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
            ndvi_clean = ndvi_fill_nan(ndvi)   # fill cloud gaps

            # Build heatmap PNG directly from the NDVI raster
            grid_lon = np.linspace(minlon, maxlon, w)
            grid_lat = np.linspace(minlat, maxlat, h)
            mask     = build_country_mask(geojson, grid_lon, grid_lat)

            # NDVI −1…1  →  0…1  for colourscale
            ndvi_norm = np.clip((ndvi_clean + 1.0) / 2.0, 0, 1)
            flat_vals = ndvi_norm[::-1].ravel()
            flat_mask = mask[::-1].ravel()
            rgba = values_to_rgba(flat_vals, flat_mask, "vegetation", alpha=210)
            img  = Image.fromarray(rgba.reshape(h, w, 4), "RGBA")
            buf  = io.BytesIO(); img.save(buf, format="PNG"); buf.seek(0)
            png_bytes = buf.read()

            # Sample NDVI at grid points for popup values
            pts = []
            for (lat, lon) in grid:
                xi = int(np.clip((lon - minlon) / (maxlon - minlon) * (w - 1), 0, w - 1))
                yi = int(np.clip((lat - minlat) / (maxlat - minlat) * (h - 1), 0, h - 1))
                # Array is stored [row0=minlat … rowN=maxlat] before the flip
                ndvi_val = float(ndvi_clean[yi, xi]) if not np.isnan(ndvi_clean[yi, xi]) else 0.5
                pts.append({
                    "lat": lat, "lon": lon,
                    "value": float(np.clip((ndvi_val + 1.0) / 2.0, 0, 1)),
                    "raw": {"NDVI (Sentinel-2)": round(ndvi_val, 3)},
                })
            return pts, png_bytes   # caller will use png_bytes directly

    # ── Path B: ERA5 water balance + CAMS AQ (no Sentinel Hub) ───────────────
    lats, lons = [p[0] for p in grid], [p[1] for p in grid]
    vars_  = ["et0_fao_evapotranspiration", "precipitation_sum"]
    is_arc = target_date and target_date < today
    dl = fetch_openmeteo(lats, lons, vars_,
                         archive_date=target_date.isoformat() if is_arc else None,
                         forecast_days=1)
    aq_data = []
    for i in range(0, len(grid), 20):
        aq_data.extend(fetch_openmeteo_aq(lats[i:i+20], lons[i:i+20]))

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

        pm25 = aqi = None
        if i < len(aq_data) and aq_data[i]:
            h_ = aq_data[i].get("hourly", {})
            vp = [v for v in h_.get("pm2_5",       []) if v is not None]
            va = [v for v in h_.get("european_aqi", []) if v is not None]
            pm25 = float(np.mean(vp)) if vp else None
            aqi  = float(np.mean(va)) if va else None
        aq_score = max(0.0, 1.0 - (aqi if aqi is not None else 30) / 100.0)

        value = float(np.clip(0.6 * env_v + 0.4 * aq_score, 0, 1))
        pts.append({
            "lat": lat, "lon": lon, "value": value,
            "raw": {
                "Water balance (mm/day)": round(wb, 1),
                "PM2.5 (μg/m³)":         round(pm25, 1) if pm25 is not None else "N/A",
                "European AQI":           int(round(aqi)) if aqi is not None else "N/A",
                "Note": "Add SH_CLIENT_ID/SECRET for real Sentinel-2 NDVI",
            },
        })
    return pts, None   # no pre-rendered PNG


def build_soil_live(grid):
    results = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(fetch_soilgrids, lat, lon): (lat, lon) for lat, lon in grid}
        for f in as_completed(futs):
            pt = futs[f]
            try:   results[pt] = f.result()
            except Exception: results[pt] = None

    pts = []
    for lat, lon in grid:
        m     = parse_soilgrids(results.get((lat, lon)))
        score = soil_score(m)
        raw   = {}
        if "phh2o"    in m: raw["Soil pH"]            = round(m["phh2o"]    / 10.0, 1)
        if "soc"      in m: raw["Org. Carbon (g/kg)"] = round(m["soc"]      / 10.0, 2)
        if "nitrogen" in m: raw["Nitrogen (mg/kg)"]   = round(m["nitrogen"] / 100.0, 1)
        pts.append({"lat": lat, "lon": lon, "value": score, "raw": raw})
    return pts


# ═══════════════════════════ Flask routes ════════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html")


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

    # ── Route: ML models for far-future dates (> 14 days ahead) ──────────────
    far_future = target_date and target_date > today + timedelta(days=14)
    use_ml     = False

    if far_future:
        points, use_ml = ml_points(code, layer_type, target_date)
        if not use_ml:
            # Models not trained yet — inform the client clearly
            return jsonify({
                "error":   "ml_not_trained",
                "message": f"ML models not available for {code}. Run: python train.py --countries {code}",
            }), 202

    # ── Route: live ERA5 / SoilGrids for present & past ──────────────────────
    if not use_ml:
        grid = generate_grid(geojson)
        if not grid:
            abort(500)

        png_override = None   # may be set by Sentinel Hub path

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
            points  = build_soil_live(grid)
            colorsc = "earth"
            label   = "Soil Quality Index"
            desc    = "Composite from SoilGrids (ISRIC): pH, organic carbon, nitrogen — 0–5 cm depth"
            sources = ["SoilGrids (ISRIC)", "Sentinel-1"]
    else:
        # ML metadata
        layer_meta = {
            "atmospheric":   ("thermal",    "Temperature (°C)",            "ML forecast — trend+seasonal model trained on ERA5 2000–2024"),
            "environmental": ("vegetation", "Environmental Health Index",  "ML forecast — water balance (precip−ET₀) trend trained on ERA5 2000–2024"),
            "soil":          ("earth",      "Soil Quality Index",          "ML forecast — SoilGrids baseline modulated by ERA5 moisture trend"),
        }
        colorsc, label, desc = layer_meta[layer_type]
        sources = ["ERA5 trend model", "SoilGrids baseline", "Open-Meteo (training data)"]

    # ── Generate heatmap PNG (or use Sentinel Hub raster directly) ───────────
    png_bytes = png_override if png_override is not None else generate_heatmap_png(points, geojson, colorsc)
    image_b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode()

    geom = shape(geojson)
    minlon, minlat, maxlon, maxlat = geom.bounds

    result = {
        "image":       image_b64,
        "bounds":      [[minlat, minlon], [maxlat, maxlon]],
        "points":      points,
        "colorscale":  colorsc,
        "label":       label,
        "description": desc,
        "sources":     sources,
        "ml_forecast": use_ml,
    }
    _heatmap_cache[cache_key] = result
    return jsonify(result)


if __name__ == "__main__":
    app.run(debug=True, port=5000, threaded=True)
