# Data sources for each heatmap

## Heatmap 1 — Atmospheric State (Meteorology)

Use ERA5 Reanalysis

**Source**: Copernicus Climate Change Service (via Climate Data Store)

**Data available**:
- temperature
- humidity
- wind
- solar radiation
- precipitation

API: from https://cds.climate.copernicus.eu/api-how-to
Step-by-step
1. Create an account
2. Get your API key
3. Install the client
https://cds.climate.copernicus.eu/api-how-to#install-the-cds-api-key

## Heatmap 2 — Environmental Health (Observational Metrics)

**NVDI Source**: Copernicus Land Monitoring Service (derived from Sentinel-2)

NDVI products exist already processed

SentinelHub API: https://docs.sentinel-hub.com/api/latest/

example of NVDI API key request:

from sentinelhub import SHConfig

config = SHConfig()
config.sh_client_id = "CLIENT_ID"
config.sh_client_secret = "CLIENT_SECRET"


**Air Quality Source**: Copernicus Atmosphere Monitoring Service

Datasets:
- NO₂
- PM2.5
- PM10
- Ozone
- Aerosol Optical Depth

API is available! (https://atmosphere.copernicus.eu/)
API access via Atmosphere Data Store
Docs: https://ads.atmosphere.copernicus.eu/api-how-to (pip install cdsapi)

**Emissions Source**: Use CAMS emission inventories.

Same ADS API key as above.
Docs: https://ads.atmosphere.copernicus.eu/datasets/cams-global-emission-inventories

## Heatmap 3 — Soil Quality

**Soil data Source**: SoilGrids

Data includes:
- soil organic carbon
- pH
- nitrogen
- clay/sand
- cation exchange capacity

API: https://rest.isric.org/soilgrids/v2.0/

**Soil Moisture (important addition)**

Use: Dataset Copernicus Soil Water Index
Dataset: Copernicus Soil Water Index

| Feature                     | Dataset        | API             |
| --------------------------- | -------------- | --------------- |
| Temperature / precipitation | ERA5           | CDS API         |
| Solar radiation             | ERA5           | CDS API         |
| NDVI                        | Sentinel-2     | SentinelHub API |
| Air quality                 | CAMS           | ADS API         |
| Emissions                   | CAMS inventory | ADS API         |
| Soil chemistry              | SoilGrids      | REST API        |
| Soil moisture               | SWI            | SentinelHub     |

