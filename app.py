import io
import base64
from flask import Flask, jsonify, render_template, request, abort
import requests
import numpy as np
from shapely.geometry import Point, shape
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from PIL import Image
from scipy.interpolate import griddata
from scipy.ndimage import gaussian_filter
from matplotlib.path import Path as MplPath

app = Flask(__name__)

EUROPEAN_COUNTRIES = [
    {"name": "Albania", "code": "AL"},
    {"name": "Andorra", "code": "AD"},
    {"name": "Austria", "code": "AT"},
    {"name": "Belarus", "code": "BY"},
    {"name": "Belgium", "code": "BE"},
    {"name": "Bosnia and Herzegovina", "code": "BA"},
    {"name": "Bulgaria", "code": "BG"},
    {"name": "Croatia", "code": "HR"},
    {"name": "Cyprus", "code": "CY"},
    {"name": "Czech Republic", "code": "CZ"},
    {"name": "Denmark", "code": "DK"},
    {"name": "Estonia", "code": "EE"},
    {"name": "Finland", "code": "FI"},
    {"name": "France", "code": "FR"},
    {"name": "Germany", "code": "DE"},
    {"name": "Greece", "code": "GR"},
    {"name": "Hungary", "code": "HU"},
    {"name": "Iceland", "code": "IS"},
    {"name": "Ireland", "code": "IE"},
    {"name": "Italy", "code": "IT"},
    {"name": "Kosovo", "code": "XK"},
    {"name": "Latvia", "code": "LV"},
    {"name": "Liechtenstein", "code": "LI"},
    {"name": "Lithuania", "code": "LT"},
    {"name": "Luxembourg", "code": "LU"},
    {"name": "Malta", "code": "MT"},
    {"name": "Moldova", "code": "MD"},
    {"name": "Montenegro", "code": "ME"},
    {"name": "Netherlands", "code": "NL"},
    {"name": "North Macedonia", "code": "MK"},
    {"name": "Norway", "code": "NO"},
    {"name": "Poland", "code": "PL"},
    {"name": "Portugal", "code": "PT"},
    {"name": "Romania", "code": "RO"},
    {"name": "San Marino", "code": "SM"},
    {"name": "Serbia", "code": "RS"},
    {"name": "Slovakia", "code": "SK"},
    {"name": "Slovenia", "code": "SI"},
    {"name": "Spain", "code": "ES"},
    {"name": "Sweden", "code": "SE"},
    {"name": "Switzerland", "code": "CH"},
    {"name": "Ukraine", "code": "UA"},
    {"name": "United Kingdom", "code": "GB"},
]

# RGB tuples (0-255) for each colorscale stop (position, (r,g,b))
COLOR_SCALES = {
    "thermal": [
        (0.00, (33, 102, 172)),
        (0.25, (67, 147, 195)),
        (0.50, (253, 219, 199)),
        (0.75, (214, 96, 77)),
        (1.00, (178, 24, 43)),
    ],
    "vegetation": [
        (0.00, (215, 48, 39)),
        (0.35, (252, 141, 89)),
        (0.50, (255, 255, 191)),
        (0.70, (145, 207, 96)),
        (1.00, (26, 152, 80)),
    ],
    "earth": [
        (0.00, (140, 81, 10)),
        (0.25, (191, 129, 45)),
        (0.50, (246, 232, 195)),
        (0.75, (128, 205, 193)),
        (1.00, (1, 102, 94)),
    ],
}

_boundary_cache = {}
_heatmap_cache = {}


# ===== Helpers =====

def get_country_name(code):
    for c in EUROPEAN_COUNTRIES:
        if c["code"] == code:
            return c["name"]
    return None


def fetch_boundary(country_name):
    headers = {"User-Agent": "ESA-AgriAdvisor/1.0 (educational project)"}
    params = {"q": country_name, "polygon_geojson": 1, "format": "json",
              "limit": 3, "featuretype": "country"}
    try:
        resp = requests.get("https://nominatim.openstreetmap.org/search",
                            params=params, headers=headers, timeout=30)
        for item in resp.json():
            if item.get("geojson") and item["geojson"].get("type") in ("Polygon", "MultiPolygon"):
                return item["geojson"]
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
    lon_range = maxlon - minlon
    lat_range = maxlat - minlat
    if lat_range == 0 or lon_range == 0:
        return []

    aspect = lon_range / lat_range
    n_lat = max(5, int(np.sqrt(target_points / aspect)))
    n_lon = max(5, int(target_points / n_lat))

    buffered = geom.buffer(0.05)
    points = []
    for lat in np.linspace(minlat, maxlat, n_lat):
        for lon in np.linspace(minlon, maxlon, n_lon):
            try:
                if buffered.contains(Point(lon, lat)):
                    points.append((float(lat), float(lon)))
            except Exception:
                pass
    return points


def values_to_rgba_array(flat_vals, mask_flat, scale_name, alpha=210):
    """Vectorised conversion of 0-1 values to RGBA uint8 array."""
    stops = COLOR_SCALES.get(scale_name, COLOR_SCALES["thermal"])
    r = np.full(len(flat_vals), float(stops[-1][1][0]))
    g = np.full(len(flat_vals), float(stops[-1][1][1]))
    b = np.full(len(flat_vals), float(stops[-1][1][2]))

    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        in_range = (flat_vals >= p0) & (flat_vals <= p1)
        denom = p1 - p0 if p1 > p0 else 1.0
        t = np.where(in_range, (flat_vals - p0) / denom, 0.0)
        r = np.where(in_range, c0[0] + (c1[0] - c0[0]) * t, r)
        g = np.where(in_range, c0[1] + (c1[1] - c0[1]) * t, g)
        b = np.where(in_range, c0[2] + (c1[2] - c0[2]) * t, b)

    rgba = np.zeros((len(flat_vals), 4), dtype=np.uint8)
    rgba[:, 0] = r.clip(0, 255).astype(np.uint8)
    rgba[:, 1] = g.clip(0, 255).astype(np.uint8)
    rgba[:, 2] = b.clip(0, 255).astype(np.uint8)
    rgba[:, 3] = np.where(mask_flat, alpha, 0).astype(np.uint8)
    return rgba


def build_country_mask(geojson, grid_lon, grid_lat):
    """Boolean mask: True where (lon,lat) falls inside the country boundary."""
    geom = shape(geojson).simplify(0.01, preserve_topology=True)
    height, width = len(grid_lat), len(grid_lon)
    glon, glat = np.meshgrid(grid_lon, grid_lat)
    pts = np.column_stack([glon.ravel(), glat.ravel()])

    mask = np.zeros(len(pts), dtype=bool)
    polygons = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)

    for poly in polygons:
        ext = np.array(poly.exterior.coords)
        inside = MplPath(ext).contains_points(pts)
        holes = np.zeros(len(pts), dtype=bool)
        for interior in poly.interiors:
            holes |= MplPath(np.array(interior.coords)).contains_points(pts)
        mask |= inside & ~holes

    return mask.reshape(height, width)


def generate_heatmap_png(points, geojson, colorscale_name):
    """Interpolate point data onto a grid, mask to country, return PNG bytes."""
    geom = shape(geojson)
    minlon, minlat, maxlon, maxlat = geom.bounds

    aspect = (maxlon - minlon) / max(maxlat - minlat, 0.001)
    base = 500
    width  = int(np.clip(base * min(aspect, 3.0), 150, 800))
    height = int(np.clip(base / max(aspect, 0.33), 150, 800))

    grid_lon = np.linspace(minlon, maxlon, width)
    grid_lat = np.linspace(minlat, maxlat, height)
    glon, glat = np.meshgrid(grid_lon, grid_lat)

    src_lons = np.array([p["lon"] for p in points])
    src_lats = np.array([p["lat"] for p in points])
    src_vals = np.array([p["value"] for p in points], dtype=float)

    # Interpolate: cubic → linear → nearest as fallbacks
    grid_vals = griddata((src_lons, src_lats), src_vals, (glon, glat), method="cubic")
    nans = np.isnan(grid_vals)
    if nans.any():
        lin = griddata((src_lons, src_lats), src_vals, (glon, glat), method="linear")
        grid_vals[nans] = lin[nans]
    nans = np.isnan(grid_vals)
    if nans.any():
        near = griddata((src_lons, src_lats), src_vals, (glon, glat), method="nearest")
        grid_vals[nans] = near[nans]

    grid_vals = np.clip(grid_vals, 0.0, 1.0)

    # Smooth with a small Gaussian blur for nicer gradients
    grid_vals = gaussian_filter(grid_vals, sigma=1.5)
    grid_vals = np.clip(grid_vals, 0.0, 1.0)

    # Country mask
    mask = build_country_mask(geojson, grid_lon, grid_lat)

    # Flip Y: grid row 0 = minlat (south), but PNG row 0 = top = maxlat (north)
    flat_vals = grid_vals[::-1].ravel()
    flat_mask = mask[::-1].ravel()

    rgba = values_to_rgba_array(flat_vals, flat_mask, colorscale_name)
    img = Image.fromarray(rgba.reshape(height, width, 4), "RGBA")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.getvalue()


# ===== Data-fetching helpers =====

def fetch_openmeteo(lats, lons, variables, archive_date=None, forecast_days=1):
    if archive_date:
        url = "https://archive-api.open-meteo.com/v1/archive"
        params = {"latitude": lats, "longitude": lons, "daily": variables,
                  "start_date": archive_date, "end_date": archive_date, "timezone": "auto"}
    else:
        url = "https://api.open-meteo.com/v1/forecast"
        params = {"latitude": lats, "longitude": lons, "daily": variables,
                  "forecast_days": forecast_days, "timezone": "auto"}
    try:
        resp = requests.get(url, params=params, timeout=30)
        data = resp.json()
        return data if isinstance(data, list) else [data]
    except Exception as e:
        print(f"Open-Meteo error: {e}")
    return [None] * len(lats)


def fetch_openmeteo_airquality(lats, lons):
    url = "https://air-quality-api.open-meteo.com/v1/air-quality"
    params = {"latitude": lats, "longitude": lons,
              "hourly": ["pm2_5", "european_aqi"], "forecast_days": 1}
    try:
        resp = requests.get(url, params=params, timeout=20)
        data = resp.json()
        return data if isinstance(data, list) else [data]
    except Exception as e:
        print(f"Air quality error: {e}")
    return [None] * len(lats)


def fetch_soilgrids(lat, lon):
    url = "https://rest.isric.org/soilgrids/v2.0/properties/query"
    params = {"lon": round(lon, 4), "lat": round(lat, 4),
              "property": ["phh2o", "soc", "nitrogen"], "depth": "0-5cm", "value": "mean"}
    try:
        resp = requests.get(url, params=params, timeout=15)
        if resp.status_code == 200:
            return resp.json()
    except Exception as e:
        print(f"SoilGrids error ({lat},{lon}): {e}")
    return None


def parse_soilgrids(raw):
    props = {}
    if not raw:
        return props
    try:
        for layer in raw.get("properties", {}).get("layers", []):
            val = layer["depths"][0]["values"]["mean"]
            if val is not None:
                props[layer["name"]] = val
    except (KeyError, IndexError, TypeError):
        pass
    return props


def soil_quality_score(metrics):
    scores = []
    if "phh2o" in metrics:
        ph = metrics["phh2o"]
        if 60 <= ph <= 70:
            scores.append(1.0)
        elif ph < 40 or ph > 90:
            scores.append(0.0)
        else:
            scores.append(max(0.0, 1.0 - abs(ph - 65) / 30.0))
    if "soc" in metrics:
        scores.append(min(1.0, metrics["soc"] / 300.0))
    if "nitrogen" in metrics:
        scores.append(min(1.0, metrics["nitrogen"] / 400.0))
    return float(np.mean(scores)) if scores else 0.5


# ===== Layer builders =====

def build_atmospheric(grid, target_date, today):
    lats = [p[0] for p in grid]
    lons = [p[1] for p in grid]
    variables = ["temperature_2m_max", "precipitation_sum", "shortwave_radiation_sum"]

    is_archive = target_date and target_date < today
    data_list = fetch_openmeteo(lats, lons, variables,
                                archive_date=target_date.isoformat() if is_archive else None,
                                forecast_days=1)
    points = []
    for i, (lat, lon) in enumerate(grid):
        d = data_list[i] if i < len(data_list) else None
        temp = prec = rad = None
        if d and "daily" in d:
            tl = d["daily"].get("temperature_2m_max", [])
            pl = d["daily"].get("precipitation_sum", [])
            rl = d["daily"].get("shortwave_radiation_sum", [])
            temp = tl[0] if tl else None
            prec = pl[0] if pl else None
            rad  = rl[0] if rl else None
        value = max(0.0, min(1.0, ((temp if temp is not None else 15) + 20) / 65.0))
        points.append({
            "lat": lat, "lon": lon, "value": value,
            "raw": {
                "Temperature max (°C)": round(temp, 1) if temp is not None else "N/A",
                "Precipitation (mm)":   round(prec, 1) if prec is not None else "N/A",
                "Solar radiation (MJ/m²)": round(rad, 1) if rad is not None else "N/A",
            },
        })
    return points, "thermal", "Temperature (°C)", \
        "Max daily temperature — ERA5 archive or 1-day forecast", ["Sentinel-3", "ERA5", "Open-Meteo"]


def build_environmental(grid, target_date, today):
    lats = [p[0] for p in grid]
    lons = [p[1] for p in grid]

    aq_data = []
    batch = 20
    for i in range(0, len(grid), batch):
        aq_data.extend(fetch_openmeteo_airquality(lats[i:i+batch], lons[i:i+batch]))

    month = (target_date or today).month
    rng = np.random.default_rng(seed=42)
    points = []
    for i, (lat, lon) in enumerate(grid):
        pm25 = aqi = None
        if i < len(aq_data) and aq_data[i]:
            h = aq_data[i].get("hourly", {})
            valid_pm  = [v for v in h.get("pm2_5", [])        if v is not None]
            valid_aqi = [v for v in h.get("european_aqi", []) if v is not None]
            pm25 = float(np.mean(valid_pm))  if valid_pm  else None
            aqi  = float(np.mean(valid_aqi)) if valid_aqi else None

        season     = np.sin(np.pi * (month - 3) / 6)
        lat_factor = max(0.0, 1.0 - max(0.0, abs(lat) - 35) / 30.0)
        ndvi       = float(np.clip(0.5 * lat_factor + 0.3 * season + rng.normal(0, 0.04), 0.05, 0.95))
        aq_score   = max(0.0, 1.0 - (aqi if aqi is not None else 30) / 100.0)
        value      = float(np.clip(0.6 * ndvi + 0.4 * aq_score, 0.0, 1.0))

        points.append({
            "lat": lat, "lon": lon, "value": value,
            "raw": {
                "NDVI (simulated)": round(ndvi, 3),
                "PM2.5 (μg/m³)":   round(pm25, 1) if pm25 is not None else "N/A",
                "European AQI":    int(round(aqi)) if aqi is not None else "N/A",
            },
        })
    return points, "vegetation", "Environmental Health Index", \
        "NDVI vegetation health (simulated) + air quality (CAMS/Open-Meteo)", \
        ["Sentinel-2", "CAMS", "Open-Meteo AQ"]


def build_soil(grid):
    results = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(fetch_soilgrids, lat, lon): (lat, lon) for lat, lon in grid}
        for f in as_completed(futures):
            pt = futures[f]
            try:
                results[pt] = f.result()
            except Exception:
                results[pt] = None

    points = []
    for lat, lon in grid:
        metrics = parse_soilgrids(results.get((lat, lon)))
        score   = soil_quality_score(metrics)
        raw = {}
        if "phh2o"    in metrics: raw["Soil pH"]            = round(metrics["phh2o"] / 10.0, 1)
        if "soc"      in metrics: raw["Org. Carbon (g/kg)"] = round(metrics["soc"]   / 10.0, 2)
        if "nitrogen" in metrics: raw["Nitrogen (mg/kg)"]   = round(metrics["nitrogen"] / 100.0, 1)
        points.append({"lat": lat, "lon": lon, "value": score, "raw": raw})

    return points, "earth", "Soil Quality Index", \
        "Composite from SoilGrids: pH, organic carbon, nitrogen (0–5 cm depth)", \
        ["SoilGrids (ISRIC)", "Sentinel-1"]


# ===== Flask routes =====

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
    geojson = fetch_boundary(name)
    if not geojson:
        abort(500)
    _boundary_cache[code] = geojson
    return jsonify(geojson)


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

    if code not in _boundary_cache:
        geojson = fetch_boundary(name)
        if not geojson:
            abort(500)
        _boundary_cache[code] = geojson

    geojson = _boundary_cache[code]
    grid    = generate_grid(geojson)
    if not grid:
        abort(500)

    today       = datetime.now().date()
    target_date = None
    if date_str:
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            pass

    if layer_type == "atmospheric":
        points, colorscale, label, desc, sources = build_atmospheric(grid, target_date, today)
    elif layer_type == "environmental":
        points, colorscale, label, desc, sources = build_environmental(grid, target_date, today)
    else:
        points, colorscale, label, desc, sources = build_soil(grid)

    # Generate interpolated PNG heatmap
    png_bytes = generate_heatmap_png(points, geojson, colorscale)
    image_b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode()

    # Bounds for Leaflet imageOverlay: [[south, west], [north, east]]
    geom = shape(geojson)
    minlon, minlat, maxlon, maxlat = geom.bounds
    bounds = [[minlat, minlon], [maxlat, maxlon]]

    result = {
        "image":      image_b64,
        "bounds":     bounds,
        "points":     points,
        "colorscale": colorscale,
        "label":      label,
        "description": desc,
        "sources":    sources,
    }
    _heatmap_cache[cache_key] = result
    return jsonify(result)


if __name__ == "__main__":
    app.run(debug=True, port=5000, threaded=True)
