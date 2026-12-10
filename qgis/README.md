# sar-sleuth for QGIS

A QGIS plugin that adds two sar-sleuth tools to the Processing Toolbox, under
**sar-sleuth › Search and rescue**:

- **Reach map (missing person)**: how far a missing person could have walked, and where to search first.
- **[Access after an earthquake](#access-after-an-earthquake)**: blocked roads and the buildings rescue
  vehicles can no longer reach.

It works in QGIS 3.34 and later and in QGIS 4 (Qt6).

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
   `dist/sar_sleuth-0.2.0.zip`.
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

## Access after an earthquake

<img src="../docs/img/qgis_access.jpg" width="820" alt="Kırıkhan after the 6 February 2023 earthquake in QGIS: closed roads in red, buildings by damage, the three clusters cut off from vehicles, and the vehicle routes to them">

*Kırıkhan (Hatay) after the 6 February 2023 earthquake, from Copernicus EMS activation EMSR648,
area 18. Left: 475 road segments closed by damage or debris (red) and 1,593 buildings by damage.
Right: Reşatlı and the villages south of town, where 39 buildings lost vehicle access (purple
stars mark the clusters); the blue routes end where the vehicle has to stop. Rendered by QGIS from
the plugin's own layers and styles. Map © OpenStreetMap contributors; damage data © European Union,
Copernicus Emergency Management Service.*

Open **Access after an earthquake** and give either:

- **an activation and area:** the activation code and the area of interest number from the
  [activation page](https://mapping.emergency.copernicus.eu/activations/), for example `EMSR648`
  and `18`. Several areas go in one run as `11,18`. The grading package is downloaded and cached.
- **or a package you downloaded:** the grading vector `.zip`.

Optional:
- **an extra entry point**: a depot, hospital or staging area where vehicles start, besides the
  places where main roads leave the mapped area;
- **a point to route to**: a building or a camp;
- **the number of routes** to the worst cut-off clusters (5 by default).

Under the advanced parameters, point layers can give more entry points and targets at once.

| Layer | What |
|---|---|
| Buildings | every graded building, by damage. Buildings cut off from vehicles are purple diamonds; `minutes_before` and `minutes_after` give the drive time from the nearest entry point. |
| Closed and slowed roads | `state` (closed, slowed) and `reason` (debris from a destroyed building, road damaged...) |
| Vehicle routes | the drive to each cut-off cluster and target, on the roads still open |
| Entry points | where help arrives |
| Cut-off clusters | groups of buildings that lost vehicle access, with their damage counts and the walk from the nearest point a vehicle can reach |

The output folder also holds `access.json` with the **turn-by-turn directions** for every route,
a **GPX file per route**, `buildings.csv`, and `access.html`, an interactive map that opens in any
browser.

```sh
qgis_process run sar_sleuth:access -- EMS=EMSR648 AOI=18 OUTPUT_FOLDER=out/kirikhan
```

The first run downloads the package and street names, which takes a couple of minutes.

## How it works

The plugin runs `skills/sar-sleuth/scripts/reach.py` and `access.py` unchanged, with `uv run --script`, and
streams its log into the algorithm dialog. **Cancel** stops it. After the script finishes, the
plugin turns its grids into GeoTIFFs with GDAL and loads the outputs. All the modelling stays in
the skill, so the CLI, the Claude Code skill and the QGIS plugin give the same numbers.

## Tests

```sh
uv run --no-project --with numpy --with scipy --with pillow --with rasterio --with scikit-image \
  --with duckdb --with pandas --with pytest pytest qgis/tests
```
