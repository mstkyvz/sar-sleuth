"""Builds the RustGIS plugin package: dist/<id>-<version>.rgplugin.

The package holds plugin/ (manifest, main.py, SDK, requirements) and a copy of the skill's scripts
and data under skill/, so the installed plugin runs without the repository.

    python rustgis/package.py            # from the repository root
    rustgis-cli plugins install dist/sar-sleuth-0.1.0.rgplugin
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLUGIN = HERE / "plugin"
SKILL = ROOT / "skills" / "sar-sleuth"
SKILL_PARTS = ["scripts", "data"]
SKIP = {"__pycache__", ".DS_Store", ".pytest_cache"}


def files(base: Path):
    for p in sorted(base.rglob("*")):
        if p.is_file() and not SKIP.intersection(p.parts) and p.suffix != ".pyc":
            yield p


def main() -> None:
    manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"{manifest['id']}-{manifest['version']}.rgplugin"
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files(PLUGIN):
            z.write(p, p.relative_to(PLUGIN).as_posix())
            n += 1
        for part in SKILL_PARTS:
            for p in files(SKILL / part):
                z.write(p, (Path("skill") / p.relative_to(SKILL)).as_posix())
                n += 1
    print(f"{out} ({n} files, {out.stat().st_size / 1024:.0f} KiB)")


if __name__ == "__main__":
    main()
