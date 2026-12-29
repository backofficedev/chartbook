"""Three small pipelines that rest on each other, each with a snapshot in one store: data, forecasts of it, and a paper on both.

``acme/curve`` has a dataframe and a claim. ``acme/forecasts`` has a table made from that dataframe. ``acme/outlook``
has a claim made from the claim and the table, a claim made from that one, a note that links to the first claim,
and a paper that cites it. Nothing is built: every file is written by hand, and the snapshots are made as they are.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple

from click.testing import CliRunner

from tests.test_claims_lock import _commit, _git, _write_toml


class Chain(NamedTuple):
    curve: Path
    forecasts: Path
    outlook: Path
    #: A folder that is in no project
    outside: Path


CURVE = {
    "project": {"id": "acme/curve", "name": "Curve"},
    "dataframes": {"yields": {"name": "Yields", "path": "yields.csv"}},
    "claims": {
        "level": {
            "name": "The level", "body": "The 10-year yield is [4.37%](#ten_year).", "depends_on": ["dataframe/yields"],
            "data": {"ten_year": {"value": 4.37, "unit": "percent"}},
        },
    },
}
FORECASTS = {
    "project": {"id": "acme/forecasts", "name": "Forecasts"},
    "dependencies": {"acme/curve": {}},
    "tables": {"errors": {"name": "Forecast errors", "path": "tables/errors.toml", "depends_on": ["acme/curve:dataframe/yields"]}},
}
OUTLOOK = {
    "project": {"id": "acme/outlook", "name": "Outlook", "tex_files": ["paper/main.tex"]},
    "dependencies": {"acme/curve": {}, "acme/forecasts": {}},
    "claims": {
        "band": {
            "name": "A band", "body": "From [4.37%](#ten_year), give or take [47 bps](#half_width).",
            "depends_on": ["acme/curve:claim/level", "acme/forecasts:table/errors"],
            "data": {"ten_year": {"value": 4.37, "unit": "percent"}, "half_width": {"value": 47, "unit": "bps"}},
        },
        "headline": {
            "name": "Headline", "body": "The band is [94 bps](#span) wide.", "depends_on": ["claim/band"],
            "data": {"span": {"value": 94, "unit": "bps"}},
        },
    },
    "notes": {"outlook": {"name": "Outlook note", "path": "notes/outlook.md"}},
}


def _text(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")


def cli(*args, folder=None):
    """A command, typed in *folder*; what it printed for a person is ``stdout``."""
    from chartbook.cli import main

    before = os.getcwd()
    os.chdir(folder if folder is not None else before)
    try:
        return CliRunner().invoke(main, [str(arg) for arg in args], catch_exceptions=False)
    finally:
        os.chdir(before)


def snapshot(folder: Path, message: str = "Work") -> None:
    """Commit what is in a project, and make a snapshot of it as it is."""
    _commit(folder, message)
    made = cli("snapshot", "--as-is", "--project-dir", folder)
    assert made.exit_code == 0, made.output


def three_pipelines(root: Path) -> Chain:
    """Make the three under *root*, with a snapshot of each in the store that ``CHARTBOOK_STORE`` names."""
    chain = Chain(root / "curve", root / "forecasts", root / "outlook", root / "outside")
    chain.outside.mkdir(parents=True)
    _write_toml(chain.curve / "chartbook.toml", CURVE)
    _text(chain.curve / "yields.csv", "day,ten_year\n2026-03-31,4.37\n")
    _write_toml(chain.forecasts / "chartbook.toml", FORECASTS)
    _text(chain.forecasts / "tables" / "errors.toml", "[h20]\nrmse = 23.7\n")
    _write_toml(chain.outlook / "chartbook.toml", OUTLOOK)
    _text(chain.outlook / "notes" / "outlook.md", "# Outlook\n\nThe yield is [4.37%](cb:acme/curve:claim/level#ten_year).\n")
    _text(chain.outlook / "paper" / "main.tex", "The yield is \\cbcheck{4.37\\%}{acme/curve:claim/level#ten_year}.\n")
    for folder in (chain.curve, chain.forecasts, chain.outlook):
        _text(folder / "README.md", f"# {folder.name}\n")
        _git(folder, "init", "--quiet", "-b", "main")
        if folder is not chain.curve:
            pinned = cli("lock", "inputs", "--project-dir", folder)
            assert pinned.exit_code == 0, pinned.output
        snapshot(folder, "First")
    return chain
