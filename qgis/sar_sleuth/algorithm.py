"""Reach Map: the sar-sleuth Processing algorithm."""

from __future__ import annotations

import json
import time
from pathlib import Path

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingContext,
    QgsProcessingException,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingOutputFolder,
    QgsProcessingOutputRasterLayer,
    QgsProcessingOutputString,
    QgsProcessingOutputVectorLayer,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterPoint,
    QgsProcessingParameterString,
)
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QIcon

from . import runner

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")

#: Post-processors must outlive the algorithm run, or QGIS calls into deleted objects.
_KEEP: list = []


def _flag_advanced():
    f = getattr(getattr(Qgis, "ProcessingParameterFlag", None), "Advanced", None)
    return f if f is not None else QgsProcessingParameterDefinition.FlagAdvanced


def _src_type(kind: str):
    t = getattr(Qgis, "ProcessingSourceType", None)
    return getattr(t, kind) if t is not None else getattr(QgsProcessing, "Type" + kind)


def _num_type(kind: str):
    t = getattr(Qgis, "ProcessingNumberParameterType", None)
    return getattr(t, kind) if t is not None else getattr(QgsProcessingParameterNumber, kind)


class _Style(QgsProcessingLayerPostProcessorInterface):
    """Styles a layer once QGIS has added it to the project."""

    def __init__(self, kind: str, rep: dict):
        super().__init__()
        self.kind, self.rep = kind, rep

    def postProcessLayer(self, layer, context, feedback):  # noqa: N802
        from . import styles
        try:
            {"time": lambda: styles.style_time(layer, self.rep), "prob": lambda: styles.style_prob(layer),
             "lines": lambda: styles.style_lines(layer), "points": lambda: styles.style_points(layer),
             "sectors": lambda: styles.style_sectors(layer)}[self.kind]()
        except Exception as e:  # noqa: BLE001 - an unstyled layer is still a result
            feedback.reportError(f"could not style {layer.name()}: {e}", False)
        if self.kind == "prob":                    # the sectors already show it; keep the map readable
            node = context.project().layerTreeRoot().findLayer(layer.id()) if context.project() else None
            if node:
                node.setItemVisibilityChecked(False)


class ReachMapAlgorithm(QgsProcessingAlgorithm):
    LAST_SEEN, SINCE, HOURS, AGE = "LAST_SEEN", "SINCE", "HOURS", "AGE"
    SEX, FITNESS, MOBILITY, DEMENTIA, INJURED, CATEGORY = "SEX", "FITNESS", "MOBILITY", "DEMENTIA", "INJURED", "CATEGORY"
    DESTINATION, TRANSIT, ROADS, PRIORITY, SECTOR_KM, MAX_CELLS = "DESTINATION", "TRANSIT", "ROADS", "PRIORITY", "SECTOR_KM", "MAX_CELLS"
    LOAD, PYTHON, OUTPUT_FOLDER = "LOAD", "PYTHON", "OUTPUT_FOLDER"

    def tr(self, text):
        return QCoreApplication.translate("ReachMapAlgorithm", text)

    def createInstance(self):  # noqa: N802
        return ReachMapAlgorithm()

    def name(self):
        return "reach"

    def displayName(self):  # noqa: N802
        return self.tr("Reach map (missing person)")

    def group(self):
        return self.tr("Search and rescue")

    def groupId(self):  # noqa: N802
        return "sar"

    def icon(self):
        return QIcon(str(Path(__file__).with_name("icon.svg")))

    def shortHelpString(self):  # noqa: N802
        return self.tr(
            "How far could a missing person have walked since they were last seen, and where should the search start?\n\n"
            "Walking time is computed over the real terrain around the last seen point: slope in the direction of travel, "
            "land cover (ESA WorldCover), roads and paths (Overture / OpenStreetMap), rivers and cliffs, scaled to the person. "
            "The result is the likely zone and the physical limit, found-distance rings from published lost-person statistics, "
            "the farthest point in each direction, and (optionally) a probability map with ranked search sectors and a GPX file per sector.\n\n"
            "Time last seen: ISO time with the UTC offset, e.g. 2026-10-13T14:00+03:00 (without the offset it is guessed from the longitude).\n\n"
            "Elevation, land cover and roads are downloaded for the area and cached, so the first run takes a few minutes. "
            "reach.py runs in its own Python environment made by uv; see the plugin's README.\n\n"
            "Decision support only: zones are calibrated on a limited set of solved cases. Local knowledge and field information take precedence.")

    def helpUrl(self):  # noqa: N802
        return "https://github.com/mstkyvz/sar-sleuth"

    def initAlgorithm(self, config=None):  # noqa: N802
        adv = _flag_advanced()

        def add(p, advanced=False):
            if advanced:
                p.setFlags(p.flags() | adv)
            self.addParameter(p)

        add(QgsProcessingParameterPoint(self.LAST_SEEN, self.tr("Last seen point")))
        add(QgsProcessingParameterString(self.SINCE, self.tr("Time last seen (ISO, with UTC offset)"),
                                         defaultValue=time.strftime("%Y-%m-%dT%H:00%z")[:-2] + ":" + time.strftime("%z")[-2:]))
        add(QgsProcessingParameterNumber(self.HOURS, self.tr("Hours since last seen"), _num_type("Double"), 24, minValue=0.25))
        add(QgsProcessingParameterNumber(self.AGE, self.tr("Age"), _num_type("Double"), 40, minValue=0, maxValue=110))
        add(QgsProcessingParameterEnum(self.SEX, self.tr("Sex"), ["any", "male", "female"], defaultValue=0))
        add(QgsProcessingParameterEnum(self.FITNESS, self.tr("Fitness"), runner.FITNESS, defaultValue=0))
        add(QgsProcessingParameterEnum(self.MOBILITY, self.tr("Mobility"), ["normal", "limps / bad leg", "uses a cane", "uses a walker"], defaultValue=0))
        add(QgsProcessingParameterBoolean(self.DEMENTIA, self.tr("Dementia"), False))
        add(QgsProcessingParameterBoolean(self.INJURED, self.tr("Injured after going missing (fall, sprain)"), False))
        add(QgsProcessingParameterEnum(self.CATEGORY, self.tr("Behaviour category (for the found-distance rings)"),
                                       [c.replace("_", " ") for c in runner.CATEGORY], defaultValue=0))
        add(QgsProcessingParameterPoint(self.DESTINATION, self.tr("Heading for (optional): adds the best route and corridor"), optional=True))
        add(QgsProcessingParameterBoolean(self.PRIORITY, self.tr("Probability map and search sectors"), True))
        add(QgsProcessingParameterEnum(self.TRANSIT, self.tr("Public transport (GTFS timetables)"), runner.TRANSIT, defaultValue=0), True)
        add(QgsProcessingParameterEnum(self.ROADS, self.tr("Roads and paths source"), runner.ROADS, defaultValue=0), True)
        add(QgsProcessingParameterNumber(self.SECTOR_KM, self.tr("Search sector size, km (empty: automatic)"), _num_type("Double"),
                                         optional=True, minValue=0.1), True)
        add(QgsProcessingParameterNumber(self.MAX_CELLS, self.tr("Grid side limit, cells (finer is slower)"), _num_type("Integer"),
                                         1000, minValue=200, maxValue=4000), True)
        add(QgsProcessingParameterBoolean(self.LOAD, self.tr("Add the results to the map"), True), True)
        add(QgsProcessingParameterString(self.PYTHON, self.tr("uv or Python to run reach.py with (empty: find uv)"), optional=True), True)
        add(QgsProcessingParameterFolderDestination(self.OUTPUT_FOLDER, self.tr("Output folder (GeoTIFFs, GeoJSON, GPX, PNG maps, reach.json)")))

        self.addOutput(QgsProcessingOutputRasterLayer("TIME", self.tr("Walking time (h)")))
        self.addOutput(QgsProcessingOutputRasterLayer("PROB", self.tr("Probability")))
        self.addOutput(QgsProcessingOutputVectorLayer("LINES", self.tr("Reach lines"), _src_type("VectorLine")))
        self.addOutput(QgsProcessingOutputVectorLayer("POINTS", self.tr("Reach points"), _src_type("VectorPoint")))
        self.addOutput(QgsProcessingOutputVectorLayer("SECTORS", self.tr("Search sectors"), _src_type("VectorPolygon")))
        self.addOutput(QgsProcessingOutputString("SUMMARY", self.tr("Summary")))
        self.addOutput(QgsProcessingOutputFolder("FOLDER", self.tr("Output folder")))

    def _point(self, parameters, name, context):
        if parameters.get(name) in (None, ""):
            return None
        p = self.parameterAsPoint(parameters, name, context, WGS84)
        return (p.y(), p.x())

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        at = self._point(parameters, self.LAST_SEEN, context)
        if at is None:
            raise QgsProcessingException(self.tr("Give the last seen point."))
        out = Path(self.parameterAsString(parameters, self.OUTPUT_FOLDER, context))
        out.mkdir(parents=True, exist_ok=True)
        values = {
            "at": at,
            "since": self.parameterAsString(parameters, self.SINCE, context),
            "hours": self.parameterAsDouble(parameters, self.HOURS, context),
            "age": self.parameterAsDouble(parameters, self.AGE, context),
            "sex": runner.SEX[self.parameterAsEnum(parameters, self.SEX, context)],
            "fitness": runner.FITNESS[self.parameterAsEnum(parameters, self.FITNESS, context)],
            "mobility": runner.MOBILITY[self.parameterAsEnum(parameters, self.MOBILITY, context)],
            "category": runner.CATEGORY[self.parameterAsEnum(parameters, self.CATEGORY, context)],
            "transit": runner.TRANSIT[self.parameterAsEnum(parameters, self.TRANSIT, context)],
            "roads": runner.ROADS[self.parameterAsEnum(parameters, self.ROADS, context)],
            "dementia": self.parameterAsBool(parameters, self.DEMENTIA, context),
            "injured": self.parameterAsBool(parameters, self.INJURED, context),
            "priority": self.parameterAsBool(parameters, self.PRIORITY, context),
            "sector_km": self.parameterAsDouble(parameters, self.SECTOR_KM, context) if parameters.get(self.SECTOR_KM) not in (None, "") else None,
            "max_cells": self.parameterAsInt(parameters, self.MAX_CELLS, context),
            "to": self._point(parameters, self.DESTINATION, context),
        }
        try:
            cmd = runner.interpreter(self.parameterAsString(parameters, self.PYTHON, context))
            args = runner.build_args(values, out)
            scripts = runner.skill_dir() / "scripts"
        except (RuntimeError, ValueError, FileNotFoundError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushCommandInfo(" ".join(cmd + ["reach.py"] + args))
        if "uv" in Path(cmd[0]).name.lower():
            feedback.pushInfo(self.tr("The first run makes reach.py's Python environment (numpy, scipy, rasterio...): this can take a minute."))

        def on_line(line):
            if line.startswith((" ", "{", "}", "\"", "[", "]")):     # reach.py's closing JSON summary
                return
            feedback.setProgressText(line[:160])

        try:
            runner.run(cmd + [str(scripts / "reach.py")] + args, scripts, on_line, feedback.isCanceled)
        except InterruptedError:
            return {}
        except (RuntimeError, OSError) as e:
            raise QgsProcessingException(str(e))

        feedback.setProgressText(self.tr("Writing layers"))
        rep = json.loads((out / "reach.json").read_text(encoding="utf-8"))
        tifs = runner.write_geotiffs(out, rep["grid"])
        vec = runner.split_geojson(out / "reach.geojson", out)
        sectors = out / "sectors.geojson"
        results = {"FOLDER": str(out), "TIME": str(tifs.get("time", "")), "PROB": str(tifs.get("prob", "")),
                   "LINES": str(vec.get("lines", "")), "POINTS": str(vec.get("points", "")),
                   "SECTORS": str(sectors) if sectors.is_file() else ""}
        msgs = runner.summary(rep)
        for m in msgs:
            (feedback.pushWarning if m.startswith("WARNING") else feedback.pushInfo)(m)
        results["SUMMARY"] = "\n".join(msgs)

        if self.parameterAsBool(parameters, self.LOAD, context):
            stamp = rep["last_seen"]["time"][:16].replace("T", " ")
            group = self.tr("SAR reach") + f" {stamp} +{rep['last_seen']['hours_since']:g} h"
            order = [("SECTORS", "sectors", self.tr("Search sectors"), 3), ("PROB", "prob", self.tr("Probability"), 1),
                     ("TIME", "time", self.tr("Walking time (h)"), 0), ("LINES", "lines", self.tr("Reach lines"), 4),
                     ("POINTS", "points", self.tr("Reach points"), 5)]
            for key, kind, label, sort in order:
                if not results[key]:
                    continue
                details = QgsProcessingContext.LayerDetails(label, context.project(), key)
                if hasattr(details, "forceName"):
                    details.forceName = True              # else QGIS names file outputs after the file
                if hasattr(details, "groupName"):
                    details.groupName = group
                if hasattr(details, "layerSortKey"):
                    details.layerSortKey = sort
                pp = _Style(kind, rep)
                _KEEP.append(pp)
                details.setPostProcessor(pp)
                context.addLayerToLoadOnCompletion(results[key], details)
        return results
