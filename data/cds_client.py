"""
Copernicus Climate / Atmosphere Data Store client.

Used by train.py for bulk historical downloads (ERA5 + CAMS).
Not used for real-time requests — CDS/ADS jobs are queued and can
take minutes to hours; Open-Meteo is used as the fast fallback in app.py.

Requires:  pip install cdsapi xarray netcdf4
Docs:      https://cds.climate.copernicus.eu/api-how-to

Setup
─────
Either set environment variables CDS_UID + CDS_API_KEY, or write
~/.cdsapirc:

    url: https://cds.climate.copernicus.eu/api/v2
    key: <UID>:<API-KEY>
    verify: 1
"""

from __future__ import annotations
import os
import tempfile
from datetime import date
from typing import Dict, List, Optional

import numpy as np


# ── ERA5 Single-Levels ────────────────────────────────────────────────────────

ERA5_VARIABLE_MAP = {
    # CDS name                           → short name in NetCDF
    "2m_temperature":                       "t2m",
    "total_precipitation":                  "tp",
    "surface_solar_radiation_downwards":    "ssrd",
    "potential_evaporation":                "pev",
    "2m_dewpoint_temperature":              "d2m",
}

ERA5_LAND_VARIABLE_MAP = {
    "volumetric_soil_water_layer_1":        "swvl1",  # 0–7 cm soil moisture
}


def _cds_client(url: str, uid: str, key: str):
    """Build a cdsapi.Client from explicit credentials or ~/.cdsapirc."""
    import cdsapi
    if uid and key:
        return cdsapi.Client(url=url, key=f"{uid}:{key}", verify=True, quiet=True)
    return cdsapi.Client(url=url, quiet=True)   # falls back to ~/.cdsapirc


def fetch_era5_monthly_point(
    lat: float,
    lon: float,
    year: int,
    month: int,
    variables: List[str],
    uid: str = "",
    key: str = "",
    cds_url: str = "https://cds.climate.copernicus.eu/api/v2",
) -> Dict[str, float]:
    """
    Download a tiny ERA5 bounding box around (lat, lon) for one month,
    then extract the nearest-grid-point monthly mean for each variable.

    Returns dict {variable_short_name: monthly_mean_value}.
    Raises on download failure.
    """
    import xarray as xr

    # 0.5° buffer around the point
    area = [lat + 0.5, lon - 0.5, lat - 0.5, lon + 0.5]   # N W S E
    days = [f"{d:02d}" for d in range(1, 32)]
    times = ["00:00", "06:00", "12:00", "18:00"]

    c = _cds_client(cds_url, uid, key)

    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as tmp:
        path = tmp.name

    try:
        c.retrieve(
            "reanalysis-era5-single-levels",
            {
                "product_type": "reanalysis",
                "variable":     variables,
                "year":         str(year),
                "month":        f"{month:02d}",
                "day":          days,
                "time":         times,
                "area":         area,
                "format":       "netcdf",
            },
            path,
        )

        ds     = xr.open_dataset(path)
        result = {}
        for var_long, short in ERA5_VARIABLE_MAP.items():
            if var_long in variables and short in ds:
                result[short] = float(
                    ds[short].sel(
                        latitude=lat, longitude=lon, method="nearest"
                    ).mean().values
                )
        ds.close()
        return result

    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def fetch_era5_land_soil_moisture(
    lat: float,
    lon: float,
    year: int,
    month: int,
    uid: str = "",
    key: str = "",
    cds_url: str = "https://cds.climate.copernicus.eu/api/v2",
) -> Optional[float]:
    """
    Download ERA5-Land volumetric soil water (layer 1, 0–7 cm) for one point/month.
    Returns monthly mean m³/m³, or None on error.
    """
    import xarray as xr

    area = [lat + 0.5, lon - 0.5, lat - 0.5, lon + 0.5]
    c    = _cds_client(cds_url, uid, key)

    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as tmp:
        path = tmp.name

    try:
        c.retrieve(
            "reanalysis-era5-land",
            {
                "variable": ["volumetric_soil_water_layer_1"],
                "year":     str(year),
                "month":    f"{month:02d}",
                "day":      ["01", "10", "20"],   # sparse to keep download small
                "time":     ["12:00"],
                "area":     area,
                "format":   "netcdf",
            },
            path,
        )
        ds  = xr.open_dataset(path)
        val = float(
            ds["swvl1"].sel(
                latitude=lat, longitude=lon, method="nearest"
            ).mean().values
        )
        ds.close()
        return val
    except Exception as e:
        print(f"  ERA5-Land soil moisture error ({lat},{lon} {year}-{month:02d}): {e}")
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# ── CAMS Air Quality (ADS) ────────────────────────────────────────────────────

CAMS_VARIABLE_MAP = {
    "nitrogen_dioxide":          "no2",
    "particulate_matter_2.5um":  "pm2p5",
    "particulate_matter_10um":   "pm10",
    "ozone":                     "go3",
}


def fetch_cams_monthly_point(
    lat: float,
    lon: float,
    year: int,
    month: int,
    variables: Optional[List[str]] = None,
    uid: str = "",
    key: str = "",
    ads_url: str = "https://ads.atmosphere.copernicus.eu/api/v2",
) -> Dict[str, float]:
    """
    Download CAMS European air quality reanalysis for one point/month.
    Returns dict {short_name: monthly_mean_μg_m³}.
    """
    import xarray as xr

    if variables is None:
        variables = list(CAMS_VARIABLE_MAP.keys())

    area = [lat + 0.5, lon - 0.5, lat - 0.5, lon + 0.5]
    c    = _cds_client(ads_url, uid, key)

    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as tmp:
        path = tmp.name

    try:
        c.retrieve(
            "cams-europe-air-quality-reanalyses",
            {
                "variable":    variables,
                "model":       "ensemble",
                "level":       "surface",
                "type":        "analysis",
                "year":        str(year),
                "month":       f"{month:02d}",
                "format":      "netcdf",
                "area":        area,
            },
            path,
        )
        ds     = xr.open_dataset(path)
        result = {}
        for long_name, short in CAMS_VARIABLE_MAP.items():
            if long_name in variables:
                candidates = [v for v in ds.data_vars if short in v.lower()]
                if candidates:
                    result[short] = float(
                        ds[candidates[0]].sel(
                            latitude=lat, longitude=lon, method="nearest"
                        ).mean().values
                    )
        ds.close()
        return result
    except Exception as e:
        print(f"  CAMS error ({lat},{lon} {year}-{month:02d}): {e}")
        return {}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
