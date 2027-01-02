"""A claim's limits make the same of a chart wherever it is shown, its bands begin and end where they say, and a change of a chart is noticed."""

import json
import re
from copy import deepcopy
from datetime import date
from urllib.parse import unquote

import polars as pl
import pytest

from chartbook import shown, textcharts
from tests import drawn_charts
from tests.drawn_charts import CHARTS


def test_the_shell_is_tested_on_what_python_makes_of_the_limits_now():
    """``web/test/limits.test.ts`` reads a file that Python wrote. Each of its numbers may differ in the last digit, by the computer."""
    written = json.loads(drawn_charts.CASES.read_text(encoding="utf-8"))
    now = drawn_charts.cases()
    other = [one["chart"] for one in now if not drawn_charts.alike(one, next((was for was in written if was["chart"] == one["chart"]), None))]
    assert not other and len(written) == len(now), f"{drawn_charts.CASES.name} is not what Python makes of {other}. Write it again, and run the shell's tests (npm test, in web/): uv run python -m tests.drawn_charts"


@pytest.mark.parametrize("name", CHARTS)
def test_a_sphinx_page_shows_a_chart_as_the_claim_does(name):
    """Its address has what Plotly is to change on the chart's own page, name by name: a number that is one off hides the wrong band."""
    figure = drawn_charts.figure_of(name)
    for limits in drawn_charts.limits_of(name):
        axes = shown.ranges(figure, limits)
        told = json.loads(unquote(shown.in_address(axes, figure=figure).partition("#axes=")[2]))
        layout = deepcopy(figure["layout"])
        for path, value in told.items():
            *parents, last = [int(one) if one.isdigit() else one for one in re.findall(r"\w+", path)]
            its = layout
            for one in parents:
                its = its[one]
            its[last] = value
        wanted = drawn_charts.makes(shown.limited(figure, limits)["layout"], axes)
        assert drawn_charts.unlike(drawn_charts.makes(layout, axes), wanted) == {}, limits
        assert layout["margin"]["t"] - figure["layout"]["margin"]["t"] == 30 * (wanted["showlegend"] - figure["layout"]["showlegend"])


def _bars(x: list, band: dict, **bands) -> list[tuple]:
    """Where the bands of a chart of bars begin and end."""
    html, pdf = textcharts.paths_of("c")
    entry = {"data": "dataframe/d", "type": "bar", "y": ["a"], "shade": [band], "path": html, "preview_path": pdf}
    figure = textcharts.make_figure("c", entry, pl.DataFrame({"x": x, "a": [1.0] * len(x)}), {"date_col": "x"}, shade_frames=bands)
    return [(one["x0"], one["x1"]) for one in figure["layout"]["shapes"] if one["type"] == "rect"]


@pytest.mark.parametrize(
    ("x", "begins", "ends"),
    [
        ([date(2024, 1, 31), date(2024, 2, 29)], "2024-01-01", "2024-03-01"),
        ([date(2024, 3, 31), date(2024, 6, 30)], "2024-01-01", "2024-07-01"),
        ([date(2023, 12, 31), date(2024, 12, 31)], "2023-01-01", "2025-01-01"),
        ([date(2024, 1, 3), date(2024, 1, 5), date(2024, 1, 9)], "2024-01-02", "2024-01-10"),
        ([date(2024, 1, 3)], "2024-01-02T12:00:00", "2024-01-03T12:00:00"),
        ([2, 4, 9], 1.0, 10.0),
        ([2], 1.5, 2.5),
    ],
)
def test_a_band_that_goes_on_past_the_bars_has_the_whole_of_the_first_and_the_last_behind_it(x, begins, ends):
    """A bar stands over its whole month, quarter or year, and any other over half the way to the next on both sides."""
    numbers = isinstance(x[0], int)
    for band in ([["", 3000], [-3000, ""]] if numbers else [["", "2100"], ["1900", ""]]):
        assert _bars(x, {"x": band}) == [(begins, ends)]


@pytest.mark.parametrize(("end", "last"), [("2024-04", "2024-04-30"), ("2024-04-15", "2024-04-15"), ("2024", "2024-08-01"), (None, "2024-08-01")])
def test_a_month_that_a_table_of_intervals_names_as_the_end_is_meant_whole(end, last):
    """2024-04 in a column of text ended the band on April 1, and written in chartbook.toml on April 30."""
    months = [date(2024, month, 1) for month in range(1, 8)]
    table = pl.DataFrame({"s": ["2024-02"], "e": [end]}, schema_overrides={"e": pl.String})
    assert _bars(months, {"data": "dataframe/s", "start": "s", "end": "e"}, **{"dataframe/s": (table, {})}) == [("2024-02-01", last)]
    assert _bars(months, {"x": ["2024-02", end or ""]}) == [("2024-02-01", last)]


def test_every_change_of_what_a_chart_says_makes_its_drawn_page_out_of_date():
    """`chartbook run --check` compares the page with what is written now. A chart made a log one passed it."""
    was = {"name": "C", "data": "dataframe/d", "y": {"a": {"label": "A"}, "b": {}}, "shade": [{"label": "S", "y": [2, 3]}]}
    frame, about = pl.DataFrame({"date": [date(2024, month, 1) for month in (1, 2, 3)], "day": [1, 2, 3], "a": [1.0, 2.0, 4.0], "b": [3.0, 2.0, 1.0]}), {"date_col": "date", "series": {"a": {"unit": "pct"}, "b": {"unit": "pct"}}}

    def says(change: dict, about: dict = about, frame: pl.DataFrame = frame) -> tuple:
        raw = {"charts": {"c": {key: one for key, one in {**was, **change}.items() if one is not None}}}
        textcharts.expand(raw)
        return textcharts._says(json.loads(json.dumps(textcharts.make_figure("c", raw["charts"]["c"], frame, about))))

    assert says({}) == says({"caption": "Other words."})
    changes = [
        {"y_scale": "log"}, {"type": "bar"}, {"name": "D"}, {"x": "day"}, {"y": {"a": {"label": "B"}, "b": {}}}, {"y": {"b": {}, "a": {"label": "A"}}}, {"y": {"a": {"label": "A"}}}, {"y": {"a": {"label": "A"}}, "y2": ["b"]},
        {"y": {"a": {"label": "A"}, "b": "b - a"}}, {"shade": None}, {"shade": [{"y": [2, 3]}]}, {"shade": [{"label": "S", "y": [2, 3.5]}]}, {"shade": [{"label": "S", "x": ["2024-01", "2024-02"]}]},
    ]
    found = [says(change) for change in changes]
    found += [says({}, {**about, "series": {key: {"unit": "bps"} for key in "ab"}}), says({}, frame=frame.with_columns(pl.col("a") + 1))]
    assert all(one != says({}) for one in found)
    assert all(one != other for number, one in enumerate(found) for other in found[:number])
