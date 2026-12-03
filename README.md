# Pollu-Map · Almaty

**Live site:** https://yeratok.github.io/Pollu-Map-v3/

Pollu-Map shows real PM2.5 readings from about 140 low-cost sensors in Almaty, estimates the air between sensors, and forecasts the next 24 hours. Every estimate and forecast comes with its **measured error**, so you can see how far to trust it.

## What it does

- **Map:** each sensor's latest reading, colored by the US EPA PM2.5 categories.
- **Estimates between sensors:** a distance-weighted average of the 5 nearest sensors. Shading is faded 2–5 km from a sensor and left blank beyond 5 km.
- **Air near you:** tap the map or share your location to get an estimate, its typical error and the nearest sensor.
- **24-hour forecast:** for the city and for individual sensors.
- **Accuracy tests:** published on the page and recalculated every day.

## How accuracy is tested

**Estimates:** each sensor is hidden in turn and estimated from the others, over the last 30 days. In the first run (data to 30 Nov 2026), the method used on the map had a typical error of about 5 µg/m³, compared with 7 for copying the nearest sensor and 11 for the city median. The error grows with distance from the nearest sensor.

**Forecast:** a regression model trained on past readings and time of day is tested on the last 14 days, which it never saw, against simply assuming "same as now". In the first run it was 10–38% better 3 to 24 hours ahead, and no better 1 hour ahead. It doesn't use weather yet, so errors are still large (about 20–30 µg/m³).

The page always shows the latest test results, not these first-run numbers.

## Limits

- An independent student project, not an official or medical service.
- Low-cost sensors can read high in humid or foggy air and are less accurate than government reference monitors. Only AirGradient sensors are used, so all readings come from the same device type.
- The EPA categories are defined for 24-hour averages; hourly readings are compared against them as a rough guide.
- Errors measured at sensor sites can't prove accuracy where there has never been a sensor.
- Data updates once a day, so readings may be up to a day old, or older if the source stops updating.

## How it works

| File | Purpose |
|---|---|
| `index.html` | The website (map, charts, tests). Uses Leaflet and OpenStreetMap. |
| `scripts/build_data.py` | Cleans the data, runs the accuracy tests and makes the forecast. Needs pandas and numpy. |
| `data/almaty.json` | The output the website loads. |
| `.github/workflows/update-data.yml` | Runs the script every day and saves new data. |

To run the script yourself:

```bash
pip install pandas numpy
curl -L -o pm25.csv.gz https://raw.githubusercontent.com/qazybekb/AirDatakz-OpenData/main/almaty/pm25.csv.gz
python scripts/build_data.py pm25.csv.gz data/almaty.json
```

## Ideas for next steps

- Add weather (wind, temperature inversions) to the forecast.
- Kazakh and Russian translations.
- Correct low-cost sensor readings using nearby government monitors.

## Data and credits

- **Air quality data:** [AirData.kz Open Air Quality Dataset for Kazakhstan](https://github.com/qazybekb/AirDatakz-OpenData), Global Shapers Almaty Hub, licensed CC BY-NC 4.0 (non-commercial use only).
- **Sensors:** AirGradient, data licensed under CC-BY-SA 4.0. Many sensors are operated by Almaty Air Initiative.
- **Map:** © OpenStreetMap contributors, via Leaflet.

## Author

Yerassyl Belgozha (Yeratok)
