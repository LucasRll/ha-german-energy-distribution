"""Energiewende map – Home Assistant app backend.

Polls public energy data, keeps the latest state in memory, serves the
map frontend via ingress and optionally publishes sensors to Home Assistant.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import aiohttp
from aiohttp import web

import sources
from plants import PlantStore

_LOG = logging.getLogger("energiewende")
STATIC = Path(__file__).parent / "static"
EC_BASE = "https://api.energy-charts.info"
EC_MIN_INTERVAL = 31  # energy-charts allows 2 requests per minute
USER_AGENT = "ha-german-energy-distribution (Home Assistant app)"


def load_options() -> dict:
    defaults = {"publish_sensors": True, "wind_layer": True, "show_plants": True,
                "plants_refresh_days": 30, "log_level": "info"}
    p = Path("/data/options.json")
    if p.exists():
        try:
            defaults.update(json.loads(p.read_text()))
        except Exception:  # noqa: BLE001
            pass
    return defaults


def iso(dt: datetime) -> str:
    return quote(dt.isoformat(timespec="minutes"), safe="")


class App:
    def __init__(self, opts: dict, data_dir: Path, fixtures: Path | None):
        self.opts = opts
        self.fixtures = fixtures
        self.state: dict = {"power": None, "flows": None, "price": None,
                            "frequency": None, "wind": None,
                            "installed_gw": dict(sources.DEFAULT_INSTALLED_GW),
                            "errors": {}}
        self.plants = PlantStore(data_dir / "plants.json", int(opts["plants_refresh_days"]))
        self._last_ec = 0.0
        self._ec_lock = asyncio.Lock()
        self.session: aiohttp.ClientSession | None = None

    # ------------------------------------------------------------------ fetch
    async def _get_json(self, url: str):
        assert self.session
        async with self.session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as r:
            r.raise_for_status()
            return await r.json(content_type=None)

    async def energy_charts(self, path: str):
        async with self._ec_lock:
            wait = self._last_ec + EC_MIN_INTERVAL - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                return await self._get_json(EC_BASE + path)
            finally:
                self._last_ec = time.monotonic()

    def fixture(self, name: str):
        assert self.fixtures
        return json.loads((self.fixtures / f"{name}.json").read_text())

    async def job_power(self):
        js = self.fixture("power") if self.fixtures else await self.energy_charts("/public_power?country=de")
        self.state["power"] = sources.parse_power(js)

    async def job_flows(self):
        js = self.fixture("flows") if self.fixtures else await self.energy_charts("/cbpf?country=de")
        self.state["flows"] = sources.parse_flows(js)

    async def job_price(self):
        if self.fixtures:
            js = self.fixture("price")
        else:
            now = datetime.now(sources.BERLIN)
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            end = start + timedelta(days=2) - timedelta(minutes=15)
            js = await self.energy_charts(f"/price?bzn=DE-LU&start={iso(start)}&end={iso(end)}")
        self.state["price"] = sources.parse_price(js)

    async def job_frequency(self):
        if self.fixtures:
            js = self.fixture("frequency")
        else:
            start = int(time.time()) - 600
            js = await self.energy_charts(f"/frequency?region=DE-Freiburg&start={start}")
        self.state["frequency"] = sources.parse_frequency(js)

    async def job_installed(self):
        if self.fixtures:
            js = self.fixture("installed")
        else:
            js = await self.energy_charts(
                "/installed_power?country=de&time_step=yearly&installation_decommission=false")
        self.state["installed_gw"] = sources.parse_installed(js)

    async def job_wind(self):
        js = self.fixture("wind") if self.fixtures else await self._get_json(sources.open_meteo_url())
        self.state["wind"] = sources.parse_wind(js)

    # -------------------------------------------------------------- scheduler
    async def scheduler(self):
        jobs = {  # name: (coroutine, interval seconds)
            "power": (self.job_power, 900),
            "flows": (self.job_flows, 900),
            "price": (self.job_price, 3600),
            "installed": (self.job_installed, 86400),
            "frequency": (self.job_frequency, 120),
        }
        due = {name: 0.0 for name in jobs}
        order = list(jobs)  # initial priority
        while True:
            now = time.time()
            ready = [n for n in order if due[n] <= now]
            if not ready:
                await asyncio.sleep(max(1.0, min(due.values()) - now))
                continue
            name = ready[0]
            fn, interval = jobs[name]
            try:
                await fn()
                self.state["errors"].pop(name, None)
                due[name] = time.time() + interval
            except Exception as err:  # noqa: BLE001
                _LOG.warning("Job %s failed: %s", name, err)
                self.state["errors"][name] = str(err)[:200]
                due[name] = time.time() + min(interval, 300)
            if name in ("power", "flows", "frequency", "price"):
                await self.publish_sensors()

    async def wind_loop(self):
        while True:
            try:
                await self.job_wind()
                self.state["errors"].pop("wind", None)
                await asyncio.sleep(3600)
            except Exception as err:  # noqa: BLE001
                _LOG.warning("Wind update failed: %s", err)
                self.state["errors"]["wind"] = str(err)[:200]
                await asyncio.sleep(600)

    async def plants_loop(self):
        if self.fixtures:
            self.plants.data = self.fixture("plants")
            return
        await asyncio.sleep(20)
        while True:
            if self.plants.is_stale():
                _LOG.info("Refreshing power plant locations from OpenStreetMap …")
                assert self.session
                await self.plants.refresh(self.session)
            await asyncio.sleep(15 * 60)

    # ------------------------------------------------------- HA sensor output
    async def publish_sensors(self):
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not (self.opts.get("publish_sensors") and token and self.session):
            return
        p, pr, fr = self.state["power"], self.state["price"], self.state["frequency"]
        sensors = []
        if p:
            sensors += [
                ("renewable_share", p["renewable_share_load"], "%", None, "mdi:leaf",
                 "Erneuerbare Anteil am Verbrauch",
                 {f"{k}_gw": v for k, v in p["groups_gw"].items()}),
                ("load", p["load_gw"], "GW", "power", "mdi:transmission-tower", "Stromverbrauch Deutschland", {}),
                ("net_export", p["net_export_gw"], "GW", "power", "mdi:swap-horizontal", "Nettoexport Strom", {}),
                ("co2_intensity", p["co2_g_per_kwh"], "g/kWh", None, "mdi:molecule-co2", "CO₂ je kWh (Schätzung)", {}),
            ]
        if pr and pr.get("current"):
            sensors.append(("price", pr["current"]["ct_per_kwh"], "ct/kWh", None, "mdi:currency-eur",
                            "Börsenstrompreis", {"cheapest": pr.get("cheapest")}))
        if fr:
            sensors.append(("grid_frequency", fr["hz"], "Hz", "frequency", "mdi:sine-wave", "Netzfrequenz", {}))
        headers = {"Authorization": f"Bearer {token}"}
        for key, value, unit, dev_class, icon, name, extra in sensors:
            if value is None:
                continue
            attrs = {"unit_of_measurement": unit, "friendly_name": name, "icon": icon,
                     "state_class": "measurement",
                     "attribution": "Energy-Charts (Fraunhofer ISE), SMARD.de", **extra}
            if dev_class:
                attrs["device_class"] = dev_class
            try:
                async with self.session.post(
                        f"http://supervisor/core/api/states/sensor.energiewende_{key}",
                        headers=headers, json={"state": value, "attributes": attrs},
                        timeout=aiohttp.ClientTimeout(total=10)) as r:
                    if r.status >= 300:
                        _LOG.debug("Sensor %s: HTTP %s", key, r.status)
            except Exception as err:  # noqa: BLE001
                _LOG.debug("Sensor %s failed: %s", key, err)

    # ------------------------------------------------------------------- http
    async def handle_state(self, _req):
        s = dict(self.state)
        s["installed_gw"] = self.state["installed_gw"]
        s["options"] = {"wind_layer": bool(self.opts.get("wind_layer")),
                        "show_plants": bool(self.opts.get("show_plants"))}
        if not self.opts.get("wind_layer"):
            s["wind"] = None
        s["server_time"] = int(time.time())
        pdata = self.plants.data or {}
        s["plants_version"] = pdata.get("attempted_at", pdata.get("fetched_at"))
        return web.json_response(s, headers={"Cache-Control": "no-store"})

    async def handle_plants(self, _req):
        if not self.opts.get("show_plants") or not self.plants.data:
            return web.json_response({"fetched_at": None, "groups": {}})
        return web.json_response(self.plants.data, headers={"Cache-Control": "max-age=3600"})

    async def handle_index(self, _req):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    async def on_startup(self, _app):
        self.session = aiohttp.ClientSession(headers={"User-Agent": USER_AGENT})
        self._tasks = [asyncio.create_task(self.scheduler()), asyncio.create_task(self.plants_loop())]
        if self.opts.get("wind_layer"):
            self._tasks.append(asyncio.create_task(self.wind_loop()))

    async def on_cleanup(self, _app):
        for t in self._tasks:
            t.cancel()
        if self.session:
            await self.session.close()

    def build(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/api/state", self.handle_state)
        app.router.add_get("/api/plants", self.handle_plants)
        app.router.add_static("/static/", STATIC)
        app.on_startup.append(self.on_startup)
        app.on_cleanup.append(self.on_cleanup)
        return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--data", default="/data")
    ap.add_argument("--fixtures", help="serve fixture files instead of live data (development)")
    args = ap.parse_args()
    opts = load_options()
    logging.basicConfig(level=getattr(logging, str(opts.get("log_level", "info")).upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    data_dir = Path(args.data)
    data_dir.mkdir(parents=True, exist_ok=True)
    app = App(opts, data_dir, Path(args.fixtures) if args.fixtures else None)
    web.run_app(app.build(), port=args.port, access_log=None)


if __name__ == "__main__":
    main()
