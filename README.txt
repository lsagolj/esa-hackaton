# Soil quality and Agriculture Advisor

Combine multiple ESA satellite datasets to estimate quality of the soil, environmental conditions that affect crops and potential for certain crops. This application would
give the user ability to gauge the quality of the terrain in his country and potential for agriculture.

If you have some interasting ideas or features to add you are free to suggest...

## Main goal of the application:

**The goal is to make a web app**

Starting screen of the application would be **minimalistic**. Black screen with a dropdwon/search bar where you would define which country you want to analyse for
agricultural potential. Dropdown would provide you with all the countries in the continent of Europe. Once a country has been picked you would move on to the next screen
which would provide the user with a couple of options based on which the appllication would generate required heat maps for the final screen. Options would be:

### Screen 1

Starting screen of the application would be **minimalistic**. Black screen with 2 options of selecting a country you want to analyze:
1. dropdwon menu with all the countries available
2. search bar where you can input a string and then the dropdown menu would suggest a country from its database 

Only countires from the continent of Europe would be available.

Once the country has been selected, user can move on to the next screen by pressing enter or clicking somekind of "pick" button in GUI


### Screen 2

You would have a sidebar that would specify what heat maps need to be generated for the next screen. Each heat map generated would need to be able to be toggled 
on the next screen (only one can be toggled at a time)
Options for the user on the 2. screen:
    1. Atmospheric State (Meteorology) -> heat map based on temperature, humidity, solar irradiance
    2. Environmental Health (Observational Metrics) -> heat map of NVDI, air quality, emissions
    3. Soil quality -> heat map of Soil Organic Matter (SOM) / Carbon Content, NDVI (Vegetation Health), Soil pH

### Screen 3

Geographical map of the selected country that would be coverd with a currently active heat map. There would be a small sidebar where the user can click betweeen
(specify which heat map he wants to display) based on what heat maps he selected for generation on the previous screen (only those are available because those have been
calculated).

Bottom of the map would feature a slidebar which would affect the timeline you are observing
1. history -> you could slide back to the oldest date available for that heat map
2. present
3. prediction which would be generated with ML (you suggest the max prediction period you could select for ex. 5 years)

## Data we would use:

### Sentinel-1 (MOISTURE)

Sentinel-1 provides all-weather, day and night radar imagery for land and ocean services

**We can calculate**:
- soil moisture
- flooded fields
- irrigation patterns
- soil roughness

### Sentinel-2 (IMAGERY)

Sentinel-2 provides high-resolution optical imagery for land services.
**Provides**: imagery of vegetation, soil and water cover, inland waterways

**We can calculate**:
- Visible (RGB)
- Near infrared (NIR)
- Shortwave infrared (SWIR)

**Result**: `NVDI` (**Normalized Difference Vegetation Index**)
**Resolution**: ~10m

`NVDI` - tells you vegetation health, photosynthesis activity, crop stress, drought effects, plant growth cycles

### Sentinel-3 (SURFACE TEMPERATURE)

Sentinel-3 provides high-accuracy optical, radar and altimetry data for marine and land services.
**Provides**: sea-surface topography, sea- and land-surface temperature, ocean colour and land colour with high-end accuracy and reliability.

**We can calculate**:
- land surface temperature
- sea surface temperature
- thermal radiation

**Result**: heat stress on crops, frost detection, climate trends
**Resolution**: ~1km

### SoilGrids - Global gridded soil information

It is a system for global digital soil mapping
The properties available are pH, soil organic carbon content, bulk density, coarse fragments content, sand content, silt content, clay content, cation exchange capacity (CEC), total nitrogen as well as soil organic carbon density and soil organic carbon stock

**Result**: wuality of the soil on a specific quadrant of a grid map 

### Copernicus Climate Data Store

This is processed data from ESA various missions (including Copernicus satelites) that we would primarily use for our application

It combines: Satellites + weather stations + ships + physics models

**1. Climate Data Store (CDS) – Climate Change Service**
It provides us with:
- seasonal forecast
- Climate Projections
- Global & Regional Reanalyses

**2. Atmosphere Data Store (ADS) – Atmosphere Monitoring Service**
It provides us with:
- Air Quality Forecasts
- Atmospheric Composition
- Solar Radiation
- Emission & Surface fluxes

**3. CEMS Early Warning Data Store (EWDS) – Emergency Management Service**
- potential for future floods
- potential for future wildfires
