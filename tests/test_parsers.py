"""Run with: python3 -m pytest tests  (or python3 tests/test_parsers.py)"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "energiewende_map" / "app"))
import sources  # noqa: E402
from plants import OverpassError, PlantStore, check_response, parse_overpass  # noqa: E402

FX = Path(__file__).parent / "fixtures"
load = lambda n: json.loads((FX / f"{n}.json").read_text())  # noqa: E731


def test_power():
    p = sources.parse_power(load("power"))
    assert p["load_gw"] == 58.74
    assert p["groups_gw"]["wind_onshore"] == 26.48
    assert p["groups_gw"]["coal"] == 10.8
    assert p["net_export_gw"] == 8.01          # cross border -8007.5 MW = export
    assert p["renewable_share_load"] == 80.5
    assert 150 < p["co2_g_per_kwh"] < 350


def test_flows_skip_unpublished_quarter():
    f = sources.parse_flows(load("flows"))
    assert f["flows_gw"]["FR"] == -3.7          # last quarter (all zero) is skipped
    assert set(f["flows_gw"]) >= {"AT", "PL", "NL", "NO", "CH"}


def test_price():
    pr = sources.parse_price(load("price"))
    assert pr["step"] == 900 and pr["current"] is not None
    assert pr["cheapest"]["end"] - pr["cheapest"]["start"] == 3600


def test_frequency_and_installed_and_wind():
    assert 49.9 < sources.parse_frequency(load("frequency"))["hz"] < 50.1
    inst = sources.parse_installed(load("installed"))
    assert inst["solar"] == 125 and inst["coal"] == 28
    w = sources.parse_wind(load("wind"))
    assert len(w["u"]) == w["rows"] * w["cols"]


def test_overpass():
    js = {"elements": [{"type": "node", "lat": 52.0, "lon": 10.0},
                       {"type": "way", "center": {"lat": 51.0, "lon": 9.0}},
                       {"type": "node", "lat": 52.0, "lon": 10.0}]}
    assert parse_overpass(js) == [[10.0, 52.0], [9.0, 51.0]]


def test_overpass_errors_are_detected():
    for status, text in [(200, "<html>too busy</html>"), (429, "rate_limited"),
                         (200, '{"elements":[],"remark":"runtime error: Query timed out"}')]:
        try:
            check_response(status, text)
        except OverpassError:
            continue
        raise AssertionError(text)
    assert check_response(200, '{"elements":[]}') == {"elements": []}


def test_empty_categories_are_retried(tmp_path=None):
    import tempfile
    import time
    d = Path(tmp_path or tempfile.mkdtemp())
    (d / "plants.json").write_text(json.dumps({"fetched_at": time.time() - 7200, "groups": {
        "wind_onshore": [], "wind_offshore": [[7.0, 54.0]]}}))
    store = PlantStore(d / "plants.json", 30)
    assert "wind_onshore" in store.missing and "wind_offshore" not in store.missing
    assert store.is_stale()  # older than 1 h and incomplete


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
