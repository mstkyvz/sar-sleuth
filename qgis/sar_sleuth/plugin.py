"""Registers the Processing provider (also loaded by qgis_process, as metadata.txt has hasProcessingProvider=yes)."""

from qgis.core import QgsApplication

from .provider import SarSleuthProvider


class SarSleuthPlugin:
    def __init__(self, iface=None):
        self.iface = iface
        self.provider = None

    def initProcessing(self):  # noqa: N802 - QGIS calls it by this name
        self.provider = SarSleuthProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):  # noqa: N802
        self.initProcessing()

    def unload(self):
        if self.provider:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
