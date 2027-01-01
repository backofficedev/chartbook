"""Make the files that a release of ChartBook writes, for :mod:`tests.test_files_of_earlier_releases` to read with this version.

Run with the code of that release, once it is out, and with nothing of this version's::

    git archive v0.9.1 src | tar -x -C /tmp/v0.9.1
    PYTHONPATH=/tmp/v0.9.1/src python tests/written_by_a_release.py tests/fixtures/written_by_0.9.1.zip

It types commands and imports nothing of ChartBook, so that the next release needs no more than another zip. In the zip are four folders: `rates`, a
project with an asset of every kind, each reviewed in every way that the release had; `store`, with its snapshot; `report`, which pins it; and
`reader`, which pins the commit of `rates` in its git repository (at MADE, an address for the test to replace) and reviews its model.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

RATES_TOML = """\
[project]
id = "acme/rates"
name = "Rates"
[dataframes.rates]
name = "Rates"
path = "_data/rates.csv"
date_col = "day"
docs = "Rates by day."
description = "The rates."
tags = ["EIA rates", "macro"]
collection = " Market "
sources = ["A bank"]
[dataframes.rates.series.rate]
name = "The rate"
units = "pct"
[charts.curve]
name = "Curve"
path = "_output/curve.html"
docs_path = "notes/curve.md"
tags = ["daily"]
collection = " Market "
depends_on = ["dataframe/rates"]
[tables.fit]
name = "Fit"
path = "tables/fit.csv"
key_cols = ["model"]
units = { rmse = "bps" }
sources = ["A fit"]
[models.ar]
name = "AR"
path = "_output/ar.json"
metrics_path = "_output/scores.json"
collection = " Market "
depends_on = ["dataframe/rates"]
[notebooks.look]
path = "_output/look.ipynb"
collection = " Looks "
[claims.level]
name = "Level"
tags = ["macro"]
sources = ["A survey"]
body = "The rate is [1.5 pct](#rate), and the error [23.5 bps](cb:table/fit#ar/rmse)."
data_path = "claims/level.toml"
depends_on = ["dataframe/rates", "table/fit"]
[notes.method]
path = "notes/method.md"
collection = " Notes "
[files.filing]
path = "_data/filing.txt"
collection = " Market "
"""
RATES = {
    "chartbook.toml": RATES_TOML, "README.md": "# Rates\n", ".gitignore": ".chartbook/\n",
    "_data/rates.csv": "day,rate\n2026-01-01,1.25\n2026-01-02,1.5\n", "_data/filing.txt": "A filing.\n",
    "_output/curve.html": "<div>A curve</div>\n", "_output/ar.json": '{"beta": 0.5}\n', "_output/scores.json": '{"r2": 0.25}\n',
    "_output/look.ipynb": '{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}\n',
    "tables/fit.csv": "model,rmse\nar,23.5\n", "claims/level.toml": 'rate = { value = 1.5, unit = "pct" }\n',
    "notes/curve.md": "The curve, by [the rates](cb:dataframe/rates).\n",
    "notes/method.md": "# A note\n\nThe rate is [1.5 pct](cb:claim/level#rate).\n",
}
REPORT = {
    "chartbook.toml": """\
[project]
id = "acme/report"
name = "Report"
[dependencies]
"acme/rates" = {}
[policy.dependencies]
reviews = "adopt"
[claims.summary]
name = "Summary"
body = "The rate is [1.5 pct](cb:acme/rates:claim/level#rate)."
depends_on = ["acme/rates:claim/level", "acme/rates:dataframe/rates", "acme/rates:model/ar", "acme/rates:table/fit"]
""",
    "README.md": "# Report\n", ".gitignore": ".chartbook/\n",
}
#: Where the files of a zip say that `rates` is
MADE = "file:///made/rates"
READER = {
    "chartbook.toml": """\
[project]
id = "acme/reader"
name = "Reader"
[dependencies]
"acme/rates" = { git = "MADE" }
[claims.fit]
name = "Fit"
body = "It fits."
depends_on = ["acme/rates:model/ar"]
""",
    "README.md": "# Reader\n", ".gitignore": ".chartbook/\n",
}
ASSETS = ("dataframe/rates", "chart/curve", "table/fit", "model/ar", "notebook/look", "claim/level", "note/method", "file/filing")
LEFT_OUT = ("/.git/hooks/", "/.git/logs/", "/.chartbook/", "/_chartbook/roots/", "/_chartbook/origins/", "reader/.git/")


def make(root: Path) -> None:
    home = root / "home"
    home.mkdir(parents=True)
    given = {
        **os.environ, "HOME": str(home), "USERPROFILE": str(home), "CHARTBOOK_STORE": str(root / "store"), "CHARTBOOK_NO_UPDATE_CHECK": "1",
        "CHARTBOOK_SYSTEM_SETTINGS": str(root / "none.toml"), "CHARTBOOK_SITE_WRITER": "react",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "Maya", "GIT_AUTHOR_EMAIL": "maya@example.invalid", "GIT_COMMITTER_NAME": "Maya", "GIT_COMMITTER_EMAIL": "maya@example.invalid",
    }

    def typed(folder: str, *command: str, may_fail: bool = False) -> bool:
        done = subprocess.run(command, cwd=root / folder, env=given, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if done.returncode and not may_fail:
            raise SystemExit(f"{' '.join(command)}:\n{done.stdout}{done.stderr}")
        return not done.returncode

    def chartbook(folder: str, *args: str, **how) -> bool:
        return typed(folder, sys.executable, "-m", "chartbook.cli", *args, **how)

    reader = {name: text.replace("MADE", (root / "rates").as_uri()) for name, text in READER.items()}
    for folder, files in (("rates", RATES), ("report", REPORT), ("reader", reader)):
        for name, text in files.items():
            (root / folder / name).parent.mkdir(parents=True, exist_ok=True)
            (root / folder / name).write_bytes(text.encode("utf-8"))
        typed(folder, "git", "init", "-q", "-b", "main")
        typed(folder, "git", "add", "-A")
        typed(folder, "git", "commit", "-qm", "First")
    chartbook("rates", "lock", "outputs", "--as-is")
    for asset in ASSETS:
        tried = [chartbook("rates", "review", "add", asset, "--scope", scope, "--set", "reviewer=Maya", "--set", "verdict=approved", may_fail=True)
                 for scope in ("value", "definition", "method", "text")]
        if not any(tried):
            raise SystemExit(f"No review of {asset} was recorded")
    typed("rates", "git", "add", "-A")
    typed("rates", "git", "commit", "-qm", "Reviewed")
    chartbook("rates", "snapshot", "--as-is")
    chartbook("report", "lock", "inputs")
    typed("report", "git", "add", "-A")
    typed("report", "git", "commit", "-qm", "Pinned")
    chartbook("reader", "lock", "inputs")
    tried = [chartbook("reader", "review", "add", "acme/rates:model/ar", "--scope", scope, "--set", "reviewer=Ann", "--set", "verdict=approved", may_fail=True)
             for scope in ("value", "definition", "method")]
    if not any(tried):
        raise SystemExit("No review of a dependency's model was recorded")


def main() -> None:
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_DEFLATED) as to:
        root = Path(folder).resolve() / "made"
        make(root)
        for file in sorted(root.rglob("*")):
            name = file.relative_to(root).as_posix()
            # Without what names the person who ran this and their computer
            if file.is_file() and name.startswith(("rates/", "store/", "report/", "reader/")) and not any(one in name for one in LEFT_OUT):
                if name.startswith("reader/"):
                    to.writestr(name, file.read_bytes().replace((root / "rates").as_uri().encode(), MADE.encode()))
                else:
                    to.write(file, name)


if __name__ == "__main__":
    main()
