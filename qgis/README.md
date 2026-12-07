# sar-sleuth for QGIS

A QGIS plugin that adds sar-sleuth's reach map to the Processing Toolbox:
**sar-sleuth › Search and rescue › Reach map (missing person)**. It works in QGIS 3.34 and later
and in QGIS 4 (Qt6).

<img src="../docs/img/qgis_reach.gif" width="720" alt="QGIS reach map over OpenStreetMap: the area reachable on foot grows hour by hour out to the physical limit, then the ranked search sectors">

*Boyabat (Sinop), 69-year-old woman, 24 hours: the area she could reach on foot, hour by hour, then
the likely zone (red), the physical limit (dashed) and the ranked search sectors. Rendered by QGIS
from the plugin's own layers and styles.*

<table>
<tr>
<td width="62%"><img src="../docs/img/qgis_screenshot.png" alt="QGIS 4.4 with the results loaded as a styled group: search sectors numbered by rank, likely zone, found-distance rings, last seen point"></td>
<td width="38%"><img src="../docs/img/qgis_dialog.png" alt="The Reach map algorithm dialog: last seen point, time, hours, age, sex, fitness, mobility"></td>
</tr>
<tr>
<td><sub>The results in QGIS 4.4: one group, styled, with a legend.</sub></td>
<td><sub>The algorithm dialog.</sub></td>
</tr>
</table>

## Install

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), which runs the
   model in its own Python environment, so nothing is installed into QGIS's Python:
   - macOS and Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows: `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Build the plugin zip from the repository root: `python qgis/package.py`. This writes
   `dist/sar_sleuth-0.1.0.zip`.
3. In QGIS, open **Plugins › Manage and Install Plugins › Install from ZIP** and pick the zip.

The first run makes the model's environment (numpy, scipy, rasterio and the rest, a few hundred
MB) and downloads elevation, land cover and roads for the area. That takes a few minutes. Later
runs over the same area take under a minute.

## Use

Open the algorithm. Click the last seen point on the map, then enter:

- **Time last seen:** ISO time with the UTC offset, for example `2026-10-13T14:00+03:00`.
- **Hours since last seen.**
- **Who the person is:** age, sex, fitness, mobility, dementia, injured, and the behaviour
  category.

You can also click the place they were heading for. The search sectors are on by default.

The results are added to the map as one group, already styled:

| Layer | What |
|---|---|
| Walking time (h) | hours of walking from the last seen point. Warm colours are inside the likely zone, green and blue lie out to the physical limit. |
| Probability | probability per cell. Hidden at first, because the sectors already show it. |
| Search sectors | ranked sectors with `poa` (probability of area) and `cum_poa`. The top 15 are labelled by rank. |
| Reach lines | the likely and max contours, hourly lines, found-distance rings, routes to the farthest points, and the route and corridor to the destination |
| Reach points | the last seen point, the farthest point per direction, and stops reachable by vehicle |

The **output folder** keeps everything: `time.tif`, `prob.tif`, the GeoJSON layers, `reach.json`
with every number and assumption, the PNG maps, `sectors.csv` and a **GPX per sector** for the
teams' GPS units. QGIS deletes its default temporary folder on exit, so pick a folder of your own
to keep these files.

**Advanced parameters:**
- the public transport and road sources;
- the sector size and the grid size;
- *uv or Python*: the path to uv when QGIS can't find it, or to a Python that has numpy, scipy,
  pillow, rasterio, scikit-image, duckdb and pandas.

From the command line:

```sh
qgis_process run sar_sleuth:reach --LAST_SEEN="34.7672,41.469 [EPSG:4326]" \
  --SINCE=2026-10-10T08:00+03:00 --HOURS=24 --AGE=69 --SEX=2 --OUTPUT_FOLDER=out/boyabat
```

## How it works

The plugin runs `skills/sar-sleuth/scripts/reach.py` unchanged, with `uv run --script`, and
streams its log into the algorithm dialog. **Cancel** stops it. After the script finishes, the
plugin turns its grids into GeoTIFFs with GDAL and loads the outputs. All the modelling stays in
the skill, so the CLI, the Claude Code skill and the QGIS plugin give the same numbers.

## Tests

```sh
uv run --no-project --with numpy --with scipy --with pillow --with rasterio --with scikit-image \
  --with duckdb --with pandas --with pytest pytest qgis/tests
```
