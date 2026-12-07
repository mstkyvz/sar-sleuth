"""sar-sleuth for QGIS: the reach map as a Processing algorithm."""


def classFactory(iface):  # noqa: N802 - QGIS's entry point name
    from .plugin import SarSleuthPlugin
    return SarSleuthPlugin(iface)
