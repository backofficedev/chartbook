"""What a chart written as text costs for each of its points, and how often a check makes it.

A project of a hundred charts of daily data is checked after each build. What is counted is calls, by Python's own profiler,
so a slow runner counts the same.
"""

from __future__ import annotations

import cProfile
import math
import subprocess
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from chartbook import audit, check, shown, textcharts
from chartbook.manifest import load_manifest

ROWS = 5_000


def _table(every: int = 1) -> pl.DataFrame:
    return pl.DataFrame({
        "date": [date(1990, 1, 1) + timedelta(days=at * every) for at in range(ROWS)],
        "a": [2 + math.sin(at / 200) for at in range(ROWS)], "b": [2 + math.cos(at / 200) for at in range(ROWS)],
    })


def _calls(frame: pl.DataFrame, lines: dict) -> int:
    html, pdf = textcharts.paths_of("c")
    entry = {"name": "C", "data": "dataframe/d", "y": lines, "path": html, "preview_path": pdf}
    said = {"date_col": "date", "series": {"a": {"unit": "pct"}, "b": {"unit": "pct"}}}
    textcharts.make_figure("c", entry, frame, said)  # what is done once in a process is done
    profile = cProfile.Profile()
    profile.runcall(textcharts.make_figure, "c", entry, frame, said)
    return sum(one.callcount for one in profile.getstats())


@pytest.mark.parametrize(("lines", "most"), [({"a": "a"}, 12), ({"a": "a", "b": "b"}, 16), ({"a": "a", "slope": "a - b"}, 45)])
def test_a_point_of_a_daily_line_takes_a_few_calls(lines, most):
    """Looking for holes made a date of each point and compared it twice: a check of a hundred charts took half as long again."""
    assert _calls(_table(), lines) / ROWS < most


@pytest.mark.parametrize("every", [7, 28])
def test_a_point_of_a_slower_line_too(every):
    """Each of its steps is longer than a holiday, and is looked at; that it is as long as those beside it is seen at once."""
    assert _calls(_table(every), {"a": "a"}) / ROWS < 20


@pytest.mark.parametrize("x", ["date", "number"])
@pytest.mark.parametrize("kind", ["line", "bar"])
def test_a_limit_reads_each_place_of_a_chart_once_however_many_lines_it_has(x, kind):
    """Each date was read for each line: a site of thirty charts of daily data, each shown with limits, took ten times as long."""
    html, pdf = textcharts.paths_of("c")
    frame = _table().with_columns(pl.int_range(pl.len()).alias("number"))
    calls = []
    for many in (1, 8):
        entry = {"name": "C", "data": "dataframe/d", "type": kind, "x": x, "y": [f"s{at}" for at in range(many)], "path": html, "preview_path": pdf}
        figure = textcharts.make_figure("c", entry, frame.with_columns(pl.col("a").alias(f"s{at}") for at in range(many)), {"date_col": "date"})
        limits = {"x_range": "1991..1992" if x == "date" else "100..900"}
        assert shown.ranges(figure, limits)
        profile = cProfile.Profile()
        profile.runcall(shown.ranges, figure, limits)
        calls.append(sum(one.callcount for one in profile.getstats()) / ROWS)
    assert calls[0] < 20
    assert (calls[1] - calls[0]) / 7 < 5


def test_a_check_and_an_audit_make_each_chart_once(tmp_path, monkeypatch):
    """It was made for the points that a claim cites, and again to hold its page against its data."""
    _table().write_parquet(tmp_path / "d.parquet")
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/own"\nname = "Own"\n[dataframes.d]\nname = "D"\npath = "d.parquet"\ndate_col = "date"\ndocs = "D."\n'
        '[charts.c]\nname = "C"\ndata = "dataframe/d"\ny = ["a", "b"]\n'
        '[claims.k]\nname = "K"\nbody = "It was [2.00](cb:chart/c#a/1990-01-01).\\n\\n![C](cb:chart/c?x_range=1990..1992)"\n', encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("# Own\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    textcharts.draw(tmp_path)
    made: list = []
    make = textcharts.make_figure
    monkeypatch.setattr(textcharts, "make_figure", lambda name, *given, **more: made.append(name) or make(name, *given, **more))
    assert not check.run_checks(load_manifest(tmp_path), tmp_path, allow_untracked=True)
    assert made == ["c"]
    made.clear()
    assert audit.audit_assets(Path(tmp_path), allow_untracked=True).ok
    assert made == ["c"]
    # And no longer than for that check: the next reads the data as they are then
    made.clear()
    _table().with_columns(pl.col("a") + 1).write_parquet(tmp_path / "d.parquet")
    assert len(check.run_checks(load_manifest(tmp_path), tmp_path, allow_untracked=True)) == 2 and made == ["c"]
