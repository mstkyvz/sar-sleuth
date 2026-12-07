"""sar-sleuth for RustGIS: the reach map as a geoprocessing tool.

The tool runs the skill's own reach.py, unchanged, in this plugin's Python environment, and turns
what it writes into map layers:

- walking-time zones as polygons (hourly bands, the likely zone and the physical limit),
- the contour lines, found-distance rings, routes and corridor from reach.geojson,
- the farthest points, reachable stops and the last seen point,
- the ranked search sectors from sectors.geojson.

The walking-time and probability grids are also written as GeoTIFFs (EPSG:4326) in the output
folder, with reach.json, the PNG maps and a GPX file per sector.

Try it on the command line:

    rustgis-cli run --cmd 'layer.addDataText={"fileName": "ls.csv", "text": "lat,lon\\n41.469,34.7672", "x": "lon", "y": "lat"}' \\
      --cmd 'gp.run={"tool": "plugin:sar-sleuth/reach", "params": {"lastSeen": "ls", "since": "2026-10-10T08:00+03:00", "hours": 24, "age": 69, "sex": "f"}}'
"""

from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from rustgis_plugin import Request, ToolOutput, geojson, host, serve

HERE = Path(__file__).resolve().parent
#: Packaged: the skill is copied into the plugin. Developing: the plugin folder sits in the repository.
SKILL_DIRS = [HERE / "skill", HERE.parent.parent / "skills" / "sar-sleuth"]

M_LAT = 110_574.0       # as in reach.py's Grid
M_LON_EQ = 111_320.0

_child: subprocess.Popen | None = None


def skill_dir() -> Path:
    for d in SKILL_DIRS:
        if (d / "scripts" / "reach.py").is_file():
            return d
    raise FileNotFoundError("sar-sleuth's scripts are missing: expected skill/scripts/reach.py beside main.py")


def cache_root() -> Path:
    base = os.environ.get("SAR_SLEUTH_CACHE")
    if base:
        return Path(base)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "sar-sleuth"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "sar-sleuth"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "sar-sleuth"


def first_point(req: Request, param: str) -> tuple[float, float] | None:
    """(lat, lon) of the first point feature of a layer parameter, None when the parameter is empty."""
    if not req.params.get(param):
        return None
    for f in req.features(param):
        g = f.get("geometry") or {}
        if g.get("type") == "Point":
            lon, lat = g["coordinates"][:2]
            return float(lat), float(lon)
        if g.get("type") == "MultiPoint" and g.get("coordinates"):
            lon, lat = g["coordinates"][0][:2]
            return float(lat), float(lon)
    raise ValueError(f"'{req.params[param]}' has no point")


def build_args(req: Request, out: Path) -> list[str]:
    p = req.params
    at = first_point(req, "lastSeen")
    since = str(p.get("since") or "").strip()
    if not since:
        raise ValueError("'Last seen at' is required, e.g. 2026-10-13T14:00+03:00")
    if p.get("age") in (None, ""):
        raise ValueError("'Age' is required")
    args = ["--at", f"{at[0]},{at[1]}", "--since", since, "--hours", str(float(p.get("hours") or 24)),
            "--age", str(float(p["age"])), "--out", str(out), "--cache", str(cache_root() / "data")]
    for name in ("sex", "fitness", "mobility", "category", "transit", "roads"):
        if p.get(name):
            args += [f"--{name}", str(p[name])]
    for flag in ("dementia", "injured"):
        if p.get(flag):
            args.append(f"--{flag}")
    if p.get("priority") is False:
        args.append("--no-priority")
    if p.get("sectorKm"):
        args += ["--sector-km", str(float(p["sectorKm"]))]
    if p.get("maxCells"):
        args += ["--max-cells", str(int(p["maxCells"]))]
    dest = first_point(req, "destination")
    if dest:
        args += ["--to", f"{dest[0]},{dest[1]}"]
    return args


def run_reach(args: list[str]) -> None:
    """Runs reach.py, passing its log lines on as progress; raises with its last lines when it fails."""
    global _child
    scripts = skill_dir() / "scripts"
    cmd = [sys.executable, "-u", str(scripts / "reach.py"), *args]
    host.log("reach.py " + " ".join(args))
    _child = subprocess.Popen(cmd, cwd=scripts, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    tail: list[str] = []
    for line in _child.stdout:
        line = line.rstrip()
        if not line:
            continue
        tail = (tail + [line])[-25:]
        if not line.startswith((" ", "{", "}", "\"", "[", "]")):     # skip the JSON summary reach.py prints last
            host.progress(line[:200])
    code = _child.wait()
    _child = None
    if code:
        raise RuntimeError(f"reach.py failed (exit {code}):\n" + "\n".join(tail[-12:]))


def stop_child(*_: object) -> None:
    if _child and _child.poll() is None:
        _child.terminate()
    sys.exit(1)


# ---------------------------------------------------------------- grids

def grid_transform(grid: dict):
    """Affine of reach.py's grid in degrees: rows run south at res/M_LAT, columns east at res/(M_LON_EQ cos lat0)."""
    from rasterio.transform import Affine
    n, res, lat0, lon0 = grid["n"], grid["res_m"], grid["lat0"], grid["lon0"]
    dx = res / (M_LON_EQ * math.cos(math.radians(lat0)))
    dy = res / M_LAT
    return Affine(dx, 0, lon0 - (n + 0.5) * dx, 0, -dy, lat0 + (n + 0.5) * dy)


def write_geotiffs(out: Path, grid: dict) -> list[str]:
    import numpy as np
    import rasterio
    written = []
    for name in ("time", "time_transit", "prob", "excess"):
        src = out / f"{name}.npy"
        if not src.is_file():
            continue
        a = np.load(src).astype("float32")
        a[~np.isfinite(a)] = np.nan
        dst = out / f"{name}.tif"
        with rasterio.open(dst, "w", driver="GTiff", width=a.shape[1], height=a.shape[0], count=1, dtype="float32",
                           crs="EPSG:4326", transform=grid_transform(grid), nodata=float("nan"), compress="deflate") as f:
            f.write(a, 1)
        written.append(dst.name)
    return written


def band_edges(hourly: list[float], likely: float, limit: float) -> list[float]:
    edges = sorted({round(h, 4) for h in hourly if 0 < h < limit} | {round(likely, 4), round(limit, 4)})
    return [0.0] + [e for e in edges if e > 0]


def time_zones(out: Path, grid: dict, rep: dict) -> list[dict]:
    """Walking-time bands as polygons, each tagged likely or max."""
    import numpy as np
    from rasterio.features import shapes
    t = np.load(out / "time.npy")
    likely = rep["budget"]["likely"]["walk_equiv_hours"]
    limit = rep["budget"]["max"]["walk_equiv_hours"]
    edges = band_edges([float(h) for h in rep.get("hourly", {})], likely, limit)
    band = np.zeros(t.shape, dtype="int16")
    for i in range(1, len(edges)):
        band[np.isfinite(t) & (t > edges[i - 1]) & (t <= edges[i])] = i
    band[np.isfinite(t) & (t <= 0)] = 1
    feats = []
    for geom, v in shapes(band, mask=band > 0, transform=grid_transform(grid)):
        i = int(v)
        lo, hi = edges[i - 1], edges[i]
        feats.append(geojson.feature(geom, {
            "band": i, "from_h": round(lo, 2), "to_h": round(hi, 2), "label": f"{lo:g}–{hi:g} h",
            "zone": "likely" if hi <= likely + 1e-6 else "max",
        }))
    feats.sort(key=lambda f: f["properties"]["band"])
    return feats


# ---------------------------------------------------------------- tool

def by_geometry(fc: dict) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {"lines": [], "points": []}
    for f in fc.get("features", []):
        kind = (f.get("geometry") or {}).get("type", "")
        groups["points" if "Point" in kind else "lines"].append(f)
    return groups


def summary(rep: dict) -> list[str]:
    b, lk, mx = rep["budget"], rep.get("likely", {}), rep.get("max", {})
    msgs = [
        f"Likely zone: {b['likely']['walk_equiv_hours']:.1f} h of walking, {lk.get('area_km2', 0)} km², up to {lk.get('max_km', 0)} km "
        f"(median {lk.get('median_km', 0)} km).",
        f"Physical limit: {b['max']['walk_equiv_hours']:.1f} h, {mx.get('area_km2', 0)} km², up to {mx.get('max_km', 0)} km.",
    ]
    r = rep.get("rings", {})
    if r.get("km"):
        msgs.append(f"Found-distance rings ({r['category']}, {r['terrain']}, n={r.get('n')}): "
                    + ", ".join(f"{q}% ≤ {km} km" for q, km in r["km"].items()))
    pr = rep.get("priority")
    if pr:
        top = pr.get("top", [])
        if top:
            msgs.append(f"Search sectors: {pr['sectors']} of {pr['sector_km']} km; the top 5 hold "
                        f"{top[min(4, len(top) - 1)]['cum_poa']:.0%} of the probability.")
    wx = rep.get("weather") or {}
    if wx.get("flags"):
        msgs.append("Weather: " + "; ".join(wx["flags"]))
    tr = rep.get("transit") or {}
    if tr.get("status"):
        msgs.append(f"Transit: {tr['status']}")
    msgs += [f"WARNING: {w}" for w in rep.get("warnings", [])]
    msgs.append(rep.get("notice", ""))
    return [m for m in msgs if m]


def reach(req: Request) -> ToolOutput:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(req.params.get("outDir") or (cache_root() / "runs" / stamp)).expanduser()
    if not out.is_absolute():
        out = cache_root() / "runs" / out
    out.mkdir(parents=True, exist_ok=True)
    run_reach(build_args(req, out))

    rep = json.loads((out / "reach.json").read_text(encoding="utf-8"))
    grid = rep["grid"]
    host.progress("Building layers")
    tifs = write_geotiffs(out, grid)
    o = ToolOutput()
    o.layer("Walking time zones", geojson.collection(time_zones(out, grid, rep)))
    parts = by_geometry(json.loads((out / "reach.geojson").read_text(encoding="utf-8")))
    if parts["lines"]:
        o.layer("Reach lines", geojson.collection(parts["lines"]))
    if parts["points"]:
        o.layer("Reach points", geojson.collection(parts["points"]))
    sectors = out / "sectors.geojson"
    if sectors.is_file():
        o.layer("Search sectors", json.loads(sectors.read_text(encoding="utf-8")))
    for m in summary(rep):
        o.message(m)
    o.message(f"Output folder: {out} ({', '.join(tifs)}, reach.json, PNG maps"
              + (", sectors.csv, gpx/" if sectors.is_file() else "") + ")")
    return o


def handle(req: Request) -> ToolOutput:
    if req.kind == "tool" and req.id == "reach":
        return reach(req)
    raise ValueError(f"sar-sleuth has no '{req.id}'")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop_child)
    serve(handle)
