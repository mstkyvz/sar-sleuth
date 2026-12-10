"""Styles for the reach map's layers. Works with the QGIS 3 (Qt5) and QGIS 4 (Qt6) APIs."""

from __future__ import annotations

from qgis.core import (
    Qgis,
    QgsSimpleMarkerSymbolLayerBase,
    QgsClassificationJenks,
    QgsColorRampShader,
    QgsGradientColorRamp,
    QgsGraduatedSymbolRenderer,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsRasterShader,
    QgsRuleBasedRenderer,
    QgsSingleBandPseudoColorRenderer,
    QgsStyle,
    QgsSymbol,
    QgsTextFormat,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtGui import QColor

from .runner import band_edges


def _enum(*candidates):
    """The first of (owner, 'A.B.C') paths that exists: scoped enums in QGIS 4, older spellings in QGIS 3."""
    for owner, path in candidates:
        obj = owner
        try:
            for part in path.split("."):
                obj = getattr(obj, part)
            return obj
        except AttributeError:
            continue
    raise AttributeError(candidates[-1][1])


def _ramp(name: str, fallback: tuple[str, str]):
    r = QgsStyle.defaultStyle().colorRamp(name)
    return r or QgsGradientColorRamp(QColor(fallback[0]), QColor(fallback[1]))


# ---------------------------------------------------------------- rasters

#: Walking-time classes, near to far: warm inside the likely zone, cool out to the physical limit.
LIKELY_COLORS = ["#b91c1c", "#ef4444", "#f97316", "#fbbf24", "#fde047"]
MAX_COLORS = ["#86efac", "#4ade80", "#22c55e", "#16a34a", "#0d9488", "#0e7490", "#1d4ed8"]


def style_time(layer, rep: dict) -> None:
    likely = rep["budget"]["likely"]["walk_equiv_hours"]
    limit = rep["budget"]["max"]["walk_equiv_hours"]
    edges = band_edges([float(h) for h in rep.get("hourly", {})], likely, limit)
    inner = [e for e in edges[1:] if e <= likely + 1e-6]
    outer = [e for e in edges[1:] if e > likely + 1e-6]
    items = []
    for i, e in enumerate(inner):
        c = LIKELY_COLORS[min(i, len(LIKELY_COLORS) - 1) if len(inner) <= len(LIKELY_COLORS) else int(i * len(LIKELY_COLORS) / len(inner))]
        items.append(QgsColorRampShader.ColorRampItem(e, QColor(c), f"≤ {e:g} h" + (" (likely)" if e == inner[-1] else "")))
    for i, e in enumerate(outer):
        c = MAX_COLORS[min(i, len(MAX_COLORS) - 1) if len(outer) <= len(MAX_COLORS) else int(i * len(MAX_COLORS) / len(outer))]
        items.append(QgsColorRampShader.ColorRampItem(e, QColor(c), f"≤ {e:g} h" + (" (limit)" if e == outer[-1] else "")))
    shader_fn = QgsColorRampShader()
    shader_fn.setColorRampType(_enum((QgsColorRampShader, "Type.Discrete"), (QgsColorRampShader, "Discrete")))
    shader_fn.setColorRampItemList(items)
    shader_fn.setClip(True)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(shader_fn)
    r = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    r.setClassificationMin(0)
    r.setClassificationMax(limit)
    layer.setRenderer(r)
    layer.setOpacity(0.55)
    layer.triggerRepaint()


def style_prob(layer) -> None:
    stats = layer.dataProvider().bandStatistics(1)
    hi = stats.maximumValue if stats.maximumValue > 0 else 1.0
    ramp = _ramp("Reds", ("#fee2e2", "#7f1d1d"))
    shader_fn = QgsColorRampShader(0, hi)
    shader_fn.setSourceColorRamp(ramp.clone())
    shader_fn.setColorRampType(_enum((QgsColorRampShader, "Type.Interpolated"), (QgsColorRampShader, "Interpolated")))
    shader_fn.classifyColorRamp(5, -1)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(shader_fn)
    r = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    r.setClassificationMin(0)
    r.setClassificationMax(hi)
    layer.setRenderer(r)
    layer.setOpacity(0.7)
    layer.triggerRepaint()


# ---------------------------------------------------------------- vectors

def _rule_renderer(layer, rules: list[tuple[str, str, dict]]):
    """rules: (label, filter expression or '' for else, symbol properties)."""
    root = QgsRuleBasedRenderer.Rule(None)
    for label, expr, props in rules:
        sym = QgsSymbol.defaultSymbol(layer.geometryType())
        sl = sym.symbolLayer(0)
        for k, v in props.items():
            if k == "color":
                sym.setColor(QColor(v))
            elif k == "width":
                sym.setWidth(v)
            elif k == "size":
                sym.setSize(v)
            elif k == "shape" and isinstance(sym, QgsMarkerSymbol) and hasattr(sl, "setShape"):
                sl.setShape(_enum((Qgis, f"MarkerShape.{v}"), (QgsSimpleMarkerSymbolLayerBase, v)))
            elif k == "dash" and hasattr(sl, "setPenStyle"):
                from qgis.PyQt.QtCore import Qt
                sl.setPenStyle(_enum((Qt, f"PenStyle.{v}"), (Qt, v)))
        rule = QgsRuleBasedRenderer.Rule(sym, 0, 0, expr if expr else "", label)
        if not expr:
            rule.setIsElse(True)
        root.appendChild(rule)
    layer.setRenderer(QgsRuleBasedRenderer(root))


def style_lines(layer) -> None:
    _rule_renderer(layer, [
        ("Likely zone", "\"name\" = 'likely'", {"color": "#dc2626", "width": 0.9}),
        ("Physical limit", "\"name\" = 'max'", {"color": "#111827", "width": 0.7, "dash": "DashLine"}),
        ("Found-distance ring", "\"name\" LIKE '%ring%'", {"color": "#2563eb", "width": 0.5, "dash": "DotLine"}),
        ("With transit", "\"name\" LIKE 'with transit%'", {"color": "#9333ea", "width": 0.6, "dash": "DashDotLine"}),
        ("Best route", "\"name\" = 'best route to destination'", {"color": "#7c3aed", "width": 1.0}),
        ("Corridor", "\"name\" LIKE 'corridor%'", {"color": "#ea580c", "width": 0.4}),
        ("Route to farthest point", "\"name\" LIKE 'route %'", {"color": "#6b7280", "width": 0.35, "dash": "DashLine"}),
        ("Walking time line", "", {"color": "#9ca3af", "width": 0.25}),
    ])
    layer.triggerRepaint()


def style_points(layer) -> None:
    _rule_renderer(layer, [
        ("Last seen", "\"name\" = 'last seen'", {"color": "#dc2626", "size": 5, "shape": "Star"}),
        ("Farthest point (likely)", "\"name\" LIKE 'farthest % (likely)'", {"color": "#f97316", "size": 2.6, "shape": "Triangle"}),
        ("Farthest point (limit)", "\"name\" LIKE 'farthest % (max)'", {"color": "#111827", "size": 2.2, "shape": "Triangle"}),
        ("Stop reachable by vehicle", "\"name\" LIKE 'stop reachable%'", {"color": "#9333ea", "size": 2.2, "shape": "Square"}),
        ("Other", "", {"color": "#6b7280", "size": 2}),
    ])
    s = QgsPalLayerSettings()
    s.fieldName = "CASE WHEN \"name\" = 'last seen' THEN 'Last seen' END"
    s.isExpression = True
    fmt = QgsTextFormat()
    fmt.setSize(9)
    fmt.buffer().setEnabled(True)
    s.setFormat(fmt)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
    layer.setLabelsEnabled(True)
    layer.triggerRepaint()


def style_sectors(layer) -> None:
    r = QgsGraduatedSymbolRenderer("poa")
    method = QgsClassificationJenks()
    method.setLabelPrecision(3)
    method.setLabelTrimTrailingZeroes(True)
    r.setClassificationMethod(method)
    sym = QgsSymbol.defaultSymbol(layer.geometryType())
    sym.setOpacity(0.55)
    sym.symbolLayer(0).setStrokeColor(QColor("#7f1d1d"))
    sym.symbolLayer(0).setStrokeWidth(0.15)
    r.setSourceSymbol(sym)
    r.updateClasses(layer, 5)
    r.updateColorRamp(_ramp("Reds", ("#fee2e2", "#7f1d1d")).clone())
    layer.setRenderer(r)
    s = QgsPalLayerSettings()
    s.fieldName = "CASE WHEN \"rank\" <= 15 THEN to_string(\"rank\") END"
    s.isExpression = True
    fmt = QgsTextFormat()
    fmt.setSize(8)
    fmt.buffer().setEnabled(True)
    s.setFormat(fmt)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
    layer.setLabelsEnabled(True)
    layer.triggerRepaint()


# ---------------------------------------------------------------- access after an earthquake

def style_roads(layer) -> None:
    _rule_renderer(layer, [
        ("Closed", "\"state\" = 'closed'", {"color": "#dc2626", "width": 0.9}),
        ("Slowed", "\"state\" = 'slowed'", {"color": "#f59e0b", "width": 0.6}),
    ])
    layer.triggerRepaint()


def style_buildings(layer) -> None:
    _rule_renderer(layer, [
        ("Cut off from vehicles", "\"cut_off\" = 1", {"color": "#7c3aed", "size": 2.4, "shape": "Diamond"}),
        ("Destroyed", "\"damage\" = 'Destroyed'", {"color": "#7f1d1d", "size": 1.8}),
        ("Damaged", "\"damage\" = 'Damaged'", {"color": "#ea580c", "size": 1.5}),
        ("Possibly damaged", "\"damage\" = 'Possibly damaged'", {"color": "#facc15", "size": 1.2}),
        ("No visible damage", "", {"color": "#9ca3af", "size": 1.0}),
    ])
    layer.triggerRepaint()


def style_clusters(layer) -> None:
    _rule_renderer(layer, [("Cut-off cluster", "", {"color": "#7c3aed", "size": 5, "shape": "Star"})])
    s = QgsPalLayerSettings()
    s.fieldName = "'Cluster ' || \"id\" || ': ' || \"buildings\" || ' buildings'"
    s.isExpression = True
    fmt = QgsTextFormat()
    fmt.setSize(9)
    fmt.buffer().setEnabled(True)
    s.setFormat(fmt)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
    layer.setLabelsEnabled(True)
    layer.triggerRepaint()


def style_routes(layer) -> None:
    _rule_renderer(layer, [("Route by vehicle", "", {"color": "#2563eb", "width": 1.1})])
    layer.triggerRepaint()


def style_entries(layer) -> None:
    _rule_renderer(layer, [("Entry point", "", {"color": "#16a34a", "size": 3.2, "shape": "Triangle"})])
    layer.triggerRepaint()
