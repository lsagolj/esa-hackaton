Currently we have these heat maps with grids displaying importance of one of the 3 factors we value:

1. Atmospheric State (Meteorology) -> heat map based on temperature, humidity, solar irradiance
2. Environmental Health (Observational Metrics) -> heat map of NVDI, air quality, emissions
3. Soil quality -> heat map of Soil Organic Matter (SOM) / Carbon Content, NDVI (Vegetation Health), Soil pH

This is good!

Now i would like for you to implement a feature in this application to add a score for each grid element in a heat map. So based on, for example, Soil quality map,
we want that for a selected grid element on the heat map (you select it with mouse) it would display these parameters in the sidebar:
- for each parameter used to generate a toggled heat map it would display its average value for the selected grid. So for example:
    - I select a quadrant in "Istra" for Republic of Crotaia and in the sidebar it would display me average  Carbon Content, average NDVI (if theres mamny parameters fodler them)
- It would generate a SCORE that would score from 1-10 score that describes the quality of soil in this quadrant
