"""Offline checks of the QGIS plugin's runner (no QGIS, no network).

    uv run --no-project --with numpy --with pytest pytest qgis/tests
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "skills" / "sar-sleuth" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# runner.py imports no QGIS, but the package's __init__ belongs to QGIS: load the module alone.
_spec = importlib.util.spec_from_file_location("runner", HERE.parent / "sar_sleuth" / "runner.py")
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)

VALUES = {"at": (41.469, 34.7672), "since": "2026-10-10T08:00+03:00", "hours": 24, "age": 69, "sex": "f",
          "fitness": "normal", "mobility": "cane", "category": "auto", "transit": "auto", "roads": "auto",
          "dementia": True, "injured": False, "priority": True, "sector_km": None, "max_cells": 1000, "to": None}


def test_skill_found():
    assert (runner.skill_dir() / "scripts" / "reach.py").is_file()


def test_build_args(tmp_path):
    a = runner.build_args(VALUES, tmp_path)
    assert a[a.index("--at") + 1] == "41.469000,34.767200"
    assert a[a.index("--mobility") + 1] == "cane" and "--dementia" in a and "--injured" not in a
    assert "--no-priority" not in a and "--to" not in a and "--sector-km" not in a
    b = runner.build_args({**VALUES, "priority": False, "to": (41.48, 34.8), "sector_km": 2}, tmp_path)
    assert "--no-priority" in b and b[b.index("--to") + 1] == "41.480000,34.800000" and b[b.index("--sector-km") + 1] == "2"


def test_args_parse_in_reach(tmp_path):
    """reach.py's own parser accepts every argument the plugin builds."""
    import argparse
    import person
    ap = argparse.ArgumentParser()
    ap.add_argument("--at"); ap.add_argument("--out"); ap.add_argument("--cache"); ap.add_argument("--max-cells")
    ap.add_argument("--category"); ap.add_argument("--transit"); ap.add_argument("--roads"); ap.add_argument("--to")
    ap.add_argument("--sector-km"); ap.add_argument("--no-priority", action="store_true")
    person.add_args(ap)
    ap.parse_args(runner.build_args({**VALUES, "priority": False, "to": (41.48, 34.8), "sector_km": 2}, tmp_path))


@pytest.mark.parametrize("since", ["", "yesterday", "10/10/2026 08:00"])
def test_bad_time(tmp_path, since):
    with pytest.raises(ValueError):
        runner.build_args({**VALUES, "since": since}, tmp_path)


def test_interpreter(tmp_path, monkeypatch):
    py = tmp_path / "python3"
    py.write_text("")
    assert runner.interpreter(str(py)) == [str(py)]
    uv = tmp_path / "uv"
    uv.write_text("")
    assert runner.interpreter(str(uv)) == [str(uv), "run", "--quiet", "--script"]
    with pytest.raises(RuntimeError, match="Not found"):
        runner.interpreter(str(tmp_path / "missing" / "uv"))
    monkeypatch.setattr(runner.shutil, "which", lambda _: None)
    monkeypatch.setattr(runner, "UV_PLACES", [])
    with pytest.raises(RuntimeError, match="uv was not found"):
        runner.interpreter("")


def test_geotransform_matches_reach_grid():
    import reach
    g = reach.Grid(41.469, 34.7672, 5000, 50)
    x0, dx, _, y0, _, dy = runner.geotransform(g.meta())
    for r, c in [(0, 0), (g.n, g.n), (g.size - 1, 3)]:
        lat, lon = g.to_ll(r, c)
        assert x0 + (c + 0.5) * dx == pytest.approx(float(lon), abs=1e-9)
        assert y0 + (r + 0.5) * dy == pytest.approx(float(lat), abs=1e-9)


def test_band_edges():
    assert runner.band_edges([0.5, 1, 2, 4, 8], 2.2, 11.8) == [0.0, 0.5, 1.0, 2.0, 2.2, 4.0, 8.0, 11.8]


def test_split_geojson(tmp_path):
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "likely"}, "geometry": {"type": "MultiLineString", "coordinates": [[[0, 0], [1, 1]]]}},
        {"type": "Feature", "properties": {"name": "last seen"}, "geometry": {"type": "Point", "coordinates": [0, 0]}}]}
    (tmp_path / "reach.geojson").write_text(json.dumps(fc))
    out = runner.split_geojson(tmp_path / "reach.geojson", tmp_path)
    assert json.loads(out["lines"].read_text())["features"][0]["properties"]["name"] == "likely"
    assert json.loads(out["points"].read_text())["features"][0]["properties"]["name"] == "last seen"


def test_run_streams_and_fails(tmp_path):
    got = []
    runner.run([sys.executable, "-c", "print('a'); print('b')"], tmp_path, got.append, lambda: False)
    assert got == ["a", "b"]
    with pytest.raises(RuntimeError, match="exit 3"):
        runner.run([sys.executable, "-c", "import sys; print('boom'); sys.exit(3)"], tmp_path, got.append, lambda: False)
    with pytest.raises(InterruptedError):
        runner.run([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, got.append, lambda: True)


# ---------------------------------------------------------------- access after an earthquake

def test_access_args_from_ems_code():
    args = runner.build_access_args({"ems": " emsr648 ", "aoi": "11, 18", "sources": [(36.48, 36.35)],
                                     "targets": [(36.51, 36.37)], "routes": 2, "edge_entries": False}, Path("/o"))
    assert args[:2] == ["--out", "/o"]
    assert args[args.index("--ems") + 1] == "EMSR648"
    assert [args[i + 1] for i, a in enumerate(args) if a == "--aoi"] == ["11", "18"]
    assert args[args.index("--from") + 1] == "36.480000,36.350000"            # lat,lon as access.py reads it
    assert args[args.index("--route-to") + 1] == "36.510000,36.370000"
    assert args[args.index("--routes") + 1] == "2" and "--no-edge-entries" in args


def test_access_args_from_zip(tmp_path):
    z = tmp_path / "EMSR648_AOI18_GRA_PRODUCT_r1_RTP01_v1_vector.zip"
    z.write_bytes(b"PK")
    args = runner.build_access_args({"zips": [z], "routes": 5, "edge_entries": True}, tmp_path)
    assert args[args.index("--ems-zip") + 1] == str(z) and "--ems" not in args and "--no-edge-entries" not in args


@pytest.mark.parametrize("p, msg", [
    ({}, "Give an EMS activation code"),
    ({"ems": "EMSR648"}, "area of interest number"),
    ({"aoi": "18"}, "Give the EMS activation code"),
    ({"ems": "EMS648", "aoi": "18"}, "not a Copernicus EMS activation code"),
    ({"ems": "EMSR648", "aoi": "x"}, "is not a number"),
    ({"zips": ["/nope.zip"]}, "EMS package not found"),
])
def test_access_args_refused(p, msg):
    with pytest.raises(ValueError, match=msg):
        runner.build_access_args(p, Path("/o"))


def test_access_layers(tmp_path):
    feats = [
        {"type": "Feature", "properties": {"state": "closed", "reason": "debris", "class": "local"},
         "geometry": {"type": "LineString", "coordinates": [[36.37, 36.51], [36.371, 36.511]]}},
        {"type": "Feature", "properties": {"name": "cut-off cluster C1", "id": "C1", "buildings": 24},
         "geometry": {"type": "Point", "coordinates": [36.37, 36.51]}},
        {"type": "Feature", "properties": {"name": "route to C1", "summary": "4.0 km"},
         "geometry": {"type": "LineString", "coordinates": [[36.34, 36.47], [36.37, 36.51]]}}]
    (tmp_path / "access.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    (tmp_path / "buildings.csv").write_text("lat,lon,damage,minutes_before,minutes_after,cut_off\n"
                                            "36.528250,36.377792,Damaged,1.4,1.4,0\n36.51,36.37,Destroyed,2.0,,1\n")
    (tmp_path / "access.json").write_text(json.dumps({"entry_points": [{"lat": 36.47, "lon": 36.34}]}))
    out = runner.access_layers(tmp_path)
    load = lambda k: json.loads(out[k].read_text())["features"]  # noqa: E731
    assert [f["properties"]["state"] for f in load("roads")] == ["closed"]
    assert load("clusters")[0]["properties"]["id"] == "C1"
    assert load("routes")[0]["properties"]["name"] == "route to C1"
    b = load("buildings")
    assert b[0]["geometry"]["coordinates"] == [36.377792, 36.52825]
    assert b[1]["properties"] == {"damage": "Destroyed", "minutes_before": 2.0, "minutes_after": None, "cut_off": 1}
    assert load("entries")[0]["geometry"]["coordinates"] == [36.34, 36.47]


def test_access_summary_on_kirikhan_example():
    rep = json.loads((HERE.parent.parent / "examples" / "kirikhan_earthquake_access" / "access.json").read_text(encoding="utf-8"))
    text = "\n".join(runner.access_summary(rep))
    assert "475 of 5918 segments closed (25.23 km)" in text
    assert "39 buildings, 35 of the 1147 damaged or destroyed" in text
    assert "Route to Cluster C1" in text
