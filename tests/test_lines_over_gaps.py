"""Where the line of a chart is joined, and where it is broken: by the dates of the series itself, and never by what else its table holds."""

import random
from datetime import date, datetime, timedelta

import polars as pl
import pytest

from chartbook import textcharts


def _figure(frame: dict, lines: object, x: str = "date", **entry) -> dict:
    html, pdf = textcharts.paths_of("c")
    said = {"name": "C", "data": "dataframe/d", "y": lines, "path": html, "preview_path": pdf, **entry}
    return textcharts.make_figure("c", said, pl.DataFrame(frame, strict=False), {"date_col": x})


def _line(days: list, values: list, **beside) -> dict:
    return _figure({"date": days, "a": values, **beside}, ["a"])["data"][0]


def _points(line: dict) -> dict:
    return {at: one for at, one in zip(line["x"], line["y"]) if one is not None}


def _pieces(line: dict) -> list[int]:
    """How many points each unbroken piece of the line has."""
    pieces = [0]
    for one in line["y"]:
        pieces = [*pieces, 0] if one is None else [*pieces[:-1], pieces[-1] + 1]
    return pieces


def _months(count: int, first: int = 2010) -> list[date]:
    return [date(first + at // 12, at % 12 + 1, 1) for at in range(count)]


def _every_day(first: date, count: int) -> list[date]:
    return [first + timedelta(days=at) for at in range(count)]


def _ends(days: list[date]) -> list[date]:
    return [(day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1) for day in days]


# --- days ------------------------------------------------------------------------------------


@pytest.mark.parametrize("empty_rows", [True, False])
def test_a_daily_line_goes_on_over_weekends_and_holidays(empty_rows):
    """FRED's tables have an empty row for a holiday, and beside a series of all seven days each weekend is one: the line was dashed."""
    days = _every_day(date(2024, 1, 1), 366)
    closed = {date(2024, 1, 1), date(2024, 1, 15), date(2024, 5, 27), date(2024, 12, 25)}
    held = {day: float(at) for at, day in enumerate(days) if day.weekday() < 5 and day not in closed}
    there = days if empty_rows else list(held)
    line = _line(there, [held.get(day) for day in there])
    assert _pieces(line) == [len(held)] and line["mode"] == "lines"


@pytest.mark.parametrize("empty_rows", [True, False])
@pytest.mark.parametrize(("without", "pieces"), [(1, 1), (10, 1), (11, 2), (200, 2)])
def test_a_daily_line_is_broken_by_eleven_days_without_a_value_and_not_by_ten(empty_rows, without, pieces):
    days = _every_day(date(2026, 1, 1), 400)
    there = [day for at, day in enumerate(days) if empty_rows or not 90 <= at < 90 + without]
    line = _line(there, [None if 90 <= (day - days[0]).days < 90 + without else 1.0 for day in there])
    assert len(_pieces(line)) == pieces
    assert len(_points(line)) == 400 - without


def test_what_follows_no_frequency_is_joined():
    """One value every 18 days between two years of days may be holes, or how it was measured then: a line is broken only where it is clear."""
    first = _every_day(date(2024, 1, 1), 60)
    sparse = [first[-1] + timedelta(days=18 * at) for at in range(1, 9)]
    days = [*first, *sparse, *_every_day(sparse[-1] + timedelta(days=1), 60)]
    assert _pieces(_line(days, [1.0] * len(days))) == [len(days)]


# --- weeks, months, quarters, years ------------------------------------------------------------


STEPS = {
    "weeks": [date(2020, 1, 3) + timedelta(weeks=at) for at in range(40)], "months": _months(40), "month ends": _ends(_months(40)),
    "quarters": _months(120)[::3], "quarter ends": _ends(_months(120)[2::3]), "years": _months(480)[::12], "year ends": [date(year, 12, 31) for year in range(1980, 2020)],
}


@pytest.mark.parametrize("every", STEPS)
@pytest.mark.parametrize("table", ["its own", "with empty rows", "of days"])
def test_a_line_is_broken_where_one_of_its_own_periods_is_missing_and_nowhere_else(every, table):
    """In a table of its own, in one with an empty row for what is missing, and among the days of a daily one it is the same line."""
    days = STEPS[every]
    held = {day: float(at) for at, day in enumerate(days) if at not in (10, 11, 20, 21)}
    there = {"its own": list(held), "with empty rows": days, "of days": _every_day(days[0], (days[-1] - days[0]).days + 1)}[table]
    line = _line(there, [held.get(day) for day in there])
    assert _points(line) == {day.isoformat(): one for day, one in held.items()}
    assert _pieces(line) == [10, 8, 18] and line["mode"] == "lines"
    one_missing = {day: one for day, one in held.items() if day not in days[20:22]} | {days[20]: 1.0, days[11]: 1.0}
    assert _pieces(_line(days, [one_missing.get(day) for day in days])) == [10, 10, 18]
    assert _pieces(_line(days, [1.0] * len(days))) == [len(days)]


@pytest.mark.parametrize("step", ["week", "month", "quarter", "year"])
@pytest.mark.parametrize("apart", [2, 3])
def test_of_several_holes_in_a_row_each_breaks_the_line_or_none_does(step, apart):
    """A monthly series without every second month, five times, was broken at two of the five, and at six times at none."""
    every = {"month": _months(240), "quarter": _months(480)[::3], "year": _months(1200, 1900)[::12], "week": _every_day(date(2010, 1, 1), 1400)[::7]}[step]
    for times in range(1, 20):
        days = [day for at, day in enumerate(every) if not 30 < at < 30 + apart * times or (at - 30) % apart == 0]
        pieces = _pieces(_line(days, [1.0] * len(days)))
        assert len(pieces) == (1 + times if times <= 6 else 1), times
        assert sum(pieces) == len(days)


def test_quarters_of_thirteen_weeks_are_one_after_the_other():
    """A firm's quarter ends on June 30, and the next on October 1, two quarters of the calendar later."""
    days = [date(2016, 3, 31), date(2016, 6, 30), date(2016, 10, 1)]
    assert _pieces(_line(days, [1.0, 2.0, 3.0])) == [3]


def test_dates_at_no_one_step_are_joined_throughout():
    days = [date(2024, 1, 1) + timedelta(days=at) for at in (0, 15, 30, 47, 61, 76)]
    assert _pieces(_line(days, [1.0, 2.0, None, 3.0, 4.0, 5.0])) == [5]
    assert _pieces(_line(days, [1.0, 2.0, 3.0, 3.0, 4.0, 5.0])) == [6]


EVENTS = {
    "the Fed's rate changes of 2017 to 2022": [date(2017, 3, 15), date(2017, 6, 14), date(2017, 12, 13), date(2018, 3, 21), date(2018, 6, 13), date(2018, 9, 26), date(2018, 12, 19), date(2022, 3, 16)],
    "the meetings of a year": [date(2023, 2, 1), date(2023, 3, 22), date(2023, 5, 3), date(2023, 6, 14), date(2023, 7, 26), date(2023, 9, 20), date(2023, 11, 1), date(2023, 12, 13)],
    "the trades of a bond": [date(2023, 1, 1) + timedelta(days=at) for at in sorted(random.Random(1).sample(range(365), 45))],
}


@pytest.mark.parametrize("events", EVENTS)
def test_the_dates_of_events_are_joined_and_each_is_a_day_under_the_pointer(events):
    """Eight rate changes, mostly a quarter apart, were a quarterly series with two holes and a dot, and `Q1 2018` under the pointer."""
    figure = _figure({"date": EVENTS[events], "a": [1.0] * len(EVENTS[events])}, ["a"])
    assert _pieces(figure["data"][0]) == [len(EVENTS[events])] and len(figure["data"]) == 1
    assert figure["layout"]["xaxis"]["hoverformat"] == "%b %-d, %Y"


# --- a series that changes its step ------------------------------------------------------------


@pytest.mark.parametrize("years", [2, 30])
@pytest.mark.parametrize("empty_rows", [True, False])
def test_a_series_that_was_monthly_before_it_was_daily_is_one_line(years, empty_rows):
    """Currency in circulation until 1999 was a row of dots. Of thirty years of months and one of days too, and the other way round."""
    monthly = _months(12 * years, 2000 - years)
    daily = [day for day in _every_day(date(2000, 1, 1), 366) if day.weekday() < 5]
    for both, missing in (([*monthly, *daily], monthly[15]), ([*daily, *_months(12 * years, 2001)], _months(12 * years, 2001)[9])):
        held = {day: float(at) for at, day in enumerate(both)}
        there = _every_day(both[0], (both[-1] - both[0]).days + 1) if empty_rows else both
        line = _line(there, [held.get(day) for day in there])
        assert _pieces(line) == [len(both)] and line["mode"] == "lines"
        line = _line(there, [None if day == missing else held.get(day) for day in there])
        assert len(_pieces(line)) == 2 and len(_points(line)) == len(both) - 1


ONE_AFTER_ANOTHER = {
    "days": _every_day(date(1990, 1, 1), 100), "business days": [day for day in _every_day(date(1990, 1, 1), 140) if day.weekday() < 5],
    "weeks": [date(1990, 1, 1) + timedelta(weeks=at) for at in range(30)], "months": _months(30, 1990), "month ends": _ends(_months(30, 1990)),
    "quarters": _months(90, 1990)[1::3], "years": _months(360, 1990)[::12], "decades": [date(1500 + 10 * at, 1, 1) for at in range(30)],
}


def _follow(slow: list[date], fast: list[date], turned: bool) -> list[date]:
    """One series after the other, the later one begun a step of the first after its end, or on the next first of a month."""
    first, then = (fast, slow) if turned else (slow, fast)
    begins = first[-1] + (first[-1] - first[-2])
    if (then[1] - then[0]).days < 28:
        return [*first, *(begins + (day - then[0]) for day in then)]
    at = begins.year * 12 + begins.month - 1 + (then[0].day == 1 and begins.day > 1)
    months = [at + (day.year - then[0].year) * 12 + day.month - then[0].month for day in then]
    moved = [date(one // 12, one % 12 + 1, 1) for one in months]
    return [*first, *(moved if then[0].day == 1 else _ends(moved))]


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize(("slow", "fast"), [(one, other) for at, one in enumerate(reversed(ONE_AFTER_ANOTHER)) for other in list(reversed(ONE_AFTER_ANOTHER))[at + 1:]])
def test_a_series_that_changes_its_frequency_is_one_line_and_broken_only_where_one_is_missing(slow, fast, turned):
    """Consumer sentiment, quarterly until 1977 and monthly since, was a hundred dots and then a line; GDP, by year until 1946, eighteen."""
    days = _follow(ONE_AFTER_ANOTHER[slow], ONE_AFTER_ANOTHER[fast], turned)
    assert days == sorted(set(days))
    figure = _figure({"date": days, "a": [1.0] * len(days)}, ["a"])
    assert _pieces(figure["data"][0]) == [len(days)] and len(figure["data"]) == 1
    parts = [(slow, len(ONE_AFTER_ANOTHER[slow])), (fast, len(ONE_AFTER_ANOTHER[fast]))]
    start = 0
    for what, count in reversed(parts) if turned else parts:
        # Twelve, so that it is no holiday of a daily one
        gone = range(start + 12, start + (24 if "days" in what else 13))
        start += count
        there = [day for at, day in enumerate(days) if at not in gone]
        assert len(_pieces(_line(there, [1.0] * len(there)))) == (1 if what == "decades" else 2), what


# --- a point that no line passes through -----------------------------------------------------------


def _with_lone_points(**entry) -> dict:
    """Two daily lines of four years: the first with two lone points, the second with none."""
    days = _every_day(date(2020, 1, 1), 1500)
    alone = {700, 1499}
    a = [None if 600 < at and at not in alone else float(at) for at in range(1500)]
    return _figure({"date": days, "b": [1.0] * 1500, "a": a}, {"b": "b", "a": {"column": "a", "label": "A"}}, **entry)


def test_a_dot_is_drawn_for_each_lone_point_and_for_no_other():
    """One of them gave each of a line's 13,000 points a marker: a second for each move of the pointer, and room for a marker at both ends of the axis."""
    figure = _with_lone_points()
    b, a, dots = figure["data"]
    assert (a["mode"], b["mode"]) == ("lines", "lines") and "marker" not in a
    assert dots["x"] == ["2021-12-01", "2024-02-08"] and dots["y"] == [700.0, 1499.0] and dots["mode"] == "markers"
    assert set(dots["x"]) <= set(a["x"])  # the line has them too, so that the pointer and an address find them there
    axis = figure["layout"]["xaxis"]["autorangeoptions"]
    assert (axis["clipmin"], axis["clipmax"]) == ("2020-01-01", "2024-02-08")
    assert "autorangeoptions" not in _figure({"date": _every_day(date(2020, 1, 1), 5), "a": [1.0] * 5}, ["a"])["layout"]["xaxis"]


def test_nothing_but_the_eye_knows_of_the_dots():
    """The legend, the addresses, a page's picture, a PDF's legend and the colours of a style: each has the lines, and not one more."""
    from chartbook import chartstyle
    from chartbook.writers import react

    figure = _with_lone_points()
    assert [one["name"] for one in figure["data"] if one.get("showlegend", True)] == ["b", "A"]
    assert list(textcharts.points(figure)) == ["b", "a"] and len(textcharts.points(figure)["a"]) == 603
    assert len(react.thumbnail(figure)) == 2
    styled = chartstyle.styled(figure, chartstyle.DEFAULT)
    for one in (figure, styled):
        b, a, dots = one["data"]
        assert dots["marker"]["color"] == a["line"]["color"] != b["line"]["color"] and dots["legendgroup"] == a["legendgroup"]
    assert textcharts.pdf_of(figure).startswith(b"%PDF")


# --- one line does not depend on another ---------------------------------------------------------


def test_a_line_is_the_same_whatever_is_drawn_beside_it():
    """With `pivot`, Italy alone was drawn straight through four months that it has not, and beside Spain it had the gap."""
    rows = [(day, who, float(at)) for at, day in enumerate(_months(24)) for who in ("Italy", "Spain") if who != "Italy" or not 8 <= at < 12]
    frame = {"date": [one[0] for one in rows], "who": [one[1] for one in rows], "value": [one[2] for one in rows]}
    alone, beside = (_figure(frame, lines, pivot={"on": "who", "values": "value"})["data"][0] for lines in (["Italy"], ["Italy", "Spain"]))
    assert (alone["x"], alone["y"]) == (beside["x"], beside["y"]) and _pieces(alone) == [8, 12]


def test_a_line_over_dates_is_read_from_its_values_alone():
    """Whichever empty rows its table holds, the line and its points are the same."""
    chance, read = random.Random(3), 0
    for _ in range(60):
        step = chance.choice([1, 1, 7, 30, 91, 365])
        days = sorted({date(2000, 1, 1) + timedelta(days=at * step + chance.randint(0, 1)) for at in range(50) if chance.random() > 0.1})
        read += len(days) > 2
        held = {day: float(at) for at, day in enumerate(days)}
        alone = _line(days, list(held.values()))
        more = sorted({*days, *(days[0] + timedelta(days=chance.randint(-9, 9_000)) for _ in range(200))})
        assert _line(more, [held.get(day) for day in more]) == alone
        assert _points(alone) == {day.isoformat(): one for day, one in held.items()}
    assert read > 30


# --- what is no series over time -----------------------------------------------------------------


@pytest.mark.parametrize("along", [[2001, 2002, 2003, 2007, 2008], [1, 2, 3, 30, 31], [0.1, 0.2, 0.3, 5.0, 5.1]])
def test_numbers_along_the_axis_are_joined_from_row_to_row(along):
    """Maturities, ranks, strikes: nothing says that one is missing between two of them, and an empty row is a gap."""
    (line,) = _figure({"n": along, "a": [1.0, 2.0, 3.0, 4.0, 5.0]}, ["a"], x="n")["data"]
    assert (line["x"], line["y"]) == (along, [1.0, 2.0, 3.0, 4.0, 5.0])
    line = _figure({"n": along, "a": [1.0, 2.0, None, 4.0, 5.0]}, ["a"], x="n")["data"][0]
    assert (line["x"], line["y"]) == (along, [1.0, 2.0, None, 4.0, 5.0])


def test_times_of_day_are_joined_from_row_to_row():
    times = [datetime(2024, 1, 2, 9, 30) + timedelta(minutes=at) for at in (0, 1, 2, 3, 5000, 5001)]
    assert _pieces(_line(times, [1.0, 2.0, None, 3.0, 4.0, 5.0])) == [2, 3]


def test_drawing_a_chart_warns_of_nothing():
    """A library's own warning was printed to the person who typed `chartbook run --check`, who can do nothing about it."""
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for days in (_months(30), _every_day(date(2020, 1, 1), 400), [date(year, 12, 31) for year in range(1990, 2020)], [datetime(2020, 1, 1, hour) for hour in range(20)], list(range(30))):
            _line(days, [None if at == 4 else float(at) for at in range(len(days))])
