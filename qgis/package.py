"""Builds the QGIS plugin zip: dist/sar_sleuth-<version>.zip, ready for Plugins › Install from ZIP.

The zip holds the sar_sleuth/ package and a copy of the skill's scripts and data under
sar_sleuth/skill/, so the installed plugin runs without the repository.

    python qgis/package.py           # from the repository root
"""

from __future__ import annotations

import configparser
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PKG = HERE / "sar_sleuth"
SKILL = ROOT / "skills" / "sar-sleuth"
SKIP = {"__pycache__", ".DS_Store", ".pytest_cache", "skill"}


def files(base: Path, skip=SKIP):
    for p in sorted(base.rglob("*")):
        if p.is_file() and not skip.intersection(p.relative_to(base).parts) and p.suffix != ".pyc":
            yield p


def main() -> None:
    meta = configparser.ConfigParser()
    meta.read(PKG / "metadata.txt", encoding="utf-8")
    version = meta["general"]["version"]
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"sar_sleuth-{version}.zip"
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files(PKG):
            z.write(p, (Path("sar_sleuth") / p.relative_to(PKG)).as_posix())
            n += 1
        for part in ("scripts", "data"):
            for p in files(SKILL / part, {"__pycache__", ".DS_Store"}):
                z.write(p, (Path("sar_sleuth/skill") / p.relative_to(SKILL)).as_posix())
                n += 1
        lic = ROOT / "LICENSE"
        if lic.is_file():
            z.write(lic, "sar_sleuth/LICENSE")
            n += 1
    print(f"{out} ({n} files, {out.stat().st_size / 1024:.0f} KiB)")


if __name__ == "__main__":
    main()
