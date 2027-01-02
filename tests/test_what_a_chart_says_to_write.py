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


def _named_apart(written: str, name: str, long: bool) -> list[dict]:
    """The lines of the chart once what the message about a name in a formula says to write is written: each line, and each series where the dataframe is declared."""
    with pytest.raises(textcharts.TextChartError) as error:
        _draw(written, "", name, long)
    said = re.split(r" is not read\. |as its own\. |are cited\. ", str(error.value))[-1].partition(" If all of it is")[0]
    lines = re.findall(r'(?:y2?|series)\.\S+ = (?:\{ [^}]* \}|"[^"]*")', said)
    table = [one for one in lines if one.startswith("series.")]
    assert len(lines) > len(table) and bool(table) is not long, said
    return _draw("\n".join(one for one in lines if one not in table), "\n".join(table), name, long)["data"]


@pytest.mark.parametrize("name", ["United States", "Total assets", "S P 500", "USD/EUR", "REPO-TRI", "x*y", "Korea, Rep.", "3 months", "S&P 500"])
@pytest.mark.parametrize("marks", ["''", '""', "``", ""])
@pytest.mark.parametrize("long", [False, True], ids=["wide", "long"])
def test_a_name_with_a_space_or_a_sign_in_a_longer_formula_is_drawn_after_one_step(name, marks, long):
    """Germany - 'United States' was to be written { column = "Germany - 'United States'" }, which there is not."""
    if not marks and not re.fullmatch(r"[^\W\d]\w*( \w+)*", name) and (not long or name not in ("USD/EUR", "REPO-TRI", "x*y")):
        pytest.skip("with no quotes, nobody can tell where such a name ends; or it is the test above")
    its = f"{marks[:1]}{name}{marks[1:]}"
    for formula, numbers in ((f"{its} - other", [3.0, 4.0, 5.0]), (f"100 * (other - {its}) / other", [-300.0, -400.0, -500.0])):
        for written in (f"y.it = {json.dumps(formula)}", f'y.it = {{ formula = {json.dumps(formula)}, label = "It" }}'):
            (line,) = [one for one in _named_apart(written, name, long) if one["meta"]["series"] == "it"]
            assert line["y"] == numbers and line["name"] == ("It" if "label" in written else "it")


def test_a_name_that_has_a_line_of_its_own_goes_by_the_key_of_that_line():
    with pytest.raises(textcharts.TextChartError, match=r'Write y\.gap = "us - other"$'):
        _draw('y.us = { column = "United States" }\ny.gap = "\'United States\' - other"', "", "United States", True)


def test_a_list_says_it_too():
    for written in ('y = ["other - United States"]', 'y = "other - United States"'):
        assert [one["y"] for one in _named_apart(written, "United States", True) if one["meta"]["series"] == "short_key"] == [[-3.0, -4.0, -5.0]]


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


def test_more_intervals_than_entries_are_told_to_stand_in_one():
    """Three recessions, typed as three entries, were "at most 2 shaded bands", and nothing said that one entry takes them all."""
    three = ", ".join(f'{{ label = "R", x = ["2024-0{month}-01", "2024-0{month}-02"] }}' for month in (1, 2, 3))
    with pytest.raises(textcharts.TextChartError) as error:
        _draw(f'y = ["a"]\nshade = [{three}]', "", "a", False)
    told = re.search(r"One entry takes as many intervals as there are: (x = .*\])\.$", str(error.value))
    assert told, error.value
    assert _draw(f'y = ["a"]\nshade = [{{ label = "R", {told[1]} }}]', "", "a", False)["data"]


def test_a_pivot_with_no_y_is_told_that_y_names_what_its_rows_are_of():
    with pytest.raises(textcharts.TextChartError, match='which of them to draw, is missing. Write their names as the table has them'):
        html, pdf = textcharts.paths_of("c")
        textcharts.read_spec("c", {"data": "dataframe/d", "pivot": {"on": "who", "values": "value"}, "path": html, "preview_path": pdf})


def test_a_space_in_an_address_is_answered_with_the_dash():
    from chartbook.refs import parse_asset_ref

    with pytest.raises(ValueError, match="with a dash: '#yoy/United-States'"):
        parse_asset_ref("chart/latest#yoy/United States")
    with pytest.raises(ValueError) as error:
        parse_asset_ref("claim/a#b#c")
    assert "dash:" not in str(error.value)


@pytest.mark.parametrize("year", ["2022", "2022-03"])
def test_one_year_alone_is_offered_beside_all_since_then(year):
    """x_range=2022 was told to be 2022.., which is every year after it too."""
    with pytest.raises(shown.ShownError) as error:
        shown.read_limit("x_range", year)
    for form, ends in ((f"{year}..{year} for {year} alone", (year, year)), (f"{year}.. for all since then", (year, ""))):
        assert form in str(error.value)
        assert shown.read_limit("x_range", form.partition(" ")[0]) == ends
