"""Offline checks of the RustGIS plugin's glue: no network, no RustGIS needed.

    uv run --with numpy --with rasterio --with pytest pytest rustgis/tests
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"
SCRIPTS = PLUGIN.parent.parent / "skills" / "sar-sleuth" / "scripts"
sys.path[:0] = [str(PLUGIN), str(SCRIPTS)]

import main  # noqa: E402
from rustgis_plugin import Request  # noqa: E402


def test_manifest_matches_handler():
    m = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    assert m["runtime"] == "process" and [t["id"] for t in m["tools"]] == ["reach"]
    assert main.skill_dir().name == "sar-sleuth"


def test_grid_transform_matches_reach_grid():
    """Cell centres from the GeoTIFF transform land where reach.py's Grid puts them."""
    import reach
    g = reach.Grid(41.469, 34.7672, 5000, 50)
    tf = main.grid_transform(g.meta())
    for r, c in [(0, 0), (g.n, g.n), (g.size - 1, 3)]:
        lon, lat = tf @ (c + 0.5, r + 0.5)
        lat_g, lon_g = g.to_ll(r, c)
        assert lat == pytest.approx(float(lat_g), abs=1e-9)
        assert lon == pytest.approx(float(lon_g), abs=1e-9)


def test_band_edges():
    assert main.band_edges([0.5, 1, 2, 4, 8], 2.2, 11.8) == [0.0, 0.5, 1.0, 2.0, 2.2, 4.0, 8.0, 11.8]


def test_time_zones(tmp_path):
    import reach
    g = reach.Grid(41.0, 34.0, 1000, 100)
    t = np.hypot(g.x, g.y) / 1000.0                     # 1 km per hour
    t[0, 0] = np.inf
    np.save(tmp_path / "time.npy", t.astype("float32"))
    rep = {"budget": {"likely": {"walk_equiv_hours": 0.4}, "max": {"walk_equiv_hours": 0.8}}, "hourly": {"0.5": {}}}
    feats = main.time_zones(tmp_path, g.meta(), rep)
    labels = {f["properties"]["label"] for f in feats}
    assert labels == {"0–0.4 h", "0.4–0.5 h", "0.5–0.8 h"}
    zones = {f["properties"]["label"]: f["properties"]["zone"] for f in feats}
    assert zones["0–0.4 h"] == "likely" and zones["0.5–0.8 h"] == "max"


def test_build_args_reads_points(tmp_path):
    pt = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [34.7672, 41.469]}}]}
    req = Request({"kind": "tool", "id": "reach", "layers": {"LS": pt, "Dest": pt},
                   "params": {"lastSeen": "LS", "destination": "Dest", "since": "2026-10-10T08:00+03:00", "age": 69,
                              "sex": "f", "dementia": True, "priority": False}})
    a = main.build_args(req, tmp_path)
    assert a[a.index("--at") + 1] == "41.469,34.7672" and a[a.index("--to") + 1] == "41.469,34.7672"
    assert "--dementia" in a and "--no-priority" in a and a[a.index("--sex") + 1] == "f"


def test_missing_time_is_an_error():
    req = {"abi": 1, "kind": "tool", "id": "reach", "lang": "en",
           "layers": {"LS": {"type": "FeatureCollection", "features": [
               {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [34, 41]}}]}},
           "params": {"lastSeen": "LS", "age": 30}}
    p = subprocess.run([sys.executable, "main.py"], cwd=PLUGIN, input=json.dumps(req) + "\n",
                       capture_output=True, text=True, timeout=60)
    last = json.loads(p.stdout.strip().splitlines()[-1])
    assert "Last seen at" in last["error"]
