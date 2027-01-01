"""A length of time goes by the calendar, and never by rows (:mod:`chartbook.spans`)."""

import calendar
import random
from datetime import date, timedelta
from statistics import fmean

import pytest

from chartbook.spans import REACH, Series, SpanError, frequency, period_of, read_span


def _months(first: int, count: int, stamp: str = "first", step: int = 1) -> list:
    """Dates a month (or *step* months) apart, from a year: at the first, the last day, or the last weekday of each."""
    found = []
    for number in range(first * 12, first * 12 + count * step, step):
        year, month = number // 12, number % 12 + 1
        last = date(year, month, calendar.monthrange(year, month)[1])
        found.append(date(year, month, 1) if stamp == "first" else last if stamp == "last" else last - timedelta(days=max(0, last.weekday() - 4)))
    return found


def _shifted(days, values, span):
    return list(Series.of(days, values).shift(read_span(span)).values)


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
    for closed, last in ((6, 19.0), (7, None)):  # in figures, or another REACH would pass
        found = _shifted(days, [None if 20 <= at < 20 + closed else float(at) for at in range(60)], "1d")
        assert found[20 + closed] == last and found[20:20 + closed] == [None] * closed


def test_what_a_market_was_is_on_its_own_days_and_goes_on_after_its_last():
    """DGS10.shift('5y') of a table with every day had a value on Saturdays and holidays."""
    days = [date(2023, 1, 2) + timedelta(days=at) for at in range(900)]
    holiday = date(2024, 7, 4)
    values = [float(at) if day.weekday() < 5 and day != holiday and at < 700 else None for at, day in enumerate(days)]
    found = dict(zip(days, _shifted(days, values, "1y")))
    assert found[date(2024, 7, 5)] is not None and found[holiday] is None and found[date(2024, 7, 6)] is None
    assert found[date(2025, 1, 3)] is not None and found[date(2025, 1, 4)] is None  # its last value is of December 2024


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
    for said in ("1m", "1Y", "12", "0y", "1y6mo", "1 y", "", "1.5y"):
        with pytest.raises(SpanError, match="is no length of time"):
            read_span(said)
    with pytest.raises(SpanError, match="A lead is a column that your build makes"):
        read_span("-3mo")


def test_a_mean_over_months_needs_each_of_them():
    days = _months(2024, 24)
    values = [None if at == 9 else float(at) for at in range(24)]
    found = Series.of(days, values).rolling(read_span("3mo"), fmean).values
    assert found == [None, None] + [None if at in (9, 10, 11) else at - 1.0 for at in range(2, 24)]
    assert Series.of(days, values).rolling(read_span("3mo"), sum).values[2] == 3.0


def test_a_mean_over_days_is_of_the_days_that_have_a_value_once_it_has_gone_that_long():
    days = [day for day in (date(2024, 1, 1) + timedelta(days=at) for at in range(100)) if day.weekday() < 5]
    values = [float(at) for at in range(len(days))]
    found = Series.of(days, values).rolling(read_span("30d"), fmean).values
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


def test_one_missing_month_need_not_empty_a_year_of_means():
    """October 2025 will never be published. `min_samples`, as polars has it, says how many months are enough."""
    values = [None if at == 9 else 1.0 for at in range(36)]
    one = Series.of(_months(2025, 36), values)
    assert [at for at, found in enumerate(one.rolling(read_span("12mo"), fmean).values) if found is not None] == list(range(21, 36))
    assert [at for at, found in enumerate(one.rolling(read_span("12mo"), fmean, 11).values) if found is not None][0] == 11
    with pytest.raises(SpanError, match="more than the 12 months"):
        one.rolling(read_span("1y"), fmean, 13)


def test_a_number_of_values_is_for_daily_data_alone():
    monthly = Series.of(_months(2025, 24), [1.0] * 24)
    with pytest.raises(SpanError, match="Write a length of time: '12mo'"):
        monthly.before(12)
    with pytest.raises(SpanError, match="'12mo'"):
        monthly.over(12, fmean, 12)
    days = [date(2024, 1, 1) + timedelta(days=at) for at in range(6)]
    daily = Series.of(days, [1.0, 2.0, None, 4.0, 5.0, None])  # a holiday has a row in some tables, and none in others
    assert daily.before(1).values == [None, 1.0, None, 2.0, 4.0, None]
    assert daily.over(3, fmean, 3).values == [None, None, None, pytest.approx(7 / 3), pytest.approx(11 / 3), None]


def test_with_nothing_said_it_is_the_month_before_and_a_missing_one_is_a_gap():
    days = [day for day in _months(2025, 24) if day != date(2025, 10, 1)]
    found = dict(zip(days, Series.of(days, [float(day.month) for day in days]).one_before().values))
    assert found[date(2025, 11, 1)] is None and found[date(2025, 12, 1)] == 11.0


def test_two_monthly_series_meet_in_their_month_and_a_quarterly_one_is_refused():
    days = sorted(_months(2024, 6) + _months(2024, 6, "last"))
    first = Series.of(days, [float(day.month) if day.day == 1 else None for day in days])
    last = Series.of(days, [float(day.month) if day.day > 1 else None for day in days])
    assert [one for one in first.beside(last, lambda a, b: b - a).values if one is not None] == [0.0] * 6
    quarters = Series.of(_months(2024, 12), [1.0 if at % 3 == 0 else None for at in range(12)])
    with pytest.raises(SpanError, match=r"one value a month together with one that has one a quarter.*\.quarterly\('mean'\)"):
        Series.of(_months(2024, 12), [1.0] * 12).beside(quarters, lambda a, b: a / b)


def _weekdays(first: date, last: date) -> list:
    return [day for day in (first + timedelta(days=at) for at in range((last - first).days + 1)) if day.weekday() < 5]


def test_daily_data_become_monthly_and_a_month_that_is_not_over_has_no_value():
    days = _weekdays(date(2026, 1, 2), date(2026, 3, 30))  # the 31st, a Tuesday, is still to come
    daily = Series.of(days, [float(at) for at in range(len(days))])
    found = {day: one for day, one in zip(days, daily.less_often("month", "last").values) if one is not None}
    assert list(found) == [date(2026, 1, 30), date(2026, 2, 27)] and found[date(2026, 1, 30)] == days.index(date(2026, 1, 30))
    whole = _weekdays(date(2026, 1, 2), date(2026, 3, 31))
    assert sum(one is not None for one in Series.of(whole, [1.0] * len(whole)).less_often("month", "mean").values) == 3
    late = _weekdays(date(2026, 1, 14), date(2026, 3, 31))  # of January the last value is known, and its mean is not
    assert [sum(one is not None for one in Series.of(late, [1.0] * len(late)).less_often("month", how).values) for how in ("last", "mean")] == [3, 2]


def test_monthly_data_become_quarterly_where_each_month_is_there():
    """A sum over a quarter without October is no fall of a third."""
    values = [None if at == 9 else 1.0 for at in range(14)]
    monthly = Series.of(_months(2025, 14), values)
    assert [sum(one is not None for one in monthly.less_often("quarter", how).values) for how in ("sum", "last", "first")] == [3, 4, 4]
    for every, why in (("month", "one value a month already"), ("week", "what it was in each week between is not known")):
        with pytest.raises(SpanError, match=why):
            monthly.less_often(every, "mean")


def test_what_adds_up_goes_on_over_a_hole_and_the_hole_is_named():
    one = Series.of(_months(2025, 12), [None if at == 9 else 1.0 for at in range(12)])
    assert one.so_far(lambda a, b: a + b).values == [*map(float, range(1, 10)), None, 10.0, 11.0]
    assert one.holes() == ["2025-10-01"]


def test_the_value_at_a_date():
    monthly = Series.of(_months(2019, 24, "weekday"), [float(at) for at in range(24)])
    assert monthly.at("2019-12") == monthly.at("2019-12-31") == 11.0
    with pytest.raises(SpanError, match="none is dated 2019-12-02. Write the month: '2019-12'"):
        monthly.at("2019-12-02")
    assert Series.of(_months(2019, 8, "last", 3), [float(at) for at in range(8)]).at("2019-Q4") == 3.0
    for said, why in (("2019", "is a year"), ("2019-Q4", "is a quarter"), ("2022-01", "no value at 2022-01"), ("2019-13", "is no date"), ("Dec 2019", "is no date")):
        with pytest.raises(SpanError, match=why):
            monthly.at(said)
    days = [day for day in (date(2019, 12, 2) + timedelta(days=at) for at in range(60)) if day.weekday() < 5]
    daily = Series.of(days, [float(at) for at in range(len(days))])
    with pytest.raises(SpanError, match="Name the day: '2019-12-31'"):
        daily.at("2019-12")


def test_the_value_at_a_day_is_of_that_day_or_the_day_to_write_is_said():
    days = [date(2019, 12, 30), date(2019, 12, 31), date(2020, 1, 2), date(2020, 1, 3)]
    daily = Series.of(days, [1.0, 2.0, 3.0, 4.0])
    assert daily.at("2019-12-31") == 2.0
    with pytest.raises(SpanError, match="no value on 2020-01-01, and the last one before it is on 2019-12-31"):
        daily.at("2020-01-01")
    with pytest.raises(SpanError, match="Name the day: '2020-02-29'"):
        daily.at("2020-02")


def _weekdays(first: date, last: date, *without: tuple) -> list:
    days = [first + timedelta(days=at) for at in range((last - first).days + 1)]
    return [day for day in days if day.weekday() < 5 and not any(a <= day <= b for a, b in without)]


def _monthly(days: list, how: str = "mean") -> dict:
    found = Series.of(days, [1.0] * len(days)).less_often("month", how)
    return {f"{day:%Y-%m}" for day, one in zip(days, found.values) if one is not None}


def test_a_month_whose_days_stop_early_has_no_monthly_value():
    days = _weekdays(date(2023, 1, 2), date(2023, 6, 30), (date(2023, 1, 11), date(2023, 2, 17)))
    for how in ("mean", "sum", "last"):
        assert "2023-01" not in _monthly(days, how), how
    assert _monthly(days) == {"2023-03", "2023-04", "2023-05", "2023-06"}
    inside = _weekdays(date(2023, 1, 2), date(2023, 3, 31), (date(2023, 2, 6), date(2023, 2, 20)))
    assert _monthly(inside) == {"2023-01", "2023-03"} and "2023-02" in _monthly(inside, "last")
    # A week of holidays at its beginning is no hole
    assert "2023-10" in _monthly(_weekdays(date(2023, 9, 1), date(2023, 11, 30), (date(2023, 9, 29), date(2023, 10, 8))))


def test_the_value_before_is_not_one_from_before_a_hole_of_months():
    days = _weekdays(date(2023, 1, 2), date(2023, 6, 30), (date(2023, 3, 1), date(2023, 4, 30)))
    daily = Series.of(days, [float(at) for at in range(len(days))])
    after = days.index(date(2023, 5, 1))
    assert daily.before().values[after] is None and daily.before().values[after + 1] == after
    assert daily.before(5).values[after + 4] is None and daily.before(5).values[after + 5] == after


def test_every_fourth_week_is_no_month():
    assert frequency([date(2024, 1, 15) + timedelta(days=28 * at) for at in range(6)]) is None
    assert frequency([date(2023, 2, 1), date(2023, 3, 1)]) == "month"


# --- both sides of each limit: faults put in on purpose that no test had caught -------------------


def _open_days(first: date, count: int) -> list[date]:
    return [day for day in (first + timedelta(days=at) for at in range(count)) if day.weekday() < 5]


def test_a_hole_of_daily_data_is_more_than_ten_days_without_a_value():
    for without, goes_on in ((10, True), (11, False)):
        days = [date(2026, 1, 1) + timedelta(days=at) for at in range(31) if not 9 <= at < 9 + without]
        series = Series.of(days, [float(day.day) for day in days])
        assert (series.one_before().values[9] is not None) is goes_on
        assert (series.less_often("month", "mean").values[-1] is not None) is goes_on
        assert series.holes() == ([] if goes_on else ["2026-01-10"])


def test_a_week_is_whole_with_two_weekdays_missing_and_not_with_three():
    for missing, whole in (((8, 9), True), ((7, 8, 9), False)):  # of the second of three weeks, from Monday the 6th; its Friday is there
        days = [day for day in _open_days(date(2026, 4, 6), 19) if day.day not in {one + 6 for one in missing}]
        found = Series.of(days, [1.0] * len(days)).less_often("week", "mean")
        assert (len([one for one in found.values if one is not None]) == 3) is whole


def test_the_first_month_is_whole_with_one_weekday_missing_and_not_with_two():
    for begins, whole in ((2, True), (3, False)):  # April 2026 begins on a Wednesday
        days = [day for day in _open_days(date(2026, 4, 1), 61) if day >= date(2026, 4, begins)]
        found = Series.of(days, [1.0] * len(days)).less_often("month", "mean")
        assert (len([one for one in found.values if one is not None]) == 2) is whole


def test_a_week_begins_on_a_monday():
    sunday, monday = date(2026, 4, 12), date(2026, 4, 13)
    assert period_of(monday, "week") == period_of(sunday, "week") + 1 == period_of(date(2026, 4, 18), "week")
