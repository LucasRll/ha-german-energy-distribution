# Energiewende Map – Home Assistant app

A live, animated map of Germany's electricity system, running as a Home Assistant app (add-on) with its own sidebar panel.

![Screenshot (demo data)](https://raw.githubusercontent.com/LucasRll/ha-german-energy-distribution/main/energiewende_map/screenshot.png)

*Screenshot rendered with the demo fixtures in `tests/fixtures` – the plant dots there are random demo points.*

## What it shows

- **Renewable share** of consumption, load, net export/import
- **Generation mix** by source (wind onshore/offshore, solar, biomass, hydro, gas, coal, other, storage)
- **Cross-border physical flows** to all 11 neighbours as animated lines
- **Day-ahead price** for today and tomorrow, incl. the cheapest hour
- **Grid frequency** and an **estimated CO₂ intensity** of the current mix
- **Wind flow** as animated particles
- **Power plants and wind turbines** as glowing dots – their brightness follows the current output of their category relative to installed capacity

The UI is in German. Zoom with the mouse wheel, a double click or a pinch gesture, drag to pan, and use the buttons in the bottom right corner to zoom or reset the view. The camera button exports the current view, including the panels and a timestamp, as a PNG image.

## Installation

1. In Home Assistant go to **Settings → Apps → App store → ⋮ → Repositories** and add
   `https://github.com/LucasRll/ha-german-energy-distribution`
2. Install **Energiewende Map**, start it and enable *Show in sidebar*.
3. On the first start the app downloads plant locations from OpenStreetMap. This takes a few minutes; the map works without them in the meantime.

To put the map on a dashboard or wall tablet, set a host port for `8099/tcp` in the app's network settings and use a *Webpage* card with `http://<home-assistant-ip>:<port>/`.

## Security

The app runs behind ingress and ships its own AppArmor profile (`apparmor.txt`), which gives it the highest security rating of 8. It uses the Home Assistant API only to publish its sensors and needs no host network or privileged capabilities.

## Sensors

With `publish_sensors` enabled the app creates (refreshed every 15 minutes):

| Entity | Unit |
|---|---|
| `sensor.energiewende_renewable_share` | % (generation per source as attributes) |
| `sensor.energiewende_load` | GW |
| `sensor.energiewende_net_export` | GW |
| `sensor.energiewende_price` | ct/kWh (cheapest hour as attribute) |
| `sensor.energiewende_co2_intensity` | g/kWh (estimate) |
| `sensor.energiewende_grid_frequency` | Hz |

These are pushed through the Home Assistant REST API, so they are recreated a few minutes after a Home Assistant restart.

## Data sources

| Data | Source | Update |
|---|---|---|
| Generation, load, cross-border flows, prices, frequency, installed capacity | [Energy-Charts API](https://api.energy-charts.info/) (Fraunhofer ISE); prices: Bundesnetzagentur / SMARD.de, CC BY 4.0 | 15 min (frequency 2 min) |
| Wind field | [Open-Meteo](https://open-meteo.com/) (free for non-commercial use) | hourly |
| Plant locations | © OpenStreetMap contributors (ODbL) via Overpass API | every 30 days |
| Borders | Natural Earth via `world-atlas`, German states via `datamaps` | static |

Screenshots use a bundled copy of [html2canvas](https://html2canvas.hertzen.com) 1.4.1 (MIT), loaded only when the button is pressed.

The Energy-Charts API allows 2 requests per minute; the backend queues all calls accordingly. Grid data is published per quarter hour, so "live" means 15-minute resolution. Per-plant output is not public – plant dots only show location and category.

Notes / assumptions:
- Cross-border flows: positive = import into Germany (Energy-Charts convention). The newest quarter hour is skipped while most borders still report 0.
- CO₂ intensity is an estimate from fixed emission factors per fuel, not an official figure.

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

## License

MIT
