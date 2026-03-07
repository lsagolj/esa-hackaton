"""
Credential loading for ESA Agriculture Advisor.

Copy .env.example to .env and fill in your keys, or export them as shell
environment variables before starting the app / running train.py.
"""

import os

# Load .env file if present (requires python-dotenv, silently skipped otherwise)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


# ── Copernicus CDS (ERA5 reanalysis) ──────────────────────────────────────────
CDS_UID     = os.environ.get("CDS_UID", "")
CDS_API_KEY = os.environ.get("CDS_API_KEY", "")
CDS_URL     = "https://cds.climate.copernicus.eu/api/v2"

# ── Copernicus ADS (CAMS atmosphere / air quality) ────────────────────────────
ADS_UID     = os.environ.get("ADS_UID", "")
ADS_API_KEY = os.environ.get("ADS_API_KEY", "")
ADS_URL     = "https://ads.atmosphere.copernicus.eu/api/v2"

# ── Sentinel Hub (Sentinel-2 NDVI + Soil Water Index) ────────────────────────
SH_CLIENT_ID     = os.environ.get("SH_CLIENT_ID", "")
SH_CLIENT_SECRET = os.environ.get("SH_CLIENT_SECRET", "")


def has_cds():
    return bool(CDS_UID and CDS_API_KEY)

def has_ads():
    return bool(ADS_UID and ADS_API_KEY)

def has_sentinelhub():
    return bool(SH_CLIENT_ID and SH_CLIENT_SECRET)


def print_status():
    ok  = "\033[32m✓\033[0m"
    mis = "\033[33m✗\033[0m"
    print("Data source credentials:")
    print(f"  {ok if has_cds()         else mis}  CDS (ERA5)         — {'configured' if has_cds()         else 'missing → using Open-Meteo fallback'}")
    print(f"  {ok if has_ads()         else mis}  ADS (CAMS)         — {'configured' if has_ads()         else 'missing → using Open-Meteo AQ fallback'}")
    print(f"  {ok if has_sentinelhub() else mis}  Sentinel Hub (NDVI)— {'configured' if has_sentinelhub() else 'missing → NDVI unavailable'}")
