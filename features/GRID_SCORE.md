Currently we have these heat maps with grids displaying importance of one of the 3 factors we value:

1. Atmospheric State (Meteorology) -> heat map based on temperature, humidity, solar irradiance
2. Environmental Health (Observational Metrics) -> heat map of NVDI, air quality, emissions
3. Soil quality -> heat map of Soil Organic Matter (SOM) / Carbon Content, NDVI (Vegetation Health), Soil pH

This is good!

Now i would like for you to implement a feature in this application to add a score for each grid element in a heat map (each grid element is a quadrant). When you click
a quadrant it should display in the side menu more information. Based on heat maps it should show:

1. Atmospheric State (Meteorology): - average temperature in quadrant
                                    - average humidity
                                    - solar irradiance
                                    - score based from 1-10 that says the quality of quadrant based on these parameters

2. Environmental Health (Observational Metrics): - average NVDI (add a small toggleable note u can open in which u describe how it is calculated)
                                                 - average air quality factor (add a small toggleable note u can open in which u describe how it is calculated)
                                                 - average emissions (add a small toggleable note u can open in which u describe how it is calculated)

3. Soil quality: - Soil Organic Matter (SOM) (just describe the basic constitution of soil organic matter mix)
                 - average Carbon Content (add a small toggleable note u can open in which u describe how it is calculated)
                 - average Soil pH 
                 - average NVDI (add a small toggleable note u can open in which u describe how it is calculated)

Also implement it for mandatory land prices heat map.


**IMPORTANT**: when i say `averge` value i mean a `yearly average value` (if it is a parameter that is static, just show average dont take a time period)
