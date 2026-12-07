# sar-sleuth for RustGIS

A [RustGIS](https://github.com/opengeos/RustGIS) process plugin that runs `reach.py` as a
geoprocessing tool: **Tools › Plugins › Search and Rescue › Reach Map**.

Pick a point layer for the last seen point, enter the time, age and the rest. The tool adds:

| Layer | What |
|---|---|
| Walking time zones | polygons per walking-time band (`label`, `from_h`, `to_h`, `zone` = likely / max) |
| Reach lines | likely and max contours, hourly lines, found-distance rings, routes, corridor |
| Reach points | farthest point per direction, reachable stops, the last seen point |
| Search sectors | ranked sectors with `poa` and `cum_poa` |

Its output folder also gets `time.tif` and `prob.tif` (EPSG:4326, add them with **Add Data**),
`reach.json`, the PNG maps, `sectors.csv` and a GPX per sector. Tip: style the zones with
graduated colours on `band`, and the sectors on `poa`.

The script runs unchanged in the plugin's own Python environment, which RustGIS builds from
`plugin/requirements.txt` on install. Downloads are cached in `~/Library/Caches/sar-sleuth`
(macOS), `%LOCALAPPDATA%\sar-sleuth` (Windows) or `~/.cache/sar-sleuth`; set `SAR_SLEUTH_CACHE` to change it.

## Install

```sh
python rustgis/package.py                                   # dist/sar-sleuth-0.1.0.rgplugin
rustgis-cli plugins install dist/sar-sleuth-0.1.0.rgplugin  # or Plugin Manager › Install From File
```

While developing, add `rustgis/plugin/` with **Plugin Manager › Settings › Add Plugin Folder…**: it
runs the scripts in `skills/sar-sleuth/` directly.

Process plugins run in the desktop app, `rustgis-cli` and the `rustgis` Python package, not the web app.

## Tests

```sh
uv run --no-project --with numpy --with scipy --with pillow --with rasterio --with scikit-image \
  --with duckdb --with pandas --with pytest pytest rustgis/tests
```
