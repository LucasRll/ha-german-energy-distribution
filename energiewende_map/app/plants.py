"""Power plant locations from OpenStreetMap (Overpass API).

Only the coordinates and the category are kept. The result is cached in
/data/plants.json. Categories that could not be loaded are retried every
hour; complete data is refreshed rarely, because it hardly changes and the
Overpass servers are a shared community resource.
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
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
RETRY_FAILED_AFTER = 3600  # seconds
PAUSE_BETWEEN_QUERIES = 20  # seconds

HEAD = '[out:json][timeout:300];area["ISO3166-1"="DE"][admin_level=2]->.de;'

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
    "gas": HEAD + 'nwr["power"="plant"]["plant:source"~"gas"]["plant:source"!~"biogas"](area.de);out center qt;',
    "coal": HEAD + 'nwr["power"="plant"]["plant:source"~"coal|lignite"](area.de);out center qt;',
    "other": HEAD + 'nwr["power"="plant"]["plant:source"~"oil|waste|geothermal|nuclear"](area.de);out center qt;',
    "storage": HEAD + (
        '(nwr["power"="plant"]["plant:method"="water-pumped-storage"](area.de);'
        'nwr["power"="plant"]["plant:source"="battery"](area.de);'
        'nwr["power"="generator"]["generator:source"="battery"](area.de););out center qt;'
    ),
}


class OverpassError(Exception):
    """Overpass answered, but not with a usable result."""


def check_response(status: int, text: str) -> dict:
    """Turn an Overpass answer into JSON or raise a readable error.

    Overpass reports overload, rate limits and timeouts in different ways:
    HTTP 429/504, an HTML error page with HTTP 200, or JSON with a "remark"
    such as "runtime error: Query timed out" and an empty element list.
    """
    snippet = " ".join(text[:300].split())
    if status != 200:
        raise OverpassError(f"HTTP {status}: {snippet[:150]}")
    try:
        js = json.loads(text)
    except ValueError as err:
        raise OverpassError(f"no JSON (probably overloaded): {snippet[:150]}") from err
    remark = js.get("remark")
    if remark and ("error" in remark.lower() or "timed out" in remark.lower()):
        raise OverpassError(f"remark: {remark[:150]}")
    return js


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
    errors = []
    for attempt in range(2):
        for url in OVERPASS_ENDPOINTS:
            host = url.split("/")[2]
            try:
                async with session.post(url, data={"data": query},
                                        timeout=aiohttp.ClientTimeout(total=360)) as r:
                    text = await r.text()
                    return check_response(r.status, text)
            except OverpassError as err:
                errors.append(f"{host}: {err}")
            except Exception as err:  # noqa: BLE001
                errors.append(f"{host}: {type(err).__name__} {err}")
            await asyncio.sleep(15)
        await asyncio.sleep(60 * (attempt + 1))
    raise OverpassError(" | ".join(errors[-3:]))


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

    @property
    def missing(self) -> list[str]:
        groups = (self.data or {}).get("groups", {})
        failed = set((self.data or {}).get("failed", []))
        # an empty category is treated as failed: every one of them exists in Germany
        return [k for k in QUERIES if not groups.get(k) or k in failed]

    def is_stale(self) -> bool:
        if not self.data:
            return True
        age = time.time() - self.data.get("attempted_at", self.data.get("fetched_at", 0))
        if self.missing:
            return age > RETRY_FAILED_AFTER
        return time.time() - self.data.get("fetched_at", 0) > self.refresh_s

    async def refresh(self, session: aiohttp.ClientSession) -> None:
        data = self.data or {}
        groups = dict(data.get("groups", {}))
        complete_refresh = not self.missing
        todo = list(QUERIES) if complete_refresh else self.missing
        failed = []
        for name in todo:
            try:
                js = await _run_query(session, QUERIES[name])
                groups[name] = parse_overpass(js)
                _LOG.info("Plants %s: %d", name, len(groups[name]))
            except Exception as err:  # noqa: BLE001
                failed.append(name)
                groups.setdefault(name, [])
                _LOG.warning("Plants %s failed, retrying in 1 h: %s", name, err)
            await asyncio.sleep(PAUSE_BETWEEN_QUERIES)
        now = int(time.time())
        self.data = {
            "fetched_at": now if (complete_refresh or not data.get("fetched_at")) else data["fetched_at"],
            "attempted_at": now,
            "failed": failed,
            "groups": groups,
        }
        if not failed:
            self.data["fetched_at"] = now
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, separators=(",", ":")))
        tmp.replace(self.path)
