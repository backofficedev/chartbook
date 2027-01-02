"""Charts written as text, by where their data come from and what a review, a pin and a check say of them over time.

Each test here goes over a class: every way to name a dependency, every key that changes what a chart says, every input that
may be away.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import index, lock, sourcing, textcharts
from chartbook.cli import main
from chartbook.manifest import load_manifest

RATES = """\
[project]
id = "bank/macro"
name = "Macro"
includes = ["./more/*.toml"]

[dataframes.rates]
name = "Rates"
path = "./_data/rates.parquet"
date_col = "date"
sources = ["FRED", "ICE"]
docs = "Rates."
series.ten = { column = "DGS10", name = "10-year", unit = "pct" }
series.two = { column = "DGS2", name = "2-year", unit = "pct" }
series.jobs = { name = "Jobs", unit = "count:k" }

[charts.theirs]
name = "Yields"
data = "dataframe/rates"
y = ["ten", "two"]
"""
RECESSIONS = """\
[dataframes.recessions]
name = "Recessions"
path = "./_data/recessions.parquet"
sources = ["NBER"]
docs = "Recessions."
"""
#: A chart that takes all it can from its dataframes: an alias, names, units, the date_col, a shade table, sources
CHART = """
[charts.mine]
name = "Yields and jobs"
data = "{at}dataframe/rates"
y = ["ten", "two"]
y2 = ["jobs"]
shade = [{{ label = "Recession", data = "{at}dataframe/recessions", start = "peak", end = "trough" }}]
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _typed(folder: Path, *words: str, code: int = 0) -> str:
    done = CliRunner().invoke(main, [*words, "--project-dir", str(folder)])
    assert done.exit_code == code, done.output
    return done.output


def _commit(folder: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-qm", "x", "--allow-empty"], cwd=folder, check=True)


def _rates(folder: Path, toml: str = RATES, more: str = RECESSIONS) -> Path:
    _write(folder / "chartbook.toml", toml)
    _write(folder / "more/recessions.toml", more)
    _write(folder / "README.md", "# Macro\n")
    _write(folder / ".gitignore", "_output/\n")
    (folder / "_data").mkdir(exist_ok=True)
    days = [date(2020, month, 1) for month in range(1, 13)]
    pl.DataFrame({
        "date": days, "other_date": [one + timedelta(days=3) for one in days],
        "DGS10": [1.5 + n / 10 for n in range(12)], "DGS2": [1.0 + n / 7 for n in range(12)], "jobs": [100 + n for n in range(12)], "jobs_last_year": [90 + n for n in range(12)],
    }).write_parquet(folder / "_data/rates.parquet")
    pl.DataFrame({"peak": [date(2020, 2, 1)], "trough": [date(2020, 4, 1)], "later": [date(2020, 6, 1)]}).write_parquet(folder / "_data/recessions.parquet")
    return folder


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return tmp_path


def _study(tmp_path: Path, how: str, chart: str = CHART) -> Path:
    """A project with the chart, over the data of `bank/macro` named in one of the ways there are; "own" has the data itself."""
    rates = tmp_path / "rates"
    if not rates.is_dir():
        _rates(rates)
        _commit(rates)
        _typed(rates, "run", "--snapshot")
    study = tmp_path / f"study_{how}"
    # A repository is read from git: no snapshot of it is here
    os.environ["CHARTBOOK_STORE"] = str(tmp_path / ("no_store" if how == "git" else "store"))  # (put back by `sandbox`)
    if how == "own":
        return _rates(study, RATES + chart.format(at=""))
    named = {
        "store": "{}", "path": f"{{ path = '{rates.as_posix()}' }}", "git": f"{{ git = '{rates.as_uri()}' }}", "results": f"{{ git = '{rates.as_uri()}', mode = \"results\" }}",
    }[how]
    _write(study / "chartbook.toml", f'[project]\nid = "bank/study"\n[dependencies]\n"bank/macro" = {named}\n' + chart.format(at="bank/macro:"))
    _write(study / "README.md", "# Study\n")
    _write(study / ".gitignore", "_output/\n")
    _commit(study)
    return study


def _drawn(study: Path) -> tuple:
    page = (study / textcharts.paths_of("mine")[0]).read_text(encoding="utf-8")
    return textcharts._says(textcharts.figure_from_html(page)), sourcing.sources_line("chart", "mine", load_manifest(study), study)


def test_a_chart_is_one_figure_by_every_way_to_name_the_project_its_data_are_in(sandbox):
    """Over a git dependency it lost the names, the units, the date_col and the sources, and drew two units on one axis."""
    own = _study(sandbox, "own")
    _typed(own, "run")
    figure, line = _drawn(own)
    assert line == "Sources: FRED, ICE, NBER" and "10-year" in str(figure)
    for how in ("path", "store", "git"):
        study = _study(sandbox, how)
        _typed(study, "run")
        assert _drawn(study) == (figure, line), how


def test_two_units_on_one_axis_are_refused_over_every_dependency(sandbox):
    both = CHART.replace('y = ["ten", "two"]\ny2 = ["jobs"]', 'y = ["ten", "jobs"]')
    for how in ("own", "path", "store", "git"):
        assert "one axis has one unit" in _typed(_study(sandbox, how, both), "run", code=1), how


def test_a_results_pin_has_no_dataframe_to_draw_and_says_so(sandbox):
    said = _typed(_study(sandbox, "results"), "run", code=1)
    assert "chart/mine is not drawn" in said and "pins only claims and tables" in said


def test_what_a_dependency_declares_is_never_taken_for_nothing(sandbox, monkeypatch):
    """A chart drawn without the names and the units of its series looks right, and is not."""
    study = _study(sandbox, "git")
    _typed(study, "run")

    def away(*_):
        raise sourcing.NotKnownError("its repository is not here.")

    monkeypatch.setattr(sourcing, "_stored_elsewhere", away)
    with pytest.raises(textcharts.DataNotThereError, match="its repository is not here"):
        textcharts.draw(study)


MIDDLE = """\
[project]
id = "bank/middle"
[scripts]
build = "echo built"
[dependencies]
"bank/macro" = {}
[dataframes.forecast]
path = "./_data/forecast.parquet"
date_col = "date"
depends_on = ["bank/macro:dataframe/rates"]
docs = "A forecast."
series.ahead = { name = "Ahead", unit = "pct" }
"""


@pytest.mark.parametrize("pinned", [True, False])
def test_the_sources_of_a_third_project_are_followed_where_it_is_pinned_here_too(sandbox, pinned):
    """Its line said "data of bank/macro" of a project that declares its sources, and the check blamed that project."""
    _study(sandbox, "path")  # which makes the first project's snapshot
    middle, last = sandbox / "middle", sandbox / "last"
    _write(middle / "chartbook.toml", MIDDLE)
    _write(middle / "README.md", "# Middle\n")
    _write(middle / ".gitignore", "_output/\n")
    (middle / "_data").mkdir()
    pl.DataFrame({"date": [date(2020, 1, 1)], "ahead": [1.0]}).write_parquet(middle / "_data/forecast.parquet")
    _commit(middle)
    _typed(middle, "run", "--snapshot")
    both = '"bank/macro" = {}\n' if pinned else ""
    _write(last / "chartbook.toml", f'[project]\nid = "bank/last"\n[dependencies]\n"bank/middle" = {{}}\n{both}[charts.mine]\ndata = "bank/middle:dataframe/forecast"\ny = ["ahead"]\n')
    _write(last / "README.md", "# Last\n")
    _commit(last)
    said = _typed(last, "run") + _typed(last, "run", "--check")
    assert _drawn(last)[1] == ("Sources: FRED, ICE" if pinned else "Sources: data of bank/macro")
    assert "does not say where its data are from" not in said
