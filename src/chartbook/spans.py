"""A series over time, and a length of time before a date in it: ``'1y'``, ``'3mo'``, ``'4w'``.

Every library counts rows: twelve of them back is a year of monthly data
with no month missing, and another month where one is. Here a length of
time goes by the calendar. Of monthly data a year before March is the March
before, on whichever day of it either is dated, and a gap where that one is
missing.

How often a series has a value is read from the dates on which it has one,
not from its table's rows: a table may hold a monthly column beside a
quarterly one.
"""

from __future__ import annotations

import calendar
import math
import re
import statistics
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional, Union

#: How often a series has a value, and how many months one period of it is
MONTHS_IN = {"month": 1, "quarter": 3, "year": 12}
#: The days between two values, as they mostly are, of each frequency
_APART = (("day", 1, 4), ("week", 5, 9), ("month", 26, 35), ("quarter", 80, 100), ("year", 350, 380))
#: Of daily data, how many days before the date asked for its last value may be: over a weekend with holidays, and no further
REACH = 6
#: How many days without a value a market may have and a series of days be whole: a week of holidays, with the weekends on both sides
AWAY = 10
#: What one value a month is called, in a formula
ADVERB = {"week": "weekly", "month": "monthly", "quarter": "quarterly", "year": "yearly"}
#: How many values become one
HOWS: dict[str, Callable[[list], float]] = {"mean": statistics.fmean, "last": lambda inside: inside[-1], "first": lambda inside: inside[0], "sum": math.fsum, "min": min, "max": max, "product": math.prod}

_AHEAD = re.compile(r"-\d+(d|w|mo|q|y)")
_SPAN = re.compile(r"([1-9]\d{0,3})(d|w|mo|q|y)")
_WORDS = {"d": "day", "w": "week", "mo": "month", "q": "quarter", "y": "year"}


class SpanError(ValueError):
    """Why a length of time cannot be gone back in a series."""


@dataclass(frozen=True)
class Span:
    """A length of time, as polars writes one: a whole number of days, weeks, months, quarters or years."""

    count: int
    unit: str

    @property
    def months(self) -> Optional[int]:
        """How many months it is; None of days and weeks."""
        return {"mo": 1, "q": 3, "y": 12}[self.unit] * self.count if self.unit in ("mo", "q", "y") else None

    @property
    def words(self) -> str:
        """``1 year``, ``3 months``."""
        return f"{self.count} {_WORDS[self.unit]}{'' if self.count == 1 else 's'}"

    def __str__(self) -> str:
        return f"{self.count}{self.unit}"

    def before(self, day: date) -> date:
        """The date it goes back to: the same day of an earlier month, or that month's last where it is shorter."""
        if self.months is None:
            return day - timedelta(days=self.count * (7 if self.unit == "w" else 1))
        year, month = divmod(day.year * 12 + day.month - 1 - self.months, 12)
        return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def read_span(said: str) -> Span:
    """A length of time as it is typed. :raises SpanError: Saying how one is written."""
    found = _SPAN.fullmatch(said)
    if _AHEAD.fullmatch(said):
        raise SpanError(f"{said!r} looks ahead, and a chart looks back. A lead is a column that your build makes.")
    if found is None:
        raise SpanError(f"{said!r} is no length of time. Write '1y', '1q', '3mo', '4w' or '30d'.")
    return Span(int(found[1]), found[2])


def frequency(days: Sequence[date]) -> Optional[str]:
    """How often a series has a value, of the dates on which it has one, in order: ``day``, ``week``, ``month``, ``quarter`` or ``year``.

    None where the dates do not say: fewer than two, or no one step between
    most of them, or two in one month of what else looks monthly.
    """
    if len(days) < 2:
        return None
    apart = statistics.median_low([(b - a).days for a, b in zip(days, days[1:])])
    found = next((name for name, least, most in _APART if least <= apart <= most), None)
    if found in (None, "day"):
        return found
    if found == "month" and len(days) > 2 and all((b - a).days == 28 for a, b in zip(days, days[1:])):
        return None  # every fourth week, of which a year has thirteen
    numbers = [period_of(day, found) for day in days]
    return found if len(set(numbers)) == len(numbers) else None


def period_of(day: date, every: str) -> int:
    """The number of the period that a day is in: two that follow each other are one apart. A week begins on a Monday."""
    if every == "day":
        return day.toordinal()
    if every == "week":
        return (day.toordinal() - 1) // 7
    return (day.year * 12 + day.month - 1) // MONTHS_IN[every]


def far(a: date, b: date) -> bool:
    """Whether more than :data:`AWAY` days without a value are between two of a daily series: a hole, and no holiday."""
    return (b - a).days - 1 > AWAY


def first_day(number: int, every: str) -> date:
    """The day a period begins on, of its number (:func:`period_of`)."""
    if every in ("day", "week"):
        return date.fromordinal(number if every == "day" else number * 7 + 1)
    year, month = divmod(number * MONTHS_IN[every], 12)
    return date(year, month + 1, 1)


def _whole(days: list[date], number: int, fine: str, every: str, how: str, *, first: bool, last: bool) -> bool:
    """Whether the values on *days* are all that a period has, as far as *how* asks: :meth:`Series.less_often`."""
    begins, after = first_day(number, every), first_day(number + 1, every)
    if fine == "day":
        weekdays_left = sum((days[-1] + timedelta(days=at)).weekday() < 5 for at in range(1, (after - days[-1]).days))
        weekdays_before = sum((begins + timedelta(days=at)).weekday() < 5 for at in range((days[0] - begins).days))
        most = 2 if every == "week" else AWAY  # of the weekdays of a week, and of the days of anything longer
        ended = weekdays_left == 0 if last else (weekdays_left if every == "week" else (after - days[-1]).days - 1) <= most
        begun = weekdays_before <= 1 or not first and (weekdays_before if every == "week" else (days[0] - begins).days) <= most
        gone_on = not any(far(a, b) for a, b in zip(days, days[1:]))
        return ended and (how == "last" or begun and (how == "first" or gone_on))
    step = [period_of(day, fine) for day in days]
    if fine == "week":  # a week is in the month that its value is dated in
        ends = (after - days[-1]).days <= 7
        return ends and (how == "last" or (days[0] - begins).days < 7 and (how == "first" or step[-1] - step[0] + 1 == len(step)))
    first, end = period_of(begins, fine), period_of(after - timedelta(days=1), fine)
    return step[-1] == end if how == "last" else step[0] == first if how == "first" else step == list(range(first, end + 1))


def periods_in(span: Span, every: str) -> int:
    """How many periods of a series a length of time is. A year of weeks is 52 of them, which is the same weekday.

    :raises SpanError: Where it is no whole number of them, as a month of quarterly data.
    """
    if every == "week":
        count = span.count if span.unit == "w" else 52 * span.count if span.unit == "y" else span.count / 7 if span.unit == "d" else 0.5
    else:
        count = (span.months or 0.5) / MONTHS_IN[every]
    if count != int(count):
        fits = {"week": "'4w' or '1y'", "month": "'1mo', '1q' or '1y'", "quarter": "'1q' or '1y'", "year": "'1y'"}[every]
        raise SpanError(f"{str(span)!r} is no whole number of {every}s, and the series has one value a {every}. Write {fits}.")
    return int(count)


@dataclass(frozen=True)
class Series:
    """Numbers, one a row of their table, in order, and None where there is none; over dates, where its table has them.

    :param days: The date of each row; None of a table over anything else, where there is no length of time.
    :param known: How often it has a value, and None where its dates do not say. One that was worked out from another
        has it from there: a change has fewer values than what it is of.
    """

    days: Optional[Sequence[date]]
    values: Sequence[Optional[float]]
    known: Optional[str] = None

    @classmethod
    def of(cls, days: Optional[Sequence[date]], values: Sequence[Optional[float]]) -> Series:
        """A column of a table: how often it has a value is read from its dates."""
        return cls(days, values, None if days is None else frequency([day for day, one in zip(days, values) if one is not None]))

    def every(self) -> str:
        """How often it has a value. :raises SpanError: Where its dates do not say."""
        if self.known is not None:
            return self.known
        if self.days is None:
            raise SpanError("the chart is not over dates, so there is no length of time to go back. Dates that have a time of day are made dates in the script that writes the dataframe. Over anything else, write a number of values, such as 1.")
        few = sum(one is not None for one in self.values) < 2
        why = "it has fewer than two values" if few else "its dates are at no one step, such as one a day, a week, a month, a quarter or a year"
        raise SpanError(f"how often the series has a value cannot be told, so no length of time can be gone back in it: {why}.")

    def each(self, done: Callable[[float], Optional[float]]) -> Series:
        """Each of its values, worked out from itself."""
        return Series(self.days, [None if one is None else done(one) for one in self.values], self.known)

    def beside(self, other: Union[Series, float], done: Callable[[float, float], Optional[float]]) -> Series:
        """Each of its values with that of *other*: on the same date, or in the same month of two monthly ones, whichever day either is dated.

        :raises SpanError: Of two that do not have a value equally often: which month of a quarter was meant is not ours to say.
        """
        if not isinstance(other, Series):
            return self.each(lambda one: done(one, other))
        theirs = other.values
        if self.known is not None and other.known is not None:
            if self.known != other.known:
                often = [name for name, *_ in _APART]
                fine, coarse = sorted((self.known, other.known), key=often.index)
                raise SpanError(f"it puts a series with one value a {fine} together with one that has one a {coarse}. Say how the first becomes one a {coarse}, such as .{ADVERB[coarse]}('mean') or .{ADVERB[coarse]}('last').")
            if self.known != "day":
                assert self.days is not None
                held, _ = other._by_period(self.known)
                theirs = [held.get(period_of(day, self.known)) for day in self.days]
        return Series(self.days, [None if a is None or b is None else done(a, b) for a, b in zip(self.values, theirs)], self.known or other.known)

    def _count_of_values(self, count: int) -> None:
        """Refuse a number of values for data that are monthly or the like: with a month missing it would be another month.

        :raises SpanError: With the length of time to write.
        """
        if self.known not in (None, "day"):
            instead = Span(count, {"week": "w", "month": "mo", "quarter": "q", "year": "y"}[self.known or ""])
            raise SpanError(f"{count} is a number of values, which is read for daily data alone, and the series has one value a {self.known}. Write a length of time: '{instead}'.")

    def before(self, count: int = 1) -> Series:
        """The series *count* of its own values before: of daily data, the day before that has one."""
        self._count_of_values(count)
        held = [row for row, one in enumerate(self.values) if one is not None]
        result: list[Optional[float]] = [None] * len(self.values)
        for at, now in enumerate(held[count:]):
            on = [] if self.days is None or self.known is None else [self.days[row] for row in held[at:at + count + 1]]
            if not any(far(a, b) for a, b in zip(on, on[1:])):  # over a hole of months it is no change from a day to the next
                result[now] = self.values[held[at]]
        return Series(self.days, result, self.known)

    def one_before(self) -> Series:
        """The series one month before, of a monthly one; the value before, of a daily one."""
        return self.before() if self.known in (None, "day") else self.shift(Span(1, {"week": "w", "month": "mo", "quarter": "q", "year": "y"}[self.known or ""]))

    def over(self, count: int, done: Callable[[list], Optional[float]], least: int) -> Series:
        """What *done* makes of its last *count* values, up to and with each: the average of 200 days."""
        self._count_of_values(count)
        held = [row for row, one in enumerate(self.values) if one is not None]
        result: list[Optional[float]] = [None] * len(self.values)
        for at, row in enumerate(held):
            inside = [self.values[one] for one in held[max(0, at + 1 - count):at + 1]]
            result[row] = done(inside) if len(inside) >= least else None
        return Series(self.days, result, self.known)

    def so_far(self, done: Callable[[float, float], float]) -> Series:
        """Each of its values put together with all before it: a sum, or a product."""
        result: list[Optional[float]] = []
        total: Optional[float] = None
        for one in self.values:
            total = total if one is None else one if total is None else done(total, one)
            result.append(None if one is None else total)
        return Series(self.days, result, self.known)

    def holes(self) -> list[str]:
        """The months (weeks, quarters, years) between its first value and its last that have none, each by its first day. Of daily data those that are longer than a holiday (:func:`far`)."""
        if self.known is None or self.days is None:
            return []
        if self.known == "day":
            held = [day for day, one in zip(self.days, self.values) if one is not None]
            return [(a + timedelta(days=1)).isoformat() for a, b in zip(held, held[1:]) if far(a, b)]
        numbers = {period_of(day, self.known or "") for day, one in zip(self.days, self.values) if one is not None}
        return [first_day(one, self.known or "").isoformat() for one in range(min(numbers, default=0), max(numbers, default=0)) if one not in numbers]

    def less_often(self, every: str, how: str) -> Series:
        """One value a month of daily data, and so on down: its *how* (:data:`HOWS`), where the last value of that month is dated.

        A period that is not whole has none. The last one is whole once its
        last weekday has a value, or a later period has begun; the first, if
        no more than a holiday of it is missing. Of monthly data made
        quarterly, each of the three months is needed, or the last of them for
        ``last``.
        """
        fine = self.every()
        assert self.days is not None
        often = [name for name, *_ in _APART]
        if often.index(fine) >= often.index(every):
            raise SpanError(f"the series has one value a {fine} already." if fine == every else f"the series has one value a {fine}, and what it was in each {every} between is not known.")
        inside: dict[int, list[int]] = {}
        for row, (day, one) in enumerate(zip(self.days, self.values)):
            if one is not None:
                inside.setdefault(period_of(day, every), []).append(row)
        result: list[Optional[float]] = [None] * len(self.days)
        for number, rows in inside.items():
            if _whole([self.days[row] for row in rows], number, fine, every, how, first=number == min(inside), last=number == max(inside)):
                values = [self.values[row] for row in rows]
                result[rows[-1]] = HOWS[how](values)
        return Series(self.days, result, every)

    def _by_period(self, every: str) -> tuple[dict, dict]:
        """Of each period its value, and the row that a result for it stands in: that of its value, or its only row."""
        assert self.days is not None
        values: dict = {}
        rows: dict = {}
        several = set()
        for row, (day, one) in enumerate(zip(self.days, self.values)):
            number = period_of(day, every)
            if one is not None:
                values[number], rows[number] = one, row
            elif number not in values:
                if number in rows:
                    several.add(number)
                rows[number] = row
        # A month with several rows and a value in none, in a table that is daily: a result would stand on any of them
        return values, {number: row for number, row in rows.items() if number in values or number not in several}

    def shift(self, span: Span) -> Series:
        """The series as it was that long before. Daily: on that date, or the last day with a value in the :data:`REACH` before it.

        A daily one has it on the days that have a value, and after its last
        on those of the week that it had: none on a Saturday of a market's.
        """
        every = self.every()
        assert self.days is not None
        if every == "day":
            held = [(day, one) for day, one in zip(self.days, self.values) if one is not None]
            days = [day for day, _ in held]
            open_on, on = {day.weekday() for day in days}, set(days)
            return Series(self.days, [_last_by(span.before(day), days, held) if day in on or days and day > days[-1] and day.weekday() in open_on else None for day in self.days], every)
        back = periods_in(span, every)
        values, rows = self._by_period(every)
        result: list[Optional[float]] = [None] * len(self.days)
        for number, row in rows.items():
            result[row] = values.get(number - back)
        return Series(self.days, result, every)

    def rolling(self, span: Span, done: Callable[[list], Optional[float]], least: Optional[int] = None) -> Series:
        """What *done* makes of its values over that long, up to and with each date.

        None where one of its months is missing, or where more are than
        *least* allows. Daily, of the days that have a value, once the series
        has gone on for that long.
        """
        every = self.every()
        assert self.days is not None
        result: list[Optional[float]] = [None] * len(self.days)
        if every == "day":
            held = [(day, one) for day, one in zip(self.days, self.values) if one is not None]
            days = [day for day, _ in held]
            for row, (day, one) in enumerate(zip(self.days, self.values)):
                since = span.before(day)
                if one is None or least is None and (days[0] - since).days > REACH:
                    continue
                inside = [value for _, value in held[bisect_right(days, since):bisect_right(days, day)]]
                result[row] = done(inside) if len(inside) >= (least or 1) else None
            return Series(self.days, result, every)
        count = periods_in(span, every)
        if least is not None and least > count:
            raise SpanError(f"min_samples = {least} is more than the {count} {every}s of {str(span)!r}.")
        values, rows = self._by_period(every)
        for number, row in rows.items():
            inside = [values[one] for one in range(number - count + 1, number + 1) if one in values]
            if len(inside) >= (count if least is None else least):
                result[row] = done(inside)
        return Series(self.days, result, every)

    def at(self, said: str) -> float:
        """Its value in a month, a quarter or a year, or on a day: as ``2019-12``, ``2019-Q4``, ``2019`` or ``2019-12-31``.

        :raises SpanError: Where it has none then, or the words name more than one of its values.
        """
        every = self.every()
        assert self.days is not None
        found = _WHEN.fullmatch(said)
        try:
            if found is None:
                raise ValueError
            month = int(found["quarter"]) * 3 if found["quarter"] else int(found["month"] or 12)
            day = date(int(found["year"]), month, int(found["day"] or 1))
        except ValueError:
            raise SpanError(f"{said!r} is no date. Write '2019-12-31', '2019-12', '2019-Q4' or '2019'.") from None
        names = "day" if found["day"] else "month" if found["month"] else "quarter" if found["quarter"] else "year"
        order = [name for name, *_ in _APART]
        if order.index(names) > order.index("day" if every == "week" else every):
            held_in = [one for one, value in zip(self.days, self.values) if value is not None and period_of(one, names) == period_of(day, names)]
            there = held_in[-1].isoformat() if held_in and every in ("day", "week") else _last_in(day, names, every)
            raise SpanError(f"{said!r} is a {names}, and the series has one value a {every}. Name the {'day' if every in ('day', 'week') else every}: {there!r}.")
        held = [(one, value) for one, value in zip(self.days, self.values) if value is not None]
        if not held:
            raise SpanError("it has no value on any date.")
        if every == "day":
            value = dict(held).get(day)
            before = [one for one, _ in held if one < day]
            if value is None and before and day < held[-1][0]:
                raise SpanError(f"it has no value on {said}, and the last one before it is on {before[-1]}. Write '{before[-1]}'.")
        elif names == "day" and day not in dict(held) and every != "week":
            raise SpanError(f"the series has one value a {every}, and none is dated {said}. Write the {every}: {_as_period(day, every)!r}.")
        else:
            value = next((value for one, value in held if period_of(one, every) == period_of(day, every)), None)
        if value is None:
            raise SpanError(f"it has no value at {said}. Its values go from {held[0][0]} to {held[-1][0]}.")
        return value


_WHEN = re.compile(r"(?P<year>\d{4})(?:-Q(?P<quarter>[1-4])|-(?P<month>\d{2})(?:-(?P<day>\d{2}))?)?")


def _as_period(day: date, every: str) -> str:
    """A month, a quarter or a year as a formula names it: ``2019-12``, ``2019-Q4``, ``2019``."""
    return {"month": f"{day:%Y-%m}", "quarter": f"{day.year}-Q{(day.month + 2) // 3}"}.get(every, f"{day.year}")


def _last_in(day: date, names: str, every: str) -> str:
    """The last day of the month, quarter or year that *day* is in, or the last month or quarter of it, as an example to write."""
    end = first_day(period_of(day, names) + 1, names) - timedelta(days=1)
    return end.isoformat() if every in ("day", "week") else _as_period(end, every)


def _last_by(day: date, days: list, held: list) -> Optional[float]:
    at = bisect_right(days, day) - 1
    return held[at][1] if at >= 0 and (day - days[at]).days <= REACH else None
