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

For the command line:
    uv tool install chartbook
    chartbook docs build
"""

import importlib

from .__about__ import __version__

# Lazy-load all public submodules so CLI startup (`import chartbook.cli`)
# does not pay to import data/plotting/polars machinery before a command needs it.
_LAZY_SUBMODULES = frozenset({
    "assets",
    "claims",
    "data",
    "env",
    "files",
    "models",
    "plotting",
    "tables",
})


def __getattr__(name: str):
    if name in _LAZY_SUBMODULES:
        module = importlib.import_module(f"chartbook.{name}")
        globals()[name] = module
        return module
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
    "tables",
]
