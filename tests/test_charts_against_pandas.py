"""Random tables, each drawn by ChartBook and computed once more in pandas: the same points, breaks, axes and bands.

The tables are out of order, wide or long, with holes, and with dates and numbers of every type that a script writes. A seed
that fails is named in the test, and draws the same chart again.
"""

import math
import random
from decimal import Decimal

import pandas as pd
import polars as pl
import pytest

from chartbook import shown, textcharts
from tests import drawn_charts

DAY, INSTANT = pd.Timedelta(days=1), pd.Timedelta(microseconds=1)
#: How far apart the rows of a table are: pandas' rule, and its name for the period that each row is then alone in
STEPS = {"days": ("B", None), "weeks": ("W-WED", "W"), "months": ("MS", "M"), "month ends": ("ME", "M"), "quarter ends": ("QE", "Q"), "year ends": ("YE", "Y"), "times": ("5h", None), "numbers": (None, None)}
FORMULAS = {"gap": "a - b", "mean": "(a + b) / 2", "share": "100 * a / b", "mixed": "2 * c - a / 4"}
#: How a script may write its dates, and its numbers
DATES = {
    "a date": lambda at: pl.Series(at, dtype=pl.Date), "a time": lambda at: pl.Series(at, dtype=pl.Datetime("us")), "utc": lambda at: pl.Series(at, dtype=pl.Datetime("us")).dt.replace_time_zone("UTC"),
    "text": lambda at: pl.Series([f"{one:%Y-%m-%d}" for one in at]), "text without zeros": lambda at: pl.Series([f"{one.year}-{one.month}-{one.day}" for one in at]),
}
NUMBERS = {
    "float": lambda y: pl.Series(y, dtype=pl.Float64), "nan": lambda y: pl.Series([math.nan if one is None else one for one in y], dtype=pl.Float64), "single": lambda y: pl.Series(y, dtype=pl.Float32),
    "decimal": lambda y: pl.Series([None if one is None else Decimal(str(one)) for one in y], dtype=pl.Decimal(20, 3)),
}


class Chance:
    """One random chart: its entry, the frames that ChartBook is given, and the same table in pandas, in order."""

    def __init__(self, seed: int):
        r = self.random = random.Random(seed)
        self.step = r.choice(list(STEPS))
        self.bars, count = r.random() < 0.35, r.choice([2, 3, 5, 9, 16, 30])
        self.log = not self.bars and r.random() < 0.25
        rule, _ = STEPS[self.step]
        low = 0.5 if self.log or r.random() < 0.6 else -4
        at = pd.date_range("2022-11-07", periods=count, freq=rule) if rule else pd.Index(sorted(r.sample([one / 4 for one in range(-40, 200)], count)))
        self.at = at
        self.table = pd.DataFrame({key: [round(r.uniform(low, 6), 3) for _ in at] for key in "abc"}, index=at)
        holes = r.choice([0, 0.15, 0.5])
        self.table = self.table.mask(pd.DataFrame({key: [r.random() < holes and not (self.bars and row < 2) for row in range(count)] for key in "abc"}, index=at))
        keys = r.sample("abc", r.choice([1, 2, 3])) + ([r.choice([one for one in FORMULAS if one != "share" or low > 0])] if r.random() < 0.5 else [])
        self.right = keys.pop() if len(keys) > 1 and not (self.bars or self.log) and r.random() < 0.5 else None
        said = {key: FORMULAS.get(key, {"column": key}) for key in [*keys, *([self.right] if self.right else [])]}
        self.entry = {"y": {key: one for key, one in said.items() if key != self.right}, **({"y2": {self.right: said[self.right]}} if self.right else {})}
        self.entry |= ({"type": "bar"} if self.bars else {}) | ({"y_scale": "log"} if self.log else {})
        self.frame = self._long({one for key in said for one in FORMULAS.get(key, key) if one in "abc"}) if r.random() < 0.3 else self._wide()
        self.lines = {key: (self.table.eval(FORMULAS[key]) if key in FORMULAS else self.table[key]) for key in said}
        self.bands = [band for band in (self._band(number) for number in range(r.choice([0, 1, 2]))) if band]

    def _along(self, at: list) -> pl.Series:
        if self.step == "numbers":
            return pl.Series([float(one) for one in at])
        return DATES["a time" if self.step == "times" else self.random.choice(list(DATES))]([one.to_pydatetime() for one in at])

    def _numbers(self, values) -> pl.Series:
        return NUMBERS[self.random.choice(list(NUMBERS))]([None if pd.isna(one) else one for one in values])

    def _wide(self) -> pl.DataFrame:
        rows = self.table.iloc[self.random.sample(range(len(self.table)), len(self.table))]
        return pl.DataFrame({"x": self._along(list(rows.index)), **{key: self._numbers(rows[key]) for key in "cab"}})

    def _long(self, wanted: set) -> pl.DataFrame:
        """A row for each number that is there, so that a row is there only where one of those that are drawn is."""
        self.entry["pivot"] = {"on": "who", "values": "value"}
        rows = [(at, key, one) for key in "abc" for at, one in self.table[key].dropna().items()]
        self.random.shuffle(rows)
        self.table = self.table.dropna(how="all", subset=sorted(wanted))
        who = pl.Series([key for _, key, _ in rows], dtype=self.random.choice([pl.String, pl.Categorical]))
        return pl.DataFrame({"x": self._along([at for at, _, _ in rows]), "who": who, "value": self._numbers([one for _, _, one in rows])})

    def _band(self, number: int):
        """An interval as the entry has it, and as pandas reads it: its two ends, None for one that is open."""
        r, at = self.random, self.at
        if r.random() < 0.3:
            low = r.uniform(0.3, 5)
            ends = (round(low, 2), round(low + r.uniform(0.2, 6), 2))
            return {"label": f"S{number}", "y": list(ends)}, "y", ends, None
        wide = (at[-1] - at[0]) or (1 if self.step == "numbers" else DAY)
        begins, ends = sorted([at[0] + wide * r.uniform(-0.4, 1.2), at[0] + wide * r.uniform(-0.4, 1.4)])
        if self.step == "numbers":
            written = read = [round(begins, 2), round(ends, 2) + 0.01]
        elif r.random() < 0.5:
            written = [f"{begins:%Y-%m}", f"{ends:%Y-%m}"]
            read = [pd.Period(written[0]).start_time, pd.Period(written[1]).end_time.normalize()]
        else:
            written = [f"{begins:%Y-%m-%d}", f"{ends + DAY:%Y-%m-%d}"]
            read = [begins.normalize(), (ends + DAY).normalize()]
        if self.step == "times":  # the last day is meant whole
            read = [read[0], read[1] + DAY - INSTANT]
        if r.random() < 0.2:
            written, read = [written[0], None], [read[0], None]
        if r.random() < 0.5:
            return {"label": f"S{number}", "x": [written[0], "" if written[1] is None else written[1]]}, "x", read, None
        name = f"dataframe/s{number}"
        frame = pl.DataFrame({"start": [written[0]], "end": [written[1]]}, schema_overrides={"end": pl.Float64 if self.step == "numbers" else pl.String})
        return {"label": f"S{number}", "data": name, "start": "start", "end": "end"}, "x", read, (name, frame)

    def figure(self) -> dict:
        raw = {"charts": {"c": {"name": "C", "data": "dataframe/d", **self.entry, **({"shade": [one for one, *_ in self.bands]} if self.bands else {})}}}
        textcharts.expand(raw)
        frames = {name: (frame, {}) for *_, given in self.bands if given for name, frame in [given]}
        return textcharts.make_figure("c", raw["charts"]["c"], self.frame, {"date_col": "x"}, shade_frames=frames)

    def place(self, at: object):
        return float(at) if self.step == "numbers" else pd.Timestamp(at)

    def breaks(self, line: pd.Series):
        """After which points a line is broken; None where its dates do not say how often it has one."""
        held, period = line.dropna().index, STEPS[self.step][1]
        if len(held) == 1:
            return set()
        if self.step == "days":
            apart = pd.Series(held[1:] - held[:-1]) / DAY
            return {a for a, days in zip(held, apart) if days > 11} if apart.median() <= 4 else None
        if period:
            number = [one.ordinal for one in held.to_period(period)]
            apart = [b - a for a, b in zip(number, number[1:])]
            return {a for a, one in zip(held, apart) if one > 1} if sorted(apart)[(len(apart) - 1) // 2] == 1 else None
        rows = list(line.index)
        found = {a for a, b in zip(held, held[1:]) if rows.index(b) - rows.index(a) > 1}
        return set() if len(found) == len(held) - 1 else found

    def drawn_over(self) -> tuple:
        """From where to where there is something to see: the points of lines, and the whole place of each bar."""
        held = sorted({at for line in self.lines.values() for at in line.dropna().index})
        first, last = held[0], held[-1]
        period = STEPS[self.step][1]
        if self.bars and period in ("M", "Q", "Y"):
            return first.to_period(period).start_time, (last.to_period(period) + 1).start_time
        half = min(b - a for a, b in zip(held, held[1:])) / 2 if self.bars else 0 * (last - first)
        return first - half, last + half


def _same(one: object, other: object) -> bool:
    return abs(one - other) <= 2 * INSTANT if isinstance(one, pd.Timestamp) else math.isclose(one, other, rel_tol=1e-9, abs_tol=1e-9)


def _same_bands(chance: Chance, layout: dict, along: tuple) -> bool:
    """Whether the bands that are seen are those of pandas, cut off at the ends of both axes."""
    wanted, (low, high), (from_, until) = [], textcharts.ends_of(layout["yaxis"]), chance.drawn_over()
    for number, (_, way, (begins, ends), given) in enumerate(chance.bands):
        if given and (begins >= until or ends is not None and ends <= from_):
            continue  # a dataframe may have the recessions of two centuries: those beside the chart's data are left out of it
        first, last = along if way == "x" else (low, high)
        ends = last if ends is None else ends
        if min(ends, last) > max(begins, first):
            wanted.append((f"S{number}", max(begins, first), min(ends, last)))
    found = [
        (one["name"], *((chance.place(one["x0"]), chance.place(one["x1"])) if one["xref"] == "x" else (one["y0"], one["y1"])))
        for one in layout["shapes"] if one["type"] == "rect" and one.get("visible") is not False
    ]
    assert all(one.get("showlegend") for one in layout["shapes"] if one["type"] == "rect" and one.get("visible") is not False)
    return len(found) == len(wanted) and all(a[0] == b[0] and _same(a[1], b[1]) and _same(a[2], b[2]) for a, b in zip(found, wanted))


def _holds_the_points_of_pandas(chance: Chance, figure: dict) -> None:
    layout, traces = figure["layout"], {one["meta"]["series"]: one for one in figure["data"] if "series" in one["meta"]}
    dots = {one["meta"]["dots_of"]: {chance.place(at) for at in one["x"]} for one in figure["data"] if "dots_of" in one["meta"]}
    assert list(traces) == list(chance.lines)
    for key, line in chance.lines.items():
        trace, held = traces[key], line.dropna()
        x = [chance.place(at) for at in trace["x"]]
        assert all(a < b for a, b in zip(x, x[1:])), key
        points = {at: one for at, one in zip(x, trace["y"]) if one is not None}
        assert list(points) == list(held.index) and all(map(_same, points.values(), held)), key
        if chance.bars:
            assert trace.get("xperiod") == {"M": "M1", "Q": "M3", "Y": "M12"}.get(STEPS[chance.step][1])
            continue
        broken, places = chance.breaks(line), list(points)
        if broken is None:
            continue
        assert {max(one for one in places if one < at) for at, y in zip(x, trace["y"]) if y is None} == broken, key
        alone = {at for before, at in zip([None, *places], places) if (before is None or before in broken) and (at in broken or at == places[-1])}
        assert dots.get(key, set()) == (alone if len(places) > 1 else set()), key


def _has_all_on_its_axes(chance: Chance, layout: dict, first: object, last: object) -> None:
    for key, line in chance.lines.items():
        low, high = textcharts.ends_of(layout["yaxis2" if key == chance.right else "yaxis"])
        assert all(low - 1e-9 <= one <= high + 1e-9 for one in line[(line.index >= first) & (line.index <= last)].dropna()), key
        assert not chance.bars or low <= 0 <= high


@pytest.mark.parametrize("seed", range(80))
def test_a_chart_is_what_pandas_makes_of_its_table(seed):
    chance = Chance(seed)
    held = sorted({at for line in chance.lines.values() for at in line.dropna().index})
    if any(line.dropna().empty or chance.log and min(line.dropna()) <= 0 for line in chance.lines.values()):
        with pytest.raises(textcharts.TextChartError, match="has no value to draw|has no row where|takes positive values alone"):
            chance.figure()
        return
    figure = chance.figure()
    _holds_the_points_of_pandas(chance, figure)
    _has_all_on_its_axes(chance, figure["layout"], held[0], held[-1])
    assert _same_bands(chance, figure["layout"], chance.drawn_over())
    assert drawn_charts.unlike(drawn_charts.page_says(figure), drawn_charts.pdf_says(figure)) == {}

    # And as a claim shows it: from one of its points to another, or from long before the first to long after the last
    wide = held[-1] - held[0]
    first, last = sorted(chance.random.choices(held, k=2)) if chance.random.random() < 0.7 else (held[0] - wide, held[-1] + wide)
    if first == last:
        return
    figure = shown.limited(figure, {"x_range": "..".join(str(one) if chance.step == "numbers" else one.isoformat() for one in (first, last))})
    begins, ends = map(chance.place, figure["layout"]["xaxis"]["range"])
    assert chance.bars or (_same(begins, first) and _same(ends, last))
    _has_all_on_its_axes(chance, figure["layout"], first, last)
    assert _same_bands(chance, figure["layout"], (begins, ends))
    assert drawn_charts.unlike(drawn_charts.page_says(figure), drawn_charts.pdf_says(figure)) == {}
