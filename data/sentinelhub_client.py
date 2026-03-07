"""
Sentinel Hub client — real Sentinel-2 NDVI and Soil Water Index.

Requires:  pip install sentinelhub
Account:   https://shapps.dataspace.copernicus.eu  (free tier: 30 000 PU/month)

What we fetch
─────────────
• NDVI  — (B08 NIR − B04 Red) / (B08 + B04)  from Sentinel-2 L2A
          10 m native resolution, resampled to requested pixel size.
          Cloud-masked using the scene classification layer (SCL).
          Mosaicked over a ±15-day window for best coverage.

• SWI   — Soil Water Index T=10 days from the Copernicus Global Land
          Service, served via Sentinel Hub's Byoc/third-party dataset.
          ~1 km resolution.  If the dataset is not available in your
          Sentinel Hub subscription it falls back to None.
"""

from __future__ import annotations
import numpy as np
from typing import Optional, Tuple


# Evalscript: returns a single FLOAT32 band — cloud-masked NDVI.
# Pixels where SCL marks cloud/shadow/saturated are set to NaN.
_EVALSCRIPT_NDVI = """
//VERSION=3
function setup() {
    return {
        input:  [{ bands: ["B04", "B08", "SCL"], units: "DN" }],
        output: { bands: 1, sampleType: "FLOAT32" }
    };
}
function evaluatePixel(sample) {
    // Scene Classification Layer masks
    // 0=no data, 1=saturated, 2=dark, 3=shadow, 8=cloud_med, 9=cloud_high, 10=cirrus
    var bad = [0, 1, 2, 3, 8, 9, 10];
    for (var i = 0; i < bad.length; i++) {
        if (sample.SCL === bad[i]) return [NaN];
    }
    var denom = sample.B08 + sample.B04;
    if (denom === 0) return [NaN];
    return [(sample.B08 - sample.B04) / denom];
}
"""

# Evalscript for Soil Water Index — expects SWI collection in your account.
_EVALSCRIPT_SWI = """
//VERSION=3
function setup() {
    return {
        input:  [{ bands: ["SWI_010"], units: "DN" }],
        output: { bands: 1, sampleType: "FLOAT32" }
    };
}
function evaluatePixel(sample) {
    // SWI stored as uint8 0-100 with 255=no-data, scale factor 0.5
    if (sample.SWI_010 === 255) return [NaN];
    return [sample.SWI_010 / 100.0];   // normalise to 0-1
}
"""


def _make_sh_config(client_id: str, client_secret: str):
    from sentinelhub import SHConfig
    cfg = SHConfig()
    cfg.sh_client_id     = client_id
    cfg.sh_client_secret = client_secret
    # Copernicus Data Space endpoint (free tier)
    cfg.sh_base_url      = "https://sh.dataspace.copernicus.eu"
    cfg.sh_token_url     = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    return cfg


def _time_window(date_str: str, half_days: int = 15) -> Tuple[str, str]:
    """Return (start, end) strings centred on date_str."""
    from datetime import date, timedelta
    d   = date.fromisoformat(date_str)
    lo  = (d - timedelta(days=half_days)).isoformat()
    hi  = (d + timedelta(days=half_days)).isoformat()
    return lo, hi


def get_ndvi_raster(
    bbox_wgs84: Tuple[float, float, float, float],
    date_str: str,
    width: int,
    height: int,
    client_id: str,
    client_secret: str,
) -> Optional[np.ndarray]:
    """
    Fetch a cloud-masked NDVI raster from Sentinel-2 L2A.

    Parameters
    ----------
    bbox_wgs84  : (west, south, east, north) in decimal degrees
    date_str    : ISO date "YYYY-MM-DD" — centre of a ±15-day search window
    width/height: output pixel dimensions
    client_id / client_secret : Sentinel Hub OAuth credentials

    Returns
    -------
    np.ndarray of shape (height, width), values in [-1, 1], NaN where cloudy.
    Returns None on error or no data.
    """
    try:
        from sentinelhub import (
            BBox, CRS, SentinelHubRequest, DataCollection, MimeType
        )
    except ImportError:
        print("sentinelhub not installed — run: pip install sentinelhub")
        return None

    try:
        cfg  = _make_sh_config(client_id, client_secret)
        bbox = BBox(bbox=bbox_wgs84, crs=CRS.WGS84)
        t0, t1 = _time_window(date_str, half_days=15)

        req  = SentinelHubRequest(
            evalscript=_EVALSCRIPT_NDVI,
            input_data=[
                SentinelHubRequest.input_data(
                    data_collection=DataCollection.SENTINEL2_L2A.define_from(
                        "SENTINEL2_L2A",
                        service_url=cfg.sh_base_url,
                    ),
                    time_interval=(t0, t1),
                    mosaicking_order="leastCC",   # pick least-cloudy scenes
                )
            ],
            responses=[SentinelHubRequest.output_response("default", MimeType.TIFF)],
            bbox=bbox,
            size=(width, height),
            config=cfg,
        )

        data = req.get_data()
        if not data or data[0] is None:
            return None

        arr = data[0][:, :, 0].astype(np.float32)
        arr[arr == 0] = np.nan   # sentinel for no-data pixels
        return arr

    except Exception as e:
        print(f"Sentinel Hub NDVI error: {e}")
        return None


def get_swi_raster(
    bbox_wgs84: Tuple[float, float, float, float],
    date_str: str,
    width: int,
    height: int,
    client_id: str,
    client_secret: str,
    swi_collection_id: str = "",
) -> Optional[np.ndarray]:
    """
    Fetch Soil Water Index (T=10 days) raster.

    SWI is served as a Bring-Your-Own-Collection (BYOC) in Sentinel Hub.
    If swi_collection_id is empty or the collection is unavailable, returns None
    and the caller should fall back to ERA5-Land soil moisture.

    Returns
    -------
    np.ndarray shape (height, width), values in [0, 1], or None.
    """
    if not swi_collection_id:
        return None

    try:
        from sentinelhub import (
            BBox, CRS, SentinelHubRequest, DataCollection, MimeType
        )
    except ImportError:
        return None

    try:
        cfg  = _make_sh_config(client_id, client_secret)
        bbox = BBox(bbox=bbox_wgs84, crs=CRS.WGS84)
        t0, t1 = _time_window(date_str, half_days=5)

        swi_collection = DataCollection.define_byoc(swi_collection_id)
        req = SentinelHubRequest(
            evalscript=_EVALSCRIPT_SWI,
            input_data=[
                SentinelHubRequest.input_data(
                    data_collection=swi_collection,
                    time_interval=(t0, t1),
                )
            ],
            responses=[SentinelHubRequest.output_response("default", MimeType.TIFF)],
            bbox=bbox,
            size=(width, height),
            config=cfg,
        )

        data = req.get_data()
        if not data or data[0] is None:
            return None

        arr = data[0][:, :, 0].astype(np.float32)
        arr[arr < 0] = np.nan
        return arr

    except Exception as e:
        print(f"Sentinel Hub SWI error: {e}")
        return None


def ndvi_fill_nan(arr: np.ndarray) -> np.ndarray:
    """
    Fill NaN (cloud/shadow) pixels using nearest-neighbour interpolation.
    Applied before colourising so gaps don't appear as holes in the heatmap.
    """
    from scipy.ndimage import distance_transform_edt
    nan_mask = np.isnan(arr)
    if not nan_mask.any():
        return arr
    filled = arr.copy()
    _, nearest_idx = distance_transform_edt(nan_mask, return_indices=True)
    filled[nan_mask] = arr[tuple(nearest_idx[:, nan_mask])]
    return filled
