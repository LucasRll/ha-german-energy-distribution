"""Power plant locations from OpenStreetMap (Overpass API).

Only the coordinates and the category are kept. The result is cached in
/data/plants.json and refreshed rarely, because the data hardly changes and
the Overpass servers are a shared community resource.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

import aiohttp

_LOG = logging.getLogger("energiewende.plants")

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

HEAD = '[out:json][timeout:240];area["ISO3166-1"="DE"][admin_level=2]->.de;'

QUERIES = {
    "wind_onshore": HEAD + 'node["power"="generator"]["generator:source"="wind"](area.de);out skel qt;',
    "wind_offshore": HEAD + (
        '(node["power"="generator"]["generator:source"="wind"](53.6,6.2,55.2,8.4);'
        'node["power"="generator"]["generator:source"="wind"](54.3,12.4,54.95,14.5);)->.sea;'
        'node.sea(area.de)->.land;(.sea; - .land;);out skel qt;'
    ),
    "solar": HEAD + 'nwr["power"="plant"]["plant:source"="solar"](area.de);out center qt;',
    "biomass": HEAD + (
        '(nwr["power"="plant"]["plant:source"~"biomass|biogas"](area.de);'
        'nwr["power"="generator"]["generator:source"~"biomass|biogas"](area.de););out center qt;'
    ),
    "hydro": HEAD + (
        '(nwr["power"="plant"]["plant:source"="hydro"](area.de);'
        'nwr["power"="generator"]["generator:source"="hydro"](area.de););out center qt;'
    ),
    "gas": HEAD + 'nwr["power"="plant"]["plant:source"~"(^|;)gas(;|$)"](area.de);out center qt;',
    "coal": HEAD + 'nwr["power"="plant"]["plant:source"~"(^|;)(coal|lignite)(;|$)"](area.de);out center qt;',
    "other": HEAD + 'nwr["power"="plant"]["plant:source"~"(^|;)(oil|waste|geothermal|nuclear)(;|$)"](area.de);out center qt;',
    "storage": HEAD + (
        '(nwr["power"="plant"]["plant:method"="water-pumped-storage"](area.de);'
        'nwr["power"="plant"]["plant:source"="battery"](area.de);'
        'nwr["power"="generator"]["generator:source"="battery"](area.de););out center qt;'
    ),
}


def parse_overpass(js: dict) -> list[list[float]]:
    pts = []
    seen = set()
    for el in js.get("elements", []):
        if "lat" in el and "lon" in el:
            lat, lon = el["lat"], el["lon"]
        elif "center" in el:
            lat, lon = el["center"]["lat"], el["center"]["lon"]
        else:
            continue
        key = (round(lon, 3), round(lat, 3))
        if key in seen:
            continue
        seen.add(key)
        pts.append([key[0], key[1]])
    return pts


async def _run_query(session: aiohttp.ClientSession, query: str) -> dict:
    last_err = None
    for url in OVERPASS_ENDPOINTS:
        try:
            async with session.post(url, data={"data": query},
                                    timeout=aiohttp.ClientTimeout(total=300)) as r:
                if r.status == 200:
                    return await r.json(content_type=None)
                last_err = f"HTTP {r.status}"
        except Exception as err:  # noqa: BLE001
            last_err = str(err)
        await asyncio.sleep(10)
    raise RuntimeError(f"Overpass query failed: {last_err}")


class PlantStore:
    def __init__(self, path: Path, refresh_days: int):
        self.path = path
        self.refresh_s = max(1, refresh_days) * 86400
        self.data: dict | None = None
        if path.exists():
            try:
                self.data = json.loads(path.read_text())
            except Exception:  # noqa: BLE001
                self.data = None

    def is_stale(self) -> bool:
        if not self.data:
            return True
        return time.time() - self.data.get("fetched_at", 0) > self.refresh_s

    async def refresh(self, session: aiohttp.ClientSession) -> None:
        old = (self.data or {}).get("groups", {})
        groups = {}
        for name, query in QUERIES.items():
            try:
                js = await _run_query(session, query)
                groups[name] = parse_overpass(js)
                _LOG.info("Plants %s: %d", name, len(groups[name]))
            except Exception as err:  # noqa: BLE001
                _LOG.warning("Plants %s failed: %s", name, err)
                groups[name] = old.get(name, [])
            await asyncio.sleep(15)  # be nice to the shared Overpass servers
        self.data = {"fetched_at": int(time.time()), "groups": groups}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, separators=(",", ":")))
        tmp.replace(self.path)
