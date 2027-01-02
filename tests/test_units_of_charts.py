"""What a chart's lines are in: two scales of one thing are never put together, and what a message says to write works as it stands."""

import re
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from chartbook import charts, formulas, textcharts
from chartbook.check import run_checks
from chartbook.manifest import load_manifest

MONTHS = [date(2026, month, 1) for month in (1, 2, 3)]
HEAD = """\
[project]
id = "acme/banks"
name = "Banks"

[dataframes.banks]
path = "_data/banks.parquet"
date_col = "date"
docs = "Banks."
"""
CHART = """
[charts.c]
name = "C"
docs = "{docs}"
data = "dataframe/banks"
"""
#: One bank, whose reserves are 47.06 percent of its assets: in millions, and in billions; and two yields, 0.5 apart
DATA = {
    "res": (3_200.0, "USD:M"), "assets": (6.8, "USD:B"), "gdp": (6.8, "USD:B/yr"), "whole": (3_200_000_000.0, "USD"), "debt": (3.4, "USD:B"), "eps": (2.0, "USD"),
    "few": (500.0, "count:k"), "many": (2.0, "count:M"), "hours": (12.0, "hr"), "days": (2.0, "day"),
    "a": (4.0, "pct"), "b": (3.5, "pct"), "points": (50.0, "bps"), "share": (0.04, "decimal"), "pe": (20.0, "ratio"), "none": (3.5, None),
}
TRUE = {name: value for name, (value, _) in DATA.items()}


def _project(folder: Path, lines: str, series: str = "", docs: str = "C.", **columns) -> Path:
    (folder / "_data").mkdir(parents=True, exist_ok=True)
    declared = "".join(f'series.{name} = {{ unit = "{unit}" }}\n' for name, (_, unit) in DATA.items() if unit) if not series else series
    (folder / "chartbook.toml").write_text(HEAD + declared + CHART.format(docs=docs) + lines + "\n", encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Banks\n", encoding="utf-8", newline="\n")
    frame = columns or {"date": MONTHS, **{name: [value] * 3 for name, value in TRUE.items()}}
    pl.DataFrame(frame, strict=False).write_parquet(folder / "_data" / "banks.parquet")
    return folder


def _figure(folder: Path) -> dict:
    textcharts.draw(folder)
    figure = textcharts.figure_from_html((folder / "_output/charts/c.html").read_text(encoding="utf-8"))
    assert figure is not None
    return figure


def _as_told(folder: Path, line: str) -> tuple[dict, list[str]]:
    """The one line of a chart once every message was followed, by pasting what it says to write; and the messages."""
    said = []
    for _ in range(4):
        try:
            (drawn,) = _figure(_project(folder, line))["data"]
            return drawn, said
        except textcharts.TextChartError as error:
            said.append(str(error))
            told = re.search(r"(?:Write|Say it:) (y\.it = .+)$", str(error))
            assert told, error
            line = told[1]
    raise AssertionError(said)


# --- two scales ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "value", "unit"),
    [
        ("res / assets", 3.2 / 6.8, "ratio"), ("100 * res / assets", 320 / 6.8, "pct"), ("res / assets * 100", 320 / 6.8, "pct"), ("-(res / assets)", -3.2 / 6.8, "ratio"),
        ("10000 * res / assets", 32_000 / 6.8, "bps"), ("assets / res", 6.8 / 3.2, "ratio"), ("1 / (assets / res)", 3.2 / 6.8, "ratio"), ("(res + res) / assets", 6.4 / 6.8, "ratio"),
        ("100 * res / gdp", 320 / 6.8, "pct"), ("whole / res", 1.0, "ratio"), ("whole / assets", 3.2 / 6.8, "ratio"), ("a / points", 8.0, "ratio"), ("few / many", 0.25, "ratio"),
        ("res + assets", 10.0, "USD:B"), ("assets - res", 3.6, "USD:B"), ("2 * res + assets", 13.2, "USD:B"),
        ("a - points", 3.5, "pp"), ("a - share", 0.0, "decimal"), ("points + a", 4.5, "pct"),
    ],
)
def test_two_scales_of_one_thing_are_refused_with_the_formula_that_is_right(tmp_path, formula, value, unit):
    """Reserves in millions over assets in billions were drawn as 47,058 percent."""
    for line in (f'y.it = "{formula}"', f'y.it = {{ formula = "{formula}", unit = "{unit}", label = "It" }}'):
        drawn, said = _as_told(tmp_path, line)
        assert said and ("numbers in" in said[0]), said
        assert drawn["y"] == pytest.approx([value] * 3) and drawn["meta"]["unit"] == unit
        assert drawn["name"] == ("It" if "label" in line else "it")  # which the message kept


@pytest.mark.parametrize("unit, value", [("ratio", 3.2 / 6.8), ("pct", 320 / 6.8), ("bps", 32_000 / 6.8)])
@pytest.mark.parametrize("formula", ["res / assets", "res / 1000 / assets"])
def test_the_unit_that_the_chart_says_is_what_its_numbers_come_out_in(tmp_path, formula, unit, value):
    drawn, said = _as_told(tmp_path, f'y.it = {{ formula = "{formula}", unit = "{unit}" }}')
    assert drawn["y"] == pytest.approx([value] * 3) and drawn["meta"]["unit"] == unit
    assert bool(said) is (formula == "res / assets" or unit in ("pct", "bps"))


@pytest.mark.parametrize(
    ("formula", "unit", "value"),
    [
        ("100 * (res / 1000) / assets", "pct", 320 / 6.8), ("res / (1000 * assets)", "ratio", 3.2 / 6.8), ("0.1 * res / assets", "pct", 320 / 6.8), ("12 * 100 * (res / 1000) / assets", "pct", 12 * 320 / 6.8),
        ("points / a", "pct", 12.5), ("12 * points / a", "pct", 150.0), ("1200 * share", "pct", 48.0), ("400 * (a - b)", "bps", 200.0), ("100 * a / 252", "bps", 400 / 252), ("100 * debt / assets / 10", "pct", 5.0),
        ("res / eps", "count:M", 1600.0), ("res * assets", "x", 21_760.0), ("res / none", "x", 3200 / 3.5), ("0.6 * a + 0.4 * b", "pct", 3.8), ("100 * (1 + share)", "index", 104.0), ("res / 1000 + assets", "USD:B", 10.0),
        ("100 * pe", "pct", 2000.0), ("a * b / 100", "pct", 0.14),
    ],
)
def test_and_what_was_brought_together_or_is_of_two_things_is_drawn(tmp_path, formula, unit, value):
    (drawn,) = _figure(_project(tmp_path, f'y.it = {{ formula = "{formula}", unit = "{unit}" }}'))["data"]
    assert drawn["y"] == pytest.approx([value] * 3)


@pytest.mark.parametrize(
    ("line", "value", "unit"),
    [
        ('y.it = { formula = "a - b", unit = "bps" }', 50.0, "bps"), ('y.it = { formula = "res", unit = "USD:B" }', 3.2, "USD:B"), ('y.it = { formula = "2 * res", unit = "USD:B" }', 6.4, "USD:B"),
        ('y.it = { formula = "res / 1000 + assets", unit = "USD:M" }', 10_000.0, "USD:M"), ('y.it = { formula = "res + assets", unit = "USD:M" }', 10_000.0, "USD:M"),
        ('y.it = { formula = "debt / assets", unit = "pct" }', 50.0, "pct"), ('y.it = { formula = "a + b", unit = "USD:B" }', 7.5, "pct"),
    ],
)
def test_a_line_that_is_in_another_unit_than_the_chart_says_is_refused_with_what_is_right(tmp_path, line, value, unit):
    drawn, said = _as_told(tmp_path, line)
    assert len(said) == 1
    assert drawn["y"] == pytest.approx([value] * 3) and drawn["meta"]["unit"] == unit


def test_a_number_a_thousand_times_too_large_passes_no_claim(tmp_path):
    line = 'y.it = { formula = "100 * res / assets", unit = "pct" }'
    folder = _project(tmp_path, line, docs="Reserves were [47,058.8%](cb:chart/c#it/2026-01-01) of assets.")
    assert any("1,000 times too large" in one.message for one in run_checks(load_manifest(folder), folder, allow_untracked=True))
    with pytest.raises(textcharts.TextChartError, match=r'Write y\.it = \{ formula = "100 \* res / assets / 1000", unit = "pct" \}'):
        textcharts.draw(folder)


@pytest.mark.parametrize("formula", ["res + a", "res - gdp", "pe - share"])
def test_two_things_have_no_sum(tmp_path, formula):
    with pytest.raises(textcharts.TextChartError, match="numbers in two units") as error:
        textcharts.draw(_project(tmp_path, f'y.it = "{formula}"'))
    assert "series / 100" not in str(error.value)


def test_money_of_each_share_is_another_thing_than_money(tmp_path):
    """Earnings in millions over earnings per share are a number of shares, as the chart says, and with no word of it a ratio a million times too small."""
    (drawn,) = _figure(_project(tmp_path, 'y.it = { formula = "res / eps", unit = "shares:M" }'))["data"]
    assert drawn["y"] == [1600.0] * 3
    with pytest.raises(textcharts.TextChartError, match="1,000,000 times too small to be a ratio. If it is something else, say so with `unit`"):
        textcharts.draw(_project(tmp_path, 'y.it = "res / eps"'))
    series = 'series.res = { unit = "USD:M" }\nseries.eps = { unit = "USD/share" }'
    (drawn,) = _figure(_project(tmp_path, 'y.it = { formula = "res / eps", unit = "shares:M" }', series + "\n"))["data"]
    assert drawn["y"] == [1600.0] * 3


# --- a unit that does not follow --------------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "value", "unit"),
    [
        ("debt / assets", 0.5, "ratio"), ("100 * debt / assets", 50.0, "pct"), ("10000 * debt / assets", 5000.0, "bps"), ("100 * (a - b)", 50.0, "bps"), ("(a + b) / 2", 3.75, "pct"), ("(a - b) / 2", 0.25, "pp"),
        ("100 * share", 4.0, "pct"), ("a / 100", 0.04, "decimal"), ("res / 1000", 3.2, "USD:B"), ("1000 * assets", 6800.0, "USD:M"), ("points / a", 12.5, "pct"), ("12 * res", 38_400.0, "USD:M"),
    ],
)
def test_a_unit_that_the_numbers_leave_one_answer_for_is_offered(tmp_path, formula, value, unit):
    drawn, said = _as_told(tmp_path, f'y.it = "{formula}"')
    assert len(said) == 1 and f'unit = "{unit}"' in said[0]
    assert drawn["y"] == pytest.approx([value] * 3) and drawn["meta"]["unit"] == unit


@pytest.mark.parametrize("formula", ["400 * (a - b)", "res * a", "res / few", "res / none", "a * b", "100 * none / a"])
def test_and_where_they_leave_more_than_one_none_is(tmp_path, formula):
    """A message that named one was wrong: 4 less 3 percent is not 1 basis point."""
    with pytest.raises(textcharts.TextChartError, match="does not follow from its series") as error:
        textcharts.draw(_project(tmp_path, f'y.it = "{formula}"'))
    assert "beside the formula what its numbers are in" in str(error.value) and not re.search(r'y\.it = \{[^}]*unit = "', str(error.value))


@pytest.mark.parametrize("its", ["", 'series.none = { name = "A name" }\n', 'series.none = { column = "b" }\n', 'series.other = { column = "none" }\n'])
def test_a_series_with_no_unit_is_named_with_how_it_is_declared(tmp_path, its):
    with pytest.raises(textcharts.TextChartError) as error:
        textcharts.draw(_project(tmp_path, 'y.it = "a - none"', 'series.a = { unit = "pct" }\n' + its))
    assert "'none' has no unit. If it is in pct too" in str(error.value) and "bps\" }" not in str(error.value)
    whole = re.search(r'(series\.none = \{ unit = "pct" \})', str(error.value))
    added = re.search(r'add unit = "pct" to (series\.none|the series whose column is \'none\')', str(error.value))
    assert (whole is None) is bool(its) and (added is None) is not bool(its)
    declared = its.replace(" }", ', unit = "pct" }') if its else f"{whole[1]}\n"
    (drawn,) = _figure(_project(tmp_path, 'y.it = "a - none"', 'series.a = { unit = "pct" }\n' + declared))["data"]
    assert drawn["y"] == pytest.approx([0.5] * 3) and drawn["meta"]["unit"] == "pp"


# --- two lines on one axis ---------------------------------------------------------------------


@pytest.mark.parametrize("second", ['y.it = "res"', 'y.it = { column = "res", label = "Reserves" }', 'y.it = { formula = "100 * (a - b)", unit = "bps" }', 'y."of.it" = "res"', "y.res = {}"])
def test_a_line_is_moved_to_the_right_as_the_message_writes_it(tmp_path, second):
    with pytest.raises(textcharts.TextChartError) as error:
        textcharts.draw(_project(tmp_path, f"y.a = {{}}\n{second}"))
    told = re.search(r"axis on the right, (y2.+?), or write both in one unit", str(error.value))
    assert told, error.value
    figure = _figure(_project(tmp_path, f"y.a = {{}}\n{told[1]}"))
    assert figure["data"][1]["yaxis"] == "y2"


def test_a_chart_with_no_room_on_the_right_is_told_to_be_two(tmp_path):
    for more in ('y_scale = "log"', 'y2 = ["pe"]'):
        with pytest.raises(textcharts.TextChartError, match="Make two charts, or write both in one unit"):
            textcharts.draw(_project(tmp_path, f'y = ["a", "res"]\n{more}'))


# --- a ratio, a share, and their words -----------------------------------------------------------


def test_a_price_over_earnings_does_not_stand_on_the_axis_of_a_yield(tmp_path):
    with pytest.raises(textcharts.TextChartError, match="'share' is in decimal and 'pe' in ratio, and one axis has one unit"):
        textcharts.draw(_project(tmp_path, 'y = ["share", "pe"]'))
    figure = _figure(_project(tmp_path, 'y = ["share"]\ny2 = ["pe"]'))
    assert [textcharts.unit_over(figure["layout"], axis) for axis in ("yaxis", "yaxis2")] == ["Fraction (0.01 = 1 percent)", "Ratio"]


def test_a_ratio_is_called_one_and_is_cited_as_any_number(tmp_path):
    line = 'y.it = { formula = "assets / debt", unit = "ratio" }'
    for said, right in (("2.0", True), ("2.1", False)):
        folder = _project(tmp_path / said, line, docs=f"It was [{said}](cb:chart/c#it/2026-01-01).")
        assert textcharts.unit_over(_figure(folder)["layout"], "yaxis") == "Ratio"
        assert charts.get("chart/c#it/2026-01-01", project_dir=folder).value == 2
        found = [one.message for one in run_checks(load_manifest(folder), folder, allow_untracked=True)]
        assert any(said in one for one in found) is not right, found


def _documented() -> list[str]:
    """Each unit in the table of docs_src/reference/claims-and-tables.md, and what it says any of them can be."""
    page = (Path(__file__).parents[1] / "docs_src/reference/claims-and-tables.md").read_text(encoding="utf-8")
    table = page.partition("| Kind | Units |")[2].partition("\n\n")[0]
    return list(dict.fromkeys(re.findall(r"`([^`]+)`", table.replace("`ROE`", "").replace("`GDP`", ""))))


def test_no_unit_that_is_documented_is_left_to_its_code():
    """Of a payroll in `count:k` the axis said count:k, and the point 91.198 count:k, beside another chart's "Billions of USD"."""
    from chartbook import units

    found = {*_documented(), *(one for one, *_ in units._BUILTIN_NUMERATORS.values()), "ratio", *(f"{of}:{scale}" for of in ("count", "bbl", "USD") for scale in "kMB")}
    assert len(_documented()) > 20 and {"count:k", "qtr", "hr", "stat", "USD:T", "BTC"} <= found
    for unit in [*found, *(f"{one}/{period}" for one in found for period in units.PERIODS)]:
        words, after = textcharts.unit_words(unit), textcharts.words_after_a_value(unit)
        code = units.parse_unit(unit).canonical
        assert words and ":" not in words + after and "/" not in words + after, unit
        assert words != code or units.parse_unit(unit).currency, unit
        assert after or code in ("count", "stat"), unit
    assert textcharts.unit_words("decimal/yr") == "Fraction per year (0.01 = 1 percent)" and textcharts.unit_words("count/mo") == "Number per month"
    assert [textcharts.words_after_a_value(one) for one in ("count:k/mo", "count/mo", "bbl:M", "USD", "USD/yr", "index", "ROE", "Billions of Dollars", None)] == [
        "thousands per month", "per month", "millions of barrels", "USD", "USD per year", "index", "ROE", "Billions of Dollars", "",
    ]


@pytest.mark.parametrize(("unit", "axis", "after"), [("count:k", "Thousands", "thousands"), ("hr", "Hours", "hours"), ("count", "Number", ""), ("USD:B/yr", "Billions of USD per year", "billions of USD per year")])
def test_its_words_are_on_the_axis_of_the_page_and_of_the_pdf_and_after_a_value(tmp_path, unit, axis, after):
    from tests.drawn_charts import in_a_pdf

    figure = _figure(_project(tmp_path, 'y = ["a"]', series=f'series.a = {{ unit = "{unit}" }}\n'))
    assert textcharts.unit_over(figure["layout"], "yaxis") == axis == in_a_pdf(figure).axes[0].get_title(loc="left")
    assert figure["layout"]["meta"]["unit_words"] == {figure["data"][0]["meta"]["unit"]: after}



# --- a table with a row for each of several things -------------------------------------------------


PIVOT = 'pivot = { on = "what", values = "value" }\n'


def _long(folder: Path, lines: str, series: str = "\n", **rows: float) -> Path:
    rows = rows or {"Rate": 4.0, "Other": 3.5, "Volume": 3_200.0, "Assets": 6.8}
    return _project(folder, PIVOT + lines, series, date=[day for day in MONTHS for _ in rows], what=list(rows) * 3, value=list(rows.values()) * 3)


@pytest.mark.parametrize(
    ("lines", "said"),
    [
        ('y.Rate = { unit = "pct" }\ny2.Volume = { unit = "USD:B" }\ny.gap = { formula = "Rate - Volume", unit = "pct" }', "it subtracts numbers in two units, pct and USD:B"),
        ('y.Rate = { unit = "pct" }\ny2.Volume = { unit = "USD:B" }\ny.gap = "Rate - Volume"', "it subtracts numbers in two units, pct and USD:B"),
        ('y.Volume = { unit = "USD:M" }\ny2.Assets = { unit = "USD:B" }\ny.gap = { formula = "Assets - Volume", unit = "USD:B" }', 'Write y.gap = { formula = "Assets - Volume / 1000", unit = "USD:B" }'),
        ('y.Rate = { unit = "pct" }\ny.gap = "Rate - Other"', "'Other' has no unit."),
        ('y.Rate = { unit = "pct" }\ny2.Other = {}\ny.gap = "Rate - Other"', '\'Other\' has no unit. If it is in pct too, say so on its line: y2.Other = { unit = "pct" }'),
        ('y.r = { column = "Rate", unit = "pct" }\ny.o = { column = "Other" }\ny2.gap = "r - o"', '\'o\' has no unit. If it is in pct too, say so on its line: y.o = { column = "Other", unit = "pct" }'),
        ('y.a = { column = "Rate", unit = "pct" }\ny2.b = { column = "Rate", unit = "bps" }', "'a' says that 'Rate' is in pct, and 'b' that it is in bps"),
    ],
)
def test_a_formula_of_a_long_table_knows_what_its_lines_say_they_are_in(tmp_path, lines, said):
    with pytest.raises(textcharts.TextChartError) as error:
        textcharts.draw(_long(tmp_path, lines))
    assert said in str(error.value)


@pytest.mark.parametrize("formula", ["Rate - Other", "Rate - o"])  # an entity by its name, and by the short key of its line
def test_the_gap_of_two_lines_in_percent_is_in_points(tmp_path, formula):
    figure = _figure(_long(tmp_path, f'y.Rate = {{ unit = "pct" }}\ny.o = {{ column = "Other", unit = "pct" }}\ny2.gap = "{formula}"'))
    assert figure["data"][2]["meta"] == {"series": "gap", "unit": "pp"} and textcharts.unit_over(figure["layout"], "yaxis2") == "Percentage points"


def test_a_long_table_and_a_wide_one_say_the_same_of_the_same_chart(tmp_path):
    """Whether a unit is said on the line or where the dataframe is declared, a formula is refused or drawn alike."""
    for formula in ("Rate - Other", "Rate - Volume", "Volume / Assets", "100 * Volume / Assets", "100 * (Rate - Other)", "Assets - Volume"):
        said = []
        units = {"Rate": "pct", "Other": "pct", "Volume": "USD:M", "Assets": "USD:B"}
        two = {name: units[name] for name in re.findall("[A-Z][a-z]+", formula)}
        lines = "".join(f'y.{name} = {{ unit = "{unit}" }}\n' for name, unit in two.items())
        wide = _project(tmp_path / "wide", f'y.it = "{formula}"', "".join(f'series.{name} = {{ unit = "{unit}" }}\n' for name, unit in units.items()), date=MONTHS, Rate=[4.0] * 3, Other=[3.5] * 3, Volume=[3_200.0] * 3, Assets=[6.8] * 3)
        for folder in (wide, _long(tmp_path / "long", f'{lines}y2.it = "{formula}"')):
            try:
                drawn = next(one for one in _figure(folder)["data"] if one["meta"]["series"] == "it")
                said.append((drawn["y"], drawn["meta"]))
            except textcharts.TextChartError as error:
                said.append(str(error).replace("y2.it", "y.it"))
        if "one axis has one unit" not in said[1]:
            assert said[0] == said[1]
