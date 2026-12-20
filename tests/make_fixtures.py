"""Generate fixture files for offline development (python3 tests/make_fixtures.py).

power/flows/price follow the real Energy-Charts v1 formats; the plant
locations are random demo points, not real data.
"""
import json, math, random, time
from pathlib import Path
from shapely.geometry import shape, Point, Polygon

out = Path(__file__).parent / "fixtures"
random.seed(4)
now = int(time.time()) // 900 * 900
ts = [now - 900 * i for i in range(40)][::-1]

power_last = {
 "Hydro pumped storage consumption": -1985.8, "Cross border electricity trading": -8007.5,
 "Hydro Run-of-River": 1344.8, "Biomass": 4581.7, "Fossil brown coal / lignite": 6684.8,
 "Fossil hard coal": 4114.5, "Fossil oil": 473.3, "Fossil coal-derived gas": 377.4,
 "Fossil gas": 7387.7, "Geothermal": 13.2, "Hydro water reservoir": 55.1,
 "Hydro pumped storage": 548.4, "Others": 222.3, "Waste": 1447.1, "Wind offshore": 6406.7,
 "Wind onshore": 26481.0, "Solar": 7736.8, "Load": 58740.4, "Residual load": 18115.9,
 "Renewable share of load": 80.5, "Renewable share of generation": 70.3}
power = {"unix_seconds": ts + [now + 900, now + 1800],
         "production_types": [{"name": k, "data": [round(v * random.uniform(.9, 1.1), 1) for _ in ts] + [None, None]}
                              for k, v in power_last.items()], "deprecated": False}
for p in power["production_types"]:
    p["data"][len(ts) - 1] = power_last[p["name"]]
flows_last = {"Austria": 1.4, "Belgium": -0.9, "Czech Republic": 1.7, "Denmark": 2.5, "France": -3.7,
              "Luxembourg": 0.6, "Netherlands": 3.5, "Norway": 0.5, "Poland": 2.1, "Sweden": 0.0,
              "Switzerland": 1.6}
flows = {"unix_seconds": ts, "countries": [{"name": k, "data": [round(v * random.uniform(.8, 1.2), 3) for _ in ts]} for k, v in flows_last.items()], "deprecated": False}
for c in flows["countries"]:
    c["data"][-2] = flows_last[c["name"]]; c["data"][-1] = 0.0  # last quarter not yet published
flows["countries"].append({"name": "sum", "data": [0] * len(ts)})
from zoneinfo import ZoneInfo
from datetime import datetime
d0 = int(datetime.now(ZoneInfo("Europe/Berlin")).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
pts = [d0 + 900 * i for i in range(192)]
def pr(t):
    h = ((t - d0) / 3600) % 24
    return round(95 + 45 * math.sin((h - 12) / 24 * 2 * math.pi + 2.5) + 30 * math.exp(-((h - 18) ** 2) / 4) - 40 * math.exp(-((h - 3) ** 2) / 6) + random.uniform(-6, 6), 2)
price = {"license_info": "CC BY 4.0 (creativecommons.org/licenses/by/4.0) from Bundesnetzagentur | SMARD.de",
         "unix_seconds": pts, "price": [pr(t) for t in pts], "unit": "EUR / MWh", "deprecated": False}
fts = list(range(now - 300, now))
freq = {"unix_seconds": fts, "data": [round(50 + 0.02 * math.sin(i / 30), 3) for i in range(len(fts))]}
installed = {"time": ["2024", "2025", "2026"], "production_types": [
    {"name": "Wind onshore", "data": [61.0, 64.5, 67.0]}, {"name": "Wind offshore", "data": [9.0, 9.5, 10.1]},
    {"name": "Solar", "data": [99, 112, 125]}, {"name": "Biomass", "data": [9, 9, 9]},
    {"name": "Fossil gas", "data": [36, 36, 36]}, {"name": "Fossil hard coal", "data": [15, 14, 13]},
    {"name": "Fossil brown coal / lignite", "data": [17, 16, 15]}]}
wind = []
for r in range(15):
    for c in range(20):
        lat, lon = 46 + .75 * r, 3 + .75 * c
        wind.append({"latitude": lat, "longitude": lon, "current": {
            "wind_speed_10m": round(3 + max(0, lat - 47) * 0.9 + random.uniform(-1, 1), 1),
            "wind_direction_10m": round(250 + 25 * math.sin(lon / 2) + random.uniform(-8, 8), 0)}})
geo = json.load(open(Path(__file__).parents[1] / "energiewende_map/app/static/geo.json"))
de = [Polygon(r) for c in geo["countries"] if c["de"] for r in c["rings"]]
def inside(lon, lat): return any(p.contains(Point(lon, lat)) for p in de)
def sample(n, w=lambda lon, lat: 1, box=(5.8, 47.2, 15.1, 55.1), test=inside):
    res = []
    while len(res) < n:
        lon, lat = random.uniform(box[0], box[2]), random.uniform(box[1], box[3])
        if test(lon, lat) and random.random() < w(lon, lat):
            res.append([round(lon, 3), round(lat, 3)])
    return res
cl = lambda pts, k: [[round(x + random.gauss(0, .25), 3), round(y + random.gauss(0, .2), 3)] for x, y in random.choices(pts, k=k)]
plants = {"fetched_at": int(time.time()), "demo": True, "groups": {
    "wind_onshore": sample(9000, lambda lon, lat: 0.15 + 0.85 * max(0, (lat - 49.5) / 5)),
    "wind_offshore": sample(500, box=(6.3, 53.8, 8.2, 55.0), test=lambda lon, lat: not inside(lon, lat)) + sample(120, box=(12.5, 54.4, 14.3, 54.85), test=lambda lon, lat: not inside(lon, lat)),
    "solar": sample(2500, lambda lon, lat: 0.3 + 0.7 * max(0, (52 - lat) / 5)),
    "biomass": sample(3500),
    "hydro": sample(900, lambda lon, lat: max(0.03, (49.5 - lat) / 2.5)),
    "gas": cl([[6.9, 51.4], [8.7, 50.1], [11.6, 48.1], [9.2, 48.8], [13.4, 52.5], [10.0, 53.5]], 260),
    "coal": cl([[6.6, 50.9], [7.2, 51.5], [14.4, 51.6], [12.3, 51.2]], 120),
    "other": sample(250), "storage": sample(120, lambda lon, lat: max(0.05, (51 - lat) / 3))}}
for name, obj in [("power", power), ("flows", flows), ("price", price), ("frequency", freq), ("installed", installed), ("wind", wind), ("plants", plants)]:
    (out / f"{name}.json").write_text(json.dumps(obj, separators=(",", ":")))
print("ok")
