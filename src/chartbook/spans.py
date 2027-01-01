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
import re
import statistics
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

#: How often a series has a value, and how many months one period of it is
MONTHS_IN = {"month": 1, "quarter": 3, "year": 12}
#: The days between two values, as they mostly are, of each frequency
_APART = (("day", 1, 4), ("week", 5, 9), ("month", 26, 35), ("quarter", 80, 100), ("year", 350, 380))
#: Of daily data, how many days before the date asked for its last value may be: over a weekend with holidays, and no further
REACH = 6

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
    numbers = [period_of(day, found) for day in days]
    return found if len(set(numbers)) == len(numbers) else None


def period_of(day: date, every: str) -> int:
    """The number of the period that a day is in: two that follow each other are one apart. A week begins on a Monday."""
    if every == "day":
        return day.toordinal()
    if every == "week":
        return (day.toordinal() - 1) // 7
    return (day.year * 12 + day.month - 1) // MONTHS_IN[every]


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
    """Numbers on dates, one a row of their table, in order; None where there is none."""

    days: Sequence[date]
    values: Sequence[Optional[float]]

    def every(self) -> str:
        """How often it has a value. :raises SpanError: Where its dates do not say."""
        held = [day for day, one in zip(self.days, self.values) if one is not None]
        found = frequency(held)
        if found is None:
            why = "it has fewer than two values" if len(held) < 2 else "its dates are at no one step: not one a day, a week, a month, a quarter or a year"
            raise SpanError(f"how often the series has a value cannot be told, so no length of time can be gone back in it: {why}.")
        return found

    def _by_period(self, every: str) -> tuple[dict, dict]:
        """Of each period its value, and the row that a result for it stands in: that of its value, or its only row."""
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
        """The series as it was that long before. Daily: on that date, or the last day with a value in the :data:`REACH` before it."""
        every = self.every()
        if every == "day":
            held = [(day, one) for day, one in zip(self.days, self.values) if one is not None]
            days = [day for day, _ in held]
            return Series(self.days, [_last_by(span.before(day), days, held) for day in self.days])
        back = periods_in(span, every)
        values, rows = self._by_period(every)
        result: list[Optional[float]] = [None] * len(self.days)
        for number, row in rows.items():
            result[row] = values.get(number - back)
        return Series(self.days, result)

    def rolling(self, span: Span, total: bool = False) -> Series:
        """Its mean over that long, up to and with each date, or its sum (*total*): none where a period of it is missing, or the series had not begun."""
        every = self.every()
        result: list[Optional[float]] = [None] * len(self.days)
        if every == "day":
            held = [(day, one) for day, one in zip(self.days, self.values) if one is not None]
            days = [day for day, _ in held]
            for row, (day, one) in enumerate(zip(self.days, self.values)):
                since = span.before(day)
                if one is None or (days[0] - since).days > REACH:
                    continue
                inside = [value for _, value in held[bisect_right(days, since):bisect_right(days, day)]]
                result[row] = sum(inside) / (1 if total else len(inside))
            return Series(self.days, result)
        count = periods_in(span, every)
        values, rows = self._by_period(every)
        for number, row in rows.items():
            inside = [values[one] for one in range(number - count + 1, number + 1) if one in values]
            if len(inside) == count:
                result[row] = sum(inside) / (1 if total else count)
        return Series(self.days, result)


def _last_by(day: date, days: list, held: list) -> Optional[float]:
    at = bisect_right(days, day) - 1
    return held[at][1] if at >= 0 and (day - days[at]).days <= REACH else None
