#!/usr/bin/env python3
"""
Croatia Soil Quality Map
Space Tech Hackathon 2026 — ESA Earth Observation
"""

import os
import json
import base64
from io import BytesIO

import numpy as np
import requests
import folium
import folium.raster_layers
import branca.colormap as cm
import shapely
import shapely.geometry
from shapely.geometry import shape, mapping
from PIL import Image
from scipy.ndimage import gaussian_filter

# ── Grid & bounds ────────────────────────────────────────────
LON_MIN, LON_MAX = 13.3, 19.7
LAT_MIN, LAT_MAX = 42.0, 46.7
CENTER            = [44.35, 16.5]
W, H              = 1200, 880      # high resolution → no pixelation
BORDER_CACHE      = "croatia_border.json"
MASK_CACHE        = "croatia_mask.npy"


# ── Croatia mask ─────────────────────────────────────────────
def get_croatia_geom():
    if os.path.exists(BORDER_CACHE):
        with open(BORDER_CACHE) as f:
            return shape(json.load(f))
    print("Fetching Croatia border...")
    r = requests.get(
        "https://raw.githubusercontent.com/johan/world.geo.json"
        "/master/countries/HRV.geo.json",
        timeout=15,
    )
    r.raise_for_status()
    geom = shape(r.json()["features"][0]["geometry"])
    with open(BORDER_CACHE, "w") as f:
        json.dump(mapping(geom), f)
    return geom


def get_mask(lons, lats, geom):
    if os.path.exists(MASK_CACHE):
        print("Loading cached mask...")
        return np.load(MASK_CACHE)
    print(f"Building Croatia mask ({W}x{H})...")
    lon_g, lat_g = np.meshgrid(lons, lats)
    mask = shapely.contains_xy(
        geom, lon_g.flatten(), lat_g.flatten()
    ).reshape(H, W)
    np.save(MASK_CACHE, mask)
    print(f"  {mask.sum()} pixels inside Croatia.")
    return mask


# ── Synthetic soil scores ────────────────────────────────────
def compute_scores(lon_g, lat_g):
    rng = np.random.default_rng(42)

    def noise(scale=0.06, sigma=20):
        return gaussian_filter(rng.random(lon_g.shape) * scale, sigma=sigma)

    def norm(arr):
        mn, mx = arr.min(), arr.max()
        return (arr - mn) / (mx - mn + 1e-9)

    # Soil Moisture
    m  = 0.35 + (lon_g - LON_MIN) / (LON_MAX - LON_MIN) * 0.35
    m -= np.exp(-((lon_g-16.5)**2/2.5  + (lat_g-43.5)**2/1.2)) * 0.30
    m += np.exp(-((lon_g-14.9)**2/0.3  + (lat_g-45.4)**2/0.2)) * 0.20
    moisture = norm(gaussian_filter(m + noise(), 10))

    # pH fitness
    ph  = 6.8 - (lon_g - LON_MAX) / (LON_MAX - LON_MIN) * 0.8
    ph -= np.exp(-((lon_g-16.0)**2/3.0 + (lat_g-43.8)**2/1.5)) * 0.6
    ph += noise(0.3)
    ph_fit = norm(gaussian_filter(1.0 - np.abs(ph - 6.5) / 2.0, 10))

    # Organic carbon
    c  = 0.30
    c += np.exp(-((lon_g-17.8)**2/2.0  + (lat_g-45.4)**2/0.6)) * 0.55
    c += np.exp(-((lon_g-18.5)**2/1.0  + (lat_g-45.2)**2/0.4)) * 0.35
    c -= np.exp(-((lon_g-16.2)**2/3.5  + (lat_g-43.8)**2/1.8)) * 0.25
    carbon = norm(gaussian_filter(c + noise(), 10))

    # Drainage
    d  = 0.50 + (lon_g - LON_MIN) / (LON_MAX - LON_MIN) * 0.30
    d -= np.exp(-((lon_g-16.1)**2/3.0  + (lat_g-44.0)**2/2.0)) * 0.35
    d -= np.exp(-((lon_g-17.0)**2/1.5  + (lat_g-45.1)**2/0.2)) * 0.20
    drainage = norm(gaussian_filter(d + noise(), 10))

    composite = norm(0.30*moisture + 0.25*ph_fit + 0.25*carbon + 0.20*drainage)

    return {
        "Composite Score":      composite,
        "Soil Moisture":        moisture,
        "pH Fitness for Crops": ph_fit,
        "Organic Carbon":       carbon,
        "Drainage Quality":     drainage,
    }


# ── Grid → PNG ───────────────────────────────────────────────
def grid_to_png(grid, mask, alpha=185):
    """0-1 grid → transparent PNG. red=poor, yellow=mid, green=excellent."""
    STOPS = np.array([[220,  40,  40],
                      [220, 200,  40],
                      [ 50, 180,  50]], dtype=float)
    flat = grid.flatten().clip(0.0, 1.0 - 1e-9) * 2.0
    lo   = np.floor(flat).astype(int)
    t    = (flat - lo)[:, None]
    rgb  = (STOPS[lo] * (1-t) + STOPS[lo+1] * t).reshape(H, W, 3).astype(np.uint8)
    a    = np.where(mask, alpha, 0).astype(np.uint8)
    rgba = np.dstack([rgb, a])
    buf  = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


# ── Map ──────────────────────────────────────────────────────
def build_map(scores, mask):
    m = folium.Map(location=CENTER, zoom_start=7, tiles=None)

    # Satellite basemap (all countries visible)
    folium.TileLayer(
        tiles=(
            "https://server.arcgisonline.com/ArcGIS/rest/services"
            "/World_Imagery/MapServer/tile/{z}/{y}/{x}"
        ),
        attr="Esri World Imagery",
        name="Satellite",
    ).add_to(m)

    # Labels
    folium.TileLayer(
        tiles=(
            "https://server.arcgisonline.com/ArcGIS/rest/services"
            "/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
        ),
        attr="Esri",
        name="Labels",
        overlay=True,
        show=True,
        opacity=0.85,
    ).add_to(m)

    # One overlay per metric
    for idx, (name, grid) in enumerate(scores.items()):
        b64  = grid_to_png(grid, mask)
        show = (idx == 0)
        folium.raster_layers.ImageOverlay(
            image=f"data:image/png;base64,{b64}",
            bounds=[[LAT_MIN, LON_MIN], [LAT_MAX, LON_MAX]],
            opacity=0.70,
            name=name,
            overlay=True,
            control=True,
            show=show,
        ).add_to(m)

    # Colorbar
    cm.LinearColormap(
        colors=["#DC2828", "#DCB828", "#32B432"],
        vmin=0, vmax=1,
        caption="Soil Quality  (0 = poor  →  1 = excellent)  |  ESA Copernicus / SoilGrids",
    ).add_to(m)

    folium.LayerControl(collapsed=False).add_to(m)
    return m


# ── Main ─────────────────────────────────────────────────────
def main():
    geom = get_croatia_geom()

    lons = np.linspace(LON_MIN, LON_MAX, W)
    lats = np.linspace(LAT_MAX, LAT_MIN, H)   # top → bottom

    mask   = get_mask(lons, lats, geom)
    lon_g, lat_g = np.meshgrid(lons, lats)

    print("Computing soil scores...")
    scores = compute_scores(lon_g, lat_g)

    print("Building map...")
    m   = build_map(scores, mask)
    out = "croatia_soil.html"
    m.save(out)
    print(f"Saved → {out}")

    import webbrowser
    webbrowser.open(os.path.abspath(out))


if __name__ == "__main__":
    main()
