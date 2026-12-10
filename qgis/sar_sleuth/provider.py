"""The sar-sleuth Processing provider."""

import os

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .access_algorithm import AccessAlgorithm
from .algorithm import ReachMapAlgorithm


class SarSleuthProvider(QgsProcessingProvider):
    def id(self):
        return "sar_sleuth"

    def name(self):
        return "sar-sleuth"

    def longName(self):  # noqa: N802
        return "sar-sleuth: search and rescue"

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))

    def loadAlgorithms(self):  # noqa: N802
        self.addAlgorithm(ReachMapAlgorithm())
        self.addAlgorithm(AccessAlgorithm())
