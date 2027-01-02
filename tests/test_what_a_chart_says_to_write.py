"""What a message about a chart says to write is right when it is written: a column with an awkward name is drawn after one step."""

import json
import re
from datetime import date

import polars as pl
import pytest
import tomli

from chartbook import charts, shown, textcharts


MONTHS = [date(2024, month, 1) for month in range(1, 4)]
#: Names that data of FRED, WRDS and CRSP have, and some that nobody should give
NAMES = [
    "DGS10", "USD/EUR", "REPO-TRI", "S&P 500", "S&P 500 - large", "GDP (real)", "CPI(YoY)", "3M-LIB", "a.b", 'say "hi"', "x*y", "10Y", "class", "GC=F", "^VIX", "back\\slash", "\u56fd-\u50b5", "1/2", "-", "a - b", "log(x)",
]


def _draw(written: str, table: str, name: str, long: bool) -> dict:
    """The chart of *written*, of a wide table with a column of this name, or of a long one with an entity."""
    html, pdf = textcharts.paths_of("c")
    entry = {"data": "dataframe/d", "path": html, "preview_path": pdf, **tomli.loads(written)}
    its, other = [4.0, 5.0, 6.0], [1.0, 1.0, 1.0]
    if long:
        entry["pivot"] = {"on": "who", "values": "value"}
        frame = pl.DataFrame({"date": MONTHS * 2, "who": [name] * 3 + ["other"] * 3, "value": [*its, *other]})
    else:
        frame = pl.DataFrame({"date": MONTHS, name: its, "other": other})
    return textcharts.make_figure("c", entry, frame, {"date_col": "date", **tomli.loads(table)})


def _after_one_step(written: str, name: str, long: bool, *, formula: bool = False) -> dict:
    """The chart as it is, or with what its message says to write in the place of `y`, or beside where the dataframe is declared."""
    try:
        return _draw(written, "", name, long)
    except textcharts.TextChartError as error:
        said = str(error)
    declared = re.search(r'declared, (series\.(\S+) = \{ .* \}), and write (\S+)', said)
    if declared:
        return _draw(written.replace(json.dumps(f"{name} - other", ensure_ascii=False), f'"{declared[3]} - other"'), declared[1], name, long)
    line = re.search(r'(y2?\.\S+ = \{ .* \}|y = \[".*"\])' if not formula else r'(y2?\.\S+ = ".*?") if', said)
    assert line, said
    return _draw(line[1], "", name, long)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("long", [False, True], ids=["wide", "long"])
def test_a_column_is_drawn_after_one_step_whatever_its_name(name, long):
    """Of an entity USD/EUR it said to write y.short_key = "USD/EUR", which is a formula of two others."""
    its = json.dumps(name, ensure_ascii=False)
    for written in (f"y = [{its}]", f"y = {its}", f"y.it = {its}", f"y.it = {{ column = {its} }}", f"y.{its} = {{}}", f'y.{its} = {{ label = "L" }}', f'y.it = {{ formula = {its}, label = "L" }}'):
        (line,) = _after_one_step(written, name, long)["data"]
        assert line["y"] == [4.0, 5.0, 6.0], written
        assert line["name"] == ("L" if "label" in written else name) or "formula" in written, written


@pytest.mark.parametrize("name", ["USD/EUR", "REPO-TRI", "x*y", "\u56fd-\u50b5", "a - b"])
def test_a_formula_of_a_column_with_a_sign_in_its_name_is_drawn_after_one_step(name):
    """"no column 'REPO'. Did you mean 'REPO-TRI'?" was what had been written."""
    (line,) = _after_one_step(f'y.it = "{name} - other"', name, False)["data"]
    assert line["y"] == [3.0, 4.0, 5.0]


def test_an_entity_with_a_sign_in_its_name_is_said_to_need_another_for_a_formula():
    with pytest.raises(textcharts.TextChartError, match="a formula reads the signs in its name as its own. Name it without them in the script"):
        _draw('y.it = "USD/EUR - other"', "", "USD/EUR", True)


def test_a_formula_in_a_list_is_drawn_after_one_step():
    (line,) = _after_one_step('y = ["DGS10 - other"]', "DGS10", False, formula=True)["data"]
    assert line["y"] == [3.0, 4.0, 5.0]


def test_a_call_is_not_taken_for_the_name_of_a_column():
    """y = ["a.log()"] was to be written { column = "a.log()" }, which there is not."""
    for written in ('y = ["DGS10.log()"]', 'y = "log(DGS10)"'):
        with pytest.raises(textcharts.TextChartError, match=r"is not read\. A formula has series, numbers"):
            _draw(written, "", "DGS10", False)


@pytest.mark.parametrize("long", [False, True])
def test_a_name_in_other_capitals_is_the_one_meant(long):
    with pytest.raises(textcharts.TextChartError, match="Did you mean 'DGS10'"):
        _draw('y = ["dgs10"]', "", "DGS10", long)
    html, pdf = textcharts.paths_of("c")
    with pytest.raises(textcharts.TextChartError, match="Did you mean 'mortgage30us'"):
        textcharts.make_figure("c", {"data": "dataframe/d", "y": ["MORTGAGE30US"], "path": html, "preview_path": pdf}, pl.DataFrame({"date": MONTHS, "MORTGAGE30_us": [1.0] * 3, "mortgage30us": [1.0] * 3}), {"date_col": "date"})


def test_the_pivot_of_a_long_table_is_suggested_with_its_own_column():
    """Of a formula it named the line, which is no column: values = "gap"."""
    html, pdf = textcharts.paths_of("c")
    entry = {"data": "dataframe/d", "y": {"gap": "rate - other"}, "path": html, "preview_path": pdf}
    with pytest.raises(textcharts.TextChartError, match='pivot = { on = "country", values = "rate" }'):
        textcharts.make_figure("c", entry, pl.DataFrame({"date": MONTHS * 2, "rate": [1.0] * 6, "other": [1.0] * 6}), {"date_col": "date"})


def test_a_month_in_an_address_is_answered_with_the_point_of_that_month():
    """#a/2026-02 was answered with January's and February's, and not with which to write."""
    known = ["2026-01-30", "2026-02-27", "2026-03-30", "2026-03-31"]
    assert charts._near("2026-02", known) == "Its one point in 2026-02 is dated 2026-02-27: write that."
    assert charts._near("2026-03", known) == "Its points in 2026-03 go from 2026-03-30 to 2026-03-31: write the date of one."
    assert charts._near("2026", known) == "Its points in 2026 go from 2026-01-30 to 2026-03-31: write the date of one."
    assert charts._near("2026-04", known) == "The nearest is 2026-03-31."


def test_bars_over_the_names_of_years_are_told_what_has_a_beginning_and_an_end():
    html, pdf = textcharts.paths_of("c")

    def bars(x: list) -> dict:
        return textcharts.make_figure("c", {"data": "dataframe/d", "x": "year", "y": ["a"], "type": "bar", "path": html, "preview_path": pdf}, pl.DataFrame({"year": x, "a": [1.0] * 3}), {})

    with pytest.raises(shown.ShownError, match="give the chart an `x` of dates, such as 2024-12-31: each bar then stands over its whole year"):
        shown.ranges(bars(["2022", "2023", "2024"]), {"x_range": "2023..2024"})
    with pytest.raises(shown.ShownError, match="so x_range does not fit it.$"):
        shown.ranges(bars(["Italy", "Spain", "2024"]), {"x_range": "2023..2024"})
    dated = shown.ranges(bars([date(2022, 12, 31), date(2023, 12, 31), date(2024, 12, 31)]), {"x_range": "2023..2024"})
    assert dated["xaxis"][0][:7] in ("2022-12", "2023-01") and dated["xaxis"][1][:7] in ("2024-12", "2025-01")
