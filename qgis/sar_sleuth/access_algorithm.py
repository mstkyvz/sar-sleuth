"""Access after an earthquake: the sar-sleuth Processing algorithm around access.py."""

from __future__ import annotations

import json
from pathlib import Path

from qgis.core import (
    QgsCoordinateTransform,
    QgsProcessingAlgorithm,
    QgsProcessingContext,
    QgsProcessingException,
    QgsProcessingOutputFolder,
    QgsProcessingOutputString,
    QgsProcessingOutputVectorLayer,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterFile,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterPoint,
    QgsProcessingParameterString,
)
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QIcon

from . import runner
from .algorithm import _KEEP, WGS84, _flag_advanced, _num_type, _src_type, _Style


class AccessAlgorithm(QgsProcessingAlgorithm):
    EMS, AOI, ZIP = "EMS", "AOI", "ZIP"
    ENTRY, ENTRY_LAYER, TARGET, TARGET_LAYER = "ENTRY", "ENTRY_LAYER", "TARGET", "TARGET_LAYER"
    ROUTES, EDGE_ENTRIES, LOAD, PYTHON, OUTPUT_FOLDER = "ROUTES", "EDGE_ENTRIES", "LOAD", "PYTHON", "OUTPUT_FOLDER"

    def tr(self, text):
        return QCoreApplication.translate("AccessAlgorithm", text)

    def createInstance(self):  # noqa: N802
        return AccessAlgorithm()

    def name(self):
        return "access"

    def displayName(self):  # noqa: N802
        return self.tr("Access after an earthquake")

    def group(self):
        return self.tr("Search and rescue")

    def groupId(self):  # noqa: N802
        return "sar"

    def icon(self):
        return QIcon(str(Path(__file__).with_name("icon.svg")))

    def shortHelpString(self):  # noqa: N802
        return self.tr(
            "Which roads are blocked after an earthquake, which buildings can no longer be reached by vehicle, "
            "and how much longer it takes to reach the rest.\n\n"
            "Input is a Copernicus Emergency Management Service (CEMS) rapid-mapping grading product: give the activation code "
            "and area of interest number from the activation page (e.g. EMSR648 and 18 for Kırıkhan, February 2023), or a "
            "grading vector package you downloaded. Every building and road segment in it is graded from post-event imagery.\n\n"
            "A damaged or destroyed road segment is closed, a possibly damaged one slowed. A destroyed building closes the road "
            "next to it within a distance that depends on the road class (debris); a damaged one slows it. Help arrives at entry "
            "points: where main roads leave the mapped area, plus any you give (a depot, a hospital, a staging area). "
            "The result: closed and slowed roads, buildings by damage with those cut off from vehicles, clusters of cut-off "
            "buildings, and vehicle routes to the worst clusters and to any targets you give, with turn-by-turn directions "
            "in access.json and a GPX file per route.\n\n"
            "Decision support only: debris distances and speeds are assumptions. Check road status on the ground.")

    def helpUrl(self):  # noqa: N802
        return "https://github.com/mstkyvz/sar-sleuth#7-after-an-earthquake-which-roads-are-blocked-who-can-be-reached"

    def initAlgorithm(self, config=None):  # noqa: N802
        adv = _flag_advanced()

        def add(p, advanced=False):
            if advanced:
                p.setFlags(p.flags() | adv)
            self.addParameter(p)

        add(QgsProcessingParameterString(self.EMS, self.tr("Copernicus EMS activation code (e.g. EMSR648)"), optional=True))
        add(QgsProcessingParameterString(self.AOI, self.tr("Area of interest number(s) in the activation (e.g. 18, or 11,18)"), optional=True))
        add(QgsProcessingParameterFile(self.ZIP, self.tr("…or a downloaded grading vector package"), extension="zip", optional=True))
        add(QgsProcessingParameterPoint(self.ENTRY, self.tr("Extra entry point (depot, hospital, staging area)"), optional=True))
        add(QgsProcessingParameterPoint(self.TARGET, self.tr("Route to this point too (a building, a camp)"), optional=True))
        add(QgsProcessingParameterNumber(self.ROUTES, self.tr("Routes to the worst cut-off clusters"), _num_type("Integer"), 5,
                                         minValue=0, maxValue=50))
        add(QgsProcessingParameterFeatureSource(self.ENTRY_LAYER, self.tr("More entry points (point layer)"),
                                                [_src_type("VectorPoint")], optional=True), True)
        add(QgsProcessingParameterFeatureSource(self.TARGET_LAYER, self.tr("More route targets (point layer)"),
                                                [_src_type("VectorPoint")], optional=True), True)
        add(QgsProcessingParameterBoolean(self.EDGE_ENTRIES, self.tr("Add entry points where main roads leave the mapped area"), True), True)
        add(QgsProcessingParameterBoolean(self.LOAD, self.tr("Add the results to the map"), True), True)
        add(QgsProcessingParameterString(self.PYTHON, self.tr("uv or Python to run access.py with (empty: find uv)"), optional=True), True)
        add(QgsProcessingParameterFolderDestination(self.OUTPUT_FOLDER, self.tr("Output folder (GeoJSON, buildings.csv, GPX routes, PNG and HTML maps)")))

        self.addOutput(QgsProcessingOutputVectorLayer("ROADS", self.tr("Closed and slowed roads"), _src_type("VectorLine")))
        self.addOutput(QgsProcessingOutputVectorLayer("BUILDINGS", self.tr("Buildings"), _src_type("VectorPoint")))
        self.addOutput(QgsProcessingOutputVectorLayer("CLUSTERS", self.tr("Cut-off clusters"), _src_type("VectorPoint")))
        self.addOutput(QgsProcessingOutputVectorLayer("ROUTES_OUT", self.tr("Vehicle routes"), _src_type("VectorLine")))
        self.addOutput(QgsProcessingOutputVectorLayer("ENTRIES", self.tr("Entry points"), _src_type("VectorPoint")))
        self.addOutput(QgsProcessingOutputString("SUMMARY", self.tr("Summary")))
        self.addOutput(QgsProcessingOutputFolder("FOLDER", self.tr("Output folder")))

    def _points(self, parameters, point_name, layer_name, context) -> list[tuple[float, float]]:
        pts = []
        if parameters.get(point_name) not in (None, ""):
            p = self.parameterAsPoint(parameters, point_name, context, WGS84)
            pts.append((p.y(), p.x()))
        src = self.parameterAsSource(parameters, layer_name, context)
        if src is not None:
            tr = QgsCoordinateTransform(src.sourceCrs(), WGS84, context.transformContext())
            for f in src.getFeatures():
                g = f.geometry()
                if g.isNull() or g.isEmpty():
                    continue
                g.transform(tr)
                for v in g.vertices():
                    pts.append((v.y(), v.x()))
        return pts

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        out = Path(self.parameterAsString(parameters, self.OUTPUT_FOLDER, context))
        out.mkdir(parents=True, exist_ok=True)
        zip_path = self.parameterAsFile(parameters, self.ZIP, context)
        values = {
            "ems": self.parameterAsString(parameters, self.EMS, context),
            "aoi": self.parameterAsString(parameters, self.AOI, context),
            "zips": [zip_path] if zip_path else [],
            "sources": self._points(parameters, self.ENTRY, self.ENTRY_LAYER, context),
            "targets": self._points(parameters, self.TARGET, self.TARGET_LAYER, context),
            "routes": self.parameterAsInt(parameters, self.ROUTES, context),
            "edge_entries": self.parameterAsBool(parameters, self.EDGE_ENTRIES, context),
        }
        try:
            cmd = runner.interpreter(self.parameterAsString(parameters, self.PYTHON, context))
            args = runner.build_access_args(values, out)
            scripts = runner.skill_dir() / "scripts"
        except (RuntimeError, ValueError, FileNotFoundError) as e:
            raise QgsProcessingException(str(e))
        feedback.pushCommandInfo(" ".join(cmd + ["access.py"] + args))
        if "uv" in Path(cmd[0]).name.lower():
            feedback.pushInfo(self.tr("The first run makes access.py's Python environment (numpy, scipy...): this can take a minute."))

        def on_line(line):
            if line.startswith((" ", "{", "}", "\"", "[", "]")):
                return
            feedback.setProgressText(line[:160])

        try:
            runner.run(cmd + [str(scripts / "access.py")] + args, scripts, on_line, feedback.isCanceled)
        except InterruptedError:
            return {}
        except (RuntimeError, OSError) as e:
            raise QgsProcessingException(str(e))

        feedback.setProgressText(self.tr("Writing layers"))
        rep = json.loads((out / "access.json").read_text(encoding="utf-8"))
        vec = runner.access_layers(out)
        results = {"FOLDER": str(out), "ROADS": str(vec.get("roads", "")), "BUILDINGS": str(vec.get("buildings", "")),
                   "CLUSTERS": str(vec.get("clusters", "")), "ROUTES_OUT": str(vec.get("routes", "")),
                   "ENTRIES": str(vec.get("entries", ""))}
        msgs = runner.access_summary(rep)
        for m in msgs:
            feedback.pushInfo(m)
        results["SUMMARY"] = "\n".join(msgs)

        if self.parameterAsBool(parameters, self.LOAD, context):
            src = ", ".join(Path(s).name.split("_GRA_")[0].replace("_", " ") for s in rep.get("source", [])[:-1]) or "EMS"
            group = self.tr("Earthquake access") + f" {src}"
            order = [("BUILDINGS", "buildings", self.tr("Buildings"), 0), ("ROADS", "roads", self.tr("Closed and slowed roads"), 1),
                     ("ROUTES_OUT", "routes", self.tr("Vehicle routes"), 2), ("ENTRIES", "entries", self.tr("Entry points"), 3),
                     ("CLUSTERS", "clusters", self.tr("Cut-off clusters"), 4)]
            for key, kind, label, sort in order:
                if not results[key]:
                    continue
                details = QgsProcessingContext.LayerDetails(label, context.project(), key)
                if hasattr(details, "forceName"):
                    details.forceName = True
                if hasattr(details, "groupName"):
                    details.groupName = group
                if hasattr(details, "layerSortKey"):
                    details.layerSortKey = sort
                pp = _Style(kind, rep)
                _KEEP.append(pp)
                details.setPostProcessor(pp)
                context.addLayerToLoadOnCompletion(results[key], details)
        return results
