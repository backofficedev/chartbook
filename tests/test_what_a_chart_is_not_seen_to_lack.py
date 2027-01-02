"""What the author of a chart written as text cannot see of it is said: a formula drawn at few of its dates, a chart that no one can draw, a name that is not in the data, an older ChartBook that passes it over."""

import warnings
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import assets, chartwords, textcharts
from chartbook.cli import main

HEAD = """\
[project]
id = "acme/macro"
name = "Macro"
requires_chartbook = ">=0.9.3.dev0"

[dataframes.d]
path = "./_data/d.parquet"
date_col = "date"
sources = ["FRED"]
docs = "Numbers."
"""
RATIO = '[charts.ratio]\nname = "Ratio"\ndocs = "Ratio."\ndata = "dataframe/d"\ny.ratio = { formula = "a / b", unit = "ratio" }\n'


def _project(folder: Path, frame: dict, chart: str = RATIO, head: str = HEAD) -> Path:
    (folder / "_data").mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(head + chart, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Macro\n", encoding="utf-8", newline="\n")
    pl.DataFrame(frame, strict=False).write_parquet(folder / "_data/d.parquet")
    return folder


def _typed(folder: Path, *words: str, code: int = 0) -> str:
    with warnings.catch_warnings(record=True) as heard:  # pytest hears them before the command line does
        warnings.simplefilter("always")
        done = CliRunner().invoke(main, [*words, "--project-dir", str(folder)], env={"COLUMNS": "1000"})
    assert done.exit_code == code, done.output
    return " ".join([*done.output.split(), *(str(one.message) for one in heard)])


def _every(step: int, count: int, first: date = date(2000, 1, 3)) -> list[date]:
    return [first + timedelta(days=step * at) for at in range(count)]


def _months(every: int, count: int) -> list[date]:
    return [date(2000 + at * every // 12, at * every % 12 + 1, 1) for at in range(count)]


def _two(a: list[date], b: list[date]) -> dict:
    """A wide table over the days of both, with no value where a series has none."""
    days = sorted({*a, *b})
    return {"date": days, "a": [2.0 if day in set(a) else None for day in days], "b": [1.0 if day in set(b) else None for day in days]}


DAILY = [day for day in _every(1, 3000) if day.weekday() < 5]
FEW = {
    "weekly over quarterly": (_every(7, 1040), _months(3, 80)),
    "daily over monthly": (DAILY, [next(day for day in DAILY if day >= one) for one in _months(1, 90)]),
    "monthly over yearly": (_months(1, 120), _months(12, 10)),
}
MOST = {
    "the same days": (DAILY, DAILY),
    "the holidays of two markets": ([day for day in DAILY if day.day % 17], [day for day in DAILY if day.day % 19]),
    "one that begins twenty years later": (_months(1, 360), _months(1, 360)[240:]),
    "one that ended long ago": (_months(1, 360)[:100], _months(1, 360)),
}


@pytest.mark.parametrize("of", FEW)
def test_a_formula_that_is_drawn_at_few_of_its_dates_says_at_how_many(tmp_path, of):
    """Sixteen points of a weekly series over a quarterly one were joined as a smooth line over twenty years, without a word."""
    a, b = FEW[of]
    folder = _project(tmp_path, _two(a, b))
    first, last = max(a[0], b[0]), min(a[-1], b[-1])
    counts = [sum(first <= day <= last for day in one) for one in (a, b)]
    shared = len({*a} & {*b})
    said = f"ratio, a / b, is drawn at {shared:,} dates, where each of its series has a value, of {counts[0]:,} of a and {counts[1]:,} of b. Bring its series to one frequency"
    for asked in (["charts", "draw"], ["run"], ["run", "--check"]):
        assert _typed(folder, *asked).count(said) == 1, asked
    assert "to_know" not in (folder / textcharts.paths_of("ratio")[0]).read_text(encoding="utf-8")


@pytest.mark.parametrize("of", MOST)
def test_holidays_and_another_first_year_are_no_reason_to_say_so(tmp_path, of):
    folder = _project(tmp_path, _two(*MOST[of]))
    for asked in (["charts", "draw"], ["run"], ["run", "--check"]):
        assert "is drawn at" not in _typed(folder, *asked), asked


def test_a_chart_of_the_two_series_themselves_loses_nothing(tmp_path):
    folder = _project(tmp_path, _two(*FEW["monthly over yearly"]), RATIO.replace('y.ratio = { formula = "a / b", unit = "ratio" }', 'y = ["a", "b"]'))
    assert "is drawn at" not in _typed(folder, "charts", "draw")


@pytest.mark.parametrize("names, said", [(40, False), (18_433, True)])
def test_bars_over_more_names_than_can_be_told_apart(tmp_path, monkeypatch, names, said):
    monkeypatch.setattr(textcharts, "pdf_of", lambda figure: b"%PDF")  # 18,433 bars take it ten seconds
    folder = _project(tmp_path, {"firm": [f"F{at}" for at in range(names)], "a": list(range(names))}, '[charts.bars]\nname = "Bars"\ndocs = "Bars."\ndata = "dataframe/d"\nx = "firm"\ntype = "bar"\ny = ["a"]\n', HEAD.replace('date_col = "date"\n', ""))
    for asked in (["charts", "draw"], ["run", "--check"]):
        assert (f"It has {names:,} bars, one for each firm of dataframe/d" in _typed(folder, *asked)) is said


# --- what is said of a name that is not there ------------------------------------------------

LONG = '[charts.long]\nname = "Long"\ndocs = "Long."\ndata = "dataframe/d"\npivot = { on = "who", values = "v" }\n'


def _long(names: list, **more) -> dict:
    return {"date": [date(2020, 1, 1)] * len(names), "who": names, "v": [1.0] * len(names), **more}


@pytest.mark.parametrize("names, y, said", [
    (["USA", "FRA", "DEU"], '{ us = { column = "United States" } }', "has no row where who is 'United States'. It has DEU, FRA, USA."),
    ([f"C{at:02}" for at in range(42)], '{ us = { column = "United States" } }', "It has C00, C01, C02, C03, C04, C05, C06, C07 and 34 more."),
    (list(range(100, 112)), '["9999"]', "It has 100, 101, 102, 103, 104, 105, 106, 107 and 4 more."),
    ([14593.0, 204083.0], '["14593"]', "Write it as whole numbers in the script that writes the dataframe, with .cast(pl.Int64) in polars, and name them in quotes."),
    ([14593, 204083], "[14593]", 'A name is in quotes, also where it is a number: y = ["14593"].'),
])
def test_an_entity_that_is_not_found_is_told_by_those_that_are(tmp_path, names, y, said):
    assert said in _typed(_project(tmp_path, _long(names), LONG + f"y = {y}\n"), "charts", "draw", code=1)


def test_a_bar_over_a_name_that_comes_twice_is_not_told_to_pivot_on_that_name(tmp_path):
    folder = _project(tmp_path, {"country": ["USA", "USA", "FRA"], "a": [1, 2, 3]}, '[charts.bars]\nname = "B"\ndocs = "B."\ndata = "dataframe/d"\nx = "country"\ntype = "bar"\ny = ["a"]\n')
    said = _typed(folder, "charts", "draw", code=1)
    assert "has more than one row where country is USA," in said and "Keep one row for each country" in said and "pivot" not in said


@pytest.mark.parametrize("key, line", [
    ("data", 'data = "other/rates:dataframe/x"\ny = ["a"]\n'),
    ("shade", 'data = "dataframe/d"\ny = ["a"]\nshade = [{ data = "other/rates:dataframe/x", start = "s", end = "e" }]\n'),
    ("depends_on", 'data = "dataframe/d"\ny = ["a"]\ndepends_on = ["other/rates:dataframe/x"]\n'),
])
def test_a_pipeline_that_is_not_declared_is_named_by_the_key_that_names_it(tmp_path, key, line):
    """Of a band's data it was said that `depends_on` names it, which nobody had written."""
    folder = _project(tmp_path, _two(DAILY, DAILY), '[charts.c]\nname = "C"\ndocs = "C."\n' + line)
    assert f"[charts.c]: {key} names 'other/rates:dataframe/x', but pipeline 'other/rates' is not declared" in _typed(folder, "run", "--check", code=1)


# --- an older ChartBook ----------------------------------------------------------------------


@pytest.mark.parametrize("line, said", [
    ("", 'Write requires_chartbook = ">=0.9.3'), ('requires_chartbook = ">=0.9.0"\n', 'under [project], in place of ">=0.9.0".'),
    ('requires_chartbook = ">=0.9.3.dev0"\n', None),
])
def test_a_check_says_that_an_older_chartbook_would_pass_over_the_charts(tmp_path, line, said):
    """0.9.2 says OK of such a project, and draws none of them."""
    folder = _project(tmp_path, _two(DAILY, DAILY), head=HEAD.replace('requires_chartbook = ">=0.9.3.dev0"\n', line))
    told = _typed(folder, "run", "--check")
    assert (said in told) if said else "requires_chartbook" not in told
    assert "OK (" in told, "it is no problem"


def test_a_project_whose_charts_are_drawn_by_scripts_is_not_told(tmp_path):
    folder = _project(tmp_path, _two(DAILY, DAILY), '[charts.c]\nname = "C"\ndocs = "C."\npath = "./c.html"\ndepends_on = ["dataframe/d"]\n', HEAD.replace('requires_chartbook = ">=0.9.3.dev0"\n', ""))
    assert "requires_chartbook" not in _typed(folder, "run", "--check")


# --- what is written for an agent ------------------------------------------------------------


@pytest.mark.parametrize("band, said", [
    ({"label": "Target", "y": [1.5, 2.5]}, "Target (y 1.5 to 2.5)"),
    ({"label": "Test", "x": ["2020-01", ""]}, "Test (from 2020-01)"),
    ({"x": ["", 1990]}, "to 1990"),
    ({"label": "War", "x": [["1914", "1918"], ["1939", "1945"]]}, "War (1914 to 1918; 1939 to 1945)"),
    ({"label": "Many", "x": [[at, at + 1] for at in range(0, 20, 2)]}, "Many (0 to 1; 2 to 3; 4 to 5; 6 to 7; 8 to 9; and 5 more)"),
    ({"label": "Recession", "data": "dataframe/r", "start": "peak", "end": "trough"}, "Recession (dataframe/r, peak to trough)"),
    ({"label": 3, "x": [None, {}]}, "to {}"), ("x", ""), ({"label": "Empty", "x": []}, "Empty"),
])
def test_get_docs_says_the_limits_of_a_band_and_a_log_scale(band, said):
    """Whatever a record of a store holds, nothing raises."""
    assert chartwords.shaded_said({"shade": [band]}) == said
    facts = dict(assets._drawn_of({"drawn_from": "dataframe/d", "y_scale": "log", "shade": [band]}, lambda value: value or ""))
    assert facts["Scale"] == "logarithmic" and facts["Shaded"] == said


@pytest.mark.parametrize("text", ["dgs10", "a - b", "log(a)", "größe", "100", "a b", "a-b", "_x"])
def test_a_line_is_a_column_or_a_formula_by_one_rule_wherever_it_is_read(text):
    try:
        line = textcharts._read_line("y", "k", text)
    except textcharts.TextChartError:
        return
    found = next(iter(chartwords.lines_of({"y": {"k": text}})))
    shown = assets._lines_drawn({"drawn_from": "dataframe/d", "y": {"k": text}})
    assert (line.formula is None) == ("column" in found) and (line.formula or line.column) == found.get("formula", found.get("column"))
    assert any((line.formula or line.column) in row for row in shown)
