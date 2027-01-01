"""The formulas of a chart's lines: their numbers beside FRED's, what each is in, and what is refused (:mod:`chartbook.formulas`)."""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from chartbook import formulas
from chartbook.spans import Series

#: FRED's transformations by their codes, and ours
FRED = {
    "chg": "x.diff()", "ch1": "x.diff('1y')", "pch": "x.pct_change()", "pc1": "x.pct_change('1y')",
    "pca": "x.pct_change().annualized()", "cch": "x.log().diff()", "cca": "x.log().diff().annualized()",
}
#: What fredgraph.csv gave on 2027-01-01: the date, the series, and the seven above. Industrial production, monthly
INDPRO = """
    2018-01-01 100.3445 0.0262 2.6788 0.02612 2.74283 0.31385 0.02611 0.31336
    2018-02-01 100.5784 0.2339 3.2982 0.23310 3.39041 2.83330 0.23283 2.79391
    2018-03-01 101.0951 0.5167 3.1485 0.51373 3.21451 6.34195 0.51241 6.14896
    2018-04-01 102.2064 1.1113 3.2613 1.09926 3.29607 14.01863 1.09326 13.11917
    2018-05-01 101.2473 -0.9591 2.1872 -0.93840 2.20795 -10.69736 -0.94283 -11.31391
    2018-06-01 102.0162 0.7689 2.7890 0.75943 2.81072 9.50358 0.75656 9.07870
    2018-07-01 102.1736 0.1574 3.2104 0.15429 3.24403 1.86726 0.15417 1.85004
    2018-08-01 102.8644 0.6908 4.3049 0.67610 4.36782 8.42185 0.67383 8.08595
    2018-09-01 102.9581 0.0937 4.2889 0.09109 4.34675 1.09858 0.09105 1.09259
    2018-10-01 102.8723 -0.0858 2.9627 -0.08333 2.96538 -0.99545 -0.08337 -1.00044
    2018-11-01 102.9512 0.0789 2.8142 0.07670 2.81035 0.92426 0.07667 0.92001
    2018-12-01 102.9434 -0.0078 2.6251 -0.00758 2.61677 -0.09088 -0.00758 -0.09092
    2019-01-01 102.3420 -0.6014 1.9975 -0.58420 1.99064 -6.78953 -0.58592 -7.03101
    2019-02-01 101.7207 -0.6213 1.1423 -0.60708 1.13573 -7.04660 -0.60893 -7.30719
    2019-03-01 101.7730 0.0523 0.6779 0.05142 0.67056 0.61873 0.05140 0.61683
"""
#: And real GDP, quarterly, over the second quarter of 2020, which fell at an annual rate of 28 percent and not by it
GDPC1 = """
    2019-01-01 20431.641 126.767 387.564 0.62432 1.93356 2.52076 0.62238 2.48951 2.5
    2019-04-01 20602.275 170.634 451.799 0.83515 2.24213 3.38266 0.83168 3.32671 3.4
    2019-07-01 20843.322 241.047 567.168 1.17000 2.79722 4.76278 1.16321 4.65284 4.8
    2019-10-01 20985.448 142.126 680.574 0.68188 3.35178 2.75554 0.67956 2.71825 2.8
    2020-01-01 20709.212 -276.236 277.571 -1.31632 1.35854 -5.16223 -1.32506 -5.30025 -5.2
    2020-04-01 19077.992 -1631.220 -1524.283 -7.87678 -7.39861 -27.97615 -8.20432 -32.81728 -28.0
    2020-07-01 20558.879 1480.887 -284.443 7.76228 -1.36467 34.85501 7.47575 29.90300 34.9
    2020-10-01 20791.917 233.038 -193.531 1.13352 -0.92222 4.61174 1.12714 4.50856 4.6
"""


def _of(text: str, columns: dict, units: dict | None = None) -> tuple:
    """The unit a formula is drawn in, its numbers in that unit, and what it says of its gaps."""
    tree = formulas.parse(text)
    unit, times = formulas.drawn_in(formulas.unit_of(tree, {name: (units or {}).get(name) for name in columns}), None)
    told: dict = {}
    found = formulas.value(tree, lambda name: Series.of(*columns[name]), told)
    return unit, [None if one is None else one * times for one in found.values], told


def _refused(text: str, columns: dict | None = None, units: dict | None = None) -> str:
    with pytest.raises(formulas.FormulaError) as error:
        _of(text, columns or MONTHLY, units)
    return str(error.value)


def _dates(first: int, count: int, step: int = 1) -> list:
    return [date((first * 12 + at) // 12, (first * 12 + at) % 12 + 1, 1) for at in range(0, count * step, step)]


MONTHLY = {name: (_dates(2024, 36), [None if at == 21 else 100 * 1.002**at for at in range(36)]) for name in ("cpi", "rate")}
_WEEKDAYS = [day for day in (date(2024, 1, 1) + timedelta(days=at) for at in range(900)) if day.weekday() < 5]
DAILY = {"spx": (_WEEKDAYS, [float(1000 + at) for at in range(len(_WEEKDAYS))])}


@pytest.mark.parametrize("table", [INDPRO, GDPC1], ids=["monthly", "quarterly"])
@pytest.mark.parametrize("code", FRED)
def test_our_numbers_are_freds(table, code):
    rows = [line.split() for line in table.strip().splitlines()]
    days = [date.fromisoformat(row[0]) for row in rows]
    _, ours, _ = _of(FRED[code], {"x": (days, [float(row[1]) for row in rows])})
    theirs = [float(row[2 + list(FRED).index(code)]) for row in rows]
    first = (12 if table is INDPRO else 4) if code in ("ch1", "pc1") else 1
    assert ours[:first] == [None] * first
    assert ours[first:] == pytest.approx(theirs[first:], abs=2e-4)


def test_a_percent_change_is_a_fraction_inside_and_is_drawn_in_percent():
    for text in ("cpi.pct_change('1y')", "100 * cpi.pct_change('1y')", "(1 + cpi.pct_change('1y')) ** 1 - 1"):
        unit, found, _ = _of(text, MONTHLY)
        assert unit == "pct" and found[12] == pytest.approx(100 * (1.002**12 - 1)), text
    assert formulas.drawn_in("change:pct", "bps") == ("bps", 10000) and formulas.drawn_in("change:pct", "decimal") == ("decimal", 1)
    with pytest.raises(formulas.FormulaError, match="the chart says USD"):
        formulas.drawn_in("change:pct", "USD")


@pytest.mark.parametrize("units", [{"rate": "pct"}, {}])
def test_a_fraction_is_not_taken_from_a_rate_in_percent(units):
    """4.33 less 0.03 is 4.30, and looks like a real rate. With a unit or without one, it is no formula."""
    said = _refused("rate - cpi.pct_change('1y')", units=units)
    assert "a fraction such as 0.02" in said and "100 * before it" in said
    assert _of("rate - 100 * cpi.pct_change('1y')", MONTHLY, {"rate": "pct"})[0] == "pp"
    assert "2 percent is 0.02" in _refused("cpi.pct_change('1y') - 2")


@pytest.mark.parametrize("text, unit, words", [
    ("rate.diff('1y')", "pp", "rate, change from a year earlier"),
    ("rate.shift('3mo')", "pct", "rate, 3 months earlier"),
    ("rate.rolling_mean('12mo', min_samples=11)", "pct", "rate, 12-month average"),
    ("rate - rate.rolling_mean('1y')", "pp", None),
    ("rate.quarterly('last').diff('1y')", "pp", "rate, end of quarter, change from a year earlier"),
    ("cpi.pct_change('3mo').annualized()", "pct", "cpi, percent change from 3 months earlier, annual rate"),
    ("cpi.log()", "natural log", "cpi, natural log"),
    ("cpi.log().diff()", "pct", "cpi, log change"),
    ("100 * cpi / cpi.at('2024-12')", "Index, 2024-12 = 100", "cpi"),
    ("cpi / cpi.at('2024-12') * 100", "Index, 2024-12 = 100", "cpi"),
    ("(1 + cpi.pct_change()).cum_prod()", "Growth of 1", None),
    ("(1 + cpi.pct_change()).cum_prod() - 1", "pct", None),
])
def test_what_a_line_is_in_and_is_called(text, unit, words):
    assert _of(text, MONTHLY, {"rate": "pct", "cpi": "index"})[0] == unit
    assert formulas.words(formulas.parse(text), str) == words


@pytest.mark.parametrize("text, why", [
    ("rate.pct_change('1y')", "a percent of a percent for points. Write .diff()"),
    ("rate.log()", "the log of a rate says nothing"),
    ("rate.rolling_sum('1y')", "a sum of rates is no rate. Write .rolling_mean()"),
    ("rate.quarterly('sum')", "Write 'mean' or 'last'"),
    ("rate.cum_prod()", "Write 1 + series / 100"),
    ("cpi.log().pct_change()", "is of a log"),
    ("cpi.pct_change('1y').pct_change()", "a percent change already"),
])
def test_what_has_no_meaning_for_its_unit_is_refused(text, why):
    assert why in _refused(text, units={"rate": "pct", "cpi": "USD"})


@pytest.mark.parametrize("text, why", [
    ("yoy(cpi)", "cpi.pct_change('1y')"), ("log(cpi)", "Write it after the series: cpi.log()"), ("cpi.yoy()", "Write .pct_change('1y')"), ("cpi.resample('QE')", "Write .monthly('mean')"),
    ("cpi.to_frame()", "These are: .shift(), .diff()"), ("pl.col('cpi')", "a column is its name alone"), ("cpi.pct_change('1Y')", "no length of time"), ("cpi.diff(-1)", "back from each date"),
    ("cpi.log(10)", "the natural log"), ("cpi.diff(n='1y')", "does not take `n`"), ("cpi.quarterly()", "'mean', 'last'"), ("cpi.annualized()", "is of a change"), ("cpi.diff('1y').annualized()", "is of a change"),
    ("cpi.at('2024-12')", "cpi / cpi.at('2024-12')"), ("cpi ^ 2", "written **"), ("2 ** cpi", "a power is a number"), ("cpi.rolling_mean()", "takes one length of time"), ("cpi.rolling_mean('1y', min_samples=0)", "how many values are enough"),
    ("cpi.__class__", "is not read"), ("cpi.diff(rate)", "takes a length of time in quotes"), ("cpi[0]", "is not read"), ("(lambda: cpi)()", "is not read"),
])
def test_what_is_written_otherwise_is_refused_with_what_to_write(text, why):
    assert why in _refused(text)


def test_what_does_not_fit_the_dates_is_refused_with_what_to_write():
    assert "Write a length of time: '12mo'" in _refused("cpi.pct_change(12)")
    assert "no whole number of months" in _refused("cpi.diff('2w')")
    assert "Name the month: '2024-12'" in _refused("100 * cpi / cpi.at('2024')")
    assert "no value at 2025-10" in _refused("100 * cpi / cpi.at('2025-10')")
    assert ".monthly('mean')" in _refused("spx / cpi", MONTHLY | DAILY)
    assert "no one annual rate" in _refused("spx.pct_change().annualized()", DAILY)
    assert "not over dates" in _refused("x.diff('1y')", {"x": (None, [1.0, 2.0])})


def test_what_happens_in_the_data_is_a_gap_and_is_told():
    """Oil was below zero for a day in 2020. A chart of its change is not to stop for it, nor to have a fall of 300 percent."""
    oil = {"oil": (_dates(2020, 6), [50.0, 20.0, -37.0, 20.0, 0.0, 40.0])}
    _, found, told = _of("oil.pct_change()", oil)
    assert found == [None, pytest.approx(-60), pytest.approx(-285), None, pytest.approx(-100), None]
    assert told == {"has no percent change from a value that is zero or below": 2}
    assert _of("oil.log()", oil)[2] == {"has no log where its value is zero or below": 2}
    _, _, told = _of("(1 + cpi.pct_change()).cum_prod()", MONTHLY)
    assert len(told) == 1 and "2025-10-01" in next(iter(told))


def test_formulas_that_need_steps_in_an_order():
    """The three that no menu could say: real pay, the gap to an average, and the Sahm rule."""
    days = _dates(2020, 40)
    columns = {"wage": (days, [20 * 1.004**at for at in range(40)]), "cpi": (days, [100 * 1.002**at for at in range(40)]), "unrate": (days, [4.0] * 36 + [5.0] * 4)}
    assert _of("(wage / cpi).pct_change('1y')", columns)[1][-1] == pytest.approx(100 * ((1.004 / 1.002) ** 12 - 1))
    unit, found, _ = _of("unrate.rolling_mean('3mo') - unrate.rolling_mean('3mo').shift('1mo').rolling_min('12mo')", columns, {"unrate": "pct"})
    assert unit == "pp" and found[35] == 0 and found[36] == pytest.approx(1 / 3) and found[-1] == pytest.approx(1)
    assert _of("spx - spx.rolling_mean(200)", DAILY)[1][-1] == pytest.approx(99.5)


# --- the page that teaches them ---------------------------------------------------------------

PAGE = (Path(__file__).parents[1] / "docs_src/reference/chart-formulas.md").read_text(encoding="utf-8")
#: What the series on the page are in
UNITS = {"x": "index", "cpi": "index", "wages": "index", "dgs10": "pct", "fedfunds": "pct", "r": "decimal"}


def _taught() -> list:
    """Each formula of the page: those of its TOML, and those of its table, with one of each kind it lists beside them."""
    in_toml = re.findall(r'^y\.\w+ = (?:\{ formula = )?"([^"]+)"', PAGE, re.M)
    table = PAGE.partition("## The methods")[2].partition("They follow one another")[0]
    in_table = [one for row in re.findall(r"^\| (.+?) \| ", table, re.M) for one in re.findall(r"`([^`]+)`", row)]
    assert len(in_toml) >= 6 and len(in_table) >= 12
    return list(dict.fromkeys([*in_toml, *in_table, "dgs10 / dgs10.shift('1y') - 1", "x.rolling_mean('12mo', min_samples=10)"]))


@pytest.mark.parametrize("formula", _taught())
def test_every_formula_of_the_page_is_read_and_has_numbers(formula):
    tree = formulas.parse(formula)
    formulas.unit_of(tree, UNITS)
    months = [date(year, month, 1) for year in range(2017, 2024) for month in range(1, 13)]
    days = [date(2019, 1, 1) + timedelta(days=at) for at in range(900)]
    daily = "monthly(" in formula

    def series(name: str) -> Series:
        over = days if daily and name != "fedfunds" else months
        return Series.of(over, [0.01 if name == "r" else 1.0 + 0.001 * at for at in range(len(over))])

    if daily and "fedfunds" in formula:  # of one table, where a monthly column is empty on most days
        monthly = Series.of(days, [1.0 if day.day == 1 else None for day in days])
        result = formulas.value(tree, lambda name: monthly if name == "fedfunds" else series(name))
    else:
        result = formulas.value(tree, series)
    assert any(one is not None for one in result.values), formula


def test_the_page_names_every_method():
    assert [one for one in formulas.METHODS if one not in PAGE] == []


@pytest.mark.parametrize("formula", [
    "(cpi.pct_change('3mo') * 4)", "4 * cpi.pct_change('3mo')", "(cpi / cpi.shift('3mo')) ** 4 - 1", "cpi.diff('1y') / cpi.shift('1y')", "cpi / cpi.shift('1y') - 1",
    "(1 + cpi.pct_change('3mo')) ** 4 - 1", "(cpi.pct_change('1y') + cpi.pct_change('3mo')) / 2",
])
@pytest.mark.parametrize("said", [None, "pct"])
def test_a_percent_change_written_out_is_drawn_in_percent_too_and_never_a_hundredth_of_it(formula, said):
    assert formulas.drawn_in(formulas.unit_of(formulas.parse(formula), {"cpi": "index"}), said) == ("pct", 100)


def test_ten_thousand_times_a_change_is_in_basis_points():
    assert formulas.drawn_in(formulas.unit_of(formulas.parse("10000 * cpi.pct_change('1y')"), {"cpi": "index"}), None) == ("bps", 1)


@pytest.mark.parametrize(("text", "why"), [
    ("x.resample('M').mean()", "Write .monthly('mean')"), ("x.rolling(200).mean()", "Write .rolling_mean(200)"), ("x.rolling_mean('12mo', min_periods=11)", "Write min_samples = 11"),
    ("x.monthly('avg')", "takes one word in quotes"), ("x.shift('-3mo')", "A lead is a column that your build makes"),
])
def test_what_pandas_has_is_answered_with_what_to_write(text, why):
    with pytest.raises(formulas.FormulaError) as error:
        formulas.parse(text)
    assert why in str(error.value)


def test_a_product_of_changes_is_refused_and_of_one_and_the_changes_is_not():
    for text in ("r.cum_prod()", "x.pct_change().cum_prod()", "x.pct_change().yearly('product')"):
        with pytest.raises(formulas.FormulaError, match="which soon makes 0"):
            formulas.unit_of(formulas.parse(text), UNITS)
    assert formulas.unit_of(formulas.parse("(1 + x.pct_change()).cum_prod()"), UNITS) == formulas.GROWTH


def test_two_hundred_values_of_daily_data_are_a_200_day_average():
    def called(text: str, daily: bool) -> str | None:
        return formulas.words(formulas.parse(text), lambda name: name, daily=daily)

    assert called("x.rolling_mean(200)", True) == "x, 200-day average"
    assert called("x.rolling_mean(200)", False) == "x, average of 200 values"
    assert called("x.rolling_mean('200d')", True) == "x, average over 200 calendar days"


def test_what_falls_by_all_it_was_has_no_annual_rate():
    told: dict = {}
    quarters = [date(2020 + at // 4, at % 4 * 3 + 1, 1) for at in range(6)]
    result = formulas.value(formulas.parse("x.pct_change().annualized()"), lambda _: Series.of(quarters, [5.0, 6.0, 5.0, -19.0, 4.0, 5.0]), told)
    assert result.values[3] is None and told["has no annual rate where it falls by 100 percent or more"] == 1


def test_a_rate_declared_as_a_fraction_stands_beside_a_change():
    units = {"x": "index", "rf": "decimal"}
    assert formulas.drawn_in(formulas.unit_of(formulas.parse("x.pct_change('1y') - rf"), units), None) == ("pp", 100)
    assert formulas.drawn_in(formulas.unit_of(formulas.parse("x.pct_change('1y') + rf"), units), None) == ("pct", 100)


def test_growth_less_where_it_began_is_in_percent():
    assert formulas.unit_of(formulas.parse("100 * (1 + r).cum_prod() - 100"), UNITS) == "pct"
    assert formulas.unit_of(formulas.parse("100 * (1 + r).cum_prod()"), UNITS) == "Growth of 100"


@pytest.mark.parametrize(("text", "why"), [
    ("x.lead('1y')", "A lead is a column that your build makes"), ("x.at('2020-01')", "write 100 * x / x.at('2020-01')"), ("x / x.at('2020-01').shift('1y')", "is one number, which has no .shift()"),
])
def test_what_cannot_be_meant_is_refused_in_words(text, why):
    with pytest.raises(formulas.FormulaError) as error:
        formulas.parse(text)
    assert why in str(error.value)


# --- what ten real pipelines met, 2027-01-01 ----------------------------------------------------

MONEY = {"small": "USD:M", "large": "USD:B", "year": "USD:B/yr", "rate": "pct", "points": "bps", "r": "decimal", "other": "EUR:M", "cpi": "index"}


@pytest.mark.parametrize("formula, said", [
    ("100 * small / large", "1,000 times too large"), ("large / small", "1,000 times too small"), ("small.monthly('mean') / year", "1,000 times too large"), ("points / rate", "100 times too large"),
    ("small + large", "small / 1000, in brackets"), ("large - small", "large * 1000, in brackets"),
])
def test_two_scales_of_one_thing_are_not_put_together(formula, said):
    """Reserves in millions over assets in billions were drawn as 12,608 percent."""
    with pytest.raises(formulas.FormulaError, match=re.escape(said)):
        formulas.unit_of(formulas.parse(formula), MONEY)


@pytest.mark.parametrize("formula", ["100 * (small / 1000) / large", "small / other", "small / small.shift('1y') - 1", "large / year", "small / cpi", "small * large"])
def test_and_what_is_in_one_scale_or_of_two_things_is(formula):
    formulas.unit_of(formulas.parse(formula), MONEY)


@pytest.mark.parametrize("formula, unit", [
    ("(1 + r).monthly('product') - 1", "change:pct"), ("(1 + r).yearly('product') - 1", "change:pct"), ("(1 + r).cum_prod() - 1", "change:pct"), ("(1 + rate / 100).monthly('product') - 1", "change:pct"),
    ("(1 + r).monthly('product')", formulas.GROWTH), ("(1 + cpi.pct_change()).yearly('product')", formulas.GROWTH), ("(1 + r).log()", "change:pct"), ("r.cum_sum()", "decimal"),
])
def test_what_returns_are_compounded_to_is_known(formula, unit):
    assert formulas.unit_of(formulas.parse(formula), MONEY) == unit


@pytest.mark.parametrize("formula, said", [
    ("r.pct_change('1y')", "in decimal already"), ("r.log()", "(1 + series).log()"), ("points.log()", "(1 + series / 10000).log()"), ("points.pct_change('1y')", "which is in basis points"), ("rate.pct_change('1y')", "which is in percentage points"),
])
def test_a_return_is_no_price(formula, said):
    """A percent change of a return was drawn, as -13,813 percent."""
    with pytest.raises(formulas.FormulaError, match=re.escape(said)):
        formulas.unit_of(formulas.parse(formula), MONEY)


def test_a_month_of_daily_data_is_answered_with_its_last_day_that_has_a_value():
    days = [day for day in (date(2009, 12, 1) + timedelta(days=at) for at in range(120)) if day.weekday() < 5]
    assert "'2010-01-29'" in _refused("100 * x / x.at('2010-01')", {"x": (days, [1.0 + at for at in range(len(days))])})  # the 31st was a Sunday


def _growing(months: int = 48, by: float = 1.005) -> tuple[list, list]:
    return [date(2020 + at // 12, at % 12 + 1, 1) for at in range(months)], [100 * by ** at for at in range(months)]


def _last(formula: str, **columns) -> tuple[str, float]:
    """What a formula is drawn in, and its last number as it is drawn."""
    tree = formulas.parse(formula)
    unit, times = formulas.drawn_in(formulas.unit_of(tree, {name: None for name in columns} | {"x": "index", "z": "index"}), None)
    found = formulas.value(tree, lambda name: Series.of(*columns[name]))
    return unit, next(one for one in reversed(found.values) if one is not None) * times


@pytest.mark.parametrize("formula, unit, number", [
    ("400 * x.log().diff('1q')", "pct", 5.985), ("400 * x.pct_change('3mo')", "pct", 6.030), ("1200 * x.log().diff('1mo')", "pct", 5.985), ("-100 * x.pct_change('1y')", "pct", -6.168),
    ("x.pct_change('1y') / 0.01", "pct", 6.168), ("100 * 12 * x.pct_change('1mo')", "pct", 6.0), ("12 * x.pct_change('1mo') * 100", "pct", 6.0), ("4 * x.pct_change('3mo')", "pct", 6.030),
    ("x.pct_change('1y') * 100 * 100", "?", 616.778), ("120000 * x.pct_change('1mo')", "bps", 600.0), ("252 * x.pct_change('1mo')", "pct", 126.0), ("x.pct_change('1y') / 2", "pct", 3.084),
    ("100 * x / x.shift('1y') - 100", "pct", 6.168), ("x / x.shift('1y') * 100 - 100", "pct", 6.168),
    ("(1 + x.pct_change('1y')) / (1 + z.pct_change('1y')) - 1", "pct", 0.0), ("x / x.shift('1y') / (z / z.shift('1y')) - 1", "pct", 0.0), ("x.log() - x.log().shift('1y')", "pct", 5.985),
])
def test_a_change_times_a_number_is_multiplied_by_a_hundred_once(formula, unit, number):
    """400 * the log change of a quarter was drawn as 598 percent, and a claim of 598 passed."""
    found = _last(formula, x=_growing(), z=_growing())
    assert found == (unit, pytest.approx(number, abs=6e-4))


@pytest.mark.parametrize("formula", ["x.pct_change('1y') / z.pct_change('1y')", "x.pct_change() * z.pct_change()", "x.log() - z.log()", "x.log() + z.log()", "150 * x.pct_change()", "1 / x.pct_change()", "0 * x.pct_change()"])
def test_what_is_no_change_is_not_called_percent(formula):
    assert formulas.unit_of(formulas.parse(formula), {"x": "index", "z": "index"}) == formulas.UNKNOWN


def test_the_log_of_a_change_is_refused_and_that_of_one_and_a_change_is_one():
    assert "(1 + change).log()" in _refused("x.pct_change('1y').log()", {"x": _growing()})
    assert _last("(1 + x.pct_change('1y')).log()", x=_growing()) == ("pct", pytest.approx(5.985, abs=6e-4))


@pytest.mark.parametrize("formula, said", [
    ("100 * x.pct_change('5y') / x.pct_change('5y').at('2021-01')", "it has no value on any date"), ("x * 10 ** 400", "too large"), ("x * 9 ** 9 ** 9", "too large"),
])
def test_what_python_would_stop_at_is_said(formula, said):
    assert said in _refused(formula, {"x": _growing()})


@pytest.mark.parametrize("formula", ["(x / z).rolling_std('3mo')", "(x / z).rolling_min('3mo')", "(x / z - x / (z - 1)).rolling_mean('3mo')", "(x / z).pct_change('1y')", "1 / (x / z)", "(1000 * x).exp()"])
def test_a_division_by_zero_within_is_not_passed_over(formula):
    days, values = _growing()
    with pytest.raises(formulas.EndlessError) as error:
        formulas.value(formulas.parse(formula), lambda name: Series.of(days, values if name == "x" else [0.0 if at == 20 else float(at) for at in range(48)]))
    assert error.value.row in (0, 1, 20)


def test_numbers_that_no_test_held():
    """Faults that were put in on purpose, and that every test let through."""
    units = {"x": "index", "rate": "pct"}
    for formula, unit in (("x.pct_change('1y') - 0.02", "change:pp"), ("rate.rolling_std('12mo')", "pp"), ("rate / rate.shift('1y') - 1", "change:pct"), ("x.diff('1y') / x.shift('2y')", formulas.UNKNOWN)):
        assert formulas.unit_of(formulas.parse(formula), units) == unit, formula
    weeks = [date(2024, 1, 3) + timedelta(weeks=at) for at in range(10)]
    assert _last("x.pct_change('4w').annualized()", x=(weeks, [1.01 ** (at / 4) for at in range(10)])) == ("pct", pytest.approx(100 * (1.01 ** 13 - 1)))
    days, _ = _growing(4)
    told: dict = {}
    fell = formulas.value(formulas.parse("x.pct_change('1mo').annualized()"), lambda _: Series.of(days, [1.0, 2.0, 0.0, 3.0]), told)
    assert fell.values[2] is None and "has no annual rate where it falls by 100 percent or more" in told


@pytest.mark.parametrize("every", ["day", "week", "month", "quarter", "year"])
def test_each_method_takes_a_series_with_no_value_left(every):
    """As a change over five years is, of three years of data."""
    days = [date(2024, 1, 1) + timedelta(days=at) for at in range(40)]
    for name, written in formulas.METHODS.items():
        if name == "annualized":
            written = {"day": "pct_change('1mo').annualized()", "week": "pct_change('4w').annualized()", "year": "pct_change('1y').annualized()"}.get(every, written)
        written = written.replace("'12mo'", "'1y'")
        try:
            found = formulas.value(formulas.parse(f"x.{written}" if name != "at" else f"x / x.{written}"), lambda _: Series(days, [None] * 40, every))
        except formulas.FormulaError as error:
            assert "no value on any date" in str(error) or "has one value a" in str(error), (name, str(error))  # .at(), and one value a month of yearly data
        else:
            assert list(found.values) == [None] * 40, name


SHARES = {**MONEY, "pe": "ratio", "fx": "USD/EUR", "barrel": "USD/bbl", "x": "index"}


@pytest.mark.parametrize("formula, unit", [
    ("pe.log()", formulas.LOG), ("pe.pct_change('1y')", "change:pct"), ("(1 + pe).log()", formulas.LOG), ("(1 - r).log()", formulas.LOG), ("(1 + rate / 100).log()", "change:pct"), ("(1 + points / 10000).log()", "change:pct"),
    ("100 * r", "pct"), ("10000 * r", "bps"), ("rate / 100", "decimal"), ("100 * (r - r.shift('1y'))", "pp"), ("rate / 100 - x.pct_change('1y')", "change:pp"), ("100 * pe", formulas.UNKNOWN), ("100 * rate", formulas.UNKNOWN),
    ("(x - x.shift('1y')) / x.shift('1y')", "change:pct"), ("100 * (x - x.shift('1y')) / x.shift('1y')", "pct"), ("(x - x.shift('1y')) / x.shift('2y')", formulas.UNKNOWN),
    ("small / fx", formulas.UNKNOWN), ("large / barrel", formulas.UNKNOWN), ("100 * (x.pct_change('1y') - 0.02)", "pp"), ("-100 * (x.pct_change('1y') - 0.02)", "pp"), ("100 * (1 + x.pct_change('1y'))", "pct"),
])
def test_rates_ratios_and_prices_are_told_apart(formula, unit):
    """What the messages say to write is right when it is written: (1 + pe).log() of a price over earnings was drawn as 321 percent."""
    assert formulas.unit_of(formulas.parse(formula), SHARES) == unit


def test_a_fraction_is_told_of_the_unit_of_a_ratio():
    for formula in ("r.log()", "r.pct_change('1y')"):
        with pytest.raises(formulas.FormulaError, match='unit = "ratio"'):
            formulas.unit_of(formulas.parse(formula), SHARES)
