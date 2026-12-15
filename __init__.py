# -*- coding: utf-8 -*-
"""Entry point of the GTWR plugin.

QGIS looks for a function named classFactory in every plugin package.
It calls this function once, when the plugin is enabled, and expects
a plugin object in return.
"""


def classFactory(iface):
    """Create and return the plugin object."""
    from .gtwr_plugin import GtwrPlugin
    return GtwrPlugin(iface)
