# Energiewende Map – Home Assistant app

A live, animated map of Germany's electricity system, running as a Home Assistant app (add-on) with its own sidebar panel.

> ⚠️ **This app was developed 100% by AI.** All code, the map design, the tests and this documentation were written by an AI assistant (Claude by Anthropic). The repository owner defined the requirements and tested the app, but did not write any of the code by hand.
>
> The app is provided as is, without warranty. The figures it shows come from public third-party sources, can be delayed, incomplete or estimated, and are for information only. This project is not affiliated with Fraunhofer ISE, the Bundesnetzagentur, Open-Meteo or OpenStreetMap.

![Screenshot (demo data)](https://raw.githubusercontent.com/LucasRll/ha-german-energy-distribution/main/energiewende_map/screenshot.png)

*Screenshot rendered with the demo fixtures in `tests/fixtures` – the plant dots there are random demo points.*

## Features

- **Renewable share** of consumption, load and net export/import
- **Generation mix** by source (wind onshore/offshore, solar, biomass, hydro, gas, coal, other, storage)
- **Cross-border physical flows** to all 11 neighbours as animated lines – the line width shows the amount
- **Day-ahead price** for today and tomorrow, including the cheapest hour
- **Grid frequency** and an **estimated CO₂ intensity** of the current mix
- **Wind flow** as animated particles over Germany
- **Power plants and wind turbines** as glowing dots – their visibility follows how much of the installed capacity of their category is producing right now, so idle sources (e.g. solar at night) almost disappear
- **Zoom and pan**: mouse wheel, double click, pinch on touch screens, drag to pan, or the +/−/reset buttons in the bottom right corner
- **Screenshot export**: the camera button saves the current view, including the panels and a timestamp, as a PNG (download, or share on mobile)
- **Home Assistant sensors** for the key figures (optional)

The user interface is in German.

## Installation

1. In Home Assistant go to **Settings → Apps → App store → ⋮ → Repositories** and add
   `https://github.com/LucasRll/ha-german-energy-distribution`
2. Install **Energiewende Map**, start it and enable *Show in sidebar*.
3. Open **Energiewende** in the sidebar.

After a start it takes about 3 minutes until all figures are shown, because the data API allows only 2 requests per minute. On the first start the app also downloads the plant locations from OpenStreetMap, which can take several minutes; the map works without them in the meantime.

To put the map on a dashboard or a wall tablet, set a host port for `8099/tcp` in the app's network settings and use a *Webpage* card with `http://<home-assistant-ip>:<port>/`.

## Configuration

| Option | Default | Description |
|---|---|---|
| `publish_sensors` | `true` | Create the `sensor.energiewende_*` entities listed below |
| `wind_layer` | `true` | Show the wind flow (fetched hourly from Open-Meteo) |
| `show_plants` | `true` | Show power plant and wind turbine locations |
| `plants_refresh_days` | `30` | Reload plant locations after this many days |
| `log_level` | `info` | `debug`, `info`, `warning` or `error` |

## Sensors

With `publish_sensors` enabled the app creates these entities, refreshed every 15 minutes (frequency every 2 minutes):

| Entity | Unit |
|---|---|
| `sensor.energiewende_renewable_share` | % (generation per source as attributes) |
| `sensor.energiewende_load` | GW |
| `sensor.energiewende_net_export` | GW (negative = net import) |
| `sensor.energiewende_price` | ct/kWh (cheapest hour as attribute) |
| `sensor.energiewende_co2_intensity` | g/kWh (estimate) |
| `sensor.energiewende_grid_frequency` | Hz |

They are pushed through the Home Assistant REST API, so after a Home Assistant restart they reappear within a few minutes.

## Data sources

| Data | Source | Update |
|---|---|---|
| Generation, load, cross-border flows, prices, frequency, installed capacity | [Energy-Charts API](https://api.energy-charts.info/) (Fraunhofer ISE); prices: Bundesnetzagentur / SMARD.de, CC BY 4.0 | 15 min (frequency 2 min) |
| Wind field | [Open-Meteo](https://open-meteo.com/) (free for non-commercial use) | hourly |
| Plant locations | © OpenStreetMap contributors (ODbL) via the Overpass API | every 30 days; failed categories are retried hourly |
| Borders | Natural Earth via `world-atlas`, German states via `datamaps` | static |

Grid data is published per quarter hour, so "live" means 15-minute resolution. The output of individual plants is not public – the dots only show location and category.

Notes and assumptions:
- Cross-border flows: positive values mean import into Germany (Energy-Charts convention). The newest quarter hour is skipped while most borders still report 0.
- The CO₂ intensity is an estimate from fixed emission factors per fuel, not an official figure.
- The Overpass servers are a shared community resource and are sometimes overloaded. The app then retries the missing categories every hour and keeps the ones it already has.

## Security

The app runs behind ingress and ships its own AppArmor profile (`apparmor.txt`), which gives it the highest security rating of 8. It uses the Home Assistant API only to publish its sensors and needs no host network or privileged capabilities.

## Troubleshooting

- **Figures show "–" or borders show "keine Daten"**: wait about 3 minutes after a start. If it stays like that, check the app log for warnings.
- **No plant dots**: check the log for lines starting with `Plants`. Failed categories are retried every hour.
- **Screenshot does not download in the mobile app**: long-press the preview image to save it.

## Project structure

```
repository.yaml              Home Assistant app repository
energiewende_map/
  config.yaml                App configuration, options and schema
  apparmor.txt               AppArmor profile
  Dockerfile, run.sh         Container build and start script
  app/server.py              Backend: scheduler, HTTP server, sensors
  app/sources.py             Energy-Charts and Open-Meteo parsers
  app/plants.py              OpenStreetMap plant locations (Overpass)
  app/static/                Map frontend (no build step)
tests/                       Parser tests and demo fixtures
```

## Development

```bash
pip install aiohttp shapely pytest
python3 tests/make_fixtures.py          # regenerate demo data
python3 -m pytest tests
cd energiewende_map/app
python3 server.py --port 8099 --data /tmp/ew --fixtures ../../tests/fixtures
# open http://localhost:8099/
```

Without `--fixtures` the server fetches live data.

Screenshots use a bundled copy of [html2canvas](https://html2canvas.hertzen.com) 1.4.1 (MIT), loaded only when the button is pressed.

## License

MIT
