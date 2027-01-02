"""What a message about a chart says to write is right when it is written: a column with an awkward name is drawn after one step."""

import json
import re
from datetime import date

import polars as pl
import pytest
import tomli

from chartbook import chartnames, charts, shown, textcharts
from chartbook.manifest import validate_series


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


#: A line to write, as a message has it: a table or a text, whatever is in its quotes
_TEXT = r'"(?:[^"\\]|\\.)*"'
LINE = re.compile(rf'(y2?|series)\.(?:[\w-]+|{_TEXT}) = (?:\{{ (?:{_TEXT}|[^"{{}}])* \}}|{_TEXT})')


def _told(said: str) -> tuple[str, str]:
    """What a message says to write: the lines of the chart, and those where the dataframe is declared. It may begin with the line that is wrong."""
    wrong = re.match(LINE.pattern + "(?=: | is )", said)
    lines = [one[0] for one in LINE.finditer(said, wrong.end() if wrong else 0)]
    return "\n".join(one for one in lines if not one.startswith("series.")), "\n".join(one for one in lines if one.startswith("series."))


def _after_one_step(written: str, name: str, long: bool, *, formula: bool = False) -> dict:
    """The chart as it is, or with what its message says to write in the place of `y`: for a formula, or for the name of one column where it has both."""
    try:
        return _draw(written, "", name, long)
    except textcharts.TextChartError as error:
        said = str(error)
    whole = re.search(r"If (?:all of it|it) is the name of (?:a|one) column, write (.*)$", said)
    line = re.search(r'(y = \[".*"\])', said)
    if formula:
        said = said.partition(" if it is a formula")[0]
    told = line[1] if line else _told(whole[1] if whole else said.rpartition(", and ")[2] if " if it is a formula, and " in said else said)[0]
    assert told, said
    return _draw(told, "", name, long)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("long", [False, True], ids=["wide", "long"])
def test_a_column_is_drawn_after_one_step_whatever_its_name(name, long):
    """Of an entity USD/EUR it said to write y.short_key = "USD/EUR", which is a formula of two others."""
    its = json.dumps(name, ensure_ascii=False)
    for written in (f"y = [{its}]", f"y = {its}", f"y.it = {its}", f"y.it = {{ column = {its} }}", f"y.{its} = {{}}", f'y.{its} = {{ label = "L" }}', f'y.it = {{ formula = {its}, label = "L" }}'):
        (line,) = _after_one_step(written, name, long)["data"]
        assert line["y"] == [4.0, 5.0, 6.0], written
        assert line["name"] == ("L" if "label" in written else name) or "formula" in written, written


def _named_apart(written: str, name: str, long: bool) -> list[dict]:
    """The lines of the chart once what the message about a name in a formula says to write is written: each line, and each series where the dataframe is declared."""
    with pytest.raises(textcharts.TextChartError) as error:
        _draw(written, "", name, long)
    lines, table = _told(str(error.value).partition(" If all of it is")[0].partition(" If the number is meant")[0])
    assert lines and bool(table) is not long, error.value
    return _draw(lines, table, name, long)["data"]


@pytest.mark.parametrize("name", ["USD/EUR", "REPO-TRI", "x*y", "\u56fd-\u50b5", "a - b"])
def test_a_formula_of_a_column_with_a_sign_in_its_name_is_drawn_after_one_step(name):
    """"no column 'REPO'. Did you mean 'REPO-TRI'?" was what had been written."""
    (line,) = _named_apart(f'y.it = "{name} - other"', name, False)
    assert line["y"] == [3.0, 4.0, 5.0]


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


@pytest.mark.parametrize("lines", ['y = ["us10"]', 'y.gap = "us10 - us2"', 'y = ["ten"]'])
def test_a_series_whose_column_is_gone_is_not_what_was_meant(lines):
    """"no column 'us10'. Did you mean 'us10'?", of a series that is declared and whose column has another name now."""
    with pytest.raises(textcharts.TextChartError) as error:
        _draw(lines, 'series.us10 = { name = "10-year" }\nseries.ten = { column = "ten_year" }\nseries.us2 = { column = "other" }', "us_10", False)
    missing, meant = re.search(r"no column '(\w+)'", str(error.value))[1], re.search(r"Did you mean '(\w+)'", str(error.value))
    assert missing in ("us10", "ten_year") and (meant is None or meant[1] in ("us_10", "other", "us2")), error.value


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


# --- odd names in a formula ----------------------------------------------------------------------

#: Accents, apostrophes, signs, digits, brackets, other letters, and words that Python keeps for itself
ODD = [
    "São Tomé", "Côte d'Ivoire", "N'Djamena", "T&T", "S&P 500", "10Y", "2Y", "001690", "US 10-year", "US 2-year", "St. Lucia", "Korea, Rep.", "in", "class", "None", "\u56fd-\u50b5", "\u0420\u043e\u0441\u0441\u0438\u044f", "\u65e5\u672c \u5186",
    "GDP (real)", "CPI(YoY)", "3M-LIB", "USD/EUR", "US$", "% of GDP", "Malmø by", "Straße", 'say "hi"', "back\\slash", "a.b", "Trinidad and Tobago", "x", "10", "10107", "2.50", "10-2", "1/2", "not it", "É", "Sa\u0303o",
]
VALUES = {"its": [4.0, 5.0, 6.0], "other": [1.0, 2.0, 4.0], "third": [7.0, 7.5, 9.0]}


def _pasted(formula: str, columns: dict, long: bool, lines: str = "", table: str = "", *, steps: int = 3) -> tuple[list, list[str]]:
    """The numbers of the line ``it`` once each message was followed by pasting what it says to write first; and the messages."""
    html, pdf = textcharts.paths_of("c")
    frame = pl.DataFrame({"date": MONTHS * len(columns), "who": [name for name in columns for _ in MONTHS], "value": [one for of in columns.values() for one in of]}) if long else pl.DataFrame({"date": MONTHS, **columns})
    written = {"y": {**tomli.loads(lines), "it": formula}, "series": tomli.loads(table)}
    said: list[str] = []
    for _ in range(steps + 1):
        try:
            entry = {"data": "dataframe/d", "path": html, "preview_path": pdf, "y": written["y"], **({"pivot": {"on": "who", "values": "value"}} if long else {})}
            series = validate_series({"series": {key: dict(one) for key, one in written["series"].items()}}, "d")
            (drawn,) = [one for one in textcharts.make_figure("c", entry, frame, {"date_col": "date", "series": series})["data"] if one["meta"]["series"] == "it"]
            return drawn["y"], said
        except textcharts.TextChartError as error:
            assert str(error) not in said, error
            said.append(str(error))
        told = re.split(r" If all of it is| If the number is meant| If it is the name", said[-1])[0]
        for table_, key in re.findall(rf"in the place of (y|series)\.([\w-]+|{_TEXT})", told):
            del written[table_][tomli.loads(f"k.{key} = 1")["k"].popitem()[0]]
        new = tomli.loads("\n".join(_told(told)))
        assert new, told
        written = {one: {**its, **new.get(one, {})} for one, its in written.items()}
    raise AssertionError(said)


@pytest.mark.parametrize("long", [False, True], ids=["wide", "long"])
@pytest.mark.parametrize("form", ["{a} - {b}", "100 * ({a} - {b}) / {b}", "-({a} + 2.5 * {b}) / 4"])
def test_a_formula_is_drawn_once_its_messages_are_followed_whatever_the_names(long, form):
    """Told to write series.são_tomé, which is no TOML, or us_10 for "US 10", a part of "US 10-year"; and of 10Y, T&T and Côte d'Ivoire nothing. A number that is a name was drawn as the number."""
    its, other, third = VALUES.values()
    meant = {"{a} - {b}": lambda a, b: a - b, "100 * ({a} - {b}) / {b}": lambda a, b: 100 * (a - b) / b, "-({a} + 2.5 * {b}) / 4": lambda a, b: -(a + 2.5 * b) / 4}[form]
    for at, a in enumerate(ODD):
        for b in (ODD[(at + 1) % len(ODD)], ODD[(at * 7 + 3) % len(ODD)], "other"):
            if a == b or "2.5" in form and "2.50" in (a, b) or chartnames.like_a_number(a) and chartnames.like_a_number(b):  # below
                continue
            found, said = _pasted(form.format(a=a, b=b), {a: its, b: other, "100 years": third}, long)
            assert found == pytest.approx([meant(*one) for one in zip(its, other)]), (a, b, said)
            assert len(said) <= 2, said


NUMBERS = [("10 - ffr", "10"), ("ffr - 10", "10"), ("10 - ffr", "10.0"), ("10.0 - ffr", "10"), ("1e1 * ffr", "10"), ("ffr / 2", "2.00"), ("ffr - 0.5", ".5"), ("-1 * ffr", "-1"), ("ffr * 10-2", "10-2"), ("1/2 - ffr", "1/2"), ("100 * (ffr - x)", "100")]


@pytest.mark.parametrize("formula, name", NUMBERS)
@pytest.mark.parametrize("long", ["wide", "long", "categories"])
def test_a_number_that_is_a_name_in_the_data_is_refused_with_both_ways_to_write_it(formula, name, long):
    """10107 - aapl, of two firms by their permno, was drawn as ten thousand less a price, and `run --check` said OK."""
    columns = {name: [3.0, 4.0, 5.0], "ffr": [1.0, 2.0, 4.0], "x": [0.5, 1.5, 2.5]}
    drawn, said = _pasted(formula, columns, long != "wide")
    assert len(said) == 1 and "is read as a number there" in said[0] and repr(name) in said[0]
    typed = re.search(r": (\S+) is read as a number", said[0])[1]
    python = formula.replace(typed, "its")
    assert drawn == pytest.approx([eval(python, {"its": a, "ffr": b, "x": c}) for a, b, c in zip(*columns.values())])
    if (number := re.search(rf"If the number is meant, write y\.it = ({_TEXT})$", said[0])) is not None:
        as_number, said = _pasted(json.loads(number[1]), columns, long != "wide")
        assert not said and as_number == pytest.approx([eval(formula, {"ffr": b, "x": c}) for _, b, c in zip(*columns.values())])
    else:
        assert name in ("-1", "10-2", "1/2")


@pytest.mark.parametrize("formula, a, b", [("10 - 2", "10", "2"), ("-10107 + 14593", "14593", "10107"), ("(7-9) ", "7", "9")])
@pytest.mark.parametrize("long", [False, True], ids=["wide", "long"])
def test_a_formula_of_numbers_alone_says_how_to_write_it_if_they_are_names(formula, a, b, long):
    """Of two firms by their permno, { column = "10107 - 14593" } was all that was offered, and there is no such firm."""
    drawn, said = _pasted(formula, {a: [4.0, 5.0, 6.0], b: [1.0, 2.0, 4.0]}, long)
    assert drawn == [3.0, 3.0, 2.0] and len(said) == 1


@pytest.mark.parametrize("dtype", [pl.Int64, pl.UInt16, pl.String, pl.Categorical])
def test_a_firm_by_its_number_is_taken_for_no_number(dtype):
    html, pdf = textcharts.paths_of("c")
    frame = pl.DataFrame({"date": MONTHS * 2, "permno": ["14593"] * 3 + ["10107"] * 3, "prc": [3.0] * 3 + [5.0] * 3}).with_columns(pl.col("permno").cast(pl.String if dtype == pl.Categorical else pl.Int64).cast(dtype) if dtype != pl.String else pl.col("permno"))
    entry = {"data": "dataframe/crsp", "pivot": {"on": "permno", "values": "prc"}, "path": html, "preview_path": pdf}
    for formula in ("10107 - aapl", "aapl - 10107.0", "100000000000000000000 * aapl - 10107"):
        with pytest.raises(textcharts.TextChartError, match=r"'10107' is in permno of dataframe/crsp too\. Write y\.s_10107 = \{ column = \"10107\" \} and y\.gap = "):
            textcharts.make_figure("c", {**entry, "y": {"aapl": {"column": "14593"}, "gap": formula}}, frame, {"date_col": "date"})
    # A line whose key is a number stands for no number either
    with pytest.raises(textcharts.TextChartError, match=r"'7' is the key of a line too\. Write y2\.s_7 = \{ column = \"14593\", label = \"Apple\" \} in the place of y2\.7 and y\.gap = \"s_7 - m\""):
        textcharts.make_figure("c", {**entry, "y": {"m": {"column": "10107"}, "gap": "7 - m"}, "y2": {"7": {"column": "14593", "label": "Apple"}}}, frame, {"date_col": "date"})
    drawn = textcharts.make_figure("c", {**entry, "y": {"m": {"column": "10107"}, "gap": "100 * m / 2"}}, frame, {"date_col": "date"})
    assert drawn["data"][1]["y"] == [250.0] * 3


def test_a_formula_with_no_number_costs_no_more_reads_of_the_table():
    """A daily table of all firms is read once for what is drawn, and the names of the firms once more only for a formula that has a number."""
    frame = pl.DataFrame({"date": MONTHS * 2, "who": ["a"] * 3 + ["b"] * 3, "value": [1.0] * 6})
    html, pdf = textcharts.paths_of("c")
    read = []
    counted = frame.lazy().map_batches(lambda one: read.append(one.columns) or one, predicate_pushdown=False, projection_pushdown=False, slice_pushdown=False)
    for formula, reads in (("a - b", 1), ("100 * (a - b)", 2)):
        read.clear()
        textcharts.make_figure("c", {"data": "dataframe/d", "pivot": {"on": "who", "values": "value"}, "y": {"it": formula}, "path": html, "preview_path": pdf}, counted, {"date_col": "date"})
        assert len(read) == reads


def test_a_series_that_is_declared_by_such_a_name_keeps_what_is_said_of_it():
    columns = {"10": [3.0, 4.0, 5.0], "ffr": [1.0, 2.0, 4.0], "US 10-year": [5.0] * 3}
    drawn, (said,) = _pasted("10 - ffr", columns, False, table='10 = { name = "10-year", unit = "pct" }\nffr = { unit = "pct" }')
    assert drawn == [2.0, 2.0, 1.0] and 'series.s_10 = { column = "10", name = "10-year", unit = "pct" } in the place of series.10' in said
    drawn, (said,) = _pasted("10 - ffr", columns, False, table='ten = { column = "10", unit = "pct" }\nffr = { unit = "pct" }')
    assert drawn == [2.0, 2.0, 1.0] and "series." not in said  # it has a short name: nothing more is declared


@pytest.mark.parametrize("formula", ["log(x) - a b", "x.diff(2) - 1", "x ** 2", "x if y else 2", "x[1] - y", "x > y", "x // y", "(x - y", "x - y)", "x - ", "* x - a b", "x - y # the gap", "x % 2"])
def test_code_is_taken_for_no_name(formula):
    assert chartnames.unread(formula) == []
