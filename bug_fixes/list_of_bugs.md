# This is the current list of bugs:

1. In the heat maps, there are no quadrants. We wanted to heat maps divided into quadrants (quadratic shape). You determine the density of these quadrants. The core 
    idea behind the feature is written in `features/GRID_SCORE.md`. The problem is that it seems that the feature was not implemented at all

2. The application is not getting the data from eurostat database for land prices. We cant generate land prices for a lot of countries and like the previous bug description lists,
    it does not have quadrants (selectable quadrants with average prices displayed). Maybe there is a better place to gather land price data...

3. For each heat map we need are scrollable timeline to be between these lines:
    oldest possible: year 2000
    maximum prediction step for future: year 2050

