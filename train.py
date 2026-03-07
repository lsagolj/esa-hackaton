#!/usr/bin/env python3
"""
ESA Agriculture Advisor — ML Training Pipeline
============================================================
Collects ERA5 historical data (2000–2024) for all European countries
and fits a trend+seasonal model per grid point to generate predictions
through 2050.

Usage:
    python train.py                        # train all countries
    python train.py --countries HR,DE,FR   # specific countries only
    python train.py --resume               # skip already-trained countries
"""

import os
import sys
import json
import time
import argparse
from datetime import date
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import requests
from shapely.geometry import Point, shape

import config

# ─────────────────────────── Config ───────────────────────────────────────────
MODELS_DIR    = "models"
ERA5_START    = "2000-01-01"
ERA5_END      = "2025-12-31"
PRED_END_YEAR = 2050
GRID_N        = 25          # grid points per country (coarser than display grid)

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

# All months 2000-01 → 2050-12
ALL_MONTHS = [
    date(y, m, 1)
    for y in range(2000, PRED_END_YEAR + 1)
    for m in range(1, 13)
]
N_MONTHS = len(ALL_MONTHS)   # 612


# ─────────────────────────── Geometry ─────────────────────────────────────────

def _main_bbox(geojson):
    """
    Return the bounding box of the largest polygon in the geometry.
    For countries with overseas territories (France, Spain, Portugal, Norway …)
    this prevents the bounding box from spanning half the globe.
    Returns (minlon, minlat, maxlon, maxlat).
    """
    geom = shape(geojson)
    if geom.geom_type == "Polygon":
        return geom.bounds
    largest = max(geom.geoms, key=lambda p: p.area)
    return largest.bounds


def fetch_boundary(country_name):
    headers = {"User-Agent": "ESA-AgriAdvisor-Training/1.0"}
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
        print(f"    boundary error: {e}")
    return None


def generate_grid(geojson, n=GRID_N):
    geom = shape(geojson).simplify(0.01, preserve_topology=True)
    minlon, minlat, maxlon, maxlat = _main_bbox(geojson)
    aspect = (maxlon - minlon) / max(maxlat - minlat, 0.001)
    n_lat  = max(3, int(np.sqrt(n / aspect)))
    n_lon  = max(3, int(n / n_lat))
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


# ─────────────────────────── Data fetching ────────────────────────────────────

ERA5_VARS = [
    "temperature_2m_max",
    "precipitation_sum",
    "shortwave_radiation_sum",
    "et0_fao_evapotranspiration",   # actual evapotranspiration = vegetation activity proxy
]


def fetch_era5_batch(lats, lons):
    """
    Fetch daily ERA5 for all grid points 2000-2024.

    Uses the CDS API when credentials are configured (proper Copernicus source),
    otherwise falls back to Open-Meteo (which serves the same ERA5 reanalysis
    data through a faster, no-auth interface).
    """
    if config.has_cds():
        return _fetch_era5_via_cds(lats, lons)
    return _fetch_era5_via_openmeteo(lats, lons)


def _fetch_era5_via_openmeteo(lats, lons):
    params = {
        "latitude":   [round(x, 4) for x in lats],
        "longitude":  [round(x, 4) for x in lons],
        "daily":      ERA5_VARS,
        "start_date": ERA5_START,
        "end_date":   ERA5_END,
        "timezone":   "UTC",
    }
    try:
        r = requests.get("https://archive-api.open-meteo.com/v1/archive",
                         params=params, timeout=180)
        data = r.json()
        return data if isinstance(data, list) else [data]
    except Exception as e:
        print(f"    Open-Meteo ERA5 error: {e}")
    return [None] * len(lats)


def _fetch_era5_via_cds(lats, lons):
    """
    Download ERA5 monthly means for each point via the official CDS API.
    Returns a list of dicts matching the Open-Meteo format so the rest of
    train_country() doesn't need to change.
    """
    from data.cds_client import fetch_era5_monthly_point

    print(f"    Using CDS API (UID {config.CDS_UID}) for ERA5 data...")

    # Build month list 2000-01 to 2025-12
    months = [(y, m) for y in range(2000, 2026) for m in range(1, 13)]
    cds_vars = [
        "2m_temperature",
        "total_precipitation",
        "surface_solar_radiation_downwards",
        "potential_evaporation",
    ]

    results = []
    for lat, lon in zip(lats, lons):
        # Accumulate monthly means into the daily-like dict format
        monthly_temp  = {}
        monthly_prec  = {}
        monthly_ssrd  = {}
        monthly_pev   = {}

        for year, month in months:
            try:
                d = fetch_era5_monthly_point(
                    lat, lon, year, month, cds_vars,
                    uid=config.CDS_UID, key=config.CDS_API_KEY,
                )
                if d:
                    key = f"{year}-{month:02d}"
                    if "t2m"  in d: monthly_temp[key] = d["t2m"]  - 273.15   # K → °C
                    if "tp"   in d: monthly_prec[key] = d["tp"]   * 1000      # m → mm
                    if "ssrd" in d: monthly_ssrd[key] = d["ssrd"] / 3_600_000 # J/m² → MJ/m²
                    if "pev"  in d: monthly_pev[key]  = abs(d["pev"]) * 1000  # m → mm
            except Exception as e:
                print(f"      CDS point ({lat},{lon}) {year}-{month:02d}: {e}")

        # Package into format compatible with daily_to_monthly()
        # We emit one fake "daily" entry per month so the aggregation step works
        times, temp_vals, prec_vals, ssrd_vals, et0_vals = [], [], [], [], []
        for year, month in months:
            key = f"{year}-{month:02d}"
            day_str = f"{year}-{month:02d}-15"   # mid-month representative day
            times.append(day_str)
            temp_vals.append(monthly_temp.get(key))
            prec_vals.append(monthly_prec.get(key))
            ssrd_vals.append(monthly_ssrd.get(key))
            et0_vals.append(monthly_pev.get(key))

        results.append({
            "daily": {
                "time":                        times,
                "temperature_2m_max":          temp_vals,
                "precipitation_sum":           prec_vals,
                "shortwave_radiation_sum":     ssrd_vals,
                "et0_fao_evapotranspiration":  et0_vals,
            }
        })

    return results


def daily_to_monthly(times_str, values):
    """Aggregate daily series → dict {(year, month): mean}."""
    from collections import defaultdict
    buckets = defaultdict(list)
    for t_str, v in zip(times_str, values):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        d = date.fromisoformat(t_str)
        buckets[(d.year, d.month)].append(float(v))
    return {k: float(np.mean(vs)) for k, vs in buckets.items() if vs}


# ─────────────────────────── ML model ─────────────────────────────────────────

def design_matrix(month_dates):
    """
    7-feature design matrix for one time series:
      intercept | linear trend | quadratic trend |
      sin/cos annual | sin/cos semi-annual
    The quadratic captures accelerating climate change without overfitting
    (damped by the /300 divisor — produces ~0.3 unit swing over 25 years).
    """
    t = np.array([(d.year - 2000) + (d.month - 1) / 12.0 for d in month_dates])
    m = np.array([d.month for d in month_dates], dtype=float)
    return np.column_stack([
        np.ones(len(t)),
        t,
        t ** 2 / 300.0,
        np.sin(2 * np.pi * m / 12),
        np.cos(2 * np.pi * m / 12),
        np.sin(4 * np.pi * m / 12),
        np.cos(4 * np.pi * m / 12),
    ])


X_ALL = design_matrix(ALL_MONTHS)   # precompute once — shared by every fit


def fit_predict(monthly_dict):
    """
    Fit trend+seasonal model on historical monthly data and predict for ALL_MONTHS.
    Returns float32 array of length N_MONTHS.
    """
    if not monthly_dict:
        return np.zeros(N_MONTHS, dtype=np.float32)

    known   = sorted(monthly_dict.keys())
    dates_h = [date(y, m, 1) for y, m in known]
    vals_h  = np.array([monthly_dict[k] for k in known], dtype=float)

    nans = np.isnan(vals_h)
    if nans.all():
        return np.zeros(N_MONTHS, dtype=np.float32)
    if nans.any():
        vals_h[nans] = np.nanmean(vals_h)

    X_h = design_matrix(dates_h)
    try:
        coeffs, _, _, _ = np.linalg.lstsq(X_h, vals_h, rcond=None)
        return (X_ALL @ coeffs).astype(np.float32)
    except Exception:
        return np.full(N_MONTHS, float(np.nanmean(vals_h)), dtype=np.float32)


# ─────────────────────────── SoilGrids baseline ───────────────────────────────

def fetch_soilgrids_baseline(grid_pts):
    """Fetch pH/SOC/nitrogen from SoilGrids for each point. Returns list of 0-1 scores."""

    def one_point(lat, lon):
        params = {"lon": round(lon, 4), "lat": round(lat, 4),
                  "property": ["phh2o", "soc", "nitrogen"],
                  "depth": "0-5cm", "value": "mean"}
        try:
            r = requests.get("https://rest.isric.org/soilgrids/v2.0/properties/query",
                             params=params, timeout=15)
            if r.status_code != 200:
                return 0.5
            metrics = {}
            for layer in r.json().get("properties", {}).get("layers", []):
                v = layer["depths"][0]["values"]["mean"]
                if v is not None:
                    metrics[layer["name"]] = v
            scores = []
            if "phh2o" in metrics:
                ph = metrics["phh2o"]
                scores.append(1.0 if 60 <= ph <= 70
                               else 0.0 if ph < 40 or ph > 90
                               else max(0.0, 1.0 - abs(ph - 65) / 30.0))
            if "soc"      in metrics: scores.append(min(1.0, metrics["soc"]      / 300.0))
            if "nitrogen" in metrics: scores.append(min(1.0, metrics["nitrogen"] / 400.0))
            return float(np.mean(scores)) if scores else 0.5
        except Exception:
            return 0.5

    results = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(one_point, lat, lon): (lat, lon) for lat, lon in grid_pts}
        for f in as_completed(futs):
            pt = futs[f]
            try:
                results[pt] = f.result()
            except Exception:
                results[pt] = 0.5
    return [results.get(pt, 0.5) for pt in grid_pts]


# ─────────────────────────── Per-country pipeline ────────────────────────────

def train_country(code, name, geojson):
    """
    Full pipeline for one country:
      1. Generate grid
      2. Fetch ERA5 2000-2024 (one API call for all points)
      3. Fit model per point per variable
      4. Fetch SoilGrids baseline
      5. Return arrays (n_pts, N_MONTHS) for all three layers
    """
    grid = generate_grid(geojson)
    if not grid:
        print(f"    no grid points — skipping")
        return None

    n_pts = len(grid)
    lats  = [p[0] for p in grid]
    lons  = [p[1] for p in grid]
    print(f"    {n_pts} grid points — fetching ERA5...", flush=True)

    era5 = fetch_era5_batch(lats, lons)

    atm_vals = np.zeros((n_pts, N_MONTHS), dtype=np.float32)
    env_vals = np.zeros((n_pts, N_MONTHS), dtype=np.float32)

    for i, (lat, lon) in enumerate(grid):
        d = era5[i] if i < len(era5) else None
        if d is None or "daily" not in d:
            atm_vals[i] = 0.5
            env_vals[i] = 0.5
            continue

        times  = d["daily"]["time"]
        temp_m = daily_to_monthly(times, d["daily"].get("temperature_2m_max",         []))
        et0_m  = daily_to_monthly(times, d["daily"].get("et0_fao_evapotranspiration", []))
        prec_m = daily_to_monthly(times, d["daily"].get("precipitation_sum",          []))

        # ── Atmospheric: max temperature → normalise (−20 to 45 °C) → 0–1 ──
        temp_pred = fit_predict(temp_m)
        atm_vals[i] = np.clip((temp_pred + 20.0) / 65.0, 0, 1)

        # ── Environmental: water balance = precip − ET0
        #    Positive = wet/lush vegetation, negative = drought stress.
        #    ET0 alone is evaporative demand (high in hot summers), but
        #    only becomes actual ET when water is available.  Precip−ET0
        #    therefore acts as a direct soil-moisture / NDVI proxy.
        #    Normalise −10 to +10 mm/day balance → 0–1  (0.5 = neutral)
        wb_m = {k: prec_m.get(k, 0) - et0_m.get(k, 0) for k in set(prec_m) | set(et0_m)}
        wb_pred = fit_predict(wb_m)
        env_vals[i] = np.clip((wb_pred + 10.0) / 20.0, 0, 1)

    # ── Soil: SoilGrids static baseline modulated by water-balance trend ──
    print(f"    fetching SoilGrids baseline...", flush=True)
    baseline = np.array(fetch_soilgrids_baseline(grid), dtype=np.float32)

    # moisture deviation from neutral (0.5) drives soil quality change:
    # prolonged drought → lower SOC, lower score
    moisture_dev = env_vals - 0.5             # range −0.5 to +0.5
    soil_vals    = np.clip(
        baseline[:, np.newaxis] + 0.25 * moisture_dev, 0, 1
    ).astype(np.float32)

    return {
        "lats":          np.array(lats,     dtype=np.float32),
        "lons":          np.array(lons,     dtype=np.float32),
        "dates":         np.array([d.strftime("%Y-%m") for d in ALL_MONTHS]),
        "atmospheric":   atm_vals,
        "environmental": env_vals,
        "soil":          soil_vals,
    }


# ─────────────────────────── Entry point ─────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--countries", help="Comma-separated codes, e.g. HR,DE,FR")
    parser.add_argument("--resume", action="store_true",
                        help="Skip countries whose .npz already exists")
    args = parser.parse_args()

    os.makedirs(MODELS_DIR, exist_ok=True)

    targets = EUROPEAN_COUNTRIES
    if args.countries:
        wanted  = set(args.countries.upper().split(","))
        targets = [c for c in EUROPEAN_COUNTRIES if c["code"] in wanted]

    total  = len(targets)
    failed = []

    print(f"ESA Agriculture Advisor — Training pipeline")
    print(f"Countries : {total}")
    print(f"Training  : 2000-01 → 2025-12  (actual ERA5 data)")
    print(f"Prediction: 2026-01 → 2050-12  ({N_MONTHS} months total in model)")
    print(f"Models dir: {os.path.abspath(MODELS_DIR)}\n")

    t_start = time.time()

    for idx, country in enumerate(targets, 1):
        code = country["code"]
        name = country["name"]
        out  = os.path.join(MODELS_DIR, f"{code}.npz")

        prefix = f"[{idx:02d}/{total}] {name} ({code})"

        if args.resume and os.path.exists(out):
            print(f"{prefix} — already trained, skipping")
            continue

        print(f"{prefix}")

        # Boundary — cache to disk so reruns don't hammer Nominatim
        bnd_path = os.path.join(MODELS_DIR, f"{code}_boundary.json")
        if os.path.exists(bnd_path):
            with open(bnd_path) as f:
                geojson = json.load(f)
        else:
            time.sleep(1.1)     # Nominatim: max 1 req/s
            geojson = fetch_boundary(name)
            if geojson:
                with open(bnd_path, "w") as f:
                    json.dump(geojson, f)

        if not geojson:
            print(f"    could not fetch boundary — skipping")
            failed.append(code)
            continue

        try:
            result = train_country(code, name, geojson)
            if result is None:
                failed.append(code)
                continue

            np.savez_compressed(out, **result)
            mb = os.path.getsize(out) / 1_048_576
            print(f"    saved {out}  ({mb:.1f} MB, "
                  f"{result['atmospheric'].shape[0]} points × {N_MONTHS} months)")
        except Exception as e:
            import traceback
            print(f"    ERROR: {e}")
            traceback.print_exc()
            failed.append(code)

    elapsed = time.time() - t_start
    ok = total - len(failed)
    print(f"\n{'='*60}")
    print(f"Finished in {elapsed/60:.1f} min — {ok}/{total} countries trained successfully.")
    if failed:
        print(f"Failed: {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
