"""Data sources and parsers for the Energiewende map.

All parsers are pure functions (dict in -> dict out) so they can be tested
with fixture files without network access.
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")

# --------------------------------------------------------------------------
# Generation groups shown in the UI
# --------------------------------------------------------------------------
GROUPS = [
    "wind_onshore", "wind_offshore", "solar", "biomass", "hydro",
    "gas", "coal", "other", "storage",
]

# Energy-Charts production type name -> group
TYPE_GROUP = {
    "wind onshore": "wind_onshore",
    "wind offshore": "wind_offshore",
    "solar": "solar",
    "biomass": "biomass",
    "hydro run-of-river": "hydro",
    "hydro water reservoir": "hydro",
    "fossil gas": "gas",
    "fossil brown coal / lignite": "coal",
    "fossil hard coal": "coal",
    "fossil oil": "other",
    "fossil coal-derived gas": "other",
    "others": "other",
    "waste": "other",
    "geothermal": "other",
    "nuclear": "other",
    "hydro pumped storage": "storage",
}
# Types that are not generation and must be ignored when summing.
NON_GENERATION = (
    "load", "residual load", "renewable share", "cross border",
    "consumption",
)

# Rough direct CO2 emission factors in g CO2 per kWh_el.
# Only used for an *estimate* of the current grid intensity.
CO2_FACTORS = {
    "fossil brown coal / lignite": 1150,
    "fossil hard coal": 860,
    "fossil gas": 380,
    "fossil coal-derived gas": 900,
    "fossil oil": 800,
    "waste": 350,
    "others": 400,
}

# Fallback installed capacity in GW (rough values for Germany 2026),
# used when the installed_power endpoint cannot be parsed.
DEFAULT_INSTALLED_GW = {
    "wind_onshore": 66.0, "wind_offshore": 9.7, "solar": 115.0,
    "biomass": 9.0, "hydro": 5.0, "gas": 36.0, "coal": 33.0,
    "other": 8.0, "storage": 12.0,
}

# Energy-Charts country names -> internal keys
COUNTRY_KEYS = {
    "austria": "AT", "belgium": "BE", "czech republic": "CZ", "czechia": "CZ",
    "denmark": "DK", "france": "FR", "luxembourg": "LU",
    "netherlands": "NL", "norway": "NO", "poland": "PL", "sweden": "SE",
    "switzerland": "CH",
}


def _last_valid_index(values, min_index=0):
    for i in range(len(values) - 1, min_index - 1, -1):
        v = values[i]
        if v is not None and not (isinstance(v, float) and math.isnan(v)):
            return i
    return None


def _num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def group_for(name: str) -> str | None:
    n = name.strip().lower()
    if any(k in n for k in NON_GENERATION):
        return None
    if n in TYPE_GROUP:
        return TYPE_GROUP[n]
    if "storage" in n or "battery" in n:
        return "storage"
    if "wind" in n and "off" in n:
        return "wind_offshore"
    if "wind" in n:
        return "wind_onshore"
    if "hydro" in n:
        return "hydro"
    return "other"


# --------------------------------------------------------------------------
# public_power (v1): {unix_seconds:[...], production_types:[{name,data}]}
# values in MW
# --------------------------------------------------------------------------
def parse_power(js: dict) -> dict:
    ts = js.get("unix_seconds") or []
    types = {p["name"]: p.get("data") or [] for p in js.get("production_types", [])}
    load_series = next((v for k, v in types.items() if k.lower() == "load"), None)
    if not ts or load_series is None:
        raise ValueError("public_power: unexpected format")

    idx = _last_valid_index(load_series)
    if idx is None:
        raise ValueError("public_power: no load value")

    def at(series):
        return _num(series[idx]) if idx < len(series) else None

    groups = {g: 0.0 for g in GROUPS}
    co2_g = 0.0
    total_gen_mw = 0.0
    cross_border = None
    ren_share_load = None
    ren_share_gen = None
    pumping_mw = 0.0

    for name, series in types.items():
        val = at(series)
        if val is None:
            continue
        lname = name.lower()
        if lname.startswith("cross border"):
            cross_border = val
            continue
        if lname == "renewable share of load":
            ren_share_load = val
            continue
        if lname == "renewable share of generation":
            ren_share_gen = val
            continue
        if "consumption" in lname:
            pumping_mw += val  # negative values
            continue
        g = group_for(name)
        if g is None:
            continue
        val = max(val, 0.0)
        groups[g] += val
        total_gen_mw += val
        co2_g += val * CO2_FACTORS.get(lname, 0)

    load_mw = at(load_series)
    renewables = sum(groups[g] for g in ("wind_onshore", "wind_offshore", "solar", "biomass", "hydro"))
    if ren_share_load is None and load_mw:
        ren_share_load = renewables / load_mw * 100
    if ren_share_gen is None and total_gen_mw:
        ren_share_gen = renewables / total_gen_mw * 100

    # net export: energy-charts reports cross border trading negative for export
    if cross_border is not None:
        net_export_mw = -cross_border
    else:
        net_export_mw = total_gen_mw + pumping_mw - (load_mw or 0)

    return {
        "timestamp": int(ts[idx]),
        "groups_gw": {g: round(v / 1000, 2) for g, v in groups.items()},
        "generation_gw": round(total_gen_mw / 1000, 2),
        "load_gw": round((load_mw or 0) / 1000, 2),
        "net_export_gw": round(net_export_mw / 1000, 2),
        "renewable_share_load": round(ren_share_load, 1) if ren_share_load is not None else None,
        "renewable_share_generation": round(ren_share_gen, 1) if ren_share_gen is not None else None,
        "co2_g_per_kwh": round(co2_g / total_gen_mw) if total_gen_mw else None,
    }


# --------------------------------------------------------------------------
# cbpf (v1): {unix_seconds:[...], countries:[{name,data}]}  values in GW,
# positive = import into Germany (same convention as energy-charts charts)
# --------------------------------------------------------------------------
def parse_flows(js: dict) -> dict:
    ts = js.get("unix_seconds") or []
    countries = [c for c in js.get("countries", []) if c.get("name", "").lower() != "sum"]
    if not ts or not countries:
        raise ValueError("cbpf: unexpected format")

    # The newest quarter hours are often only partially published (zeros).
    # Use the newest index where at least half of the borders report a
    # non-zero value.
    best = None
    for i in range(len(ts) - 1, -1, -1):
        vals = [_num(c["data"][i]) if i < len(c.get("data") or []) else None for c in countries]
        nonzero = sum(1 for v in vals if v not in (None, 0.0))
        if nonzero >= max(1, len(countries) // 2):
            best = i
            break
    if best is None:
        best = len(ts) - 1

    flows = {}
    for c in countries:
        key = COUNTRY_KEYS.get(c["name"].lower())
        if not key:
            continue
        data = c.get("data") or []
        v = _num(data[best]) if best < len(data) else None
        flows[key] = round(v, 2) if v is not None else None
    return {"timestamp": int(ts[best]), "flows_gw": flows}


# --------------------------------------------------------------------------
# price (v1): {unix_seconds:[...], price:[...], unit:"EUR / MWh"}
# --------------------------------------------------------------------------
def parse_price(js: dict, now: float | None = None) -> dict:
    now = now or time.time()
    ts = js.get("unix_seconds") or []
    prices = js.get("price") or []
    if not ts or len(ts) != len(prices):
        raise ValueError("price: unexpected format")
    step = (ts[1] - ts[0]) if len(ts) > 1 else 3600
    series = [[int(t), round(_num(p) / 10, 2) if _num(p) is not None else None]
              for t, p in zip(ts, prices)]

    current = None
    for t, p in series:
        if t <= now < t + step:
            current = {"start": t, "end": t + step, "ct_per_kwh": p}

    # cheapest full hour tomorrow (or the rest of today if tomorrow is missing)
    today = datetime.fromtimestamp(now, BERLIN).date()
    tomorrow = today + timedelta(days=1)

    def day_of(t):
        return datetime.fromtimestamp(t, BERLIN).date()

    def cheapest(filter_fn):
        pts = [(t, p) for t, p in series if p is not None and filter_fn(t)]
        n = max(1, round(3600 / step))
        best = None
        for i in range(0, len(pts) - n + 1):
            window = pts[i:i + n]
            if window[-1][0] - window[0][0] != (n - 1) * step:
                continue
            avg = sum(p for _, p in window) / n
            if best is None or avg < best[2]:
                best = (window[0][0], window[-1][0] + step, avg)
        return best

    cheap = cheapest(lambda t: day_of(t) == tomorrow)
    cheap_day = "morgen"
    if cheap is None:
        cheap = cheapest(lambda t: t >= now - step)
        cheap_day = "heute"

    return {
        "step": step,
        "series": series,
        "current": current,
        "cheapest": ({"start": cheap[0], "end": cheap[1], "ct_per_kwh": round(cheap[2], 2), "day": cheap_day}
                     if cheap else None),
    }


# --------------------------------------------------------------------------
# frequency (v1): {unix_seconds:[...], data:[...]}  1 s resolution
# --------------------------------------------------------------------------
def parse_frequency(js: dict) -> dict:
    ts = js.get("unix_seconds") or []
    values = js.get("data")
    if values is None:
        # be tolerant: use the first other numeric list of the same length
        for k, v in js.items():
            if k != "unix_seconds" and isinstance(v, list) and len(v) == len(ts):
                values = v
                break
    if not ts or not values:
        raise ValueError("frequency: unexpected format")
    idx = _last_valid_index(values)
    if idx is None:
        raise ValueError("frequency: no value")
    hz = _num(values[idx])
    if hz is not None and hz > 1000:  # mHz
        hz /= 1000
    return {"timestamp": int(ts[idx]), "hz": round(hz, 3)}


# --------------------------------------------------------------------------
# installed_power (v1): {time:[...], production_types:[{name,data}]}
# --------------------------------------------------------------------------
def parse_installed(js: dict) -> dict:
    result = dict(DEFAULT_INSTALLED_GW)
    types = js.get("production_types") or []
    found = {}
    for p in types:
        g = group_for(p.get("name", ""))
        if g is None:
            continue
        data = p.get("data") or []
        idx = _last_valid_index(data)
        if idx is None:
            continue
        v = _num(data[idx]) or 0.0
        found[g] = found.get(g, 0.0) + v
    if found:
        unit_mw = max(found.values()) > 2000  # values in MW instead of GW
        for g, v in found.items():
            v = v / 1000 if unit_mw else v
            if v > 0.1:
                result[g] = round(v, 2)
    return result


# --------------------------------------------------------------------------
# Wind field from Open-Meteo (multiple coordinates in one request)
# --------------------------------------------------------------------------
WIND_GRID = {
    "lat0": 46.0, "lon0": 3.0, "step": 0.75, "rows": 15, "cols": 20,
}


def wind_grid_points():
    g = WIND_GRID
    lats, lons = [], []
    for r in range(g["rows"]):
        for c in range(g["cols"]):
            lats.append(round(g["lat0"] + r * g["step"], 2))
            lons.append(round(g["lon0"] + c * g["step"], 2))
    return lats, lons


def open_meteo_url():
    lats, lons = wind_grid_points()
    return (
        "https://api.open-meteo.com/v1/forecast?latitude="
        + ",".join(map(str, lats)) + "&longitude=" + ",".join(map(str, lons))
        + "&current=wind_speed_10m,wind_direction_10m&wind_speed_unit=ms"
    )


def parse_wind(js) -> dict:
    items = js if isinstance(js, list) else [js]
    g = WIND_GRID
    if len(items) != g["rows"] * g["cols"]:
        raise ValueError("wind: unexpected number of points")
    u, v = [], []
    for it in items:
        cur = it.get("current") or {}
        s = _num(cur.get("wind_speed_10m")) or 0.0
        d = math.radians(_num(cur.get("wind_direction_10m")) or 0.0)
        # meteorological direction = where the wind comes FROM
        u.append(round(-s * math.sin(d), 2))
        v.append(round(-s * math.cos(d), 2))
    return {**g, "u": u, "v": v, "timestamp": int(time.time())}
