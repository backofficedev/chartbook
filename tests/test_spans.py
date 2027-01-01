"""A length of time goes by the calendar, and never by rows (:mod:`chartbook.spans`)."""

import calendar
import random
from datetime import date, timedelta

import pytest

from chartbook.spans import REACH, Series, SpanError, frequency, read_span


def _months(first: int, count: int, stamp: str = "first", step: int = 1) -> list:
    """Dates a month (or *step* months) apart, from a year: at the first, the last day, or the last weekday of each."""
    found = []
    for number in range(first * 12, first * 12 + count * step, step):
        year, month = number // 12, number % 12 + 1
        last = date(year, month, calendar.monthrange(year, month)[1])
        found.append(date(year, month, 1) if stamp == "first" else last if stamp == "last" else last - timedelta(days=max(0, last.weekday() - 4)))
    return found


def _shifted(days, values, span):
    return list(Series(days, values).shift(read_span(span)).values)


@pytest.mark.parametrize("stamp", ["first", "last", "weekday"])
def test_a_year_before_is_the_same_month_however_it_is_dated(stamp):
    days = _months(2022, 48, stamp)
    assert _shifted(days, list(range(48)), "1y") == [None] * 12 + list(range(36))
    assert _shifted(days, list(range(48)), "1mo") == [None, *range(47)]


def test_a_missing_month_is_a_gap_and_moves_no_other():
    """October 2025 has no official CPI: twelve rows back from any month after it is another month."""
    days = _months(2024, 36)
    hole = days.index(date(2025, 10, 1))
    without = [day for day in days if day != days[hole]]
    values = [100 + days.index(day) for day in without]
    for day, one in zip(without, _shifted(without, values, "1y")):
        at = days.index(day)
        assert one == (None if at < 12 or at - 12 == hole else 100 + at - 12), day
    # As an empty row it is the same, and the month itself has the year before it
    empty = [None if at == hole else 100 + at for at in range(36)]
    assert _shifted(days, empty, "1y") == [None] * 12 + [None if at - 12 == hole else 88 + at for at in range(12, 36)]


def test_daily_data_go_to_the_date_or_the_last_day_before_it_with_a_value():
    days = [day for day in (date(2023, 1, 2) + timedelta(days=at) for at in range(800)) if day.weekday() < 5]
    held = {day: float(at) for at, day in enumerate(days)}
    found = dict(zip(days, _shifted(days, list(held.values()), "1y")))
    assert found[date(2024, 3, 4)] == held[date(2023, 3, 3)]  # a year before it was a Saturday
    assert found[date(2024, 2, 29)] == held[date(2023, 2, 28)]
    assert found[date(2024, 1, 1)] is None
    assert dict(zip(days, _shifted(days, list(held.values()), "1d")))[date(2023, 1, 9)] == held[date(2023, 1, 6)]  # Friday, of a Monday


def test_daily_data_reach_no_further_than_over_a_weekend_with_holidays():
    days = [date(2024, 1, 1) + timedelta(days=at) for at in range(60)]
    closed = range(20, 40)
    values = [None if at in closed else float(at) for at in range(60)]
    found = _shifted(days, values, "1d")
    assert found[20 + REACH] == 19.0 and found[21 + REACH] is None and found[40] is None


def test_a_year_of_weeks_is_52_of_them_and_a_moved_weekday_is_the_same_week():
    days = [date(2022, 1, 6) + timedelta(weeks=at) for at in range(120)]
    days[30] -= timedelta(days=1)
    assert _shifted(days, list(range(120)), "1y") == [None] * 52 + list(range(68))


def test_a_monthly_column_in_a_daily_table_stays_on_its_own_dates():
    days = [date(2022, 1, 1) + timedelta(days=at) for at in range(1096)]
    values = [float(day.year * 12 + day.month) if day.day == 15 else None for day in days]
    found = _shifted(days, values, "1y")
    assert {day.day for day, one in zip(days, found) if one is not None} == {15}
    assert all(one == day.year * 12 + day.month - 12 for day, one in zip(days, found) if one is not None)


def test_how_often_is_read_from_the_dates_that_have_a_value():
    for step, every in ((1, "month"), (3, "quarter"), (12, "year")):
        for stamp in ("first", "last", "weekday"):
            assert frequency(_months(2000, 20, stamp, step)) == every
    assert frequency([date(2024, 1, 1) + timedelta(days=at) for at in range(10)]) == "day"
    assert frequency([date(2024, 1, 1), date(2024, 1, 20), date(2024, 5, 1), date(2024, 11, 3)]) is None
    assert frequency([date(2025, 11, 1), date(2026, 1, 1)]) is None  # and not one a year
    assert frequency([date(2024, 1, 1)]) is None


@pytest.mark.parametrize("step, span", [(3, "1mo"), (3, "4mo"), (12, "1q"), (1, "2w"), (1, "30d")])
def test_a_span_that_does_not_fit_is_refused(step, span):
    with pytest.raises(SpanError, match="is no whole number of"):
        _shifted(_months(2000, 20, step=step), list(range(20)), span)


def test_dates_at_no_one_step_are_refused_and_a_span_is_typed_as_polars_has_it():
    with pytest.raises(SpanError, match="cannot be told"):
        _shifted([date(2024, 1, 1), date(2024, 1, 20), date(2024, 5, 1)], [1, 2, 3], "1y")
    for said in ("1m", "1Y", "12", "0y", "-1y", "1y6mo", "1 y", "", "1.5y"):
        with pytest.raises(SpanError, match="is no length of time"):
            read_span(said)


def test_a_mean_over_months_needs_each_of_them():
    days = _months(2024, 24)
    values = [None if at == 9 else float(at) for at in range(24)]
    found = Series(days, values).rolling(read_span("3mo")).values
    assert found == [None, None] + [None if at in (9, 10, 11) else at - 1.0 for at in range(2, 24)]
    assert Series(days, values).rolling(read_span("3mo"), total=True).values[2] == 3.0


def test_a_mean_over_days_is_of_the_days_that_have_a_value_once_it_has_gone_that_long():
    days = [day for day in (date(2024, 1, 1) + timedelta(days=at) for at in range(100)) if day.weekday() < 5]
    values = [float(at) for at in range(len(days))]
    found = Series(days, values).rolling(read_span("30d")).values
    for row, day in enumerate(days):
        inside = [one for other, one in zip(days, values) if timedelta(0) <= day - other < timedelta(days=30)]
        begun = (days[0] - (day - timedelta(days=30))).days <= REACH
        assert found[row] == (pytest.approx(sum(inside) / len(inside)) if begun else None)


def test_by_time_is_by_rows_where_no_row_is_missing():
    """Against the plain rule, on random tables: with rows left out, with empty ones, in three ways of dating."""
    draw = random.Random(7)
    for _ in range(200):
        step = draw.choice([1, 3, 12])
        days = _months(draw.randint(1990, 2010), 40, draw.choice(["first", "last", "weekday"]), step)
        whole: list = [draw.random() for _ in days]
        back = draw.randint(1, 6)
        span = f"{back * step}mo"
        assert _shifted(days, whole, span) == [None] * back + whole[:-back]
        gone, empty = set(draw.sample(range(40), 4)), set(draw.sample(range(40), 3))
        kept = [at for at in range(40) if at not in gone]
        known = {at: whole[at] for at in kept if at not in empty}
        assert _shifted([days[at] for at in kept], [known.get(at) for at in kept], span) == [known.get(at - back) for at in kept]
