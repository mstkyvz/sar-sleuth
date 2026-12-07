"""Runs the skill's reach.py and reads what it wrote. No QGIS imports here, so it can be tested on its own.

reach.py runs unchanged, in its own environment: `uv run --script` builds it from the script's
inline dependencies (numpy, scipy, rasterio...) on first use and caches it, so nothing is installed
into QGIS's Python. A Python that already has those packages can be given instead.
"""

from __future__ import annotations

import math
import os
import queue
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
#: Packaged: the skill is copied into the plugin. Developing: the plugin sits in the repository.
SKILL_DIRS = [HERE / "skill", HERE.parent.parent / "skills" / "sar-sleuth"]

M_LAT = 110_574.0       # as in reach.py's Grid
M_LON_EQ = 111_320.0

SEX = ["any", "m", "f"]
FITNESS = ["normal", "low", "high"]
MOBILITY = ["normal", "limp", "cane", "walker"]
CATEGORY = ["auto", "child_1_3", "child_4_6", "child_7_12", "child_13_15", "dementia", "elderly", "hiker", "hunter",
            "forager", "shepherd", "despondent", "mental_illness", "intellectual_disability", "autism", "any"]
TRANSIT = ["auto", "yes", "no"]
ROADS = ["auto", "overture", "overpass", "none"]

#: Where uv usually is: QGIS on macOS starts with a bare PATH, so look beyond it.
UV_PLACES = ["~/.local/bin/uv", "~/.cargo/bin/uv", "/opt/homebrew/bin/uv", "/usr/local/bin/uv",
             "/Library/Frameworks/Python.framework/Versions/Current/bin/uv", "~/AppData/Local/Programs/uv/uv.exe",
             "~/.local/bin/uv.exe"]

UV_MISSING = ("uv was not found. Install it (https://docs.astral.sh/uv/getting-started/installation/: "
              "'curl -LsSf https://astral.sh/uv/install.sh | sh' on macOS and Linux, "
              "'powershell -c \"irm https://astral.sh/uv/install.ps1 | iex\"' on Windows), "
              "or give the path to uv, or to a Python that has numpy, scipy, pillow, rasterio, scikit-image, duckdb "
              "and pandas, in the algorithm's advanced parameters.")


def skill_dir() -> Path:
    for d in SKILL_DIRS:
        if (d / "scripts" / "reach.py").is_file():
            return d
    raise FileNotFoundError("sar-sleuth's scripts are missing: expected skill/scripts/reach.py in the plugin folder")


def cache_root() -> Path:
    base = os.environ.get("SAR_SLEUTH_CACHE")
    if base:
        return Path(base)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "sar-sleuth"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "sar-sleuth"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "sar-sleuth"


def find_uv(given: str = "") -> str | None:
    if given:
        return given
    found = shutil.which("uv")
    if found:
        return found
    for p in UV_PLACES:
        q = Path(p).expanduser()
        if q.is_file():
            return str(q)
    return None


def interpreter(given: str = "") -> list[str]:
    """The command that runs reach.py: `uv run --script`, or a given Python."""
    given = (given or "").strip()
    if given and not (Path(given).expanduser().is_file() or shutil.which(given)):
        raise RuntimeError(f"Not found: {given}. " + UV_MISSING.replace("uv was not found. ", ""))
    if given and "uv" not in Path(given).name.lower():
        return [given]
    uv = find_uv(given)
    if not uv:
        raise RuntimeError(UV_MISSING)
    return [uv, "run", "--quiet", "--script"]


def build_args(p: dict, out: Path) -> list[str]:
    """reach.py's arguments from the algorithm's values.

    p: at (lat, lon), since, hours, age, sex, fitness, mobility, category, transit, roads (strings),
    dementia, injured, priority (bools), sector_km, max_cells, to (lat, lon) or None.
    """
    since = str(p.get("since") or "").strip()
    if not since:
        raise ValueError("Give the time last seen, e.g. 2026-10-13T14:00+03:00")
    try:
        datetime.fromisoformat(since)
    except ValueError:
        raise ValueError(f"Time last seen '{since}' is not an ISO time: write it like 2026-10-13T14:00+03:00") from None
    lat, lon = p["at"]
    args = ["--at", f"{lat:.6f},{lon:.6f}", "--since", since, "--hours", f"{float(p.get('hours') or 24):g}",
            "--age", f"{float(p['age']):g}", "--out", str(out), "--cache", str(cache_root() / "data")]
    for name in ("sex", "fitness", "mobility", "category", "transit", "roads"):
        if p.get(name):
            args += [f"--{name}", str(p[name])]
    for flag in ("dementia", "injured"):
        if p.get(flag):
            args.append(f"--{flag}")
    if not p.get("priority", True):
        args.append("--no-priority")
    if p.get("sector_km"):
        args += ["--sector-km", f"{float(p['sector_km']):g}"]
    if p.get("max_cells"):
        args += ["--max-cells", str(int(p["max_cells"]))]
    if p.get("to"):
        args += ["--to", f"{p['to'][0]:.6f},{p['to'][1]:.6f}"]
    return args


def run(cmd: list[str], cwd: Path, on_line: Callable[[str], None], canceled: Callable[[], bool]) -> None:
    """Runs cmd, giving each output line to on_line; stops it when canceled() turns true."""
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            text=True, encoding="utf-8", errors="replace", env=env, **kw)
    lines: queue.Queue = queue.Queue()

    def read() -> None:
        with proc.stdout:
            for line in proc.stdout:
                lines.put(line.rstrip())
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    tail: list[str] = []
    while True:
        if canceled():
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise InterruptedError("canceled")
        try:
            line = lines.get(timeout=0.2)
        except queue.Empty:
            continue
        if line is None:
            break
        if line:
            tail = (tail + [line])[-15:]
            on_line(line)
    code = proc.wait()
    if code:
        raise RuntimeError(f"reach.py failed (exit {code}):\n" + "\n".join(tail))


# ---------------------------------------------------------------- grids

def geotransform(grid: dict) -> tuple[float, float, float, float, float, float]:
    """GDAL geotransform of reach.py's grid in degrees (rows south at res/M_LAT, columns east at res/(M_LON_EQ cos lat0))."""
    n, res, lat0, lon0 = grid["n"], grid["res_m"], grid["lat0"], grid["lon0"]
    dx = res / (M_LON_EQ * math.cos(math.radians(lat0)))
    dy = res / M_LAT
    return (lon0 - (n + 0.5) * dx, dx, 0.0, lat0 + (n + 0.5) * dy, 0.0, -dy)


def write_geotiffs(out: Path, grid: dict) -> dict[str, Path]:
    """time.npy, prob.npy... as float32 GeoTIFFs in EPSG:4326, with NaN where there is no value."""
    import numpy as np
    from osgeo import gdal, osr
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    written = {}
    for name in ("time", "time_transit", "prob", "excess"):
        src = out / f"{name}.npy"
        if not src.is_file():
            continue
        a = np.load(src).astype("float32")
        a[~np.isfinite(a)] = np.nan
        if name == "prob":
            a[a <= 0] = np.nan
        dst = out / f"{name}.tif"
        ds = gdal.GetDriverByName("GTiff").Create(str(dst), a.shape[1], a.shape[0], 1, gdal.GDT_Float32,
                                                  options=["COMPRESS=DEFLATE", "TILED=YES"])
        ds.SetGeoTransform(geotransform(grid))
        ds.SetProjection(srs.ExportToWkt())
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(float("nan"))
        band.WriteArray(a)
        band.ComputeStatistics(False)
        ds = None
        written[name] = dst
    return written


def split_geojson(src: Path, out: Path) -> dict[str, Path]:
    """reach.geojson holds lines and points together; write them as two files."""
    import json
    fc = json.loads(src.read_text(encoding="utf-8"))
    parts: dict[str, list] = {"lines": [], "points": []}
    for f in fc.get("features", []):
        kind = (f.get("geometry") or {}).get("type", "")
        parts["points" if "Point" in kind else "lines"].append(f)
    written = {}
    for name, feats in parts.items():
        if feats:
            p = out / f"reach_{name}.geojson"
            p.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False), encoding="utf-8")
            written[name] = p
    return written


def summary(rep: dict) -> list[str]:
    b, lk, mx = rep["budget"], rep.get("likely", {}), rep.get("max", {})
    msgs = [
        f"Likely zone: {b['likely']['walk_equiv_hours']:.1f} h of walking, {lk.get('area_km2', 0)} km², up to {lk.get('max_km', 0)} km "
        f"(median {lk.get('median_km', 0)} km).",
        f"Physical limit: {b['max']['walk_equiv_hours']:.1f} h, {mx.get('area_km2', 0)} km², up to {mx.get('max_km', 0)} km.",
    ]
    r = rep.get("rings", {})
    if r.get("km"):
        msgs.append(f"Found-distance rings ({r['category']}, {r['terrain']}): " + ", ".join(f"{q}% ≤ {km} km" for q, km in r["km"].items()))
    pr = rep.get("priority")
    if pr and pr.get("top"):
        top = pr["top"]
        msgs.append(f"Search sectors: {pr['sectors']} of {pr['sector_km']} km; the top 5 hold {top[min(4, len(top) - 1)]['cum_poa']:.0%} of the probability.")
    wx = rep.get("weather") or {}
    if wx.get("flags"):
        msgs.append("Weather: " + "; ".join(wx["flags"]))
    tr = rep.get("transit") or {}
    if tr.get("status"):
        msgs.append(f"Transit: {tr['status']}")
    msgs += [f"WARNING: {w}" for w in rep.get("warnings", [])]
    if rep.get("notice"):
        msgs.append(rep["notice"])
    return msgs


def band_edges(hourly: list[float], likely: float, limit: float) -> list[float]:
    """Class edges for the walking-time raster: the hourly lines, the likely budget and the limit."""
    edges = sorted({round(h, 4) for h in hourly if 0 < h < limit} | {round(likely, 4), round(limit, 4)})
    return [0.0] + [e for e in edges if e > 0]
