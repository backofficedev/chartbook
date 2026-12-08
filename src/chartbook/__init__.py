"""
chartbook - Package management for data science projects.

For data loading:
    from chartbook import data
    df = data.load(pipeline="yield_curve", dataframe="repo_public")

For the path of anything a pipeline declares:
    from chartbook import assets, models
    assets.path("chart/yield_curve")
    models.path("rate_forecaster")

For the files of an asset, and a table of them:
    assets.files("file/filings")
    assets.index("file/filings")

For plotting:
    from chartbook import plotting
    plotting.line(df, x="date", y="value").save(chart_id="my_chart")

For CLI (install via pipx):
    pipx install chartbook
    chartbook docs build
"""

import importlib

from . import assets, claims, data, env, files, models
from .__about__ import __version__

# Lazy import for plotting to avoid requiring plotting dependencies
# when only using data loading features
_plotting_module = None


def __getattr__(name: str):
    global _plotting_module
    if name == "plotting":
        if _plotting_module is None:
            _plotting_module = importlib.import_module("chartbook.plotting")
        return _plotting_module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "__version__",
    "assets",
    "claims",
    "data",
    "models",
    "files",
    "env",
    "plotting",
]
