"""A chart written as a few lines of ``chartbook.toml``, which ChartBook draws.

::

    [charts.yields]
    name = "Treasury yields"
    caption = "Daily, constant maturity."
    data = "dataframe/treasury_yields"
    y = ["dgs10", "dgs2"]

A line may be a formula (``y.slope = "dgs10 - dgs2"``, :mod:`chartbook.formulas`),
``y2`` is drawn by a second axis on the right, and ``type = "bar"`` draws
``y`` as bars.

It is drawn twice from one figure: a Plotly page for the site, and a PDF for
a paper (``\\cbchart``, ``\\cbfigure``), both under ``_output/charts``. What
reads a manifest sees an ordinary chart with a ``path``, a ``preview_path``
and its dataframe in ``depends_on`` (:func:`expand`), so locks, snapshots,
reviews and lineage treat it as any other.

The page holds each point with the key of its line, so the points of a chart
in a snapshot, or of another pipeline's pinned chart, are read from the chart
and not from data that may have moved on since (:func:`points`).
"""

from __future__ import annotations

import calendar
import io
import json
import logging
import math
import re
import textwrap
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional, Union

from chartbook import chartstyle, formulas, units
from chartbook.spans import MONTHS_IN, Series, far, first_day, frequency, period_of

#: Where the charts are drawn, in the pipeline's folder
DRAWN_IN = "./_output/charts"
#: The most lines one chart has: the colours that are told apart
MOST_LINES = chartstyle.COLORS
#: What a line's key is made of: what an address takes (:mod:`chartbook.refs`)
_KEY = re.compile(r"[A-Za-z0-9._-]+")
#: What a line's table may say
_LINE_KEYS = ("label", "column", "formula", "unit")
#: Fields that only a chart written as text has
SPEC_KEYS = ("data", "x", "y", "y2", "type")
#: How ``y`` is drawn. What ``y2`` names is drawn as lines
TYPES = ("line", "bar")
#: What the numbers of a vertical axis are apart by
SCALES = ("linear", "log")
#: What a legend says after the name of a line that is read on the right
ON_THE_RIGHT = " (right axis)"

_UNIT_WORDS = {"pct": "Percent", "pp": "Percentage points", "bps": "Basis points", "decimal": "Fraction (0.01 = 1 percent)", "ratio": "Ratio", "count": "", "yr": "Years", "mo": "Months", "wk": "Weeks", "day": "Days"}
_SCALE_WORDS = {"k": "Thousands", "M": "Millions", "B": "Billions", "T": "Trillions"}
_PERIOD_WORDS = {"yr": "year", "qtr": "quarter", "mo": "month", "wk": "week", "day": "day"}


class TextChartError(ValueError):
    """What is wrong with a chart written as text, or with the data it names. Of several charts, *drawn* are those that were drawn all the same."""

    drawn: Sequence[Drawn] = ()


class DataNotThereError(TextChartError):
    """The data of a chart are not on this computer, or not built yet: nothing is wrong with the chart."""


@dataclass(frozen=True)
class Line:
    """One line of a chart, or one set of bars: its key (``#key/2026-12-31``), the series or column it is, or the formula, and the name its chart gives it."""

    key: str
    column: str
    label: Optional[str] = None
    formula: Optional[str] = None
    unit: Optional[str] = None
    right: bool = False


@dataclass(frozen=True)
class Spec:
    """What the entry of a chart says to draw."""

    data: str
    lines: tuple[Line, ...]
    x: Optional[str] = None
    type: str = "line"
    log: bool = False
    shade: Optional[str] = None
    #: Of a table with a row for each firm or country: the rows that each name stands for, and the column that the numbers of each are in
    pick: Optional[Mapping[str, Mapping[str, Any]]] = None
    values: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Drawn:
    """One chart as it was drawn: its two files, and which of them were written anew."""

    name: str
    html: Path
    pdf: Path
    written: list[Path] = field(default_factory=list)


def is_text(entry: object) -> bool:
    """Whether a chart's entry is one that ChartBook draws: it says what to draw (``y``, ``y2``) or of which dataframe (``data``)."""
    return isinstance(entry, Mapping) and ("y" in entry or "y2" in entry or isinstance(entry.get("data"), str))


#: Fields that somebody may try on a chart written as text, each with what to do
_A_NOTE = "What stands under a chart is its `caption`. Write it there."
_ITS_LIMITS = "A chart is drawn whole, and a claim or a note shows a part of it: under the claim, `shown_by` with these limits."
_A_LABEL = 'A label belongs to a line: y.dgs10 = { label = "10-year" }.'
_ITS_AXIS = 'An axis says the unit of its series, which the dataframe declares: series.dgs10 = { name = "10-year", unit = "pct" }.'
_A_LOOK = "Charts written as text have one look. For another, draw the chart with a script."
_PICKED = 'pick.italy = { country = "Italy" }'
_A_PICK = f"Of a table with a row for each country or firm, name the rows of each: {_PICKED}."
_A_SHADE = 'What is shaded is a column that is 1 there and 0 elsewhere: shade = "usrec".'
_ROWS = "A chart is drawn of every row. Make a dataframe of the rows you want in the build, and name that one."
_NOT_READ = {
    "kind": 'How a chart is drawn is its `type`: write type = "bar", or nothing for lines.',
    "title": "The title of a chart is its `name`. Write it there.",
    "subtitle": _A_NOTE, "note": _A_NOTE, "notes": _A_NOTE,
    "sources": "The line of sources is made from the `sources` of its dataframes. To write the whole line yourself, use `sources_line`.",
    "x_range": _ITS_LIMITS, "y_range": _ITS_LIMITS, "y2_range": _ITS_LIMITS,
    "y3": "A chart has two vertical axes, `y` and `y2`. Make two charts.",
    "y2_scale": 'The axis on the left can be a log one, y_scale = "log", in a chart without `y2`.',
    "log": 'For a log axis, write y_scale = "log". For the log of a series, y.short_key = "gdp.log()".', "scale": 'For a log axis, write y_scale = "log".',
    "recessions": _A_SHADE, "shading": _A_SHADE, "shaded": _A_SHADE,
    **{key: 'For a log axis, write y_scale = "log".' for key in ("log_y", "logy", "ylog", "yscale")},
    **{key: _ITS_LIMITS for key in ("start", "end", "from", "to", "since", "until", "range", "xlim", "ylim", "x_lim", "y_lim", "x_min", "x_max", "y_min", "y_max", "xmin", "xmax", "ymin", "ymax")},
    "by": _A_PICK, "hue": _A_PICK, "color_by": _A_PICK, "legend": "The legend names the lines by their labels: y.dgs10 = { label = \"10-year\" }.",
    "label": _A_LABEL, "labels": _A_LABEL, "formula": 'A formula belongs to a line: y.slope = "dgs10 - dgs2".',
    "unit": _ITS_AXIS, "xlabel": _ITS_AXIS, "ylabel": _ITS_AXIS, "x_label": _ITS_AXIS, "y_label": _ITS_AXIS, "y2_label": _ITS_AXIS,
    "color": _A_LOOK, "colors": _A_LOOK, "style": _A_LOOK, "width": _A_LOOK, "height": _A_LOOK,
    "filter": _ROWS, "where": _ROWS, "query": _ROWS,
    "lines": _A_PICK, "group": _A_PICK, "group_by": _A_PICK, "picks": _A_PICK, "entity": _A_PICK, "values": "The column of the numbers is `value`, beside `pick`.",
}


def paths_of(name: str) -> tuple[str, str]:
    """The page and the PDF a chart is drawn in, as a manifest would declare them."""
    return f"{DRAWN_IN}/{name}.html", f"{DRAWN_IN}/{name}.pdf"


def expand(raw_manifest: dict) -> None:
    """Give each chart written as text the fields every chart has: where its files are, and the dataframe it is made from.

    Nothing is refused here: this is run on whatever is read, a snapshot's
    manifest too, and :func:`read_spec` says what is wrong as a manifest is
    loaded. A ``path`` the entry gives itself is left, for that to refuse.
    """
    charts = raw_manifest.get("charts")
    if not isinstance(charts, dict):
        return
    for name, entry in charts.items():
        if not isinstance(name, str) or not is_text(entry):
            continue
        html, pdf = paths_of(name)
        entry.setdefault("path", html)
        entry.setdefault("preview_path", pdf)
        data = entry.get("data")
        if not isinstance(data, str) or not data.strip():
            continue
        declared = entry.get("depends_on", [])
        if isinstance(declared, list) and data not in declared:
            entry["depends_on"] = [data, *declared]


def read_spec(name: str, entry: Mapping[str, Any]) -> Spec:
    """What a chart's entry says to draw. :raises TextChartError: Naming the field that is wrong, and what to write."""
    from chartbook.refs import parse_asset_ref

    example = 'data = "dataframe/treasury_yields"\ny = ["dgs10", "dgs2"]'
    data, given = entry.get("data"), entry.get("y")
    for key, mine in zip(("path", "preview_path"), paths_of(name)):
        if entry.get(key) != mine:
            raise TextChartError(
                f"ChartBook draws this chart, at {mine}, so it has no `{key}` of its own. "
                f"Remove `{key}`; or, if a script draws the chart, remove `y` and `data`, or give them other names: they are what ChartBook draws a chart from."
            )
    if isinstance(data, list):
        raise TextChartError('`data` is a list, and a chart is drawn of one dataframe. Write data = "dataframe/<name>".')
    if not isinstance(data, str) or not data.strip():
        raise TextChartError(f"`y` says what to draw, and `data` of which dataframe is missing. Write both:\n{example}")
    if given is None:
        other = next((key for key in entry if key != "y2" and key.casefold().startswith("y")), None)
        if other is not None:
            raise TextChartError(f"`{other}` is not read. What a chart draws is its `y`: y = [\"dgs10\", \"dgs2\"].")
        raise TextChartError("`data` names a dataframe, and `y`, what to draw of it, is missing" + (" (`y2` is what is read on the right beside it)" if "y2" in entry else "") + f". Write both:\n{example}")
    try:
        ref = parse_asset_ref(data, require_kind=True)
    except ValueError:
        meant = f'data = "dataframe/{data}"' if _KEY.fullmatch(data) else 'data = "dataframe/treasury_yields", the name that chartbook.toml gives it'
        raise TextChartError(f"`data` names a dataframe by its kind and its name, and {data!r} does not. Write {meant}.") from None
    if ref.kind != "dataframe" or ref.part is not None:
        raise TextChartError(f'data = "{data}" is not a dataframe. Write data = "dataframe/<name>".')
    lines = _read_lines("y", given) + ([replace(one, right=True) for one in _read_lines("y2", entry["y2"])] if "y2" in entry else [])
    if len(lines) > MOST_LINES:
        raise TextChartError(f"The chart has {len(lines)} lines, and a chart has at most {MOST_LINES}, whose colours can be told apart. Make two charts.")
    twice = next((one.key for one in lines if sum(other.key == one.key for other in lines) > 1), None)
    if twice is not None:
        raise TextChartError(f"`y` and `y2` both have {twice!r}, and a line is on one axis.")
    drawn_as = entry.get("type", "line")
    if drawn_as not in TYPES:
        raise TextChartError(f"type = {drawn_as if not isinstance(drawn_as, str) else chr(34) + drawn_as + chr(34)} is not one that ChartBook draws. It is one of: {', '.join(TYPES)}. For another, draw the chart with a script.")
    x = entry.get("x")
    if x is not None and (not isinstance(x, str) or not x.strip()):
        raise TextChartError('`x` is the name of one column, such as x = "date".')
    scale, shade = entry.get("y_scale", "linear"), entry.get("shade")
    if scale not in SCALES:
        raise TextChartError(f'`y_scale` is "log", or "linear", which it is without it. {scale!r} is neither.')
    if scale == "log" and drawn_as == "bar":
        raise TextChartError('y_scale = "log" is for lines: a bar stands on 0, which a log axis never reaches.')
    if scale == "log" and "y2" in entry:
        raise TextChartError('A chart with a log axis has no `y2`: the numbers of the two would not stand at the same lines. Make two charts, or draw the log of the series: y.short_key = "gdp.log()".')
    if shade is not None and (not isinstance(shade, str) or not shade.strip()):
        raise TextChartError('`shade` is the name of one column, which is 1 where the chart is shaded and 0 elsewhere, such as shade = "usrec".')
    for key, why in _NOT_READ.items():
        if key in entry:
            raise TextChartError(f"`{key}` is not read. {why}")
    for key in ("caption", "sources_line"):
        check_text(key, entry.get(key))
    picks = _read_picks(entry)
    for line in lines:
        if line.unit and not line.formula and not picks:
            raise TextChartError(f"{'y2' if line.right else 'y'}.{line.key} has a `unit`, which is for a formula, or for a `pick`. What a series is in is said where the dataframe is declared: series.{line.column}.unit")
    return Spec(data=data, lines=tuple(lines), x=x, type=drawn_as, log=scale == "log", shade=shade, **picks)


def _read_picks(entry: Mapping[str, Any]) -> dict[str, Any]:
    """The rows that ``pick`` names, and the column of ``value``."""
    pick, value = entry.get("pick"), entry.get("value")
    if pick is None and value is None:
        return {}
    if pick is None:
        raise TextChartError(f'`value` is the column of the numbers that `pick` picks, and there is no `pick`. Write {_PICKED}, or remove `value`.')
    if not isinstance(pick, Mapping) or not pick or not all(isinstance(one, Mapping) and one for one in pick.values()):
        raise TextChartError(f"`pick` names the rows of each series by their columns, such as {_PICKED}.")
    # The column of a pick's numbers, where its own are in another than the others'
    values = {name: rows.get("value", value) for name, rows in pick.items()}
    if not all(isinstance(one, str) and one.strip() for one in values.values()):
        raise TextChartError('`pick` says which rows, and `value`, the column that their numbers are in, is missing: value = "y". Where they are in several columns, each pick has its own: pick.ours = { country = "Italy", value = "spread" }.')
    pick = {name: {column: one for column, one in rows.items() if column != "value"} for name, rows in pick.items()}
    for name, rows in pick.items():
        if not rows:
            raise TextChartError(f"pick.{name} names a `value` and no rows, such as {_PICKED}.")
        if not re.fullmatch(r"[^\W\d]\w*", str(name)):
            raise TextChartError(f"pick.{name}: a formula has this name, so it takes letters, digits and '_', and begins with a letter.")
        for column, one in rows.items():
            if not isinstance(one, (str, int, float, date)):
                raise TextChartError(f"pick.{name}: {column} is one text, number or date, such as {_PICKED}.")
    return {"pick": pick, "values": values}


def check_text(key: str, value: object) -> None:
    """Refuse a ``caption`` or a ``sources_line`` that is no text. An empty ``sources_line`` is refused: a chart's sources are never left out without a word."""
    if value is None:
        return
    if not isinstance(value, str):
        raise TextChartError(f"`{key}` is text, in quotes.")
    if key == "sources_line" and not value.strip():
        raise TextChartError("`sources_line` is empty. Write the whole line, or remove it, and ChartBook makes it from the dataframes' `sources`.")


def _read_lines(axis: str, given: object) -> list[Line]:
    """The lines that ``y`` or ``y2`` names."""
    listed = f'`{axis}` is a list of series, such as {axis} = ["dgs10", "dgs2"].'
    if isinstance(given, str):
        if re.fullmatch(r"[\w.-]+", given):
            raise TextChartError(f'{axis} = "{given}" is one word, and `{axis}` is a list. Write {axis} = ["{given}"].')
        raise TextChartError(f'A formula has a short key, by which its points are cited. Write {axis}.short_key = "{given}"')
    if isinstance(given, list):
        if not all(isinstance(one, str) for one in given):
            raise TextChartError(listed)
        if len(set(given)) < len(given):
            raise TextChartError(f"`{axis}` names {next(one for one in given if given.count(one) > 1)!r} twice.")
        lines = [Line(one, one) for one in given]
    elif isinstance(given, Mapping):
        lines = [_read_line(axis, str(key), said) for key, said in given.items()]
    else:
        raise TextChartError(listed)
    if not lines:
        raise TextChartError(f"`{axis}` is empty: name at least one series to draw" + (", or remove it." if axis == "y2" else "."))
    for line in lines:
        if not _KEY.fullmatch(line.key) or line.key in (".", ".."):
            is_formula = isinstance(given, list) and re.search(r"[-+*/(]", line.key)
            raise TextChartError(
                f"{line.key!r} cannot be part of an address (#{line.key}/2026-12-31), which takes letters, digits, '.', '_' and '-'. Give the line a short key: "
                + (f'{axis}.short_key = "{line.key}"' if is_formula else f'{axis}.short_key = {{ column = "{line.column}" }}')
            )
    return lines


def _read_line(axis: str, key: str, said: object) -> Line:
    if isinstance(said, str):
        said = {"column" if re.fullmatch(r"\w+", said) else "formula": said}
    at = f"{axis}.{key}"
    if not isinstance(said, Mapping):
        raise TextChartError(f'{at} takes a series, a formula or a table, such as {at} = "dgs10 - dgs2" or {at} = {{ label = "10-year" }}.')
    other = sorted(set(said) - set(_LINE_KEYS))
    if other:
        raise TextChartError(f"{at} has {other[0]!r}, which is not read. A line takes: {', '.join(_LINE_KEYS)}.")
    for one in _LINE_KEYS:
        if one in said and (not isinstance(said[one], str) or not said[one].strip()):
            raise TextChartError(f"{at}: `{one}` is text, in quotes.")
    formula = said.get("formula")
    if formula is None:
        return Line(key, said.get("column", key), said.get("label"), unit=said.get("unit"))
    if "column" in said:
        raise TextChartError(f"{at} has a `column` and a `formula`, and a line is one of the two.")
    try:
        formulas.parse(formula)
    except formulas.FormulaError as error:
        raise TextChartError(f'{at} = "{formula}" is read as a formula, and {error} If it is the name of a column, write {at} = {{ column = "{formula}" }}') from None
    return Line(key, key, said.get("label"), formula, said.get("unit"))


# ---------------------------------------------------------------------------
# The figure
# ---------------------------------------------------------------------------

#: A call that draws a figure: ``Plotly.newPlot(`` and the id of the element, in quotes. Plotly's own
#: bundle, which ``write_html`` puts in the file by default, holds ``Plotly.newPlot(`` with no quote after it
NEW_PLOT = re.compile(r"Plotly\.newPlot\(\s*[\"']")
#: The call after it that gives an animation its frames, to where they begin: plotly.py puts this id in single quotes
_ADD_FRAMES = re.compile(r"""Plotly\.addFrames\(\s*(?:"[^"]*"|'[^']*')\s*,""")


def figure_from_html(html: str) -> Optional[dict]:
    """The figure (``data``, ``layout``, and the ``frames`` of an animation) a Plotly HTML file draws; None if there is none, or it cannot be read.

    The file is anyone's who can write to a store, in a catalog: whatever it
    holds, this returns a figure whose traces are objects, or None.
    """
    decoder = json.JSONDecoder()

    def value(i):
        while html[i].isspace():
            i += 1
        found, i = decoder.raw_decode(html, i)
        while html[i].isspace():
            i += 1
        return found, i + 1  # past the comma

    for match in NEW_PLOT.finditer(html):
        try:
            _, i = value(match.end() - 1)  # the element's id
            data, i = value(i)
            layout, i = value(i)
        except (ValueError, IndexError, RecursionError):
            continue
        if isinstance(data, list) and isinstance(layout, dict) and all(isinstance(t, dict) for t in data):
            figure = {"data": data, "layout": layout}
            added, after = _ADD_FRAMES.search(html, i), NEW_PLOT.search(html, i)
            if added is not None and (after is None or added.start() < after.start()):
                try:
                    frames, _ = value(added.end())
                except (ValueError, IndexError, RecursionError):
                    frames = None
                if isinstance(frames, list) and frames and all(
                    isinstance(frame, dict) and isinstance(frame.get("data", []), list) and all(isinstance(t, dict) for t in frame.get("data", [])) for frame in frames
                ):
                    figure["frames"] = frames
            return figure
    return None


def unit_words(unit: Optional[str]) -> str:
    """A unit as the title of an axis: ``pct`` is Percent, ``USD:B`` is Billions of USD. One of someone's own stays as it is written."""
    if not unit:
        return ""
    if unit == "ratio":
        return _UNIT_WORDS[unit]
    try:
        spec = units.parse_unit(unit)
    except units.UnitError:
        return unit
    if spec.custom:
        return f"{unit[0].upper()}{unit[1:]}" if unit in ("index", formulas.LOG) else unit
    base = spec.canonical.split("/", 1)[0]
    if spec.currency:
        scale = _SCALE_WORDS.get(base.partition(":")[2])
        words = f"{scale} of {spec.currency}" if scale else spec.currency
    else:
        words = _UNIT_WORDS.get(base, base)
    if not spec.period:
        return words
    return f"{words or 'Number'} per {_PERIOD_WORDS.get(spec.period, spec.period)}"


def _x_values(column, name: str, data: str, *, bars: bool = False) -> list:
    """The values along the axis: an ISO date, a number, or the name that a bar stands over."""
    import polars as pl

    if isinstance(column.dtype, (pl.Categorical, pl.Enum)):
        column = column.cast(pl.String)
    if column.dtype == pl.String:
        for pattern in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%.f", "%Y-%m-%d %H:%M:%S%.f"):
            read = column.str.strptime(pl.Date if pattern == "%Y-%m-%d" else pl.Datetime, pattern, strict=False)
            if read.null_count() == 0:
                column = read
                break
        else:
            if bars:
                return column.to_list()
            raise TextChartError(f'{name!r} of {data} is text, and not a date such as 2026-12-31: a line is drawn over dates or numbers. For a bar over each name, write type = "bar".')
    if column.dtype == pl.Date:
        return [one.isoformat() for one in column.to_list()]
    if isinstance(column.dtype, pl.Datetime):
        moments = [one.replace(tzinfo=None) for one in column.to_list()]
        if all(one.hour == one.minute == one.second == one.microsecond == 0 for one in moments):
            return [one.date().isoformat() for one in moments]
        return [one.isoformat() for one in moments]
    if column.dtype.is_integer():
        return column.to_list()
    if column.dtype.is_numeric():
        # Without the noise of binary arithmetic (0.1 + 0.2), which would be in the address of the point
        found = [units._without_noise(one) for one in _numbers(column)]
        if all(one is not None for one in found):
            return found
    raise TextChartError(f"{name!r} of {data} is {column.dtype}: a chart is drawn over dates or numbers.")


def _numbers(column) -> list:
    """A column's numbers, with None for one that is missing; of a 32-bit one, the shortest number that is the same."""
    import polars as pl

    if column.dtype == pl.Float32:
        column = column.cast(pl.String).cast(pl.Float64)
    elif not column.dtype.is_integer():
        column = column.cast(pl.Float64)
    return [None if one is None or (isinstance(one, float) and math.isnan(one)) else one for one in column.to_list()]


def _line_through(x: list, y: list, days: Optional[list[date]]) -> tuple[list, list]:
    """A line's points, without the empty ends. A gap stays a gap, and a holiday is none.

    A row that is empty says the same as a row that is not there. So a daily
    line goes on over a few days without a value, as it does over a weekend,
    and a monthly one among daily rows from month to month; where a month has
    no value, or ten days in a row, the line is broken, and an empty place is
    put there if the table has none.
    """
    held = [i for i, one in enumerate(y) if one is not None]
    if not held:
        return [], []
    every = None if days is None else frequency([days[i] for i in held])
    if days is None or every is None:
        if len(held) > 1 and all(b - a > 1 for a, b in zip(held, held[1:])):  # of some other step than the table's: no line could be seen of it otherwise
            return [x[i] for i in held], [y[i] for i in held]
        return x[held[0]:held[-1] + 1], y[held[0]:held[-1] + 1]
    kept_x, kept_y = [x[held[0]]], [y[held[0]]]
    slower = _slower([days[i] for i in held]) if every == "day" else set()
    for at, (a, b) in enumerate(zip(held, held[1:])):
        whole = not far(days[a], days[b]) or at in slower if every == "day" else period_of(days[b], every) - period_of(days[a], every) <= 1
        if not whole:  # one empty place is enough to break it
            between = days[a] + timedelta(days=1) if every == "day" else first_day(period_of(days[a], every) + 1, every)
            kept_x.append(x[a + 1] if b - a > 1 else between.isoformat() if isinstance(x[a], str) else between.year)
            kept_y.append(None)
        kept_x.append(x[b])
        kept_y.append(y[b])
    return kept_x, kept_y


def _slower(days: list[date]) -> set[int]:
    """Which steps of a daily series are of a part with fewer values, and no holes in it: one a month until 1999, say, or a quarter or a year. Six in a row at least."""
    found: set[int] = set()
    apart = [(b - a).days for a, b in zip(days, days[1:])]
    begun = 0
    for at in range(len(apart) + 1):
        if at < len(apart) and far(days[at], days[at + 1]):
            continue
        part = apart[begun:at]
        every = frequency(days[begun:at + 1]) if len(part) >= 6 else None
        if every in MONTHS_IN:
            found |= {i for i in range(begun, at) if period_of(days[i + 1], every) - period_of(days[i], every) == 1}
        begun = at + 1
    return found


def _few_decimals(line: Line, y: list) -> dict:
    """What a number of a formula has under the pointer: 2.867 and not 2.866949324, which nobody measured. A column's has all that it was given."""
    largest = max((abs(one) for one in y if one is not None), default=0)
    if not line.formula or not largest:
        return {}
    return {"yhoverformat": f",.{min(max(0, 4 - math.floor(math.log10(largest))), 12)}~f"}


def _lone(y: list) -> list[int]:
    """Where a value has a gap on both sides, or an end: a line passes through none of these, so each is drawn as a dot."""
    beside = [None, *y, None]
    return [i for i, one in enumerate(y) if one is not None and beside[i] is None and beside[i + 2] is None]


def make_figure(name: str, entry: Mapping[str, Any], frame, dataframe: Mapping[str, Any]) -> dict:
    """The Plotly figure of a chart.

    :param frame: The dataframe, lazy or not; the columns drawn are all that is read.
    :param dataframe: The dataframe's entry: its ``date_col``, and the name and the unit of each of its ``series``.
    """

    import polars as pl

    from chartbook.formats import _this_column

    spec = read_spec(name, entry)
    frame = frame.lazy()
    schema = frame.collect_schema()
    series = dataframe.get("series") if isinstance(dataframe.get("series"), Mapping) else {}
    x_name = spec.x or dataframe.get("date_col")
    if not x_name:
        raise TextChartError(f'{spec.data} names no date_col. Give it one, such as date_col = "date", or give the chart `x`, the column along its axis.')

    wanted = {line.key: formulas.names(formulas.parse(line.formula)) if line.formula else [line.column] for line in spec.lines}
    if spec.pick is not None:
        frame, series = _picked(spec, frame, series, x_name, list(dict.fromkeys(one for named in wanted.values() for one in named)))
        schema = frame.collect_schema()

    def column_of(said: str) -> tuple[str, Mapping[str, Any]]:
        table = series.get(said)
        if isinstance(table, Mapping):
            return str(table.get("column", said)), table
        return said, next((one for one in series.values() if isinstance(one, Mapping) and one.get("column") == said), {})

    found = {said: column_of(said) for said in dict.fromkeys(one for named in wanted.values() for one in named)}
    for said, column in ((x_name, x_name), *((said, column) for said, (column, _) in found.items())):
        if column not in schema:
            raise TextChartError(_no_such_column(spec, said, column, list(schema), series, wanted))
    shade = None if spec.shade is None else column_of(spec.shade)
    if shade is not None and shade[0] not in schema:
        raise TextChartError("`shade`: " + _no_such_column(spec, str(spec.shade), shade[0], list(schema), series, wanted))
    rows = frame.select(list(dict.fromkeys([x_name, *(column for column, _ in found.values()), *([shade[0]] if shade else [])]))).collect().drop_nulls(x_name)
    if rows.is_empty():
        raise TextChartError(f"{spec.data} has no rows to draw.")
    bars = spec.type == "bar"
    x = _x_values(rows[x_name], x_name, spec.data, bars=bars)
    named = rows[x_name].dtype in (pl.String, pl.Categorical, pl.Enum) and not _dated(x)
    if not named:  # bars over names stand in the order of the rows, which the script chose
        rows = rows.sort(_this_column(x_name))
        x = _x_values(rows[x_name], x_name, spec.data, bars=bars)
    elif any(line.right for line in spec.lines):
        raise TextChartError(f"`y2` is drawn as lines, and {x_name!r} of {spec.data} has names and not dates or numbers, over which there is no line. Make two charts.")
    _refuse_two_rows_at_one_place(spec, rows[x_name], x_name, x, named)
    numbers_of: dict = {}
    for said, (column, _) in found.items():
        if not rows[column].dtype.is_numeric():
            raise TextChartError(f"{column!r} of {spec.data} is {rows[column].dtype}, and a {spec.type} is drawn of numbers. Write it as numbers in the script that writes the dataframe, or name another column.")
        numbers_of[said] = _numbers(rows[column])
        endless = next((at for at, one in zip(x, numbers_of[said]) if isinstance(one, float) and math.isinf(one)), None)
        if endless is not None:
            raise TextChartError(f"{column!r} of {spec.data} is infinite where {x_name} is {endless}, which cannot be drawn. Leave that row empty in the script that writes the dataframe.")
    stored = {said: _canonical(table.get("unit")) for said, (_, table) in found.items()}
    days = _days(x)
    traces, unit_of = [], {}
    for number, line in enumerate(spec.lines):
        y = _computed(name, line, numbers_of, days, stored) if line.formula else numbers_of[line.column]
        what = f"{line.key!r}, {line.formula}, of {spec.data}" if line.formula else f"{found[line.column][0]!r} of {spec.data}"
        endless = next((at for at, one in zip(x, y) if isinstance(one, float) and math.isinf(one)), None)
        if endless is not None:
            why = "is infinite" if not line.formula else "divides by zero" if "/" in line.formula else "has no number, or one that is too large,"
            raise TextChartError(f"{what} {why} where {x_name} is {endless}, which cannot be drawn." + (" Leave that row empty in the script that writes the dataframe." if line.formula else ""))
        as_bars = bars and not line.right
        if spec.log and (below := sum(one is not None and one <= 0 for one in y)):
            warnings.warn(f"chart/{name}: {line.key!r} has no place on a log axis where it is zero or below: {below} gap{'s' if below > 1 else ''} in the line.", stacklevel=2)
            y = [None if one is None or one <= 0 else one for one in y]
        kept_x, kept_y = [list(one) for one in zip(*((at, one) for at, one in zip(x, y) if one is not None))] or [[], []] if as_bars else _line_through(x, y, days)
        if not kept_y:
            raise TextChartError(f"{what} has no value to draw." + (" A log axis has no place for a value that is zero or below." if spec.log else "") + (" No row has all of its series." if line.formula and len(wanted[line.key]) > 1 else ""))
        unit_of[line.key] = _unit_of(line, stored)[0]
        declared = None if line.formula else found[line.column][1].get("name")
        if line.formula:
            declared = formulas.words(formulas.parse(line.formula), lambda said: str(found[said][1].get("name") or said), daily=days is not None and all(Series.of(days, numbers_of[said]).known == "day" for said in wanted[line.key]))
        label = (line.label or (declared if isinstance(declared, str) else None) or line.column) + (ON_THE_RIGHT if line.right else "")
        meta = {"series": line.key, **({"unit": unit_of[line.key]} if unit_of[line.key] else {})}
        if as_bars:
            traces.append({"type": "bar", "name": label, "x": kept_x, "y": kept_y, "marker": {"color": chartstyle.DEFAULT.colors[number]}, "hovertemplate": "%{x}: %{y}", "meta": meta, **_few_decimals(line, kept_y)})
            continue
        lone = _lone(kept_y) if len(kept_y) > 1 else []
        traces.append({
            "type": "scatter", "mode": "lines+markers" if lone else "lines" if len(kept_y) > 1 else "markers", "name": label, "x": kept_x, "y": kept_y,
            "line": {"color": chartstyle.DEFAULT.colors[number], "width": 2},
            **({"marker": {"size": [6 if i in lone else 0 for i in range(len(kept_y))]}} if lone else {}),
            **({"cliponaxis": False} if lone or len(kept_y) == 1 else {}),  # a dot at the top of an axis is seen whole
            "meta": meta, **_few_decimals(line, kept_y), **({"hovertemplate": "%{x}: %{y}"} if bars else {}), **({"yaxis": "y2"} if line.right else {}),
        })
    # Of the bars, and not of the table's rows: one a month may be made of daily ones
    stand = [at for at in x if at in {one for trace in traces if trace["type"] == "bar" for one in trace["x"]}] if bars else []
    period = {"xperiod": months, "xperiodalignment": "middle"} if bars and (months := _period(stand)) else {}
    for trace in traces:
        trace.update(period)
    title = entry.get("name")
    heading = textwrap.wrap(title if isinstance(title, str) else name, 80) or [name]  # Plotly cuts off what is wider than the page
    kind = "category" if named else "date" if _dated(x) else "linear"
    places = sorted(set(x)) if kind == "date" else []
    every = None if days is None or bars or kind != "date" else frequency(sorted(set(days)))
    grid = {"automargin": True, "gridcolor": _RULE, "gridwidth": 1, "zerolinecolor": "#6b7280", "linecolor": "#9aa1ab", "tickfont": {"color": _PALE}}
    upright = {
        # As many decimals on each of its numbers, and under the pointer as many as the value has
        "tickformatstops": [
            *({"dtickrange": [float(f"0.99e-{places}"), float(f"5.1e-{places}")], "value": f",.{places}f"} for places in range(12, 0, -1)), {"dtickrange": [0.99, None], "value": ",.0f"},
        ],
        "hoverformat": ",.10~r",
    }
    sides = [[line for line in spec.lines if line.right is right] for right in (False, True)]
    seen = [([one for trace in traces if trace.get("yaxis", "y") == side for one in trace["y"] if one is not None], bars and side == "y") for side, lines in zip(("y", "y2"), sides) if lines]
    ends = [log_ends(seen[0][0])] if spec.log else even_axes(seen)
    shaded = [] if shade is None else _shaded(spec, shade, rows[shade[0]], x, days, named, stand, [] if bars else [at for trace in traces for at in (trace["x"][0], trace["x"][-1])])
    only = spec.lines[0]
    # Of a lone formula that ChartBook has words for too: "Percent" over the axis does not say from when to when
    worded = only.formula is not None and traces[0]["name"] not in (only.key, *(str(table.get("name") or said) for said, (_, table) in found.items()))
    legend = len(traces) > 1 or only.label is not None or bool(shaded) or worded
    left, right = (_axis_title(lines, unit_of, found, one_more=bool(sides[1])) if lines else None for lines in sides)
    return {
        "data": traces,
        "layout": {
            "title": {"text": "<br>".join(heading), "x": 0, "xref": "paper", "font": {"size": 17}},
            "xaxis": {
                **grid, "zeroline": False, "type": kind, "showgrid": False, **({"title": {"text": _words_of_x(x_name, column_of(x_name)[1])}} if kind == "linear" else {}),
                # Each bar over the middle of its month or quarter, with the name of that under it: one dated the 31st stood nearer to the next
                **({"ticklabelmode": "period"} if period else {}),
                **({"tickformatstops": [{"dtickrange": [None, "M11"], "value": "Q%q\n%Y"}, {"dtickrange": ["M12", None], "value": "%Y"}]} if period.get("xperiod") == "M3" else {}),
                # Of a daily date the whole day, which the axis is too long to have; a lone one has no axis but itself
                **({"hoverformat": {"month": "%b %Y", "quarter": "Q%q %Y", "year": "%Y"}.get(str(every), "%b %-d, %Y") + (" %H:%M" if "T" in places[0] else "")} if places and not period else {"hoverformat": {"M1": "%b %Y", "M3": "Q%q %Y", "M12": "%Y"}[period["xperiod"]]} if period else {}),
                **({"tickmode": "array", "tickvals": places, "ticktext": [places[0].replace("T", " ")]} if len(places) == 1 else {}),
                **({"tickmode": "array", "tickvals": x, "ticktext": [str(one) for one in x]} if kind == "linear" and _few_whole_numbers(x) else {}),
                **({"categoryorder": "array", "categoryarray": x} if named else {}),
            },
            "yaxis": {**grid, **(_LOG_AXIS if spec.log else upright), **vertical(ends[0], log=spec.log)},
            # `tickmode`: of its own, or Plotly puts its ticks beside the left axis', at 358 and 199
            **({"yaxis2": {**grid, **upright, **vertical(ends[1]), "zeroline": False, "overlaying": "y", "side": "right", "showgrid": False, "tickmode": "auto"}} if right is not None else {}),
            # What each axis is in, level over it, where it is read before the numbers are
            "shapes": [*line_at_the_top(ends[0], log=spec.log), *shaded],
            "annotations": [
                {"name": f"unit of {axis}", "text": text, "xref": "paper", "yref": "paper", "x": at, "xanchor": anchor, "y": 1, "yanchor": "bottom", "yshift": 7, "showarrow": False, "font": {"size": 12, "color": _PALE}}
                for axis, text, at, anchor in (("yaxis", left, 0, "left"), ("yaxis2", right, 1, "right")) if text
            ],
            # Of bars, the one under the pointer: a click on it is for its own address
            "hoverlabel": {"namelength": -1},
            "hovermode": "closest" if bars else "x unified", "showlegend": legend,
            **({"barmode": "group", "bargap": _gap(len(x if named else stand), named), "bargroupgap": 0.06} if bars else {}),
            "legend": {"orientation": "h", "x": 0, "y": 1.07, "yanchor": "bottom"},
            "margin": {"l": 50, "r": 50 if right is not None else 20, "t": (115 if legend else 85) + 22 * (len(heading) - 1), "b": 45},
            "paper_bgcolor": "#ffffff", "plot_bgcolor": "#ffffff", "font": {"family": "Inter, system-ui, sans-serif", "color": _INK},
            "meta": {"chartbook": "text"},
        },
    }


def _as_typed(one: object) -> str:
    """A value as ``chartbook.toml`` has it: a text in quotes, a number or a date without."""
    return f'"{one}"' if isinstance(one, str) else str(one).lower() if isinstance(one, bool) else str(one)


def _picked(spec: Spec, frame, series: Mapping[str, Any], x_name: str, wanted: list[str]) -> tuple[Any, dict]:
    """A table with a row for each country or firm as one with a column for each that the chart names, and what those columns are called and are in."""
    import difflib

    import polars as pl

    from chartbook.formats import _this_column

    assert spec.pick is not None
    schema, columns = frame.collect_schema(), list(frame.collect_schema())

    def value_of(name: str) -> tuple[str, Mapping[str, Any]]:
        """The column of a pick's numbers, and what its dataframe says of it."""
        said = spec.values[name]
        declared = series.get(said)
        if isinstance(declared, Mapping):
            return str(declared.get("column", said)), declared
        return said, next((one for one in series.values() if isinstance(one, Mapping) and one.get("column") == said), {})

    unpicked = next((one for one in wanted if one not in spec.pick), None)
    if unpicked is not None:
        near = difflib.get_close_matches(unpicked, list(spec.pick), n=1)
        raise TextChartError(f"{unpicked!r} is none of the chart's picks, which are what it can draw: {', '.join(spec.pick)}." + (f" Did you mean {near[0]!r}?" if near else f" Pick its rows: pick.{unpicked} = {{ ... }}."))
    shade = None if spec.shade is None else str(series[spec.shade].get("column", spec.shade)) if isinstance(series.get(spec.shade), Mapping) else spec.shade
    keys = list(dict.fromkeys(column for name in wanted for column in spec.pick[name]))
    values = list(dict.fromkeys(value_of(name)[0] for name in wanted))
    for where, column in (("its `x`", x_name), *(("`value`", one) for one in values), *(("`pick`", one) for one in keys), *([("`shade`", shade)] if shade else [])):
        if column not in schema:
            near = difflib.get_close_matches(column, columns, n=1)
            raise TextChartError(f"{where}: {spec.data} has no column {column!r}." + (f" Did you mean {near[0]!r}?" if near else "") + f" Its columns: {', '.join(columns[:12])}" + (", ..." if len(columns) > 12 else "."))
    rows = frame.select(list(dict.fromkeys([x_name, *values, *keys, *([shade] if shade else [])]))).collect().drop_nulls(x_name)
    table, named = None, {}
    along = series.get(x_name) if isinstance(series.get(x_name), Mapping) else next((one for one in series.values() if isinstance(one, Mapping) and one.get("column") == x_name), None)
    if along is not None and x_name not in spec.pick:
        named[x_name] = {**along, "column": x_name}
    for name in wanted:
        mine = rows
        value, about = value_of(name)
        for column, one in spec.pick[name].items():
            held = mine[column]
            if isinstance(held.dtype, (pl.Categorical, pl.Enum)):
                held = held.cast(pl.String)
            if isinstance(held.dtype, pl.Datetime) and isinstance(one, date) and not isinstance(one, datetime):
                held = held.dt.date()  # as pandas writes a date
            if (held.dtype == pl.String) != isinstance(one, str) or isinstance(one, bool) != (held.dtype == pl.Boolean) or isinstance(one, date) != held.dtype.is_temporal():
                shown = held.drop_nulls().head(1).to_list()
                raise TextChartError(f"pick.{name}: {column!r} of {spec.data} is {held.dtype}" + (f", such as {_as_typed(shown[0])}" if shown else "") + f", and {_as_typed(one)} is not.")
            try:
                found = mine.filter(held == one)
            except Exception:  # noqa: BLE001 - a number that the column's type cannot hold is in none of its rows
                found = mine.clear()
            if found.is_empty():
                others = sorted(str(other) for other in held.unique().drop_nulls().to_list())
                near = difflib.get_close_matches(str(one), others, n=1, cutoff=0.5)
                raise TextChartError(f"pick.{name}: {spec.data} has no row where {column} is {_as_typed(one)}" + (" and the others are as it says" if mine is not rows else "") + "." + (f" Did you mean {near[0]!r}?" if near else f" It has {', '.join(others)}." if len(others) <= 8 else ""))
            mine = found
        twice = mine.filter(mine[x_name].is_duplicated())
        if not twice.is_empty():
            # Of what tells rows apart: no number that is measured, and no index that pandas kept
            differs = [column for column in columns if column not in (x_name, *values, *spec.pick[name]) and not schema[column].is_float() and not column.startswith("__index_level_") and frame.select(_this_column(column).n_unique()).collect().item() > 1]
            more = f" More columns tell its rows apart: name one of them too, of {', '.join(differs[:8])}." if differs else ""
            raise TextChartError(f"pick.{name} has more than one row where {x_name} is {str(twice[x_name][0]).removesuffix(' 00:00:00')}, and a {spec.type} has one value there.{more}")
        mine = mine.select(_this_column(x_name), _this_column(value).alias(f"{name} (pick)"))
        table = mine if table is None else table.join(mine, on=x_name, how="full", coalesce=True, maintain_order="left_right")
        label = ", ".join(str(one) for one in spec.pick[name].values())
        if len(values) > 1:  # two columns of the same rows: each with its own name
            label += f", {about.get('name') or value}"
        # Rows of one column may be rates and volumes: then the line says what its own are in, and the column nothing
        unit = next((line.unit for line in spec.lines if line.unit and not line.formula and line.column == name), about.get("unit"))
        if about.get("unit") and _canonical(unit) != _canonical(about["unit"]):
            raise TextChartError(f"The line of {name!r} says unit = \"{unit}\", and {value!r} of {spec.data} is declared in {about['unit']}. If its rows are in several units, remove the unit where the dataframe is declared, and say it on each line.")
        named[name] = {"name": label, "column": f"{name} (pick)", **({"unit": unit} if unit else {})}
    assert table is not None
    if shade:
        behind = rows.select(_this_column(x_name), _this_column(shade)).drop_nulls().unique()
        if behind[x_name].is_duplicated().any():
            raise TextChartError(f"`shade`: {shade!r} of {spec.data} is 1 in one row and 0 in another of the same {x_name}, and a chart is shaded for all of its lines.")
        as_it_is = series.get(spec.shade)
        table = table.join(behind.rename({shade: f"{shade} (shade)"}), on=x_name, how="left", maintain_order="left")
        named[str(spec.shade)] = {"name": shade, **(as_it_is if isinstance(as_it_is, Mapping) else {}), "column": f"{shade} (shade)"}
    return table.lazy(), named


def _shaded(spec: Spec, shade: tuple[str, Mapping[str, Any]], column, x: list, days: Optional[list[date]], named: bool, stand: list, ends: list) -> list[dict]:
    """The times at which a column is 1, as Plotly's shapes, of which the first is named in the legend.

    A month is shaded from its first day to its last, on whichever day it is
    dated. With *ends*, those of the lines, nothing is shaded past them. Bars
    that are not of a month or the like are shaded by the whole bar, *stand*
    being where they are.
    """
    name, table = shade
    if named:
        raise TextChartError(f"`shade` is for a chart over dates or numbers, and {spec.data} has names along the axis.")
    values = column.to_list() if str(column.dtype) == "Boolean" else _numbers(column) if column.dtype.is_numeric() else None
    other = None if values is None else next((one for one in values if one not in (None, 0, 1)), None)
    if values is None or other is not None:
        raise TextChartError(f"`shade`: {name!r} of {spec.data} is {column.dtype if values is None else f'{other} in one row'}, and a column to shade by is 1 where the chart is shaded and 0 elsewhere.")
    told = [(at, None if days is None else days[i], bool(one)) for i, (at, one) in enumerate(zip(x, values)) if one is not None]
    every = None if days is None or not isinstance(x[0], str) else frequency([day for _, day, _ in told if day is not None])

    half: Any = None
    if len(stand) > 1 and _period(stand) is None:
        places = [datetime.fromisoformat(one) for one in stand] if isinstance(stand[0], str) else stand
        half = min(b - a for a, b in zip(places, places[1:])) / 2

    def beside(at: Any, by: Any) -> Any:
        return (datetime.fromisoformat(at) + by).isoformat() if isinstance(at, str) else at + by

    def begins(i: int) -> Any:
        at, day, _ = told[i]
        if half is not None:
            return beside(at, -half)
        if every in (None, "day") or day is None:
            return at
        return first_day(period_of(day, every), every).isoformat()

    def after(i: int) -> Any:
        at, day, _ = told[i]
        if half is not None:
            return beside(at, half)
        if every in (None, "day") or day is None:
            return told[i + 1][0] if i + 1 < len(told) else at
        return first_day(period_of(day, every) + 1, every).isoformat()

    spans: list[list] = []
    for i, (_, _, on) in enumerate(told):
        if on and i and told[i - 1][2]:
            spans[-1][1] = after(i)
        elif on:
            spans.append([begins(i), after(i)])
    if ends:
        low, high = min(ends), max(ends)
        spans = [[max(a, low), min(b, high)] for a, b in spans if a < high and b > low]
    said = table.get("name")
    label = said if isinstance(said, str) and said.strip() else name
    return [
        {"name": label, "type": "rect", "xref": "x", "x0": a, "x1": b, "yref": "paper", "y0": 0, "y1": 1, "layer": "below", "line": {"width": 0}, "fillcolor": SHADE, "showlegend": not number, "legendgroup": "shade"}
        for number, (a, b) in enumerate(spans) if a < b
    ]


def even_axes(sides: list[tuple[list, bool]]) -> list[list]:
    """Where each vertical axis begins and ends: on ticks, of 1, 2 or 5 and their tens, and with as many steps on the left as on the right, so that both have their numbers at the same lines.

    :param sides: Of each axis the values that are seen on it, and whether they are bars, which stand on 0.
    """
    spans = []
    for values, bars in sides:
        values = values or [0, 1]
        low, high = min([*values, 0] if bars else values), max([*values, 0] if bars else values)
        if high - low <= 1e-9 * max(abs(low), abs(high)):  # one value: room around it
            room = abs(high) * 0.05 or 1
            low, high = low - (0 if bars and high >= 0 else room), high + (0 if bars and high < 0 else room)
        spans.append((low, high))

    def on_ticks(low: float, high: float, most: int) -> tuple[float, float, float]:
        """The axis of the least step that needs no more than *most* of them: its step, and its ends as steps from 0."""
        tens = math.floor(math.log10((high - low) / most))
        for step in (of * 10.0 ** power for power in range(tens, tens + 3) for of in (1, 2, 5)):
            first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
            if last - first <= most:
                return step, first, last
        raise AssertionError("a step of a hundred times the span is enough")  # pragma: no cover

    if len(spans) == 1:
        found = [on_ticks(*spans[0], MOST_STEPS)]
    else:
        def wasted(steps: int) -> float:
            return sum(steps * on_ticks(low, high, steps)[0] / (high - low) for low, high in spans)

        steps = min(range(FEWEST_STEPS, MOST_STEPS + 1), key=wasted)
        found = []
        for (low, high), (_, bars) in zip(spans, sides):
            step, first, last = on_ticks(low, high, steps)
            # The steps it has to spare are half above and half below it, and not past 0, which its values do not pass
            spare = steps - (last - first)
            first -= spare if last <= 0 else min(spare // 2, first) if first >= 0 else spare // 2
            found.append((step, first, first + steps))
    return [[float(f"{first * step:.12g}"), float(f"{last * step:.12g}")] for step, first, last in found]


#: What a log axis has in place of even decimals: its ticks are 0.5, 1, 2
_LOG_AXIS = {"type": "log", "tickmode": "array", "tickformat": ",.12~r", "hoverformat": ",.10~r"}
#: What a part of a chart is shaded with: under the grid, and under the lines
SHADE = "#dbe0e6"
#: How many steps a vertical axis has from its foot to its top
FEWEST_STEPS, MOST_STEPS = 4, 7


def steps_of(ends: list) -> Optional[tuple[int, float]]:
    """How many steps an axis of :func:`even_axes` has, and of what; None for one whose ends are on no ticks, which somebody chose."""
    low, high = ends
    for power in range(math.floor(math.log10(high - low)) - 1, math.floor(math.log10(high - low)) + 1):
        for of in (1, 2, 5):
            step = of * 10.0 ** power
            count = (high - low) / step
            if 1 <= round(count) <= MOST_STEPS and all(abs(end / step - round(end / step)) < 1e-6 for end in ends):
                return round(count), step
    return None


def _log_ticks(low: float, high: float) -> list[float]:
    """The ticks of a log axis that reaches from *low* or a little under it to *high* or a little over: 1, 2, 5, 10; or of an index that went from 80 to 120, even steps, and of a long way, powers of ten."""
    if high / low <= 4:
        (begins, ends), = even_axes([([low, high], False)])
        steps = steps_of([begins, ends])
        if begins > 0 and steps is not None and ends / begins <= 4:  # or the same question of these ends would have another answer
            return [float(f"{begins + i * steps[1]:.12g}") for i in range(steps[0] + 1)]
    first, last = math.floor(math.log10(low) + 1e-9), math.ceil(math.log10(high) - 1e-9)
    every = [float(f"{of}e{power}") for power in range(first, last + 1) for of in (1, 2, 5)]
    under, over = max(one for one in every if one <= low * (1 + 1e-9)), min(one for one in every if one >= high * (1 - 1e-9))
    within = [one for one in every if under <= one <= over]
    if len(within) <= MOST_STEPS + 1:
        return within
    apart = math.ceil((last - first) / MOST_STEPS)
    return [float(f"1e{power}") for power in range(first, first + apart * math.ceil((last - first) / apart) + 1, apart)]


def log_ends(values: list) -> list[float]:
    """Where a log axis of these values, all above zero, begins and ends: on ticks."""
    low, high = min(values), max(values)
    if high - low <= 1e-9 * high:  # one value: room around it
        low, high = low / 1.1, high * 1.1
    ticks = _log_ticks(low, high)
    return [ticks[0], ticks[-1]]


def log_ticks(ends: list) -> list[float]:
    """The ticks of a log axis that begins and ends at *ends*, which somebody may have chosen: three at least, by which a log axis is known for one."""
    low, high = ends
    found = [one for one in _log_ticks(low, high) if low * (1 - 1e-9) <= one <= high * (1 + 1e-9)]
    power = math.floor(math.log10(high - low)) + 1
    while len(found) < 3:
        for of in (5, 2, 1):
            step = of * 10.0 ** (power - 1)
            found = [float(f"{at * step:.12g}") for at in range(max(1, math.ceil(low / step - 1e-9)), math.floor(high / step + 1e-9) + 1)]
            if len(found) >= 3:
                break
        power -= 1
    return found


def is_log(layout: Mapping[str, Any]) -> bool:
    """Whether the left axis of a figure is a log one."""
    return (layout.get("yaxis") or {}).get("type") == "log"


def ends_of(axis: Mapping[str, Any]) -> list[float]:
    """Where a vertical axis begins and ends, in its own numbers: Plotly has the powers of ten of a log one."""
    return [float(f"{10 ** one:.12g}") for one in axis["range"]] if axis.get("type") == "log" else axis["range"]


def vertical(ends: list, *, log: bool = False) -> dict:
    """What an axis that begins and ends at *ends* says of itself to Plotly: its ticks, and a line at 0 where it goes past it."""
    if log:
        return {"range": [math.log10(one) for one in ends], "tickvals": log_ticks(ends), "zeroline": False}
    steps = steps_of(ends)
    # One more than there are: Plotly takes the next step above an nth of the axis
    return {"range": ends, "nticks": steps[0] + 1 if steps else 6, "zeroline": ends[0] < 0 < ends[1]}


def line_at_the_top(ends: list, *, log: bool = False) -> list[dict]:
    """The grid's line at the top tick of the left axis, as a shape: Plotly leaves out the one at an axis' very end, and its number would stand beside nothing. Not seen where no number stands there."""
    there = math.isclose((log_ticks(ends) or [0])[-1], ends[1]) if log else steps_of(ends) is not None
    # Twice as wide as the others: the half of it that is over the chart is cut off
    return [{"name": "top", "type": "line", "xref": "paper", "x0": 0, "x1": 1, "yref": "y", "y0": ends[1], "y1": ends[1], "visible": there, "layer": "below", "line": {"color": _RULE if ends[1] else "#6b7280", "width": 2}}]


def unit_over(layout: Mapping[str, Any], axis: str) -> str:
    """What the vertical axis is in, which stands level over it; "" for none."""
    return next((str(one.get("text") or "") for one in layout.get("annotations") or [] if isinstance(one, Mapping) and one.get("name") == f"unit of {axis}"), "")


def _period(x: list) -> Optional[str]:
    """Of bars over dates, one in each month, quarter or year: which, as Plotly names it (``M1``, ``M3``, ``M12``). None for any others."""
    if not _dated(x) or len(x) < 2 or any("T" in one for one in x):
        return None
    for months in (12, 3, 1):
        at = [(int(one[:4]) * 12 + int(one[5:7]) - 1) // months for one in x]
        apart = [b - a for a, b in zip(at, at[1:])]
        if min(apart) == 1 and len(set(at)) == len(at):
            return f"M{months}"
    return None


def middle_of(at: date, period: Optional[str]) -> datetime:
    """Where a bar of a month, a quarter or a year stands: in the middle of it."""
    if not period:
        return datetime(at.year, at.month, at.day)
    months = int(period[1:])
    first = (at.year * 12 + at.month - 1) // months * months
    begins, ends = (datetime(one // 12, one % 12 + 1, 1) for one in (first, first + months))
    return begins + (ends - begins) / 2


def _few_whole_numbers(x: list) -> bool:
    """Whether each place along the axis has room for its own number: years 2003 to 2010, which Plotly and matplotlib number 2003.5 too."""
    return len(x) <= 12 and all(float(one).is_integer() for one in x)


def _words_of_x(x_name: str, series: Mapping[str, Any]) -> str:
    """What stands under an axis of numbers: the name and the unit of its column, or the column."""
    name, unit = series.get("name"), _canonical(series.get("unit"))
    words = unit_words(unit) if unit else ""
    return (name if isinstance(name, str) and name.strip() else x_name) + (f" ({words[0].lower()}{words[1:]})" if words else "")


def _dated(x: list) -> bool:
    return all(isinstance(one, str) and re.match(r"\d{4}-\d{2}-\d{2}(T|$)", one) is not None for one in x)


def _canonical(unit: object) -> Optional[str]:
    """A unit as it is written once. ``ratio`` stays itself: to a claim it is ``decimal``, and here a price over earnings is no rate."""
    if isinstance(unit, str) and unit.strip() == "ratio":
        return "ratio"
    return units.parse_unit(unit).canonical if isinstance(unit, str) and unit.strip() else None


def _no_such_column(spec: Spec, said: str, column: str, columns: list, series: Mapping[str, Any], wanted: Mapping[str, list]) -> str:
    """That the dataframe has no such column, with what was probably meant."""
    import difflib

    whole = next((line for line in spec.lines if line.formula in columns and said in wanted[line.key]), None)
    if whole is not None:  # a column named "a-b", which reads as a formula
        return f'{whole.formula!r} is a column of {spec.data}, and is read as a formula. Write {"y2" if whole.right else "y"}.{whole.key} = {{ column = "{whole.formula}" }}'
    formula = next((line.formula for line in spec.lines if line.formula and said in wanted[line.key]), None)
    signs = next((one for one in columns if formula and not re.fullmatch(r"\w+", one) and said in one and one in formula), None)
    if signs is not None:
        return f"{signs!r} is a column of {spec.data}, and a formula reads the signs in it as its own. Give it a short name where the dataframe is declared, series.short = {{ column = \"{signs}\" }}, and write that name in the formula."
    near = [one for one in (*columns, *map(str, series)) if one.casefold() == said.casefold()] or difflib.get_close_matches(said, [*columns, *map(str, series)], n=1)
    shown = ", ".join(columns[:12]) + (", ..." if len(columns) > 12 else "")
    return f"{spec.data} has no column {column!r}." + (f" Did you mean {near[0]!r}?" if near else "") + f" Its columns: {shown}."


def _refuse_two_rows_at_one_place(spec: Spec, column, x_name: str, x: list, named: bool) -> None:
    """A line has one value at each place, and a bar one over each name; and each name has an address of its own."""
    seen: dict = {}
    twice = next((at for at in x if at in seen or seen.setdefault(at, at) is None), None)
    if twice is not None and getattr(column.dtype, "time_zone", None) not in (None, "UTC"):
        raise TextChartError(
            f"{spec.data} has more than one row where {x_name} is {twice}, in the time of {column.dtype.time_zone}. Where the clocks were set "
            f"back, an hour comes twice: write the column in UTC."
        )
    if twice is not None:
        raise TextChartError(
            f"{spec.data} has more than one row where {x_name} is {twice}, and a {spec.type} has one value there. "
            + (f"Name more columns in `pick`, until each name has one row for each {x_name}." if spec.pick else f"If it has a row for each country or firm, pick the rows of each: {_PICKED} and value = \"{spec.lines[0].column}\", and y = [\"italy\"].")
        )
    places: dict = {}
    for at in x if named else ():
        place = as_address(at)
        if place and place in places:
            raise TextChartError(f"{places[place]!r} and {at!r}, in {x_name!r} of {spec.data}, have one address (#{spec.lines[0].key}/{place}), and a link to one would be to both. Name them so that they differ in letters or digits.")
        places[place] = at


def _days(x: list) -> Optional[list[date]]:
    """The dates along the axis, for what goes back in time. A year that is a whole number is its first day; None of other numbers, names and times of day."""
    if _dated(x):
        return None if any("T" in one for one in x) else [date.fromisoformat(one) for one in x]
    if x and all(type(one) is int and 1000 <= one <= 2999 for one in x):
        return [date(one, 1, 1) for one in x]
    return None


def _computed(name: str, line: Line, numbers_of: Mapping[str, list], days: Optional[list[date]], stored: Mapping[str, Optional[str]]) -> list:
    """A formula's numbers, in the unit that the line is drawn in: none where one of its series has none."""
    assert line.formula is not None
    tree = formulas.parse(line.formula)
    of = formulas.names(tree)
    large = next((said for said in of if any(isinstance(one, int) and abs(one) > 2**53 for one in numbers_of[said])), None)
    if large is not None:
        raise TextChartError(f'{line.key} = "{line.formula}": {large} has whole numbers above 2^53, which a formula would round. Make the column in the script that writes the dataframe.')
    times = _unit_of(line, stored)[1]
    left_out: dict = {}
    try:
        result = formulas.value(tree, lambda said: Series.of(days, [None if one is None else float(one) for one in numbers_of[said]]), left_out)
    except formulas.EndlessError as error:
        return [math.inf if row == error.row else None for row in range(len(numbers_of[of[0]]))]
    except formulas.FormulaError as error:
        raise TextChartError(f'{line.key} = "{line.formula}": {error}') from None
    for why, count in left_out.items():
        warnings.warn(f'chart/{name}: {line.key} = "{line.formula}" {why}' + (f": {count} gap{'s' if count > 1 else ''} in the line." if why.startswith("has no") else "."), stacklevel=2)
    result = _dated_as_beside(result, [Series.of(days, one) for one in numbers_of.values()])
    # Without the noise of binary arithmetic: 4.18 - 3.47 is 0.71, and not 0.7099999999999995. And 0/0 is no gap in the data
    return [None if one is None else math.inf if not math.isfinite(one) else units._without_noise(one * times) for one in result.values]


def _dated_as_beside(result: Series, beside: list[Series]) -> Series:
    """A monthly figure made of days, dated as a monthly column of the chart is, and a quarterly one made of months that are dated on the first, on its first day.

    It stands on its month's last day otherwise, and beside a series that is
    dated on the first it would look a month late.
    """
    every, days = result.known, result.days
    if every not in MONTHS_IN or days is None:
        return result
    its = {period_of(day, every): row for row, (day, one) in enumerate(zip(days, result.values)) if one is not None}
    alike = next((one for one in beside if one.known == every), None)
    theirs = [alike] if alike is not None else [one for one in beside if one.known in MONTHS_IN]
    if not theirs:
        return result
    to = {}
    if all(day.day == 1 for one in theirs for day, value in zip(days, one.values) if value is not None):
        for row, day in enumerate(days):  # its first row: a month that the other has not stands among the rest all the same
            to.setdefault(period_of(day, every), row)
    if alike is not None:
        to.update({period_of(day, every): row for row, (day, one) in enumerate(zip(days, alike.values)) if one is not None})
    values: list[Optional[float]] = [None] * len(days)
    for number, row in its.items():
        values[to.get(number, row)] = result.values[row]
    return Series(days, values, every)


def _unit_of(line: Line, stored: Mapping[str, Optional[str]]) -> tuple[Optional[str], int]:
    """What a line is in, and what its numbers are multiplied by for it: what its series is declared in, or what follows from its formula, or what the chart says of that."""
    if not line.formula:
        return stored[line.column], 1
    at = f"{'y2' if line.right else 'y'}.{line.key}"
    try:
        follows = formulas.unit_of(formulas.parse(line.formula), stored)
        unit, times = formulas.drawn_in(follows, _canonical(line.unit))
    except formulas.FormulaError as error:
        raise TextChartError(f'{at} = "{line.formula}": {error}') from None
    if times != 1 or follows is not None and follows.startswith(formulas.CHANGE):
        return unit, times
    said = _canonical(line.unit)
    if said is None and follows == formulas.UNKNOWN:
        bare = [one for one in formulas.names(formulas.parse(line.formula)) if stored.get(one) is None]
        why = f" {' and '.join(map(repr, bare))} {'has' if len(bare) == 1 else 'have'} no unit, which is declared with the dataframe: series.{bare[0]} = {{ unit = \"pct\" }}." if bare else ""
        raise TextChartError(f'What {at} = "{line.formula}" is in does not follow from its series.{why} {"Or say" if why else "Say"} it: {at} = {{ formula = "{line.formula}", unit = "..." }}, with what its numbers are in as they come out, such as "pct", "bps", "ratio" or "USD:B".')
    if said is not None and follows is not None and re.match("Growth of |Index, ", follows):
        return said, 1  # 1 dollar that grows is in dollars, and an index may be called by a name of its own
    if said is not None and follows not in (None, formulas.UNKNOWN) and formulas.family(said) != formulas.family(follows):
        raise TextChartError(f'{at} = "{line.formula}" is in {follows}, and the chart says {said}. To draw it in {said}, multiply it in the formula.')
    return said or follows, 1


def _axis_title(lines: list[Line], unit_of: Mapping[str, Optional[str]], found: Mapping[str, tuple], *, one_more: bool) -> str:
    """What one axis is in, in words. :raises TextChartError: Where its lines are in two units, or one of them says none."""
    first = {formulas.family(unit_of[line.key]): line for line in reversed(lines)}
    said = [line for unit, line in first.items() if unit is not None]
    if len(said) > 1:
        a, b = sorted(said, key=lines.index)[:2]
        if str(unit_of[a.key]).startswith("Index, ") and str(unit_of[b.key]).startswith("Index, "):
            raise TextChartError(f"{a.key!r} is in {unit_of[a.key]} and {b.key!r} in {unit_of[b.key]}, and one axis has one base. Write the same date in both .at(): a month, such as '2019-12', is read of a monthly series and of a quarterly one.")
        other = "Make two charts" if one_more else f'Draw one of them by the axis on the right, y2 = ["{b.key}"]'
        raise TextChartError(f"{a.key!r} is in {unit_of[a.key]} and {b.key!r} in {unit_of[b.key]}, and one axis has one unit. {other}, or write both in one unit.")
    bare = first.get(None)
    if said and bare is not None:
        unit = unit_of[said[0].key]
        if bare.formula:
            where = f'here: {"y2" if bare.right else "y"}.{bare.key} = {{ formula = "{bare.formula}", unit = "{unit}" }}'
        else:
            column = found[bare.column][0]
            plain = _KEY.fullmatch(column) is not None
            where = f'where the dataframe is declared: series.{column if plain else bare.key} = {{ ' + ("" if plain else f'column = "{column}", ') + f'unit = "{unit}" }}'
        raise TextChartError(f"{said[0].key!r} is in {unit} and {bare.key!r} has no unit, and one axis has one unit. Say what it is in, {where}")
    # A difference beside the rates it is of: the axis is in percent
    drawn = [unit_of[line.key] for line in lines]
    return unit_words(next((one for one in drawn if one == formulas.family(one)), drawn[0]))


def as_address(at: object) -> str:
    """A place along the axis as an address has it (``web/src/chartPoint.ts`` too): ``2026-12-31``; of a time, ``2026-12-31T09-30-00``; of a name, ``Non-bank-dealers``.

    An address takes letters, digits, ``.``, ``_`` and ``-``. Empty for a
    name that has none of them, which cannot be cited.
    """
    return re.sub(r"[^A-Za-z0-9._-]+", "-", at).strip("-") if isinstance(at, str) else _number_in_an_address(at)


def _number_in_an_address(at: Any) -> str:
    """A number along the axis, as a browser writes it, since a reader copies the address there: ``1`` for 1.0, ``0.00001`` for 1e-05. No ``+``, which an address does not take."""
    if isinstance(at, float):
        at = units._without_noise(at)
        if at == 0:
            return "0"
        if not 1e-6 <= abs(at) < 1e21:
            digits, _, power = repr(at).partition("e")
            return f"{digits.removesuffix('.0')}e{int(power)}" if power else digits
        text = format(Decimal(repr(at)), "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(at)


def points(figure: Mapping[str, Any]) -> dict:
    """The points of a figure ChartBook drew: each line by its key, a labelled vector of its values by date. Empty for a chart that a script drew.

    The figure may be out of a store that others write to, so nothing is assumed of its shape.
    """
    from chartbook.claims import ClaimVector

    layout = figure.get("layout") if isinstance(figure.get("layout"), Mapping) else {}
    meta = layout.get("meta")
    if not isinstance(meta, Mapping) or meta.get("chartbook") != "text":
        return {}
    found: dict = {}
    for trace in figure.get("data") or []:
        about, x, y = trace.get("meta"), trace.get("x"), trace.get("y")
        if not isinstance(about, Mapping) or not isinstance(about.get("series"), str) or not isinstance(x, list) or not isinstance(y, list):
            continue
        unit = about.get("unit") if isinstance(about.get("unit"), str) else None
        found[about["series"]] = ClaimVector({as_address(at): one for at, one in zip(x, y) if type(one) in (int, float) and as_address(at)}, unit=unit)
    return found


# ---------------------------------------------------------------------------
# The PDF
# ---------------------------------------------------------------------------


def _places(kind: str, named: Optional[list], period: Optional[str] = None):
    """Where along the axis of the PDF each place is, as numbers: days of a date, or of the middle of its month (:func:`middle_of`), and the order of a name."""
    import numpy
    from matplotlib.dates import date2num

    if kind == "category":
        order = {one: number for number, one in enumerate(named or [])}
        return lambda x: [order[one] for one in x]
    if kind == "date" and period:
        return lambda x: [float(date2num(middle_of(date.fromisoformat(one), period))) for one in x]
    if kind == "date":
        return lambda x: date2num(numpy.array(x, dtype="datetime64[us]")).tolist()  # all at once: one by one, daily data of fifty years take a second
    return lambda x: x


def _names_of_periods(x: list, period: str, seen: Callable[[str], bool]) -> tuple[list, list]:
    """Which bars have their month, quarter or year written under them in the PDF, and the words: as many as the width has room for, a round number of them apart."""
    months = int(period[1:])
    of = {one: (int(one[:4]) * 12 + int(one[5:7]) - 1) // months for one in x if seen(one)}
    step = next((step for step in {1: (1, 2, 3, 6, 12, 24, 60, 120), 3: (1, 2, 4, 8, 20, 40, 80), 12: (1, 2, 5, 10, 20, 50)}[months] if len(of) / step <= 9), 100)
    at = [one for one, number in of.items() if number % step == 0]
    words = {12: lambda one: one[:4], 3: lambda one: f"{one[:4]} Q{(int(one[5:7]) + 2) // 3}", 1: lambda one: f"{calendar.month_abbr[int(one[5:7])]} {one[:4]}"}[months]
    return at, [one[:4] if step * months % 12 == 0 else words(one) for one in at]


def pdf_of(figure: Mapping[str, Any]) -> bytes:
    """The figure as a PDF for a paper: no title, which the paper's caption gives, the letters of its style, and the same bytes for the same figure.

    :raises ModuleNotFoundError: Where this ChartBook has no matplotlib, which the tool (``chartbook-cli``) brings.
    """
    # On a new computer matplotlib lists the computer's fonts once, and says so on the terminal, in a build that has nothing to do with them
    log = logging.getLogger("matplotlib")
    level = log.level
    log.setLevel(logging.ERROR)
    try:
        return _pdf_of(figure)
    finally:
        log.setLevel(level)


def _say_the_first_year(axes, locator, within: tuple) -> None:
    """Where the first tick of dates is a month or a day, its year with it: a chart that begins in May 2024 has May, Sep, 2025."""
    from matplotlib.dates import num2date
    from matplotlib.ticker import FixedFormatter, FixedLocator

    ticks = [one for one in locator() if within[0] <= one <= within[1]]
    labels = axes.xaxis.get_major_formatter().format_ticks(ticks)
    if not labels or re.search(r"\d{4}", labels[0]) or not any(re.search("[A-Za-z]", one) for one in labels):
        return
    first = num2date(ticks[0])
    month = calendar.month_abbr[first.month]
    labels[0] = f"{month} {first.year}" if re.fullmatch("[A-Za-z]+", labels[0]) else f"{month} {first.day}, {first.year}"
    axes.xaxis.set_major_locator(FixedLocator(ticks))
    axes.xaxis.set_major_formatter(FixedFormatter(labels))


def _pdf_of(figure: Mapping[str, Any]) -> bytes:
    """:func:`pdf_of`, which keeps matplotlib's own words off the terminal meanwhile."""
    try:
        import matplotlib
        from matplotlib.backends.backend_pdf import FigureCanvasPdf
        from matplotlib.dates import YEARLY, AutoDateLocator, ConciseDateFormatter
        from matplotlib.figure import Figure
        from matplotlib.font_manager import fontManager
        from matplotlib.ticker import MaxNLocator
        from matplotlib.transforms import Bbox, TransformedBbox
    except ModuleNotFoundError as error:
        raise ModuleNotFoundError(
            f"Drawing a chart needs matplotlib, which the chartbook command brings, and this environment has no {error.name}. "
            f"Draw it with the command: chartbook charts draw", name=error.name,
        ) from None

    layout, traces, style = figure["layout"], figure["data"], chartstyle.letters_of(figure)
    ink, pale, rule = _INK, _PALE, "#9aa1ab"
    look = {
        # Faces that matplotlib itself brings, or ChartBook, so that a chart is the same on every computer, and written whole into the PDF
        "font.family": [*(["Inter"] if style.font == "sans" else ["STIXGeneral"]), "DejaVu Sans"], "font.size": style.font_size, "pdf.fonttype": 42, "text.parse_math": False, "text.usetex": False,
        "axes.linewidth": 0.6, "axes.edgecolor": rule, "text.color": ink, "axes.labelcolor": pale, "xtick.color": rule,
        "ytick.color": rule, "xtick.labelcolor": pale, "ytick.labelcolor": pale, "xtick.major.width": 0.6, "xtick.major.size": 3, "ytick.major.size": 0,
        "axes.titlecolor": pale, "axes.titlesize": style.font_size, "axes.titlepad": 7,
        "path.simplify": True, "agg.path.chunksize": 0,
    }
    if style.font == "sans" and not any(one.name == "Inter" and Path(one.fname) == _INTER for one in fontManager.ttflist):
        # The face of the React site, from ChartBook itself. One of that name on this computer may be another edition
        fontManager.ttflist[:] = [one for one in fontManager.ttflist if one.name != "Inter" or one.weight != 400 or one.style != "normal"]
        fontManager.addfont(str(_INTER))
    with matplotlib.rc_context():
        matplotlib.rcdefaults()  # a matplotlibrc of this computer's would draw another chart than a colleague's
        matplotlib.rcParams.update(look)
        drawn, size, line = Figure(figsize=(6.5, 3.1), layout="constrained"), style.font_size, chartstyle.width_of(figure, style)
        FigureCanvasPdf(drawn)
        axes = drawn.add_subplot()
        axes.margins(x=0.01)
        sides = {"y": axes}
        if "yaxis2" in layout:
            sides["y2"] = axes.twinx()
        kind, named, shown = layout["xaxis"]["type"], layout["xaxis"].get("categoryarray"), []
        bars = [trace for trace in traces if trace["type"] == "bar"]
        period = traces[0].get("xperiod")
        along, width = _places(kind, named, period), 0.0
        if bars:
            places = sorted({at for trace in bars for at in along(trace["x"])})
            width = (1 - layout["bargap"]) * min((b - a for a, b in zip(places, places[1:])), default=1) / len(bars)
        for number, trace in enumerate(traces):
            side, x = sides[trace.get("yaxis", "y")], along(trace["x"])
            if trace["type"] == "bar":
                shown.append(side.bar([at + (number - (len(bars) - 1) / 2) * width for at in x], trace["y"], width * (1 - layout["bargroupgap"] if len(bars) > 1 else 1), color=trace["marker"]["color"], linewidth=0))
                continue
            y = [float("nan") if one is None else one for one in trace["y"]]
            shown += side.plot(
                x, y, color=trace["line"]["color"], linewidth=line, solid_capstyle="round", solid_joinstyle="round", marker="o" if len(y) == 1 else None, markersize=4,
            )
            lone = _lone(trace["y"]) if len(y) > 1 else []
            if lone:
                side.plot([x[i] for i in lone], [y[i] for i in lone], color=trace["line"]["color"], linestyle="none", marker="o", markersize=2.6)
        for axis, side in zip(("yaxis", "yaxis2"), sides.values()):
            low, high = ends_of(layout[axis])
            log = layout[axis].get("type") == "log"
            if log:
                side.set_yscale("log")
                side.minorticks_off()
            side.set_ylim(low, high)
            for drawn_line in side.get_lines():  # one that runs along the top or the foot is seen whole, and not half of it
                drawn_line.set_clip_box(TransformedBbox(Bbox([[0, -0.02], [1, 1.02]]), side.transAxes))
            steps = None if log else steps_of([low, high])
            if log:
                ticks = log_ticks([low, high])
                step = min(ticks, default=1)
            elif steps:
                count, step = steps
                ticks = [low + step * i for i in range(count + 1)]
            else:  # ends that somebody chose, which are on no ticks
                ticks = [one for one in MaxNLocator(nbins=6, steps=[1, 2, 5, 10]).tick_values(low, high) if low <= one <= high]
                step = ticks[1] - ticks[0] if len(ticks) > 1 else high - low
            places_after = max(0, -math.floor(math.log10(step) + 1e-9))
            side.set_yticks(ticks, [f"{one:,.12g}" if log else f"{float(f'{one:.12g}') + 0.0:,.{places_after}f}".replace("-", "\u2212") for one in ticks])
            # Bars that hang below stand on a line at zero, and the chart's foot has none
            over_zero = side is axes and low < 0 and (high > 0 or bool(bars))
            if over_zero:
                side.axhline(0, color="#6b7280", linewidth=0.8)
            for edge in ("top", "left", "right", *(("bottom",) if bars and axes.get_ylim()[0] < 0 else ())):
                side.spines[edge].set_visible(False)
        axes.grid(axis="y", color=_RULE, linewidth=0.5)
        axes.set_axisbelow(True)
        for one in axes.get_ygridlines():  # the one at the foot too, which is half outside
            one.set_clip_on(False)
        locator = None
        if period:
            ends = _places(kind, named)(layout["xaxis"].get("range") or []) or [-math.inf, math.inf]
            at, labels = _names_of_periods(sorted({one for trace in traces for one in trace["x"]}), period, lambda one: ends[0] <= along([one])[0] <= ends[1])
            axes.set_xticks(along(at), labels)
            axes.tick_params(axis="x", length=0)
        elif kind == "date" and len(days := {one for trace in traces for one in trace["x"]}) == 1:
            (day,) = days  # with an axis of its own it would stand among hours, or years
            axes.set_xticks(along([day]), [f"{calendar.month_abbr[int(day[5:7])]} {int(day[8:10])}, {day[:4]}"])
        elif kind == "date":
            locator = AutoDateLocator(minticks=3, maxticks=9)
            locator.intervald[YEARLY] = [1, 2, 5, 10, 20, 50, 100, 200, 500]  # and not 4, which looks like elections
            axes.xaxis.set_major_locator(locator)
            axes.xaxis.set_major_formatter(ConciseDateFormatter(locator))
        elif kind == "category":
            long = sum(map(len, named)) + 2 * len(named) > 95  # what fits in one row of the width
            steep = len(named) > 26  # and how many fit aslant; upright, 40
            every = math.ceil(len(named) / 40)
            in_rows = [textwrap.wrap(one, max(90 // len(named), 1)) for one in named] if long and len(named) <= 7 else []
            if in_rows and max(map(len, in_rows)) <= 4:  # a few long names: each in rows under its own place
                long, named = False, ["\n".join(one) for one in in_rows]
            words = [one if not long or len(one) <= 36 else one[:35].rstrip() + "…" for one in named]
            axes.set_xticks(range(0, len(named), every), words[::every], **({"rotation": 90 if steep else 35, "ha": "right", "va": "center" if steep else "baseline", "rotation_mode": "anchor"} if long else {}))
            axes.tick_params(axis="x", length=0)
        else:
            axes.set_xlabel(layout["xaxis"]["title"]["text"])
            if "tickvals" in layout["xaxis"]:
                axes.set_xticks(layout["xaxis"]["tickvals"], layout["xaxis"]["ticktext"])
        for axis, side in zip(("yaxis", "yaxis2"), sides.values()):
            side.set_title(unit_over(layout, axis), loc="left" if axis == "yaxis" else "right")
        if layout["xaxis"].get("range"):  # a claim's own limits (chartbook.shown)
            axes.set_xlim(*_places(kind, named)(layout["xaxis"]["range"]))
        within = axes.get_xlim()
        if locator is not None:
            _say_the_first_year(axes, locator, within)
        patches = [one for one in layout.get("shapes") or [] if one.get("type") == "rect"]
        for one in patches:
            band = axes.axvspan(*_places(kind, named)([one["x0"], one["x1"]]), color=one["fillcolor"], linewidth=0, zorder=0)
            if one.get("showlegend"):
                shown.append(band)
        if patches:
            axes.set_xlim(*within)
        if layout.get("showlegend"):
            names = [*(trace["name"] for trace in traces), *(one["name"] for one in patches if one.get("showlegend"))]
            order, columns = _in_rows(names, size)
            rows = math.ceil(len(names) / columns)
            drawn.set_size_inches(6.5, 3.1 + max(0, rows - 2) * size * 1.6 / 72)
            drawn.legend([shown[i] for i in order], [names[i] for i in order], loc="outside upper left", ncols=columns, frameon=False, handlelength=1.4, handletextpad=0.5, columnspacing=1.4, borderpad=0, borderaxespad=0.2)
        held = io.BytesIO()
        with warnings.catch_warnings(record=True) as told:
            warnings.simplefilter("always")
            # The unit of each axis at the edge of the page, over its numbers and under the legend: one edge, and not three
            drawn.draw_without_rendering()
            drawn.set_layout_engine("none")
            for axis, side in zip(("yaxis", "yaxis2"), sides.values()):
                box, pad = side.get_position(), 3 / 72 / drawn.get_figwidth()
                edge = pad if axis == "yaxis" else 1 - pad
                side.set_title(unit_over(layout, axis), loc="left" if axis == "yaxis" else "right", x=(edge - box.x0) / box.width)
            # No time and no version in it: drawn again from the same data, it is the same file
            drawn.savefig(held, format="pdf", metadata={"Creator": "ChartBook", "Producer": None, "CreationDate": None})
    lacking = sorted({chr(int(number)) for one in told for number in re.findall(r"^Glyph (\d+) ", str(one.message))})
    if lacking:
        title = (layout.get("title") or {}).get("text") or "A chart"
        warnings.warn(f"{title}: its PDF has an empty box for {', '.join(lacking[:8])}{' and others' if len(lacking) > 8 else ''}, which the PDF's fonts do not have. Its page shows {'it' if len(lacking) == 1 else 'them'}. For a paper, write them in other letters: a series in its `label`, a name along the axis in the data.", stacklevel=2)
    return held.getvalue()


def _gap(places: int, named: bool) -> float:
    """What part of its place a group of bars leaves white: more where a few names would have slabs, and none where there are so many bars that it would flicker."""
    return 0.44 if named and places <= 4 else 0.34 if named and places <= 12 else 0.0 if places > 120 else 0.24


def _in_rows(names: list[str], size: float) -> tuple[list[int], int]:
    """The legend of a PDF: in which order matplotlib is to have its entries, and in how many columns, so that they fill one row, or as few as they need, from left to right."""
    room, wide = 6.4 * 72 / size, [1.9 + sum(1.0 if letter > "\u2e80" else 0.7 if letter.isupper() else 0.52 for letter in name) for name in names]  # in letters of this size: the sign and the gap after it, and the name
    columns = next((n for n in range(len(names), 1, -1) if sum(max(wide[i::n]) + 1.4 for i in range(n)) <= room), 1)
    # It fills one column after another, the first of them with one more where they are not even
    return [i for first in range(columns) for i in range(first, len(names), columns)], columns


#: The ink of a chart's words, the paler one of its numbers and units, and its grid's
_INK, _PALE, _RULE = "#2b2f36", "#5c636e", "#dfe3e8"
#: The letters of ``font = "sans"``: Inter, which the React site has, under the SIL Open Font License beside it
_INTER = Path(__file__).parent / "fonts" / "Inter-Regular.ttf"

#: What lets a page that frames the chart show a part of it, where a claim has limits of its own (:mod:`chartbook.shown`):
#: ``yields.html#axes={"xaxis.range": ["2024-01-01", "2026-12-31"]}``
_AXES_ASKED = """<script>(function () {
  var asked = /^#axes=(.+)$/.exec(window.location.hash), axes, to = {}, tries = 0;
  if (!asked) { return; }
  try { axes = JSON.parse(decodeURIComponent(asked[1])); } catch (error) { return; }
  Object.keys(axes || {}).forEach(function (key) { if (/^(xaxis|yaxis2?)[.](range|nticks|tickvals|zeroline)$|^shapes[[]0][.](y0|y1|visible)$/.test(key)) { to[key] = axes[key]; } });
  var waiting = setInterval(function () {
    var chart = document.getElementById('ELEMENT');
    if (window.Plotly && chart && chart._fullLayout) { clearInterval(waiting); window.Plotly.relayout(chart, to); }
    if (++tries > 400) { clearInterval(waiting); }
  }, 50);
})();</script>
"""


def _write(path: Path, content: bytes) -> bool:
    """Put *content* at *path*, by a rename; False where the file holds it already, unless a build is to write it all the same."""
    import uuid

    from chartbook import built
    from chartbook.replacing import replace_when_let

    try:
        if path.read_bytes() == content and not built.to_be_written(path):
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    beside = path.with_name(f".{path.name}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        beside.write_bytes(content)
        replace_when_let(beside, path)
    except BaseException:
        beside.unlink(missing_ok=True)
        raise
    return True


# ---------------------------------------------------------------------------
# Drawing a pipeline's charts
# ---------------------------------------------------------------------------


def names_in(manifest: Mapping[str, Any]) -> list[str]:
    """The charts of a pipeline that are written as text."""
    return sorted(name for name, entry in (manifest.get("charts") or {}).items() if is_text(entry))


def _figure_now(name: str, manifest: Mapping[str, Any], base: Path) -> dict:
    """The figure of a chart as its entry and its data make it now.

    :raises TextChartError: Naming the chart, and why it cannot be drawn.
    """
    from chartbook import data
    from chartbook.errors import AssetNotPinnedError
    from chartbook.sourcing import entry_of
    from chartbook.store import StoreError

    entry = manifest["charts"][name]
    try:
        spec = read_spec(name, entry)
        return make_figure(name, entry, data.load(spec.data, project_dir=base), entry_of(spec.data, manifest, base))
    except FileNotFoundError as error:
        raise DataNotThereError(f"chart/{name} is not drawn: {entry.get('data')} is not built yet ({error.filename or error}).") from None
    except TextChartError as error:
        raise TextChartError(f"chart/{name} is not drawn: {error}") from error
    except Exception as error:  # noqa: BLE001 - whatever stops the read of its data is said by the chart's name
        said = f"chart/{name} is not drawn: {str(error.args[0]) if isinstance(error, KeyError) and error.args else error}"
        raise (DataNotThereError if isinstance(error, (AssetNotPinnedError, OSError, StoreError)) else TextChartError)(said) from error


def _says(figure: Optional[Mapping[str, Any]]) -> tuple:
    """What a figure tells its reader: its points with their names and units, and then its titles. Not its look, which another ChartBook may draw otherwise."""
    figure = figure or {}
    layout = figure.get("layout") or {}

    def title(of: object) -> object:
        return ((of if isinstance(of, dict) else {}).get("title") or {}).get("text")

    drawn = figure.get("data") or []
    return [(one.get("meta"), one.get("x"), one.get("y")) for one in drawn], (
        [(one.get("name"), one.get("type"), one.get("yaxis")) for one in drawn], title(layout), title(layout.get("xaxis")), *(unit_over(layout, axis) for axis in ("yaxis", "yaxis2")),
        is_log(layout), [(one.get("name"), one.get("x0"), one.get("x1")) for one in layout.get("shapes") or [] if one.get("type") == "rect"],
    )


def figure_now(project_dir: Union[str, Path], name: str, manifest: Mapping[str, Any]) -> Optional[dict]:
    """A chart's figure as its data make it now; None where its data are not here to tell.

    :raises TextChartError: Where the data are here, and the chart cannot be drawn of them.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # of the gaps in a line, which are said as it is drawn
            return _figure_now(name, manifest, Path(project_dir).resolve())
    except DataNotThereError:
        return None


def not_as_drawn(project_dir: Union[str, Path], manifest: Mapping[str, Any]) -> dict[str, str]:
    """The charts whose drawn page is not what their data and ``chartbook.toml`` make now, each with what changed; and those that cannot be drawn. One that is not drawn yet, and can be, is not among them."""
    names = names_in(manifest)
    if not names:
        return {}
    base = Path(project_dir).resolve()
    found = {}
    for name in names:
        page = base / paths_of(name)[0]
        try:
            now = figure_now(base, name, manifest)
        except TextChartError as error:
            found[name] = f"it cannot be drawn: {str(error).partition(' is not drawn: ')[2] or error}"
            continue
        if now is None or not page.is_file():
            continue
        was, makes = _says(figure_from_html(page.read_text(encoding="utf-8", errors="replace"))), _says(now)
        if was != makes:
            found[name] = "its data have changed since it was drawn." if was[0] != makes[0] else "what chartbook.toml says of it has changed since it was drawn."
    return found


def is_ours(figure: Optional[Mapping[str, Any]]) -> bool:
    """Whether a figure is one that ChartBook drew of a few lines of text, and not a script."""
    meta = ((figure or {}).get("layout") or {}).get("meta")
    return isinstance(meta, Mapping) and meta.get("chartbook") == "text"


def draw(project_dir: Union[str, Path], names: Optional[list[str]] = None, *, manifest: Optional[Mapping[str, Any]] = None, style: Optional[chartstyle.Style] = None) -> list[Drawn]:
    """Draw a pipeline's charts that are written as text, or those of *names*: each as its page and its PDF, written where they changed.

    :param style: Their look (:mod:`chartbook.chartstyle`), for this once; else the project's own.
    :raises TextChartError: Naming each chart that cannot be drawn, and why. The others are drawn.
    """
    from chartbook.manifest import load_manifest
    from chartbook.sitefiles import plotly_html

    base = Path(project_dir).resolve()
    manifest = manifest if manifest is not None else load_manifest(base)
    drawn = []
    names = names_in(manifest) if names is None else names
    if names and style is None:
        try:
            style = chartstyle.of_project(manifest, base)
        except chartstyle.ChartStyleError as error:
            raise TextChartError(str(error)) from None
    wrong: list[TextChartError] = []
    for name in names:
        try:
            figure = chartstyle.styled(_figure_now(name, manifest, base), style or chartstyle.DEFAULT)
        except TextChartError as error:
            wrong.append(error)
            continue
        try:
            html, pdf = (base / one for one in paths_of(name))
            one = Drawn(name, html, pdf)
            element = f"chartbook-{re.sub(r'[^A-Za-z0-9_-]', '-', name)}"
            page = plotly_html(figure, element) + _AXES_ASKED.replace("ELEMENT", element)
            for path, content in ((html, page.encode("utf-8")), (pdf, pdf_of(figure))):
                if _write(path, content):
                    one.written.append(path)
        except ModuleNotFoundError:
            raise
        except Exception as error:  # noqa: BLE001 - whatever stops the drawing is said by the chart's name
            raise TextChartError(f"chart/{name} is not drawn: {error}") from error
        drawn.append(one)
    if wrong:
        error = wrong[0] if len(wrong) == 1 else (DataNotThereError if all(isinstance(one, DataNotThereError) for one in wrong) else TextChartError)("\n".join(map(str, wrong)))
        error.drawn = tuple(drawn)
        raise error
    return drawn
