Implement a new feature in the application that would enable a simple heat map (that would awlays be toggleable so it does not need to be specificaly enabled in SCREEN2)
that would show prices of land (you can also add a timeline like in other heat map options so you can see where the prices are heading).

It does not need to feature a score, but when a quadrant is selected it should display domekoind of an average price for a m^2 of land in that area.

This would enable the user to quickly toggle a heat map for current land prices if he finds a quadrant that has quality soil for example and a good score

## Data source:

Eurostat has a free API!

Dataset page: https://ec.europa.eu/eurostat/databrowser/view/apri_lprc/default/table
Docs: https://ec.europa.eu/eurostat/web/json-and-unicode-web-services

Example request: https://ec.europa.eu/eurostat/api/discover?dataset=apri_lprc
Excample query: https://ec.europa.eu/eurostat/api/discover/apri_lprc

Example result: Croatia farmland price = €7,000 / hectare → €0.70 / m²
