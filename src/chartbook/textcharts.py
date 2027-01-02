"""A chart written as a few lines of ``chartbook.toml``, which ChartBook draws.

::

    [charts.yields]
    name = "Treasury yields"
    caption = "Daily, constant maturity."
    data = "dataframe/treasury_yields"
    y = ["dgs10", "dgs2"]

A line may be a simple arithmetic formula (``y.slope = "dgs10 - dgs2"``,
:mod:`chartbook.formulas`), ``y2`` is drawn by a second axis on the right,
``type = "bar"`` draws ``y`` as bars, ``y_scale = "log"`` uses a log axis,
``pivot = { on = "country", values = "spread" }`` reshapes a single-key long
table, and ``shade = [...]`` draws explicit vertical or horizontal bands.

It is drawn twice from one figure: a Plotly page for the site, and a PDF for
a paper (``\\cbchart``, ``\\cbfigure``), both under ``_output/charts``. What
reads a manifest sees an ordinary chart with a ``path``, a ``preview_path``
and its dataframes in ``depends_on`` (:func:`expand`), so locks, snapshots,
reviews and lineage treat it as any other.

The page holds each point with the key of its line, so the points of a chart
in a snapshot, or of another pipeline's pinned chart, are read from the chart
and not from data that may have moved on since (:func:`points`).
"""

from __future__ import annotations

import calendar
import contextlib
import contextvars
import functools
import io
import json
import logging
import math
import re
import statistics
import textwrap
import warnings
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple, Optional, Union

from chartbook import chartnames, chartstyle, chartwords, formulas, hashing, looking, units

#: Where the charts are drawn, in the pipeline's folder
DRAWN_IN = "./_output/charts"
#: The most lines one chart has: the colours that are told apart
MOST_LINES = chartstyle.COLORS
#: The most distinct shaded bands one chart has
MOST_SHADES = 2
#: What a line's key is made of: what an address takes (:mod:`chartbook.refs`)
_KEY = re.compile(r"[A-Za-z0-9._-]+")
#: What a line's table may say
_LINE_KEYS = ("label", "column", "formula", "unit")
#: What a ``pivot`` table says
_PIVOT_KEYS = frozenset({"on", "values"})
#: What a ``shade`` table may say
_SHADE_KEYS = frozenset({"label", "x", "y", "data", "start", "end"})
#: Fields that only a chart written as text has
SPEC_KEYS = ("data", "x", "y", "y2", "y_scale", "shade", "pivot", "type")
#: How ``y`` is drawn. What ``y2`` names is drawn as lines
TYPES = ("line", "bar")
#: What the numbers of a vertical axis are apart by
SCALES = ("linear", "log")
#: What a legend says after the name of a line that is read on the right
ON_THE_RIGHT = " (right axis)"
#: Neutral grey and subtle warm tint for up to two distinct shaded bands, translucent so overlaps remain visible
_SHADE_STYLES = (("#cbd5e1", 0.42), ("#e5ccb0", 0.38))

#: Each unit that ChartBook converts (:mod:`chartbook.units`) as the title of an axis. None of them is left to its code: ``tests/test_units_of_charts.py``
_UNIT_WORDS = {
    "pct": "Percent", "pp": "Percentage points", "bps": "Basis points", "decimal": "Fraction (0.01 = 1 percent)", "ratio": "Ratio", "count": "Number", "stat": "Test statistic",
    "sec": "Seconds", "min": "Minutes", "hr": "Hours", "day": "Days", "wk": "Weeks", "mo": "Months", "qtr": "Quarters", "yr": "Years",
    "bbl": "Barrels", "Wh": "Watt-hours", "kWh": "Kilowatt-hours", "MWh": "Megawatt-hours", "GWh": "Gigawatt-hours", "TWh": "Terawatt-hours",
}
_SCALE_WORDS = {"k": "Thousands", "M": "Millions", "B": "Billions", "T": "Trillions"}
_PERIOD_WORDS = {"sec": "second", "min": "minute", "hr": "hour", "day": "day", "wk": "week", "mo": "month", "qtr": "quarter", "yr": "year"}
#: What is not said after a value: a number that is counted is that number
_NOT_AFTER_A_VALUE = ("Number", "Test statistic")
_INT_LIMITS = {
    "Int8": (-(2**7), 2**7 - 1),
    "Int16": (-(2**15), 2**15 - 1),
    "Int32": (-(2**31), 2**31 - 1),
    "Int64": (-(2**63), 2**63 - 1),
    "Int128": (-(2**127), 2**127 - 1),
    "UInt8": (0, 2**8 - 1),
    "UInt16": (0, 2**16 - 1),
    "UInt32": (0, 2**32 - 1),
    "UInt64": (0, 2**64 - 1),
}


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
class Pivot:
    """A single-key long-to-wide reshape: ``pivot = { on = "country", values = "spread" }``."""

    on: str
    values: str


@dataclass(frozen=True)
class Shade:
    """One shaded interval rule: inline ``x`` band(s), inline ``y`` band(s), or a ``(start, end)`` interval dataframe."""

    label: Optional[str] = None
    x: tuple[tuple[Any, Any], ...] = ()
    y: tuple[tuple[float, float], ...] = ()
    data: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None


@dataclass(frozen=True)
class Spec:
    """What the entry of a chart says to draw."""

    data: str
    lines: tuple[Line, ...]
    x: Optional[str] = None
    type: str = "line"
    log: bool = False
    pivot: Optional[Pivot] = None
    shade: tuple[Shade, ...] = ()


@dataclass
class Drawn:
    """One chart as it was drawn: its two files, and which of them were written anew."""

    name: str
    html: Path
    pdf: Path
    written: list[Path] = field(default_factory=list)
    to_know: Sequence[str] = ()  #: what its author may not see of it (:func:`to_know_of`), each a sentence or two


def is_text(entry: object, name: Optional[str] = None) -> bool:
    """Whether a chart's entry is one that ChartBook draws: it says what to draw (``y``, ``y2``) or of which dataframe (``data``).

    When reading a stored snapshot from an earlier ChartBook (:func:`~chartbook.config.stored_version_build`),
    a chart that declares a ``path`` of its own in ``chartbook.toml`` is left as a script chart so
    historical manifests with author-defined ``data`` or ``y`` fields still render.
    """
    if not isinstance(entry, Mapping):
        return False
    if not ("y" in entry or "y2" in entry or isinstance(entry.get("data"), str)):
        return False
    from chartbook.config import stored_version_build

    if stored_version_build() and isinstance(entry.get("path"), str) and not entry.get("_text_chart"):
        return False
    return True


def _bare(key: object) -> str:
    """A field's name however it is typed: ``xlim``, ``x_lim`` and ``X-Lim`` are one."""
    return re.sub(r"[-_ ]", "", str(key)).casefold()


#: Fields that somebody may try on a chart written as text, each with what to do
_A_NOTE = "What stands under a chart is its `caption`. Write it there."
_ITS_LIMITS = "A chart is drawn whole, and a claim or a note shows a part of it: under the claim, `shown_by` with these limits."
_A_LABEL = 'A label belongs to a line: y.dgs10 = { label = "10-year" }.'
_ITS_AXIS = 'An axis says the unit of its series, which the dataframe declares: series.dgs10 = { name = "10-year", unit = "pct" }.'
_A_LOOK = "The charts of a project have one look, `chart_style` under `[project]`. For a chart that looks otherwise, draw it with a script."
_TWO_KINDS = "`y` is drawn as lines or, with type = \"bar\", as bars side by side, and `y2` as lines. For another kind of chart, draw it with a script."
_IN_THE_BUILD = "A chart draws the numbers as they are. Make the column in the script that writes the dataframe."
_ON_THE_DATAFRAME = "That is said where the dataframe is declared. Of a chart, `data` names the dataframe, `x` the column along the bottom, and `y` the columns to draw."
_A_PIVOT = 'For a long table with one entity column, reshape it with `pivot`: pivot = { on = "country", values = "spread" }.'
_A_SHADE = 'Shade explicit intervals with `shade`: shade = [{ label = "Recession", x = ["2020-02", "2020-04"] }] or { label = "NBER recessions", data = "dataframe/recessions", start = "peak", end = "trough" }.'
_ROWS = "A chart is drawn of every row. Make a dataframe of the rows you want in the build, and name that one."
_NOT_READ = {_bare(key): why for key, why in {
    "kind": 'How a chart is drawn is its `type`: write type = "bar", or nothing for lines.',
    "title": "The title of a chart is its `name`. Write it there.",
    "subtitle": _A_NOTE, "note": _A_NOTE, "notes": _A_NOTE,
    "sources": "The line of sources is made from the `sources` of its dataframes. To write the whole line yourself, use `sources_line`.",
    **{key: _ITS_LIMITS for key in ("x_range", "y_range", "y2_range", "range", "start", "end", "begin", "since", "until", "from", "to", "x_lim", "y_lim", "y2_lim", "x_limits", "y_limits", "x_min", "x_max", "y_min", "y_max")},
    **{key: 'For a log axis, write y_scale = "log".' for key in ("log", "scale", "log_y", "y_log", "log_scale")},
    "legend": "A chart of more than one line has a legend by itself, with the `label` of each line, or else its name.",
    "y3": "A chart has two vertical axes, `y` and `y2`. Make two charts.",
    "y2_scale": 'The axis on the left can be a log one, y_scale = "log", in a chart without `y2`.',
    "recessions": _A_SHADE, "shading": _A_SHADE, "shaded": _A_SHADE,
    "label": _A_LABEL, "labels": _A_LABEL, "formula": 'A formula belongs to a line: y.slope = "dgs10 - dgs2".',
    "unit": _ITS_AXIS, "x_label": _ITS_AXIS, "y_label": _ITS_AXIS, "y2_label": _ITS_AXIS,
    "chart_style": _A_LOOK, "shown_by": "A claim says which chart it shows, with `shown_by`. Write it there.",
    **{key: _ON_THE_DATAFRAME for key in ("date_col", "series", "key_col", "key_cols", "columns", "table", "table_path", "source", "format", "read_options", "trained_on")},
    **{key: "What is written of a chart is its `docs`, or the file that `docs_path` names." for key in ("body", "body_path")},
    "order_by": _IN_THE_BUILD, "sort": _IN_THE_BUILD,
    "filter": _ROWS, "where": _ROWS, "query": _ROWS,
    "pick": _A_PIVOT, "picks": _A_PIVOT, "value": _A_PIVOT, "values": _A_PIVOT,
    "by": _A_PIVOT, "hue": _A_PIVOT, "color_by": _A_PIVOT, "group": _A_PIVOT, "group_by": _A_PIVOT, "lines": _A_PIVOT, "entity": _A_PIVOT,
}.items()}
#: Words of these that a field of one's own may have too, as `sample_size` does: they are a drawing's where they are the whole of it
_WORDS_OF_ANY = frozenset({"size", "text", "range", "window", "mean", "average", "mode", "box", "mark", "right", "left", "style", "shift", "width", "height", "area", "scaled", "trace", "symbol", "symbols", "band", "bands", "background", "layout"})
#: What stands beside a word of a drawing in the name of one of its options, as in `show_legend` and `line_width`
_BESIDE_ONE = frozenset("""x y y1 y2 x2 show hide visible enable enabled use no on off with is set position pos loc location title titles label labels name format angle rotation family weight type kind map col cols row rows
    group grouped line lines gap gaps between to zero ratio pct percent order reverse reversed min max major minor step interval ticks top bottom upper lower inside outside primary secondary second point points
    error values vals step steps side edge border face custom default chart plot figure fig""".split())
#: Two that are a field of one's own as they stand: the tick size of a market, and that a series is normalized
_ONES_OWN = frozenset({"ticksize", "normalized", "normalised"})
#: Words that a field of a drawing library has, of Plotly, matplotlib, Vega or ggplot: whoever writes one means it to be drawn, and no list has them all
_WORDS_OF_A_DRAWING = (
    (re.compile(r"(stack|stacked|stackgroup|bar|bars|barmode|barstack|dodge|mode|mark|marks|scatter|area|fill|filled|pie|heatmap|histogram|hist|bins|box|orientation|horizontal|facet|facets|subplot|subplots|trace|traces|encoding)"), _TWO_KINDS),
    (re.compile(r"([xy]2?axis2?|axis|axes|[xy]2?ticks?|ticks?|ticklabels|tickformat|secondary|twinx|right|left)"), "A chart makes its own axes and their marks. " + _ITS_AXIS + " What is read on the right is `y2`."),
    (re.compile(r"(annotations?|annotate|text|[hv]lines?|(ax)?[hv]rect|(ax)?[hv]span|ax[hv]line|arrows?|shapes?|band|bands)"), "A chart has no words or lines of its own on it. " + _A_SHADE + " For more, draw the chart with a script."),
    (re.compile(r"(limits?|domain|range|rangeslider|rangemode|zoom|[xy]window|window)"), _ITS_LIMITS),
    (re.compile(r"(colou?rs?|colou?rscale|colou?rway|palette|cmap|theme|template|style|font|fonts|fontsize|size|figsize|width|height|aspect|dpi|margins?|opacity|alpha|dash|dashes|dashed|linestyle|linewidth|linestyles|markers?|markersize|symbols?|grid|gridlines|background|layout|hover|hovermode|hovertemplate|tooltips?|smooth|interpolate|interpolation|spline)"), _A_LOOK),
    (re.compile(r"(rolling|moving|lag|lags|shift|diff|cumulative|cumsum|normali[sz]e|rebased?|resample|aggregate|agg|average|mean|transform|scaled?)"), _IN_THE_BUILD),
)


def _why_not_read(key: str, said: object = None) -> Optional[str]:
    """Why a field that somebody gave a chart written as text does nothing, and what to do; None of one that is read, and of one of their own, such as ``author``.

    An option of a drawing is known by all of its words: ``legend_position`` is one, and ``legend_note`` is somebody's own.
    """
    from chartbook.manifest import _ASSET_KEYS

    if key in SPEC_KEYS or key == "series" and isinstance(said, list):  # the names of its series, which its page lists
        return None
    if _bare(key) in _NOT_READ or key in _ASSET_KEYS or key.startswith("_"):
        return _NOT_READ.get(_bare(key))
    if _bare(key) in _ONES_OWN:
        return None

    def of(word: str) -> Optional[str]:
        return _NOT_READ["legend"] if word == "legend" else next((why for pattern, why in _WORDS_OF_A_DRAWING if pattern.fullmatch(word)), None)

    words = [word.casefold() for word in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+", key)]
    if not all(word.isdigit() or word in _BESIDE_ONE or word in _WORDS_OF_ANY or of(word) for word in words):
        return of(_bare(key))
    return next((why for word in (_bare(key), *(one for one in words if one not in _WORDS_OF_ANY)) if (why := of(word))), None)


def paths_of(name: str) -> tuple[str, str]:
    """The page and the PDF a chart is drawn in, as a manifest would declare them."""
    return f"{DRAWN_IN}/{name}.html", f"{DRAWN_IN}/{name}.pdf"


def expand(raw_manifest: dict) -> None:
    """Give each chart written as text the fields every chart has: where its files are, and the dataframes it reads.

    Nothing is refused here: this is run on whatever is read, a snapshot's
    manifest too, and :func:`read_spec` says what is wrong as a manifest is
    loaded. A ``path`` the entry gives itself is left, for that to refuse.
    """
    charts = raw_manifest.get("charts")
    if not isinstance(charts, dict):
        return
    for name, entry in charts.items():
        if not isinstance(name, str) or not is_text(entry, name):
            continue
        entry["_text_chart"] = True
        html, pdf = paths_of(name)
        entry.setdefault("path", html)
        entry.setdefault("preview_path", pdf)
        deps: list[str] = []
        data = entry.get("data")
        if isinstance(data, str) and (data := data.strip()):
            deps.append(data)
        shade = entry.get("shade")
        if isinstance(shade, list):
            for item in shade:
                if isinstance(item, Mapping):
                    sdata = item.get("data")
                    if isinstance(sdata, str) and (sdata := sdata.strip()) and sdata not in deps:
                        deps.append(sdata)
        declared = entry.get("depends_on", [])
        if isinstance(declared, list):
            added = [one for one in deps if one not in declared]
            if added:
                entry["depends_on"] = [*added, *declared]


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
    data = data.strip()
    if given is None:
        other = next((key for key in entry if key != "y2" and key.casefold().startswith("y")), None)
        if other is not None:
            raise TextChartError(f"`{other}` is not read. What a chart draws is its `y`: y = [\"dgs10\", \"dgs2\"].")
        if "pivot" in entry:
            raise TextChartError("`pivot` makes a line of each name in its `on` column, and `y`, which of them to draw, is missing. Write their names as the table has them, such as y = [\"Italy\", \"Spain\"], or with a short key, y.us = { column = \"United States\" }.")
        raise TextChartError("`data` names a dataframe, and `y`, what to draw of it, is missing" + (" (`y2` is what is read on the right beside it)" if "y2" in entry else "") + f". Write both:\n{example}")
    try:
        ref = parse_asset_ref(data, require_kind=True)
    except ValueError:
        meant = f'data = "dataframe/{data}"' if _KEY.fullmatch(data) else 'data = "dataframe/treasury_yields", the name that chartbook.toml gives it'
        raise TextChartError(f"`data` names a dataframe by its kind and its name, and {data!r} does not. Write {meant}.") from None
    if ref.kind != "dataframe" or ref.part is not None:
        raise TextChartError(f'data = "{data}" is not a dataframe. Write data = "dataframe/<name>".')
    pivot = _read_pivot(entry)
    beside = _lines_of_columns(entry)
    lines = _read_lines("y", given, allow_unit=pivot is not None, beside=beside) + (
        [replace(one, right=True) for one in _read_lines("y2", entry["y2"], allow_unit=pivot is not None, beside=beside)] if "y2" in entry else []
    )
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
    scale = entry.get("y_scale", "linear")
    if scale not in SCALES:
        raise TextChartError(f'`y_scale` is "log", or "linear", which it is without it. {scale!r} is neither.')
    if scale == "log" and drawn_as == "bar":
        raise TextChartError('y_scale = "log" is for lines: a bar stands on 0, which a log axis never reaches.')
    if scale == "log" and "y2" in entry:
        raise TextChartError('A chart with a log axis has no `y2`: the numbers of the two would not stand at the same lines. Make two charts.')
    shade = _read_shade(entry, log=scale == "log")
    for key in entry:
        why = _why_not_read(key, entry[key])
        if why is not None:
            raise TextChartError(f"`{key}` is not read. {why}")
    for key in ("caption", "sources_line"):
        check_text(key, entry.get(key))
    return Spec(data=data, lines=tuple(lines), x=x, type=drawn_as, log=scale == "log", pivot=pivot, shade=shade)


def refused(manifest: Mapping[str, Any]) -> Optional[str]:
    """What is wrong with the first chart of a manifest whose entry ChartBook would refuse to draw (:func:`read_spec`); None where none is."""
    for name in names_in(manifest):
        try:
            read_spec(name, manifest["charts"][name])
        except TextChartError as error:
            return f"[charts.{name}]: {error}"
    return None


def _read_pivot(entry: Mapping[str, Any]) -> Optional[Pivot]:
    """Read ``pivot = { on = "country", values = "spread" }``."""
    raw = entry.get("pivot")
    if raw is None:
        return None
    example = 'pivot = { on = "country", values = "spread" }'
    if not isinstance(raw, Mapping):
        raise TextChartError(f"`pivot` takes a table with `on` and `values`, such as {example}.")
    if "columns" in raw and "on" not in raw:
        raise TextChartError(f'`pivot` uses Polars\' key `on`, not `columns`. Write {example}.')
    if "index" in raw:
        raise TextChartError(f'`pivot` uses the chart\'s `x` (or the dataframe\'s `date_col`) as the index, not `index`. Write {example}.')
    other = sorted(set(raw) - _PIVOT_KEYS)
    if other:
        raise TextChartError(f"`pivot` has {other[0]!r}, which is not read. It takes `on` and `values`, such as {example}.")
    on, values = raw.get("on"), raw.get("values")
    if not isinstance(on, str) or not on.strip():
        raise TextChartError(f"`pivot`: `on` is the name of one entity column, in quotes, such as {example}.")
    if not isinstance(values, str) or not values.strip():
        raise TextChartError(f"`pivot`: `values` is the name of one numeric column, in quotes, such as {example}.")
    return Pivot(on=on.strip(), values=values.strip())


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _as_bound(value: object) -> Union[str, int, float]:
    """Normalize a single inline x-bound: non-bool finite number, ISO date/datetime string, or empty string for open-ended."""
    if isinstance(value, bool):
        raise TextChartError("`shade`: a bound is a date or a number, not a boolean.")
    if isinstance(value, datetime):
        return value.isoformat()  # with its offset, where it has one (_on_the_axis)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise TextChartError("`shade`: a bound must be a finite number.")
        return value
    if isinstance(value, str):
        return value.strip()
    raise TextChartError("`shade`: each bound is a date in quotes, a number, or \"\" for an open end.")


def _read_pairs(raw: object, key: str) -> list[tuple[Any, Any]]:
    """Read either ``[a, b]`` or ``[[a, b], ...]``."""
    if not isinstance(raw, list) or not raw:
        raise TextChartError(f"`shade`: `{key}` is a pair [start, end] or a list of pairs [[start, end], ...].")
    if isinstance(raw[0], list):
        if not all(isinstance(one, list) and len(one) == 2 for one in raw):
            raise TextChartError(f"`shade`: every interval in `{key}` is a two-element pair [start, end].")
        return [(one[0], one[1]) for one in raw]
    if len(raw) != 2:
        raise TextChartError(f"`shade`: `{key}` is a two-element pair [start, end] or a list of pairs.")
    return [(raw[0], raw[1])]


def _read_shade(entry: Mapping[str, Any], *, log: bool) -> tuple[Shade, ...]:
    """Read ``shade = [...]``: inline ``x`` bands, inline ``y`` bands, or ``(start, end)`` interval dataframes."""
    from chartbook.refs import parse_asset_ref

    raw = entry.get("shade")
    if raw is None:
        return ()
    if isinstance(raw, str):
        raise TextChartError(
            f'`shade` takes a list of explicit intervals, not a 0/1 column name ({raw!r}). '
            'Write shade = [{ label = "Recession", x = ["2020-02", "2020-04"] }], '
            'shade = [{ label = "Target", y = [1.5, 2.5] }], '
            'or shade = [{ label = "NBER recessions", data = "dataframe/recessions", start = "peak", end = "trough" }].'
        )
    if not isinstance(raw, list) or not raw:
        raise TextChartError('`shade` is a non-empty list of interval tables, such as shade = [{ label = "Out-of-sample", x = ["2020-01", "2024-12"] }].')
    if len(raw) > MOST_SHADES:
        raise TextChartError(f"`shade` has {len(raw)} entries, and a chart has at most {MOST_SHADES}, each in a colour of its own. One entry takes as many intervals as there are: x = [[\"2001-03\", \"2001-11\"], [\"2007-12\", \"2009-06\"]].")
    result: list[Shade] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise TextChartError("`shade`: each entry is a table with `x`, `y`, or `data`/`start`/`end`.")
        other = sorted(set(item) - _SHADE_KEYS)
        if other:
            raise TextChartError(f"`shade` has {other[0]!r}, which is not read. Allowed keys: {', '.join(sorted(_SHADE_KEYS))}.")
        label = item.get("label")
        if label is not None and (not isinstance(label, str) or not label.strip()):
            raise TextChartError("`shade`: `label` is non-empty text, in quotes.")
        label = label.strip() if isinstance(label, str) else None
        has_x, has_y = "x" in item, "y" in item
        has_data = any(k in item for k in ("data", "start", "end"))
        if sum((has_x, has_y, has_data)) != 1:
            raise TextChartError("`shade`: each entry specifies exactly one of `x`, `y`, or `data` with `start` and `end`.")
        if has_x:
            pairs = []
            for a, b in _read_pairs(item["x"], "x"):
                ba, bb = _as_bound(a), _as_bound(b)
                if ba == "" and bb == "":
                    raise TextChartError('`shade`: an `x` interval cannot leave both ends open ("", "").')
                if _is_number(ba) and _is_number(bb) and ba >= bb:
                    raise TextChartError(f"`shade`: `x` interval [{ba}, {bb}] must have start < end.")
                pairs.append((ba, bb))
            result.append(Shade(label=label, x=tuple(pairs)))
        elif has_y:
            pairs_y: list[tuple[float, float]] = []
            for a, b in _read_pairs(item["y"], "y"):
                if not (_is_number(a) and _is_number(b)):
                    raise TextChartError("`shade`: `y` bounds must be finite numbers, such as y = [1.5, 2.5].")
                fa, fb = float(a), float(b)
                if fa >= fb:
                    raise TextChartError(f"`shade`: `y` interval [{a}, {b}] must have low < high.")
                if log and fa <= 0:
                    raise TextChartError(f'`shade`: `y` interval [{a}, {b}] goes to zero or below, which y_scale = "log" never reaches.')
                pairs_y.append((fa, fb))
            result.append(Shade(label=label, y=tuple(pairs_y)))
        else:
            sdata, start, end = item.get("data"), item.get("start"), item.get("end")
            if not isinstance(sdata, str) or not sdata.strip():
                raise TextChartError('`shade`: `data` names an interval dataframe, such as data = "dataframe/nber_recessions".')
            try:
                ref = parse_asset_ref(sdata, require_kind=True)
            except ValueError:
                raise TextChartError(f'`shade`: `data` = {sdata!r} must name a dataframe by kind and name, such as "dataframe/nber_recessions".') from None
            if ref.kind != "dataframe" or ref.part is not None:
                raise TextChartError(f'`shade`: data = "{sdata}" is not a dataframe.')
            if not isinstance(start, str) or not start.strip() or not isinstance(end, str) or not end.strip():
                raise TextChartError('`shade`: a data-backed band needs `start` and `end` column names, such as start = "peak", end = "trough".')
            result.append(Shade(label=label, data=sdata.strip(), start=start.strip(), end=end.strip()))
    return tuple(result)


def check_text(key: str, value: object) -> None:
    """Refuse a ``caption`` or a ``sources_line`` that is no text. An empty ``sources_line`` is refused: a chart's sources are never left out without a word."""
    if value is None:
        return
    if not isinstance(value, str):
        raise TextChartError(f"`{key}` is text, in quotes.")
    if key == "sources_line" and not value.strip():
        raise TextChartError("`sources_line` is empty. Write the whole line, or remove it, and ChartBook makes it from the dataframes' `sources`.")


def _lines_of_columns(entry: Mapping[str, Any]) -> list[Line]:
    """The lines of a chart that are one column each, as far as they can be read: what a message about another line needs to know of them."""
    return [
        Line(one["key"], one["column"], one.get("label"), unit=one.get("unit"), right=axis == "y2")
        for axis in ("y", "y2") for one in chartwords.lines_of({axis: entry.get(axis)}) if "column" in one
    ]


def _read_lines(axis: str, given: object, *, allow_unit: bool = False, beside: Sequence[Line] = ()) -> list[Line]:
    """The lines that ``y`` or ``y2`` names.

    :param beside: The lines of both that are one column each, for a message (:func:`_lines_of_columns`).
    """
    listed = f'`{axis}` is a list of series, such as {axis} = ["dgs10", "dgs2"].'
    if isinstance(given, str):
        if _KEY.fullmatch(given):
            raise TextChartError(f'{axis} = "{given}" is one word, and `{axis}` is a list. Write {axis} = ["{given}"].')
        raise TextChartError(f"A formula has a short key, by which its points are cited. {_with_a_short_key(axis, given, pivoted=allow_unit)}")
    if isinstance(given, list):
        number = next((one for one in given if isinstance(one, int) and not isinstance(one, bool)), None)
        if number is not None:
            raise TextChartError(f'{listed} A name is in quotes, also where it is a number: {axis} = ["{number}"].')
        if not all(isinstance(one, str) for one in given):
            raise TextChartError(listed)
        if len(set(given)) < len(given):
            raise TextChartError(f"`{axis}` names {next(one for one in given if given.count(one) > 1)!r} twice.")
        lines = [Line(one, one) for one in given]
    elif isinstance(given, Mapping):
        lines = [_read_line(axis, str(key), said, allow_unit=allow_unit, beside=beside) for key, said in given.items()]
    else:
        raise TextChartError(listed)
    if not lines:
        raise TextChartError(f"`{axis}` is empty: name at least one series to draw" + (", or remove it." if axis == "y2" else "."))
    for line in lines:
        if not _KEY.fullmatch(line.key) or line.key in (".", ".."):
            how = _with_a_short_key(axis, line.key, pivoted=allow_unit) if isinstance(given, list) else f"Write {_as_written(replace(line, key='short_key', right=axis == 'y2'))}"
            raise TextChartError(f"{line.key!r} cannot be part of an address (#{line.key}/2026-12-31), which takes letters, digits, '.', '_' and '-'. {how}")
    return lines


def _names_apart(
    line: Line, names: Sequence[chartnames.Found], *, pivoted: bool, beside: Sequence[Line] = (), series: Mapping[str, Any] = {}, taken: Collection[str] = (),
) -> Optional[str]:
    """How to write a formula with *names* that a formula cannot have, each by a short one that is said beside it. None where the formula is not read then either.

    :param beside: The lines that are one column each. With ``pivot``, a formula has an entity by the key of its line.
    :param series: The dataframe's, where they are known. Without ``pivot``, a formula has a column by the key of its series.
    :param taken: Names that none of the short ones may be.
    """
    text, short, said = str(line.formula), {}, []
    others = set(re.findall(r"\w+", chartnames.put_in(text, [(one, " ") for one in names])))
    used = {line.key, *others, *taken, *(one.key for one in beside), *series}
    for name in dict.fromkeys(one.name for one in names):
        if chartnames.fits(name):  # in quotes
            short[name] = name
            continue
        if pivoted:
            key, column, now = next(((one.key, one.column, one) for one in beside if name in (one.key, one.column)), (None, name, None))
        else:
            key, now = next(((key, one) for key, one in series.items() if isinstance(one, Mapping) and name in (key, one.get("column", key))), (None, {}))
            column = str(now.get("column", key or name))
        if key is not None and chartnames.fits(key):
            short[name] = key
            continue
        short[name] = chartnames.short(name, used)
        used.add(short[name])
        if pivoted:
            written = _as_written(replace(now, key=short[name]) if now else Line(short[name], column, right=line.right))
            old = f"{'y2' if now and now.right else 'y'}.{_toml_key(key)}" if key is not None else ""
        else:
            table = {"column": column, **{one: its for one, its in (now or {}).items() if isinstance(its, str) and one != "column"}}
            written = f"series.{short[name]} = {{ {', '.join(f'{one} = {_in_quotes(its)}' for one, its in table.items())} }}"
            old = f"series.{_toml_key(key)}" if key is not None else ""
        said.append(written + (f" in the place of {old}" if old else ""))
    text = chartnames.put_in(text, [(one, short[one.name]) for one in names])
    try:
        formulas.parse(text)
    except formulas.FormulaError:
        return None
    formula = _as_written(replace(line, formula=text))
    if not said:
        return f"Write {formula}"
    if pivoted:
        return f"Write {' and '.join([*said, formula])}"
    unit = "" if all(" unit = " in one for one in said) else ", with the unit if it has one"
    return f"Where the dataframe is declared, give it a short name, {' and '.join(said)}{unit}. Then write {formula}"


def _with_names_apart(line: Line, *, pivoted: bool, beside: Sequence[Line] = ()) -> Optional[str]:
    """What to write in the place of a formula that is not read because of a name in it, such as United States, 10Y or T&T; None where that is not why."""
    text = str(line.formula)
    found = chartnames.unread(text)
    numbers = [] if found or re.search(r"[^\W\d]", text) else chartnames.unread_numbers(text)
    if not found and len(numbers) < 2:
        return None
    how = _names_apart(line, found or numbers, pivoted=pivoted, beside=beside)
    if how is None:
        return None
    names = list(dict.fromkeys(one.name for one in found))
    quoted = [one.name for one in found if text[one.begins:one.ends] != one.name]
    said = f"A formula cannot have {' and '.join(map(repr, names))} as {'it is' if len(names) == 1 else 'they are'}: such a name goes by a short one. {how}" if found else f"It names no series. If its numbers are names in the data, each goes by a short one. {how}"
    glued = next((one for one in names if one not in quoted and chartnames.has_a_sign(one)), None)
    if glued is not None:
        said += f". If a sign in {glued!r} is the formula's, write it with a space on both sides"
    return said if quoted else f"{said}. If all of it is the name of one column, write {_as_written(replace(line, column=text, formula=None, unit=None))}"


def _with_a_short_key(axis: str, text: str, *, pivoted: bool = False) -> str:
    """How to write a line that is given as *text* alone: a formula, or the name of a column. Of one that may be either, each."""
    said = _in_quotes(text)
    column = f"{axis}.short_key = {{ column = {said} }}"
    try:
        formulas.parse(text)
    except formulas.FormulaError as error:
        apart = _with_names_apart(Line("short_key", "short_key", formula=text, right=axis == "y2"), pivoted=pivoted)
        if apart is not None:
            return apart
        if re.search(r"\w\(", text) and not chartnames.is_one_name(text):  # a.log()
            return f"As a formula, {error} If it is the name of a column, write {column}"
        return f"Give the line a short key: {column}"
    return f"Give the line a short key: {axis}.short_key = {said} if it is a formula, and {column} if that is the name of a column."


def _read_line(axis: str, key: str, said: object, *, allow_unit: bool = False, beside: Sequence[Line] = ()) -> Line:
    if isinstance(said, str):
        said = {chartwords.drawn_from(said): said}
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
        if "unit" in said and not allow_unit:
            raise TextChartError(f"{at} has a `unit`, which is for a formula. What a series is in is said where the dataframe is declared: series.{said.get('column', key)}.unit")
        return Line(key, said.get("column", key), said.get("label"), unit=said.get("unit"))
    if "column" in said:
        raise TextChartError(f"{at} has a `column` and a `formula`, and a line is one of the two.")
    try:
        formulas.parse(formula)
    except formulas.FormulaError as error:
        apart = _with_names_apart(Line(key, key, said.get("label"), formula, said.get("unit"), right=axis == "y2"), pivoted=allow_unit, beside=beside)
        if apart is not None:
            raise TextChartError(f"{at} = {_in_quotes(formula)} is not read. {apart}") from None
        if chartnames.is_one_name(formula):
            raise TextChartError(f"{at} = {_in_quotes(formula)} is no formula. If all of it is the name of one column, write {axis}.{_toml_key(key)} = {{ column = {_in_quotes(formula)} }}") from None
        raise TextChartError(f'{at} = "{formula}" is read as a formula, and {error} If it is the name of a column, write {axis}.{_toml_key(key)} = {{ column = {_in_quotes(formula)} }}') from None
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
        return "Index" if unit == "index" else unit
    base, _, scale = spec.canonical.split("/", 1)[0].partition(":")
    words = spec.currency or _UNIT_WORDS[base]
    if scale:
        words = _SCALE_WORDS[scale] + ("" if base == "count" else f" of {spec.currency or words.lower()}")
    if not spec.period:
        return words
    words, bracket, rest = words.partition(" (")
    return f"{words} per {_PERIOD_WORDS[spec.period]}{bracket}{rest}"


def words_after_a_value(unit: Optional[str]) -> str:
    """A unit as it is said after a number: 4.18 percent, 3 billions of USD, 12 per month; "" of one that is counted."""
    words = unit_words(unit)
    for none in _NOT_AFTER_A_VALUE:
        if words == none or words.startswith(f"{none} "):
            words = words[len(none):].strip()
    return words if words == unit or not re.match("[A-Z][a-z]", words) else words[0].lower() + words[1:]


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
        return column.dt.strftime("%F").to_list()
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
        nowhere = next((one for one in found if one is None or isinstance(one, float) and math.isinf(one)), 0)
        if nowhere != 0:
            raise TextChartError(f"{name!r} of {data} is {'not a number (NaN)' if nowhere is None else 'infinite'} in one of its rows, which has no place along the axis. Leave that row out in the script that writes the dataframe.")
        return found
    raise TextChartError(f"{name!r} of {data} is {column.dtype}: a chart is drawn over dates or numbers.")


def _numbers(column) -> list:
    """A column's numbers, with None for one that is missing; of a 32-bit one, the shortest number that is the same."""
    import polars as pl

    if column.dtype == pl.Float32:
        column = column.cast(pl.String).cast(pl.Float64)
    elif not column.dtype.is_integer():
        column = column.cast(pl.Float64)
    return (column.fill_nan(None) if column.dtype == pl.Float64 else column).to_list()


#: The days from one value to the next of a series with one a day, a week, a month, a quarter or a year: of business days, of 13 weeks and of a month's last Friday too
_APART = {"day": (1, 1), "week": (6, 8), "month": (27, 35), "quarter": (88, 95), "year": (360, 371)}
_MONTHS_IN = {"month": 1, "quarter": 3, "year": 12}
#: How many days without a value a daily line goes on over: a week of holidays, with the weekends on both its sides
_HOLIDAY = 10
#: How many steps on each side of a long one say how often the series has a value there
_NEAR = 6
#: Two steps that are less than this many times apart are as long as each other: 28 days and 35 are, a month and two are not
_ALIKE = 1.4


def _day_numbers(x: list):
    """Dates along the axis as days since 1970, in an array; None of those with a time of day."""
    import numpy

    return numpy.array(x, dtype="datetime64[D]").astype("int64") if not any("T" in one for one in x) else None


def _days(x: list) -> Optional[list[date]]:
    """The dates along the axis; None of numbers, names and times of day."""
    return [date.fromisoformat(one) for one in x] if _dated(x) and not any("T" in one for one in x) else None


def _frequency(steps: list[int]) -> Optional[str]:
    """How often a series has a value, by the days from each to the next; None of dates at no regular step, such as those of events."""
    middle = statistics.median_low(steps) if steps else 0
    return next((every for every, (least, most) in _APART.items() if least <= middle <= most and 2 * sum(least <= one <= most for one in steps) >= len(steps)), None)


def _name_of_dates(days) -> Optional[str]:
    """What the pointer calls the dates of a chart's lines, all of them together, each once and in order: a month, a quarter or a year, as Plotly names it. None where each is a day to name.

    A date stands for its month where each is at the same place in its month: the 1st, the 15th, or one of its first or last days. Those of events are not.
    """
    import numpy

    least = int(numpy.diff(days).min()) if len(days) > 1 else 0
    if least < _APART["month"][0]:
        return None
    months = days.astype("datetime64[D]").astype("datetime64[M]")
    after = days - months.astype("datetime64[D]").astype("int64")
    before = (months + numpy.timedelta64(1, "M")).astype("datetime64[D]").astype("int64") - days
    if after.min() != after.max() and after.max() > 3 and before.max() > 4:
        return None
    return "M12" if least >= _APART["year"][0] else "M3" if least in range(_APART["quarter"][0], _APART["quarter"][1] + 1) else "M1"


def _few_digits(y: list) -> str:
    """How the pointer says the numbers of a formula: with five digits, or as many as the largest has before its point. 1.485895664 is no more exact than 1.4859."""
    whole = max((len(str(int(abs(one)))) for one in y if one is not None), default=1)
    return f",.{max(5, whole)}~r"


def _number_of_period(day: date, every: str) -> int:
    """The week, month, quarter or year that a day is in, as a number: two that follow each other are one apart. A week begins on a Monday."""
    return (day.toordinal() - 1) // 7 if every == "week" else (day.year * 12 + day.month - 1) // _MONTHS_IN[every]


def _is_whole(a: int, b: int, every: str) -> bool:
    """Whether no value is missing between two days that follow each other. A quarter that ends on June 30, and the next on October 1, are two in a row too."""
    if every == "day":
        return b - a - 1 <= _HOLIDAY
    first, last = (date.fromordinal(one + _1970) for one in (a, b))
    return b - a <= _APART[every][1] or _number_of_period(last, every) - _number_of_period(first, every) <= 1


_1970 = date(1970, 1, 1).toordinal()


def _holes(days: list[int]) -> list[int]:
    """Which steps of a series pass over a value that is missing, by the days on which it has one.

    Each long step is judged by the steps near it, on both sides, since a series may be quarterly until 1977 and monthly from then on.
    It is a hole where one side says so (:func:`_is_a_hole`) and the other does not say otherwise, or where it is one of a few long ones
    in a row with the same regular series before and after them. Where that is not clear, the line is joined.
    """
    steps = [b - a for a, b in zip(days, days[1:])]
    if not steps or max(steps) <= _HOLIDAY + 1:
        return []
    found = []
    for at, step in enumerate(steps):
        if step <= _HOLIDAY + 1:
            continue
        before, after = steps[max(0, at - _NEAR):at][::-1], steps[at + 1:at + 1 + _NEAR]
        if step < _ALIKE * min(before + after, default=step):
            continue
        said = [_is_a_hole(days[at], days[at + 1], near) for near in (before, after)]
        if True in said and False not in said or _is_among_holes(steps, at, days):
            found.append(at)
    return found


def _is_among_holes(steps: list[int], at: int, days: list[int]) -> bool:
    """Whether a step is one of a few long ones, as of a monthly series that lacks every second month of a year: it is as long as those beside it, and before and after them the series is monthly."""
    first, last = at, at
    while first > 0 and steps[first - 1] * _ALIKE > steps[at] and last - first < _NEAR:
        first -= 1
    while last + 1 < len(steps) and steps[last + 1] * _ALIKE > steps[at] and last - first < _NEAR:
        last += 1
    around = steps[max(0, first - _NEAR):first][::-1], steps[last + 1:last + 1 + _NEAR]
    return last - first < _NEAR and all(_is_a_hole(days[at], days[at + 1], near) for near in around) and len({_frequency(near) for near in around}) == 1


def _is_a_hole(a: int, b: int, near: list[int]) -> Optional[bool]:
    """Whether a value is missing between two days, by the steps on one side of them, the nearest first; None where they do not say.

    They say so where they are those of a regular series, and this is more than one of its steps. They deny it where it is one, where
    there are three or more at no regular step, as of events or decades, and where the one or two that there are are as long as this.
    A regular series that begins further off, past more than a lone value, says nothing of this one.
    """
    every = _frequency(near)
    if every is not None:
        least, most = _APART[every]
        return not _is_whole(a, b, every) if any(least <= one <= most for one in near[:2]) else None
    return False if len(near) >= 3 or near and all((b - a) / _ALIKE < one < (b - a) * _ALIKE for one in near) else None


def _line_through(x: list, y: list, days) -> tuple[list, list]:
    """A line's points, all of them, with an empty place where the line is broken.

    Over dates, a row that is empty says the same as a row that is not there, and the dates on which the series has a value
    say where one is missing (:func:`_holes`). Over anything else an empty row breaks the line, unless no two rows side by
    side have a value: no line could be seen otherwise.

    :param days: The places along the axis as day numbers (:func:`_day_numbers`), or None.
    """
    held = [i for i, one in enumerate(y) if one is not None]
    if not held:
        return [], []
    if days is None and any(b - a == 1 for a, b in zip(held, held[1:])):
        return x[held[0]:held[-1] + 1], y[held[0]:held[-1] + 1]
    kept_x, kept_y = [x[i] for i in held], [y[i] for i in held]
    if days is not None:
        there = days[held].tolist()
        for at in reversed(_holes(there)):
            kept_x.insert(at + 1, date.fromordinal(there[at] + 1 + _1970).isoformat())
            kept_y.insert(at + 1, None)
    return kept_x, kept_y


def _lone(y: list) -> list[int]:
    """Where a value has a gap on both sides, or an end: a line passes through none of these, so each is drawn as a dot."""
    beside = [None, *y, None]
    return [i for i, one in enumerate(y) if one is not None and beside[i] is None and beside[i + 2] is None]


def _dots(key: str, label: str, color: str, x: list, y: list, *, right: bool) -> dict:
    """The dots of a line's lone points, as a trace of their own: as markers of the line, each of its points would be one, and a chart of fifty years slow.

    They are seen, and no more: the legend, the pointer and an address have the line, which holds their points too.
    """
    return {
        "type": "scatter", "mode": "markers", "name": label, "x": x, "y": y, "marker": {"size": 6, "color": color},
        "hoverinfo": "skip", "showlegend": False, "legendgroup": key, "cliponaxis": False, "meta": {"dots_of": key}, **({"yaxis": "y2"} if right else {}),
    }


def are_dots(trace: Mapping[str, Any]) -> bool:
    """Whether a trace is the lone points of another once more (:func:`_dots`)."""
    meta = trace.get("meta")
    return isinstance(meta, Mapping) and "dots_of" in meta


def _resolve_column(said: str, series: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]]:
    """Resolve a declared series key or raw column name against a dataframe's ``series`` table."""
    table = series.get(said)
    if isinstance(table, Mapping):
        return str(table.get("column", said)), table
    return said, next((one for one in series.values() if isinstance(one, Mapping) and one.get("column") == said), {})


def _unit_on_its_lines(said: str, lines: Sequence[Line]) -> Optional[str]:
    """What the lines of a pivoted chart say that the rows of *said* are in: rows of one column may be rates and volumes, and a formula of them has to know it.

    :raises TextChartError: Where two lines say two things of the same rows.
    """
    on_lines = {_canonical(line.unit): line for line in lines if line.unit and not line.formula and line.column == said}
    if len(on_lines) > 1:
        a, b = list(on_lines.values())[:2]
        raise TextChartError(f"{a.key!r} says that {said!r} is in {a.unit}, and {b.key!r} that it is in {b.unit}. Its rows are in one of the two. Write the same unit on both lines.")
    return next(iter(on_lines), None)


def _pivot_frame(spec: Spec, frame, series: Mapping[str, Any], x_name: str, wanted: list[str]) -> tuple[Any, str, dict[str, tuple[str, Mapping[str, Any]]], Mapping[str, Any]]:
    """Lazily filter and reshape a single-key long table without calling ``df.pivot`` (immune to regex/entity-name collisions and Polars 1.31 safe)."""
    import difflib

    import polars as pl

    from chartbook.formats import _this_column

    assert spec.pivot is not None
    schema = frame.collect_schema()
    columns = list(schema)
    on_col, _ = _resolve_column(spec.pivot.on, series)
    val_col, val_meta = _resolve_column(spec.pivot.values, series)
    x_col, x_meta = _resolve_column(x_name, series)
    x_use = x_col if x_col in schema else x_name
    for where, col in (("its `x`", x_use), ("`pivot.on`", on_col), ("`pivot.values`", val_col)):
        if col not in schema:
            near = difflib.get_close_matches(col, columns, n=1)
            shown = ", ".join(columns[:12]) + (", ..." if len(columns) > 12 else "")
            raise TextChartError(f"{where}: {spec.data} has no column {col!r}." + (f" Did you mean {near[0]!r}?" if near else "") + f" Its columns: {shown}.")
    if len({x_use, on_col, val_col}) < 3:
        raise TextChartError(f"`pivot`: `x` ({x_use!r}), `on` ({on_col!r}) and `values` ({val_col!r}) must be three distinct columns.")
    if not schema[val_col].is_numeric():
        raise TextChartError(f"`pivot.values`: {val_col!r} of {spec.data} is {schema[val_col]}, and a {spec.type} is drawn of numbers.")

    on_dtype = schema[on_col]
    if on_dtype == pl.String:
        on_expr = _this_column(on_col)
        typed_wanted: list[Any] = list(wanted)
    elif isinstance(on_dtype, (pl.Categorical, pl.Enum)):
        on_expr = _this_column(on_col).cast(pl.String)
        typed_wanted = list(wanted)
    elif on_dtype.is_integer():
        limits = _INT_LIMITS.get(str(on_dtype))
        typed_wanted = []
        for one in wanted:
            if not re.fullmatch(r"0|-?[1-9]\d*", one):
                raise TextChartError(f"`pivot.on`: {on_col!r} of {spec.data} is {on_dtype}, and {one!r} is not a plain integer.")
            parsed = int(one)
            if limits is not None and not (limits[0] <= parsed <= limits[1]):
                raise TextChartError(f"`pivot.on`: {one!r} is outside the range of {on_col!r} ({on_dtype}).")
            typed_wanted.append(parsed)
        on_expr = _this_column(on_col)
    else:
        raise TextChartError(f"`pivot.on`: {on_col!r} of {spec.data} is {on_dtype}. `pivot.on` takes a text, categorical or integer entity column."
            + (" Write it as whole numbers in the script that writes the dataframe, with .cast(pl.Int64) in polars, and name them in quotes." if on_dtype.is_float() else " Write it as text in the script that writes the dataframe."))

    narrow = (
        frame.select(
            _this_column(x_use).alias("_x"),
            on_expr.alias("_on"),
            _this_column(val_col).alias("_val"),
        )
        .drop_nulls("_x")
        .filter(pl.col("_on").is_in(typed_wanted))
        .collect()
    )
    present = set(narrow["_on"].unique().to_list())
    missing = next((said for said, typed in zip(wanted, typed_wanted) if typed not in present), None)
    if missing is not None:
        others = [str(one) for one in frame.select(on_expr.alias("_on")).drop_nulls().unique().collect()["_on"].sort().to_list()]
        needs = {line.key: formulas.names(formulas.parse(line.formula)) for line in spec.lines if line.formula}
        whole = next((line for line in spec.lines if line.formula in others and missing in needs[line.key]), None)
        if whole is not None:
            raise TextChartError(f"`pivot`: {whole.formula!r} is in {on_col} of {spec.data}, and is read as a formula. Write {_as_written(replace(whole, column=whole.formula, formula=None))}")
        for line in (line for line in spec.lines if line.formula and missing in needs[line.key]):
            signs = chartnames.signs_in_names(line.formula, others, set(needs[line.key]) - set(others))
            if signs:
                how = _names_apart(line, signs, pivoted=True, beside=[one for one in spec.lines if not one.formula], taken=others)
                raise TextChartError(f"`pivot`: {_listed_names(signs)} in {on_col} of {spec.data}, and a formula reads the signs in {'its name' if len(signs) == 1 else 'their names'} as its own. {how or 'Name it without them in the script that writes the dataframe.'}")
        near = [one for one in others if one.casefold() == missing.casefold()] or difflib.get_close_matches(missing, others[:20_000], n=1, cutoff=0.5)
        more = f" and {len(others) - 8:,} more" if len(others) > 8 else ""
        hint = f" Did you mean {near[0]!r}?" if near else f" It has {', '.join(others[:8])}{more}." if others else ""
        raise TextChartError(f"`pivot`: {spec.data} has no row where {on_col} is {missing!r}.{hint}")

    dups = narrow.filter(pl.struct(["_x", "_on"]).is_duplicated())
    if not dups.is_empty():
        bad_x, bad_on = dups["_x"][0], dups["_on"][0]
        colliding = frame.filter((_this_column(x_use) == bad_x) & (on_expr == bad_on)).collect()
        differs = [
            col for col in columns
            if col not in (x_use, on_col, val_col)
            and not schema[col].is_float()
            and not col.startswith("__index_level_")
            and colliding[col].n_unique() > 1
        ]
        more = f" Columns that differ on those rows: {', '.join(differs[:8])}. Filter or pivot in your build script." if differs else " Filter or pivot to one row per pair in your build script."
        shown_x = str(bad_x).removesuffix(" 00:00:00")
        raise TextChartError(f"{spec.data} has more than one row where {x_use} is {shown_x} and {on_col} is {bad_on!r}, and a {spec.type} has one value there.{more}")

    wide = narrow.group_by("_x", maintain_order=True).agg(
        [pl.col("_val").filter(pl.col("_on") == val).first().alias(f"_c{i}") for i, val in enumerate(typed_wanted)]
    )
    found = {}
    for i, said in enumerate(wanted):
        unit = val_meta.get("unit") or _unit_on_its_lines(said, spec.lines)
        found[said] = (f"_c{i}", {"name": said, **({"unit": unit} if unit else {})})
    return wide, "_x", found, x_meta


def _short_keys(spec: Spec, frame, series: Mapping[str, Any], wanted: Mapping[str, list[str]]) -> dict[str, str]:
    """Of the names in the formulas of a pivoted chart, those that are the key of another line, each with its entity: after ``y.us = { column = "United States" }``, ``us``. :raises TextChartError: Where the table has an entity of that very name too."""
    import polars as pl

    from chartbook.formats import _this_column

    assert spec.pivot is not None
    lines = {line.key: line.column for line in spec.lines if not line.formula and line.key != line.column}
    short = {said: lines[said] for line in spec.lines if line.formula for said in wanted[line.key] if said in lines}
    on_col, _ = _resolve_column(spec.pivot.on, series)
    if short and on_col in frame.collect_schema():
        both = frame.select(_this_column(on_col).cast(pl.String).alias("_on")).filter(pl.col("_on").is_in(list(short))).head(1).collect()
        if not both.is_empty():
            key = both["_on"][0]
            raise TextChartError(f"{key!r} in a formula is two things: the line of {short[key]!r}, and a {on_col} of {spec.data}. Give that line another key.")
    return short


def _entities_like_numbers(spec: Spec, frame, series: Mapping[str, Any], numbers: Collection[Decimal]) -> list[str]:
    """The entities of a pivoted table that a formula with these numbers may have meant; and the keys of its lines, which stand for entities there."""
    import polars as pl

    from chartbook.formats import _this_column

    assert spec.pivot is not None
    on_col, _ = _resolve_column(spec.pivot.on, series)
    dtype = frame.collect_schema()[on_col]
    if dtype.is_integer():
        low, high = _INT_LIMITS.get(str(dtype), (-math.inf, math.inf))
        its = frame.select(_this_column(on_col).alias("_on")).filter(pl.col("_on").is_in([int(one) for one in numbers if one == one.to_integral_value() and low <= one <= high]))
    else:
        its = frame.select(_this_column(on_col).cast(pl.String).alias("_on")).filter(pl.col("_on").str.contains(r"^[0-9.\s+*/()eE-]*[0-9][0-9.\s+*/()eE-]*$"))
    return [*map(str, its.unique().collect()["_on"].to_list()), *(line.key for line in spec.lines if not line.formula and line.key != line.column)]


def _refuse_numbers_that_are_names(spec: Spec, names_of: Callable[[Collection[Decimal]], Collection[str]], series: Mapping[str, Any]) -> None:
    """Refuse a formula with a number that is the name of something in the data too, such as the permno 10107 or a column 10: it would be drawn as the number, and nobody would see it.

    :param names_of: The names in the data that are like these numbers. It is asked only where a formula has a number.
    """
    numbers = {line.key: chartnames.numbers_in(line.formula) for line in spec.lines if line.formula}
    if not any(numbers.values()):
        return
    names = names_of({value for of in numbers.values() for value in of.values()})
    for line in spec.lines:
        found = chartnames.numbers_that_are_names(line.formula, names) if line.formula and numbers[line.key] else []
        if not found:
            continue
        keys = [one.key for one in spec.lines if not one.formula and one.key != one.column]
        name = repr(found[0].name)
        where = f"{name} is the key of a line" if found[0].name in keys else f"{name} is a column of {spec.data}" if spec.pivot is None else f"{name} is in {spec.pivot.on} of {spec.data}"
        text = str(line.formula)
        typed = text[found[0].begins:found[0].ends]
        how = _names_apart(line, found, pivoted=spec.pivot is not None, beside=[one for one in spec.lines if not one.formula], series=series, taken=names)
        apart = [(one, chartnames.in_two(text[one.begins:one.ends], names) if re.fullmatch(r"[\d._eE+]+", text[one.begins:one.ends]) else None) for one in found]
        number = _as_written(replace(line, formula=chartnames.put_in(text, [(one, other) for one, other in apart if other]))) if all(other for _, other in apart) else None
        raise TextChartError(
            f"{'y2' if line.right else 'y'}.{line.key} = {_in_quotes(text)}: {typed} is read as a number there, and {where} too. {how or 'Give it another name in the script that writes the dataframe.'}" + (f". If the number is meant, write {number}" if number else "")
        )


def _listed_names(found: Sequence[chartnames.Found]) -> str:
    names = list(dict.fromkeys(repr(one.name) for one in found))
    return f"{' and '.join(names)} {'is' if len(names) == 1 else 'are'}"


def _prepare_frame(spec: Spec, frame, dataframe: Mapping[str, Any]) -> tuple[Any, str, str, Mapping[str, Any], dict[str, tuple[str, Mapping[str, Any]]], dict[str, list[str]]]:
    """Resolve columns (wide or pivoted) and collect the minimal frame needed for rendering."""
    from chartbook.formats import _this_column

    frame = frame.lazy()
    series = dataframe.get("series") if isinstance(dataframe.get("series"), Mapping) else {}
    x_name = spec.x or dataframe.get("date_col")
    if not x_name:
        raise TextChartError(f'{spec.data} names no date_col. Give it one, such as date_col = "date", or give the chart `x`, the column along its axis.')
    wanted = {line.key: formulas.names(formulas.parse(line.formula)) if line.formula else [line.column] for line in spec.lines}
    flat_wanted = list(dict.fromkeys(one for named in wanted.values() for one in named))
    if spec.pivot is not None:
        short = _short_keys(spec, frame, series, wanted)
        entities = [short.get(one, one) if line.formula else one for line in spec.lines for one in wanted[line.key]]
        rows, x_col, found, x_meta = _pivot_frame(spec, frame, series, x_name, list(dict.fromkeys(entities)))
        _refuse_numbers_that_are_names(spec, lambda numbers: _entities_like_numbers(spec, frame, series, numbers), series)
        return rows, x_name, x_col, x_meta, {**found, **{key: found[entity] for key, entity in short.items()}}, wanted
    schema = frame.collect_schema()
    found = {said: _resolve_column(said, series) for said in flat_wanted}
    x_resolved, x_meta = _resolve_column(x_name, series)
    x_col = x_resolved if x_resolved in schema else x_name
    for said, col in ((x_name, x_col), *((said, col) for said, (col, _) in found.items())):
        if col not in schema:
            raise TextChartError(_no_such_column(spec, said, col, list(schema), series, wanted))
    _refuse_numbers_that_are_names(spec, lambda _: [*schema, *map(str, series)], series)
    cols = list(dict.fromkeys([x_col, *(col for col, _ in found.values())]))
    rows = frame.select([_this_column(col) for col in cols]).collect().drop_nulls(x_col)
    return rows, x_name, x_col, x_meta, found, wanted


def make_figure(
    name: str,
    entry: Mapping[str, Any],
    frame,
    dataframe: Mapping[str, Any],
    *,
    shade_frames: Optional[Mapping[str, tuple[Any, Mapping[str, Any]]]] = None,
) -> dict:
    """The Plotly figure of a chart.

    :param frame: The dataframe, lazy or not; only the columns drawn (and pivoted entities) are read.
    :param dataframe: The dataframe's entry: its ``date_col``, and the name and the unit of each of its ``series``.
    :param shade_frames: Optional mapping of ``shade[*].data`` ref -> ``(frame, dataframe_entry)`` for data-backed interval bands.
    """
    spec = read_spec(name, entry)
    rows, x_name, x_col, x_meta, found, wanted = _prepare_frame(spec, frame, dataframe)
    return _render_figure(name, entry, spec, rows, x_name, x_col, x_meta, found, wanted, shade_frames or {})


def _render_figure(
    name: str,
    entry: Mapping[str, Any],
    spec: Spec,
    rows,
    x_name: str,
    x_col: str,
    x_meta: Mapping[str, Any],
    found: Mapping[str, tuple[str, Mapping[str, Any]]],
    wanted: Mapping[str, list[str]],
    shade_frames: Mapping[str, tuple[Any, Mapping[str, Any]]],
) -> dict:
    """Pure figure renderer from prepared wide Polars rows + typed spec metadata."""
    import polars as pl

    if rows.is_empty():
        raise TextChartError(f"{spec.data} has no rows to draw.")
    bars = spec.type == "bar"
    x = _x_values(rows[x_col], x_name, spec.data, bars=bars)
    dated = _dated(x)
    named = rows[x_col].dtype in (pl.String, pl.Categorical, pl.Enum) and not dated
    if not named:  # bars over names stand in the order of the rows, which the script chose
        # By the dates, and not by how the column has them: as text, 2020-1-10 comes before 2020-1-2
        if any(one > other for one, other in zip(x, x[1:])):
            order = sorted(range(len(x)), key=x.__getitem__)
            rows, x = rows[order], [x[at] for at in order]
    elif any(line.right for line in spec.lines):
        raise TextChartError(f"`y2` is drawn as lines, and {x_name!r} of {spec.data} has names and not dates or numbers, over which there is no line. Make two charts.")
    _refuse_two_rows_at_one_place(spec, rows[x_col], x_name, x, named, next(iter(found)))
    numbers_of: dict = {}
    for said, (column, _) in found.items():
        if not rows[column].dtype.is_numeric():
            raise TextChartError(f"{column!r} of {spec.data} is {rows[column].dtype}, and a {spec.type} is drawn of numbers. Write it as numbers in the script that writes the dataframe, or name another column.")
        numbers_of[said] = _numbers(rows[column])
        endless = next((at for at, one in zip(x, numbers_of[said]) if isinstance(one, float) and math.isinf(one)), None) if rows[column].dtype.is_float() and rows[column].is_infinite().any() else None
        if endless is not None:
            raise TextChartError(f"{column if spec.pivot is None else said!r} of {spec.data} is infinite where {x_name} is {endless}, which cannot be drawn. Leave that row empty in the script that writes the dataframe.")
    stored = {said: _canonical(table.get("unit")) for said, (_, table) in found.items()}
    days = _day_numbers(x) if dated else None
    traces, dots, unit_of, drawn = [], [], {}, []
    for number, line in enumerate(spec.lines):
        y = _computed(line, numbers_of) if line.formula else numbers_of[line.column]
        what = f"{line.key!r}, {line.formula}, of {spec.data}" if line.formula else f"{found[line.column][0] if spec.pivot is None else line.column!r} of {spec.data}"
        row = next((row for row, one in enumerate(y) if one is not None and math.isinf(one)), None) if line.formula else None
        if row is not None:
            zero = formulas.divides_by_zero(formulas.parse(line.formula), lambda said, row=row: numbers_of[said][row])
            raise TextChartError(f"{what} {'divides by zero' if zero else 'is too large to be a number'} where {x_name} is {x[row]}, which cannot be drawn. Leave that row empty in the script that writes the dataframe.")
        if spec.log:
            bad = next(((at, one) for at, one in zip(x, y) if one is not None and one <= 0), None)
            if bad is not None:
                raise TextChartError(
                    f'{what} is {bad[1]} where {x_name} is {bad[0]}, and y_scale = "log" takes positive values alone. '
                    f"Filter non-positive rows in your build script, or use a linear axis."
                )
        as_bars = bars and not line.right
        drawn.append(y)
        kept_x, kept_y = [list(one) for one in zip(*((at, one) for at, one in zip(x, y) if one is not None))] or [[], []] if as_bars else _line_through(x, y, days)
        if not kept_y:
            raise TextChartError(f"{what} has no value to draw." + (" No row has all of its series." if line.formula and len(wanted[line.key]) > 1 else ""))
        unit_of[line.key] = _unit_of(line, stored, found, spec.lines, pivoted=spec.pivot is not None)
        declared = None if line.formula else found[line.column][1].get("name")
        label = (line.label or (declared if isinstance(declared, str) else None) or line.column) + (ON_THE_RIGHT if line.right else "")
        few = {"yhoverformat": _few_digits(kept_y)} if line.formula else {}
        meta = {"series": line.key, **({"unit": unit_of[line.key]} if unit_of[line.key] else {})}
        if as_bars:
            traces.append({"type": "bar", "name": label, "x": kept_x, "y": kept_y, "marker": {"color": chartstyle.DEFAULT.colors[number]}, "hovertemplate": "%{x}: %{y}", "meta": meta, **few})
            continue
        lone = _lone(kept_y) if len(kept_y) > 1 else []
        if lone:
            dots.append(_dots(line.key, label, chartstyle.DEFAULT.colors[number], [kept_x[i] for i in lone], [kept_y[i] for i in lone], right=line.right))
        traces.append({
            "type": "scatter", "mode": "lines" if len(kept_y) > 1 else "markers", "name": label, "x": kept_x, "y": kept_y,
            "line": {"color": chartstyle.DEFAULT.colors[number], "width": 2},
            **({"legendgroup": line.key} if lone else {}),
            **({"cliponaxis": False} if len(kept_y) == 1 else {}),  # a dot at the top of an axis is seen whole
            "meta": meta, **few, **({"hovertemplate": "%{x}: %{y}"} if bars else {}), **({"yaxis": "y2"} if line.right else {}),
        })
    to_know = [said for line in spec.lines if line.formula and (said := _little_of_it(spec, line, x, numbers_of, dated))]
    if named and len(x) > MOST_NAMES:
        to_know.append(f"It has {len(x):,} bars, one for each {x_name} of {spec.data}, of which no more than about {MOST_NAMES} can be told apart. Keep those you mean to show, in a dataframe of their own.")
    period = _stand_over_their_periods(traces) if bars else None
    title = entry.get("name")
    heading = textwrap.wrap(title if isinstance(title, str) else name, 80) or [name]  # Plotly cuts off what is wider than the page
    kind = "category" if named else "date" if dated else "linear"
    # Of what is drawn, and not of every row: a table of days may have a bar a quarter
    along = x if named else sorted({at for trace in traces for at in trace["x"]})
    places = along if kind == "date" else []
    timed = kind == "date" and any("T" in one for one in places)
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
    shaded = _shaded_bands(spec, traces, kind, _Axis(getattr(rows[x_col].dtype, "time_zone", None), f"{x_name!r} of {spec.data}", timed), ends[0], shade_frames)
    left, right = (_axis_title(lines, unit_of, found, room=not (sides[1] or spec.log or named), pivoted=spec.pivot is not None) if lines else None for lines in sides)
    trace_legend = len(traces) > 1 or spec.lines[0].label is not None
    legend = trace_legend or any(one.get("showlegend") for one in shaded)
    gap = _gap(len(along if named else {middle_of(date.fromisoformat(at), period) if period else at for trace in traces if trace["type"] == "bar" for at in trace["x"]}), named) if bars else 0
    # Under the pointer a month is a month, where each of the dates is one
    own = period or (_name_of_dates(days[[row for row, one in enumerate(zip(*drawn)) if any(number is not None for number in one)]]) if days is not None and not bars else None)
    return {
        "data": [*traces, *dots],
        "layout": {
            "title": {"text": "<br>".join(heading), "x": 0, "xref": "paper", "font": {"size": 17}},
            "xaxis": {
                **grid, "zeroline": False, "type": kind, "showgrid": False, **({"title": {"text": _words_of_x(x_name, x_meta)}} if kind == "linear" else {}),
                # Each bar over the middle of its month or quarter, with the name of that under it: one dated the 31st stood nearer to the next
                **({"ticklabelmode": "period"} if period else {}),
                # No shorter time than that is named, or two bars of months would stand among the weeks
                **({"tickformatstops": [{"dtickrange": [None, "M11"], "value": {"M1": "%b", "M3": "Q%q", "M12": "%Y"}[period] + ("" if period == "M12" else "\n%Y")}, {"dtickrange": ["M12", None], "value": "%Y"}]} if period else {}),
                # Of a daily date the whole day, which the axis is too long to have; a lone one has no axis but itself
                **({"hoverformat": _OF_A_PERIOD[own] if own else _OF_A_DAY + (" %H:%M" if timed else "")} if places else {}),
                **({"tickmode": "array", "tickvals": places, "ticktext": [places[0].replace("T", " ")]} if len(places) == 1 else {}),
                **({"tickmode": "array", "tickvals": along, "ticktext": [str(one) for one in along]} if kind == "linear" and _few_whole_numbers(along) else {}),
                **({"categoryorder": "array", "categoryarray": x} if named else {}),
                # Plotly makes room at both ends for a dot, which is years of a long chart
                **({"autorangeoptions": {"clipmin": min(ends_x), "clipmax": max(ends_x)}} if dots and not bars and (ends_x := [at for trace in traces for at in (trace["x"][0], trace["x"][-1])]) else {}),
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
            **({"barmode": "group", "bargap": gap, "bargroupgap": 0.06 if gap else 0} if bars else {}),
            "legend": {"orientation": "h", "x": 0, "y": 1.07, "yanchor": "bottom", **({"traceorder": "normal"} if dots else {})},
            "margin": {"l": 50, "r": 50 if right is not None else 20, "t": (115 if legend else 85) + 22 * (len(heading) - 1), "b": 45},
            "paper_bgcolor": "#ffffff", "plot_bgcolor": "#ffffff", "font": {"family": _FACES, "color": _INK},
            "meta": {"chartbook": "text", "trace_legend": trace_legend, **({"unit_words": after} if (after := {unit: words_after_a_value(unit) for unit in unit_of.values() if unit}) else {}), **({"to_know": to_know} if to_know else {})},
        },
    }


#: Over more names than this no bar can be told from the next: a page is some thousand pixels wide
MOST_NAMES = 500


def _little_of_it(spec: Spec, line: Line, x: list, numbers_of: Mapping[str, list], dated: bool) -> Optional[str]:
    """What to say of a formula that is drawn at fewer than half of the places of one of its series, as one of a weekly and a quarterly series is; None of any other.

    Counted from where each of them has begun to where the first of them ends: a series that starts later,
    and the holidays of another market, are no reason to say anything.
    """
    assert line.formula is not None
    of = {said: [row for row, one in enumerate(numbers_of[said]) if one is not None] for said in dict.fromkeys(formulas.names(formulas.parse(line.formula)))}
    if len(of) < 2 or not all(of.values()):
        return None
    first, last = max(rows[0] for rows in of.values()), min(rows[-1] for rows in of.values())
    within = {said: {row for row in rows if first <= row <= last} for said, rows in of.items()}
    shared, most = len(set.intersection(*within.values())), max(map(len, within.values()))
    if 2 * shared >= most:
        return None
    counts = " and ".join(f"{len(rows):,} of {said}" for said, rows in within.items())
    what = ("date" if dated else "place") + ("" if shared == 1 else "s")
    how = "Bring its series to one frequency" if dated else "Give its series the same rows"
    return f"{line.key}, {line.formula}, is drawn at {shared:,} {what}, where each of its series has a value, of {counts}. {how} in the script that writes {spec.data}."


def to_know_of(figure: Mapping[str, Any]) -> list[str]:
    """What the author of a chart may not see of it, and nothing that is wrong: a formula that is drawn at few dates of its series, bars too many to tell apart."""
    meta = (figure.get("layout") or {}).get("meta")
    return list(meta.get("to_know") or ()) if isinstance(meta, Mapping) else []


def _period_bounds(at: date, period: str) -> tuple[datetime, datetime]:
    """Start and exclusive end of the period containing *at* (for periodic bar shading)."""
    months = int(period[1:])
    first = (at.year * 12 + at.month - 1) // months * months
    return (datetime(first // 12, first % 12 + 1, 1), datetime((first + months) // 12, (first + months) % 12 + 1, 1))


def _x_clip_bounds(traces: list[dict], kind: str) -> tuple[Any, Any]:
    """The visible x-span of the plotted traces: of the points of a line, of whole bars, and of the whole month of a bar that stands over its month."""
    read = datetime.fromisoformat if kind == "date" else float
    stand = sorted({read(at) for trace in traces if trace["type"] == "bar" for at in trace["x"]})
    half: Any = min((b - a for a, b in zip(stand, stand[1:])), default=timedelta(days=1) if kind == "date" else 1.0) / 2
    spans = []
    for trace in traces:
        low, high = read(trace["x"][0]), read(trace["x"][-1])
        if "xperiod" in trace:
            low, high = _period_bounds(low, trace["xperiod"])[0], _period_bounds(high, trace["xperiod"])[1]
        elif trace["type"] == "bar":
            low, high = low - half, high + half
        spans.append((low, high))
    return min(low for low, _ in spans), max(high for _, high in spans)


def _format_x_bound(value: Any, timed: bool) -> Any:
    if isinstance(value, datetime):
        return value.isoformat() if (timed or value.hour or value.minute or value.second or value.microsecond) else value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return units._without_noise(float(value))


class _Axis(NamedTuple):
    """The dates along a chart: the time zone they are in, None where the column names none; what the column is called; and whether they have times."""

    zone: Optional[str]
    called: str
    timed: bool


def _on_the_axis(at: datetime, axis: _Axis, whose: Optional[str] = None) -> datetime:
    """A moment where a band begins or ends, in the time of the chart's axis. One at midnight that names no zone is a day, and so is any of a chart of days.

    :param whose: The column it is from; None for one written in ``chartbook.toml``.
    :raises TextChartError: Where one of the two names a time zone and the other none: nothing says how far apart they are.
    """
    import polars as pl

    midnight = at.hour == at.minute == at.second == at.microsecond == 0
    if at.tzinfo is not None and axis.zone is not None:
        return pl.Series([at.astimezone(timezone.utc)]).dt.convert_time_zone(axis.zone).to_list()[0].replace(tzinfo=None)
    if (at.tzinfo is None and axis.zone is None) or (midnight and (at.tzinfo is None or not axis.timed)):
        return at.replace(tzinfo=None)
    said = whose or repr(at.isoformat())
    if axis.zone is None:
        raise TextChartError(f"`shade`: {said} names a time zone, and {axis.called} has none. " + (
            "In the script that writes them, give both a time zone, or neither." if whose else f"Write the time as {axis.called} has it, without a zone."
        ))
    utc = at.replace(tzinfo=timezone.utc).isoformat()
    raise TextChartError(f"`shade`: {said} names no time zone, and {axis.called} is in {axis.zone}. " + (
        "Give the column its time zone in the script that writes it." if whose else f"Write the time with its zone, such as {utc!r} for a time in UTC."
    ))


def _parse_date_bound(bound: Any, axis: _Axis, *, last: bool, whose: Optional[str] = None) -> datetime:
    from chartbook import shown

    if not isinstance(bound, str):
        raise TextChartError(f"`shade`: {bound!r} is not a date on a date axis. Write an ISO date such as \"2020-02\" or \"2020-02-01\".")
    try:
        at = None
        if re.match(r"\d{4}-\d{2}-\d{2}[T ]\d", bound):
            with contextlib.suppress(ValueError):  # (which _moment says)
                at = datetime.fromisoformat(re.sub(r"[Zz]$", "+00:00", bound))
        if at is not None:
            return _on_the_axis(at, axis, whose)
        return shown._moment(bound, last=last, timed=axis.timed)
    except shown.ShownError as error:
        raise TextChartError(f"`shade`: {error}") from None


def _interval_column(column, col_name: str, data: str, kind: str, axis: _Axis, *, last: bool) -> list[Any]:
    """Read a ``start`` or ``end`` column from a data-backed interval dataframe into comparable Python values."""
    import polars as pl

    if column.dtype == pl.Null:
        return [None] * len(column)
    if kind == "date":
        if isinstance(column.dtype, (pl.Categorical, pl.Enum)):
            column = column.cast(pl.String)
        if column.dtype == pl.String:
            non_null = column.drop_nulls()
            parsed = None
            for pattern in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%.f", "%Y-%m-%d %H:%M:%S%.f"):
                trial = column.str.strptime(pl.Date if pattern == "%Y-%m-%d" else pl.Datetime, pattern, strict=False)
                if trial.null_count() == column.null_count():
                    parsed = trial
                    break
            if parsed is None:
                if non_null.is_empty():
                    return [None] * len(column)
                return [None if one is None else _parse_date_bound(one, axis, last=last, whose=f"{col_name!r} of {data}") for one in column.to_list()]
            column = parsed
        if isinstance(column.dtype, pl.Datetime) and column.dtype.time_zone is None and (column.drop_nulls().dt.time() == time()).all():
            column = column.cast(pl.Date)  # pandas writes a day as its midnight, and the last day of a band is meant whole
        if column.dtype == pl.Date:
            out = []
            for one in column.to_list():
                if one is None:
                    out.append(None)
                elif axis.timed:
                    dt = datetime(one.year, one.month, one.day)
                    out.append(dt + timedelta(days=1) - timedelta(microseconds=1) if last else dt)
                else:
                    out.append(datetime(one.year, one.month, one.day))
            return out
        if isinstance(column.dtype, pl.Datetime):
            return [None if one is None else _on_the_axis(one, axis, f"{col_name!r} of {data}") for one in column.to_list()]
        raise TextChartError(f"`shade`: {col_name!r} of {data} is {column.dtype}, and this chart's x-axis is dates.")
    if column.dtype.is_numeric():
        return _numbers(column)
    raise TextChartError(f"`shade`: {col_name!r} of {data} is {column.dtype}, and this chart's x-axis is numbers.")


def _shaded_bands(
    spec: Spec,
    traces: list[dict],
    kind: str,
    axis: _Axis,
    y_ends: list[float],
    shade_frames: Mapping[str, tuple[Any, Mapping[str, Any]]],
) -> list[dict]:
    """Resolve explicit inline and data-backed ``shade`` intervals into clipped Plotly ``rect`` shapes."""
    from chartbook.formats import _this_column

    if not spec.shade:
        return []
    timed = axis.timed
    clip_x: Optional[tuple[Any, Any]] = None
    if kind != "category":
        clip_x = _x_clip_bounds(traces, kind)
    y_low, y_high = float(y_ends[0]), float(y_ends[1])
    rects: list[dict] = []

    for group_idx, band in enumerate(spec.shade):
        color, opacity = _SHADE_STYLES[group_idx % len(_SHADE_STYLES)]
        label = band.label or ""
        if band.y:
            shown_first = False
            for lo, hi in band.y:
                raw_meta = {"shade": group_idx, "source": "inline", "raw_y": [units._without_noise(lo), units._without_noise(hi)], "labeled": bool(label)}
                if lo < y_high and hi > y_low:
                    clo, chi = max(lo, y_low), min(hi, y_high)
                    if clo < chi:
                        show = bool(label) and not shown_first
                        shown_first = shown_first or show
                        rects.append({
                            "name": label, "type": "rect", "xref": "paper", "x0": 0, "x1": 1,
                            "yref": "y", "y0": units._without_noise(clo), "y1": units._without_noise(chi),
                            "layer": "below", "line": {"width": 0}, "fillcolor": color, "opacity": opacity,
                            "showlegend": show, "legendgroup": f"shade-{group_idx}",
                            "meta": raw_meta,
                        })
                        continue
                # Off the whole chart's auto-range: kept hidden so a `shown_by` claim that widens `y_range` can show it
                rects.append({
                    "name": label, "type": "rect", "xref": "paper", "x0": 0, "x1": 1,
                    "yref": "y", "y0": units._without_noise(lo), "y1": units._without_noise(hi),
                    "visible": False, "layer": "below", "line": {"width": 0}, "fillcolor": color, "opacity": opacity,
                    "showlegend": False, "legendgroup": f"shade-{group_idx}",
                    "meta": raw_meta,
                })
            continue

        if kind == "category":
            raise TextChartError('`shade` with vertical intervals is for dates or numbers, and this chart has names along its x-axis. Use `y = [low, high]` for a horizontal band.')
        assert clip_x is not None
        dt_low, dt_high = clip_x
        raw_intervals: list[tuple[Any, Any]] = []

        if band.x:
            for a, b in band.x:
                if kind == "date":
                    pa = dt_low if a == "" else _parse_date_bound(a, axis, last=False)
                    pb = dt_high if b == "" else _parse_date_bound(b, axis, last=True)
                else:
                    if a != "" and not _is_number(a):
                        raise TextChartError(f"`shade`: {a!r} is not a number on a numeric x-axis.")
                    if b != "" and not _is_number(b):
                        raise TextChartError(f"`shade`: {b!r} is not a number on a numeric x-axis.")
                    pa = dt_low if a == "" else float(a)
                    pb = dt_high if b == "" else float(b)
                if a != "" and b != "" and pa >= pb:
                    raise TextChartError(f"`shade`: `x` interval [{a!r}, {b!r}] ends on or before it begins.")
                if a == "" or b == "" or pa < pb:
                    raw_intervals.append((None if a == "" else pa, None if b == "" else pb))
        else:
            assert band.data is not None and band.start is not None and band.end is not None
            if band.data not in shade_frames:
                raise DataNotThereError(f"`shade`: {band.data} is not loaded.")
            sframe, smeta = shade_frames[band.data]
            sframe = sframe.lazy()
            sschema = sframe.collect_schema()
            sseries = smeta.get("series") if isinstance(smeta.get("series"), Mapping) else {}
            start_col, _ = _resolve_column(band.start, sseries)
            end_col, _ = _resolve_column(band.end, sseries)
            for role, col in (("`start`", start_col), ("`end`", end_col)):
                if col not in sschema:
                    shown = ", ".join(list(sschema)[:12]) + (", ..." if len(sschema) > 12 else "")
                    raise TextChartError(f"`shade`: {role} column {col!r} is not in {band.data}. Its columns: {shown}.")
            srows = sframe.select([_this_column(start_col).alias("_s"), _this_column(end_col).alias("_e")]).collect()
            starts = _interval_column(srows["_s"], start_col, band.data, kind, axis, last=False)
            ends_vals = _interval_column(srows["_e"], end_col, band.data, kind, axis, last=True)
            for row_idx, (sval, eval_) in enumerate(zip(starts, ends_vals)):
                if sval is None:
                    raise TextChartError(f"`shade`: {start_col!r} of {band.data} is null in row {row_idx + 1}. Every shaded interval must have a start.")
                if eval_ is not None and sval > eval_:
                    raise TextChartError(f"`shade`: {band.data} has start ({sval}) after end ({eval_}) in row {row_idx + 1}.")
                if eval_ is None or sval < eval_:
                    raw_intervals.append((sval, eval_))

        source, shown_first = "data" if band.data else "inline", False
        for raw in raw_intervals:
            pa, pb = dt_low if raw[0] is None else raw[0], dt_high if raw[1] is None else raw[1]
            ca, cb = max(pa, dt_low), min(pb, dt_high)
            seen = ca < cb
            if not seen and source == "data":
                continue
            # Where the data cut it off, its own ends are kept: a claim's `x_range` may go on past the data. One beside the data is hidden till then
            cut = {"raw_x": [None if one is None else _format_x_bound(one, timed) for one in raw], "labeled": bool(label)} if raw != (ca, cb) else {}
            rects.append({
                "name": label, "type": "rect", "xref": "x",
                "x0": _format_x_bound(ca if seen else pa, timed), "x1": _format_x_bound(cb if seen else pb, timed),
                "yref": "paper", "y0": 0, "y1": 1, **({} if seen else {"visible": False}),
                "layer": "below", "line": {"width": 0}, "fillcolor": color, "opacity": opacity,
                "showlegend": bool(label) and seen and not shown_first, "legendgroup": f"shade-{group_idx}",
                "meta": {"shade": group_idx, "source": source, **cut},
            })
            shown_first = shown_first or seen
    return rects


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
        if begins > 0 and steps is not None and ends / begins <= 4:
            return [float(f"{begins + i * steps[1]:.12g}") for i in range(steps[0] + 1)]
    first, last = math.floor(math.log10(low) + 1e-12), math.ceil(math.log10(high) - 1e-12)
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


#: What the pointer says of a day, and of a bar that stands over its month, quarter or year
_OF_A_DAY = "%b %-d, %Y"
_OF_A_PERIOD = {"M1": "%b %Y", "M3": "Q%q %Y", "M12": "%Y"}


def _period(x: list) -> Optional[str]:
    """Of bars over dates, one in each month, quarter or year: which, as Plotly names it (``M1``, ``M3``, ``M12``). None for any others.

    Two that are a month apart are months, though each is in a year of its own, as December and January are.
    """
    days = _days(x)
    if not days or len(days) < 2:
        return None
    least = min((b - a).days for a, b in zip(days, days[1:]))
    for every, apart in (("year", 300), ("quarter", 70), ("month", 20)):
        at = [_number_of_period(day, every) for day in days]
        if least >= apart and min(b - a for a, b in zip(at, at[1:])) == 1:
            return f"M{_MONTHS_IN[every]}"
    return None


def _stand_over_their_periods(traces: list[dict]) -> Optional[str]:
    """Has each bar stand over the whole of its month, quarter or year, where each series of bars has one there at most; returns which it is.

    It is read from the dates that have a bar: the rows of the table may be days. A line beside them goes to the
    middle of its months with the bars if it has one value in each too, and else has its own dates.
    """
    places = [[at for at, one in zip(trace["x"], trace["y"]) if one is not None] for trace in traces]
    bars = [x for x, trace in zip(places, traces) if trace["type"] == "bar"]
    found = [one for x in bars if (one := _period(x))] or [_period(sorted({at for x in bars for at in x}))]
    period = min(found, key=lambda one: int(one[1:]) if one else 0)
    if period is None or any(len({middle_of(day, period) for day in _days(x) or []}) < len(x) for x in bars):
        return None
    for x, trace in zip(places, traces):
        if trace["type"] == "bar" or _period(x) == period:
            trace.update(xperiod=period, xperiodalignment="middle")
        else:
            trace["xhoverformat"] = _OF_A_DAY
    return period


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
    words = words_after_a_value(unit).partition(" (")[0]
    return (name if isinstance(name, str) and name.strip() else x_name) + (f" ({words})" if words else "")


_A_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(T|$)")


def _dated(x: list) -> bool:
    return all(isinstance(one, str) and _A_DATE.match(one) is not None for one in x)


def _canonical(unit: object) -> Optional[str]:
    """A unit as it is written once. ``ratio`` stays itself: to a claim it is ``decimal``, and here a price over earnings is no share."""
    if isinstance(unit, str) and unit.strip().lower() == "ratio":
        return "ratio"
    return units.parse_unit(unit).canonical if isinstance(unit, str) and unit.strip() else None


def _no_such_column(spec: Spec, said: str, column: str, columns: list, series: Mapping[str, Any], wanted: Mapping[str, list]) -> str:
    """That the dataframe has no such column, with what was probably meant."""
    import difflib

    whole = next((line for line in spec.lines if line.formula in columns and said in wanted[line.key]), None)
    if whole is not None:  # a column named "a-b", which reads as a formula
        return f"{whole.formula!r} is a column of {spec.data}, and is read as a formula. Write {_as_written(replace(whole, column=whole.formula, formula=None, unit=None))}"
    known = {*columns, *series}
    for line in (line for line in spec.lines if line.formula and said in wanted[line.key]):
        signs = chartnames.signs_in_names(line.formula, known, set(wanted[line.key]) - known)
        if signs:
            how = _names_apart(line, signs, pivoted=False, series=series, taken=known)
            return f"{_listed_names(signs)} a column of {spec.data}, and a formula reads the signs in such a name as its own. {how or 'Name it without them in the script that writes the dataframe.'}"
    # And the series whose column is there: of a column that was renamed, the series still has the old name
    named = [*columns, *(str(key) for key, one in series.items() if str(key) != said and (one.get("column", key) if isinstance(one, Mapping) else key) in columns)]
    near = [one for one in named if one.casefold() == said.casefold()] or difflib.get_close_matches(said, named, n=1)
    shown = ", ".join(columns[:12]) + (", ..." if len(columns) > 12 else "")
    return f"{spec.data} has no column {column!r}." + (f" Did you mean {near[0]!r}?" if near else "") + f" Its columns: {shown}."


def _refuse_two_rows_at_one_place(spec: Spec, column, x_name: str, x: list, named: bool, values: str) -> None:
    """A line has one value at each place, and a bar one over each name; and each name has an address of its own."""
    seen: dict = {}
    twice = next((at for at in x if at in seen or seen.setdefault(at, at) is None), None)
    if twice is not None and getattr(column.dtype, "time_zone", None) not in (None, "UTC"):
        raise TextChartError(
            f"{spec.data} has more than one row where {x_name} is {twice}, in the time of {column.dtype.time_zone}. Where the clocks were set "
            f"back, an hour comes twice: write the column in UTC."
        )
    if twice is not None and named:
        raise TextChartError(f"{spec.data} has more than one row where {x_name} is {twice}, and there is one bar for each name. Keep one row for each {x_name} in the script that writes the dataframe.")
    if twice is not None:
        raise TextChartError(
            f"{spec.data} has more than one row where {x_name} is {twice}, and a {spec.type} has one value there. "
            f'If it is a long table with an entity column, reshape it with `pivot`: pivot = {{ on = "country", values = {_in_quotes(values)} }}.'
        )
    places: dict = {}
    for at in x if named else ():
        place = as_address(at)
        if place and place in places:
            raise TextChartError(f"{places[place]!r} and {at!r}, in {x_name!r} of {spec.data}, have one address (#{spec.lines[0].key}/{place}), and a link to one would be to both. Name them so that they differ in letters or digits.")
        places[place] = at


def _computed(line: Line, numbers_of: Mapping[str, list]) -> list:
    """A formula's numbers: none where one of its series has none."""
    import polars as pl

    assert line.formula is not None
    of = formulas.names(formulas.parse(line.formula))
    large = next((said for said in of if any(isinstance(one, int) and abs(one) > 2**53 for one in numbers_of[said])), None)
    if large is not None:
        raise TextChartError(f'{line.key} = "{line.formula}": {large} has whole numbers above 2^53, which a formula would round. Make the column in the script that writes the dataframe.')
    try:
        result = formulas.value(formulas.parse(line.formula), lambda said: pl.Series(numbers_of[said], dtype=pl.Float64))
    except formulas.FormulaError as error:
        raise TextChartError(f'{line.key} = "{line.formula}": {error}') from None
    whole = [all(numbers_of[said][row] is not None for said in of) for row in range(len(result))]
    # Without the noise of binary arithmetic: 4.18 - 3.47 is 0.71, and not 0.7099999999999995. And 0/0 is no gap in the data
    return [math.inf if one is None and here else units._without_noise(one) for one, here in zip(_numbers(result), whole)]


def _in_quotes(text: str) -> str:
    """A text as ``chartbook.toml`` has it, whose strings are written as JSON's are."""
    return json.dumps(text, ensure_ascii=False, allow_nan=True)


def _toml_key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else _in_quotes(name)


def _as_written(line: Line) -> str:
    """A line as ``chartbook.toml`` has it, for a message that says what to write."""
    said = {"formula": line.formula} if line.formula else {"column": line.column} if line.column != line.key else {}
    said.update({key: one for key, one in (("unit", line.unit), ("label", line.label)) if one})
    at = f"{'y2' if line.right else 'y'}.{_toml_key(line.key)}"
    if line.formula and len(said) == 1:
        return f"{at} = {_in_quotes(line.formula)}"
    return f"{at} = {{ " + ", ".join(f"{key} = {_in_quotes(one)}" for key, one in said.items()) + " }"


def _declared_in(said: str, found: tuple[str, Mapping[str, Any]], unit: str) -> str:
    """How a series is declared to be in *unit*: with a table of its own, or with a word more in the one it has."""
    column, table = found
    if not table:
        return f'series.{_toml_key(column)} = {{ unit = "{unit}" }}'
    its = f"series.{_toml_key(said)}" if table.get("column") != said else f"the series whose column is {column!r}"
    return f'add unit = "{unit}" to {its}'


def _unit_of(line: Line, stored: Mapping[str, Optional[str]], found: Mapping[str, tuple], lines: Sequence[Line], *, pivoted: bool = False) -> Optional[str]:
    """What a line is in: what its series is declared in, or what follows from its formula, or what the chart says of that."""
    at = f"{'y2' if line.right else 'y'}.{line.key}"
    said = _canonical(line.unit)
    if not line.formula:
        base = stored[line.column]
        if pivoted and said is not None:
            if base is not None and formulas.family(said) != formulas.family(base):
                raise TextChartError(
                    f'{at} says unit = "{line.unit}", and its pivoted values column is declared in {base}. '
                    f"If its rows are in several units, remove the unit where the dataframe is declared, and say it on each line."
                )
            return said
        return base
    tree = formulas.parse(line.formula)
    try:
        follows = formulas.unit_of(tree, stored, said)
    except formulas.ScaleError as error:
        raise TextChartError(f'{at} = "{line.formula}": {error} Write {_as_written(replace(line, formula=error.formula, unit=error.unit or line.unit))}') from None
    except formulas.FormulaError as error:
        raise TextChartError(f'{at} = "{line.formula}": {error}') from None
    if said is None and follows == formulas.UNKNOWN:
        raise TextChartError(f'What {at} = "{line.formula}" is in does not follow from its series. {_how_to_say(line, tree, stored, found, lines, pivoted)}')
    if said is not None and follows not in (None, formulas.UNKNOWN) and formulas.family(said) != formulas.family(follows):
        raise TextChartError(f'{at} = "{line.formula}" is in {follows}, and the chart says {said}. Write {_as_written(replace(line, unit=follows))}')
    return said or follows


def drawn_words(name: Optional[str], entry: Mapping[str, Any], dataframe: Mapping[str, Any]) -> dict:
    """What a chart prints whatever its points are, for a review of its method: its title, the name and the unit of each line, and those of ``x``. Nothing of an entry that cannot be read.

    Much of it is declared with the dataframe and not with the chart. A review of the dataframe's method is not ended by another
    name of a column, and this chart calls its lines by those names.
    """
    try:
        pivoted = _read_pivot(entry) is not None
        lines = [replace(one, right=axis == "y2") for axis in ("y", "y2") if axis in entry for one in _read_lines(axis, entry[axis], allow_unit=pivoted)]
        series = dataframe.get("series") if isinstance(dataframe.get("series"), Mapping) else {}
        shared = _resolve_column(entry["pivot"]["values"].strip(), series)[1].get("unit") if pivoted else None
        wanted = {said for line in lines for said in (formulas.names(formulas.parse(line.formula)) if line.formula else [line.column])}
        short = {line.key: line.column for line in lines if not line.formula}  # with `pivot`, a formula may name a line by its key (_short_keys)
        declared = {said: (said, {"unit": shared or _unit_on_its_lines(short.get(said, said), lines)}) if pivoted else _resolve_column(said, series) for said in wanted}
        stored = {said: _canonical(one.get("unit")) for said, (_, one) in declared.items()}
        found = {}
        for line in lines:
            called = None if line.formula else declared[line.column][1].get("name")
            found[line.key] = {"name": line.label or (called if isinstance(called, str) else None) or line.column, "unit": _unit_of(line, stored, declared, lines, pivoted=pivoted)}
        x = entry.get("x") or dataframe.get("date_col")
        about = _resolve_column(x, series)[1] if isinstance(x, str) else {}
        along = {"name": about.get("name") or x, "unit": _canonical(about.get("unit"))}
    except (TextChartError, units.UnitError, KeyError, AttributeError, TypeError):
        return {}
    title = entry.get("name")
    return {"title": title if isinstance(title, str) else name, "x": along, "lines": found}


def _how_to_say(line: Line, tree, stored: Mapping[str, Optional[str]], found: Mapping[str, tuple], lines: Sequence[Line], pivoted: bool) -> str:
    """What to write where the unit of a formula does not follow: the unit of a series that has none, or that of the formula."""
    likely = formulas.likely_unit(tree, stored)
    if likely is not None:
        return f"Say it: {_as_written(replace(line, unit=likely))}"
    its = "Say beside the formula what its numbers are in as they come out, with `unit`: pct, bps, ratio, USD:B, or a word of your own."
    bare = next((one for one in formulas.names(tree) if stored.get(one) is None), None)
    if bare is None:
        return its
    others = {stored[one] for one in formulas.names(tree)} - {None}
    unit = others.pop() if len(others) == 1 else None
    if not pivoted:
        like = f"If it is in {unit} too, say so where the dataframe is declared: {_declared_in(bare, found[bare], unit)}." if unit else "Say what it is in where the dataframe is declared."
        return f"{bare!r} has no unit. {like} Or {its[0].lower()}{its[1:]}"
    its_line = next((one for one in lines if not one.formula and bare in (one.column, one.key)), None)
    like = f" If it is in {unit} too, say so on its line: {_as_written(replace(its_line, unit=unit))}. Or {its[0].lower()}{its[1:]}" if unit and its_line else f" {its}"
    return f"{bare!r} has no unit.{like}"


def _axis_title(lines: list[Line], unit_of: Mapping[str, Optional[str]], found: Mapping[str, tuple], *, room: bool, pivoted: bool = False) -> str:
    """What one axis is in, in words.

    :param room: Whether the chart can have an axis on the right that it has not yet.
    :raises TextChartError: Where its lines are in two units, or one of them says none.
    """
    first = {formulas.family(unit_of[line.key]): line for line in reversed(lines)}
    said = [line for unit, line in first.items() if unit is not None]
    if len(said) > 1:
        a, b = sorted(said, key=lines.index)[:2]
        moved = f'y2 = ["{b.key}"]' if b == Line(b.key, b.key) else _as_written(replace(b, right=True))
        other = f"Draw one of them by the axis on the right, {moved}" if room else "Make two charts"
        raise TextChartError(f"{a.key!r} is in {unit_of[a.key]} and {b.key!r} in {unit_of[b.key]}, and one axis has one unit. {other}, or write both in one unit.")
    bare = first.get(None)
    if said and bare is not None:
        unit = str(unit_of[said[0].key])
        if bare.formula or pivoted:
            where = f"here: {_as_written(replace(bare, unit=unit))}"
        else:
            where = f"where the dataframe is declared: {_declared_in(bare.column, found[bare.column], unit)}"
        raise TextChartError(f"{said[0].key!r} is in {unit} and {bare.key!r} has no unit, and one axis has one unit. If it is in {unit} too, say so {where}")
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
        return lambda x: date2num(numpy.array(x, dtype="datetime64[us]")).tolist()
    return lambda x: x


def _names_of_periods(x: list, period: str, seen: Callable[[str], bool]) -> tuple[list, list]:
    """Which bars have their month, quarter or year written under them in the PDF, and the words: as many as the width has room for, a round number of them apart."""
    months = int(period[1:])
    of = {(int(one[:4]) * 12 + int(one[5:7]) - 1) // months: one for one in x if seen(one)}
    step = next((step for step in {1: (1, 2, 3, 6, 12, 24, 60, 120), 3: (1, 2, 4, 8, 20, 40, 80), 12: (1, 2, 5, 10, 20, 50)}[months] if len(of) / step <= 9), 100)
    at = [one for number, one in of.items() if number % step == 0]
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


def _dates_said(locator):
    """What is written under an axis of dates: as little as tells them apart, and at its end what they have in common, as the page says it: ``Jan 5, 2026``."""
    from matplotlib.dates import ConciseDateFormatter

    class Dates(ConciseDateFormatter):
        def format_ticks(self, values):
            return [re.sub(r"^([A-Za-z]+) 0(\d)\Z", r"\1 \2", one) for one in super().format_ticks(values)]

        def get_offset(self):
            return re.sub(r" 0(\d),", r" \1,", super().get_offset())

    day = "%b %d, %Y"
    return Dates(locator, zero_formats=["", "%Y", "%b", "%b %d", "%H:%M", "%H:%M"], offset_formats=["", "%Y", "%b %Y", day, day, f"{day} %H:%M"])


def _pdf_of(figure: Mapping[str, Any]) -> bytes:
    """:func:`pdf_of`, which keeps matplotlib's own words off the terminal meanwhile."""
    try:
        import matplotlib
        from matplotlib.backends.backend_pdf import FigureCanvasPdf
        from matplotlib.dates import YEARLY, AutoDateLocator
        from matplotlib.figure import Figure
        from matplotlib.font_manager import FontProperties, fontManager
        from matplotlib.textpath import text_to_path
        from matplotlib.ticker import MaxNLocator
        from matplotlib.transforms import Bbox, TransformedBbox
    except ModuleNotFoundError as error:
        raise ModuleNotFoundError(
            f"Drawing a chart needs matplotlib, which the chartbook command brings, and this environment has no {error.name}. "
            f"Draw it with the command: chartbook charts draw", name=error.name,
        ) from None

    layout, style = figure["layout"], chartstyle.letters_of(figure)
    traces = [trace for trace in figure["data"] if not are_dots(trace)]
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
        axes.margins(x=0)  # from the first place to the last, as on the page: a band that is open goes to the edge
        sides = {"y": axes}
        if "yaxis2" in layout:
            sides["y2"] = axes.twinx()
        kind, named, shown = layout["xaxis"]["type"], layout["xaxis"].get("categoryarray"), []
        letters, page, under = FontProperties(size=size), 72 * drawn.get_figwidth() - 6, 0.0

        def wide(text: str) -> float:
            """How wide a text is in the letters of this chart, in points."""
            return text_to_path.get_text_width_height_descent(text, letters, False)[0]

        bars = [trace for trace in traces if trace["type"] == "bar"]
        period = bars[0].get("xperiod") if bars else None
        width = 0.0
        if bars:
            places = sorted({at for trace in bars for at in _places(kind, named, period)(trace["x"])})
            width = (1 - layout["bargap"]) * min((b - a for a, b in zip(places, places[1:])), default=1) / len(bars)
        for number, trace in enumerate(traces):
            side, x = sides[trace.get("yaxis", "y")], _places(kind, named, trace.get("xperiod"))(trace["x"])
            if trace["type"] == "bar":
                shown.append(side.bar([at + (number - (len(bars) - 1) / 2) * width for at in x], trace["y"], width * (1 - layout["bargroupgap"] if len(bars) > 1 else 1), color=trace["marker"]["color"], edgecolor=trace["marker"]["color"], linewidth=0 if layout["bargap"] else 0.3))  # bars that touch overlap a little, or a viewer shows the paper between them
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
            beside = 0 if layout["xaxis"].get("range") else 0.01
            for drawn_line in side.get_lines():  # one that runs along the top or the foot is seen whole, and not half of it, and so is a dot at either end
                drawn_line.set_clip_box(TransformedBbox(Bbox([[-beside, -0.02], [1 + beside, 1.02]]), side.transAxes))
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
                side.axhline(0, color="#6b7280", linewidth=0.8, zorder=0.9)  # over the grid, and behind the data, as on the page
            for edge in ("top", "left", "right", *(("bottom",) if bars and axes.get_ylim()[0] < 0 else ())):
                side.spines[edge].set_visible(False)
        axes.grid(axis="y", color=_RULE, linewidth=0.5)
        axes.set_axisbelow(True)
        for one in axes.get_ygridlines():  # the one at the foot too, which is half outside
            one.set_clip_on(False)
        locator = None
        if period:
            along = _places(kind, named, period)
            ends = _places(kind, named)(layout["xaxis"].get("range") or []) or [-math.inf, math.inf]
            at, labels = _names_of_periods(sorted({one for trace in traces if "xperiod" in trace for one in trace["x"]}), period, lambda one: ends[0] <= along([one])[0] <= ends[1])
            axes.set_xticks(along(at), labels)
            axes.tick_params(axis="x", length=0)
        elif kind == "date" and len(days := {one for trace in traces for one in trace["x"]}) == 1:
            (day,) = days  # with an axis of its own it would stand among hours, or years
            axes.set_xticks(_places(kind, named)([day]), [f"{calendar.month_abbr[int(day[5:7])]} {int(day[8:10])}, {day[:4]}"])
        elif kind == "date":
            locator = AutoDateLocator(minticks=3, maxticks=9)
            locator.intervald[YEARLY] = [1, 2, 5, 10, 20, 50, 100, 200, 500]  # and not 4, which looks like elections
            axes.xaxis.set_major_locator(locator)
            axes.xaxis.set_major_formatter(_dates_said(locator))
        elif kind == "category":
            every = math.ceil(len(named) / 40)
            words, stand = _names_under_bars(named, size)
            under = max(len(row) for one in words for row in one.split("\n")) * 0.52 * size * math.sin(math.radians(stand.get("rotation", 0)))
            axes.set_xticks(range(0, len(named), every), words[::every], **stand)
            axes.tick_params(axis="x", length=0)
        else:
            axes.set_xlabel("\n".join(_rows_within(layout["xaxis"]["title"]["text"], 0.8 * page, wide)))
            if "tickvals" in layout["xaxis"]:
                axes.set_xticks(layout["xaxis"]["tickvals"], layout["xaxis"]["ticktext"])
        said = dict(zip(("yaxis", "yaxis2"), _units_within(unit_over(layout, "yaxis"), unit_over(layout, "yaxis2"), page, wide)))
        for axis, side in zip(said, sides.values()):
            side.set_title(said[axis], loc="left" if axis == "yaxis" else "right")
        if layout["xaxis"].get("range"):  # a claim's own limits (chartbook.shown)
            axes.set_xlim(*_places(kind, named)(layout["xaxis"]["range"]))
        within_x, within_y = axes.get_xlim(), axes.get_ylim()
        if locator is not None:
            _say_the_first_year(axes, locator, within_x)
        patches = [one for one in layout.get("shapes") or [] if one.get("type") == "rect" and one.get("visible") is not False]
        for one in patches:
            alpha = float(one.get("opacity", 1.0))
            if one.get("yref") == "y" and one.get("xref") == "paper":
                band = axes.axhspan(one["y0"], one["y1"], color=one["fillcolor"], alpha=alpha, linewidth=0, zorder=0)
            else:
                band = axes.axvspan(*_places(kind, named)([one["x0"], one["x1"]]), color=one["fillcolor"], alpha=alpha, linewidth=0, zorder=0)
            if one.get("showlegend"):
                shown.append(band)
        if patches:
            axes.set_xlim(*within_x)
            axes.set_ylim(*within_y)
        tall = max(0.0, under - 110)  # the names under the bars, where they are longer than the page has room for
        if layout.get("showlegend"):
            names = [*(trace["name"] for trace in traces), *(one["name"] for one in patches if one.get("showlegend"))]
            entries = [_rows_within(name, page - 3 * size, wide) for name in names]
            order, columns = _in_rows([max(rows, key=len) for rows in entries], size)
            names = ["\n".join(rows) for rows in entries]
            rows_n = sum(max(map(len, entries[at : at + columns])) for at in range(0, len(entries), columns))
            tall += max(0, rows_n - 2) * size * 1.6
            drawn.legend([shown[i] for i in order], [names[i] for i in order], loc="outside upper left", ncols=columns, frameon=False, handlelength=1.4, handletextpad=0.5, columnspacing=1.4, borderpad=0, borderaxespad=0.2)
        drawn.set_size_inches(6.5, 3.1 + tall / 72)
        held = io.BytesIO()
        with warnings.catch_warnings(record=True) as told:
            warnings.simplefilter("always")
            # The unit of each axis at the edge of the page, over its numbers and under the legend: one edge, and not three
            drawn.draw_without_rendering()
            drawn.set_layout_engine("none")
            for axis, side in zip(said, sides.values()):
                box, pad = side.get_position(), 3 / 72 / drawn.get_figwidth()
                edge = pad if axis == "yaxis" else 1 - pad
                side.set_title(said[axis], loc="left" if axis == "yaxis" else "right", x=(edge - box.x0) / box.width)
            # No time and no version in it: drawn again from the same data, it is the same file
            drawn.savefig(held, format="pdf", metadata={"Creator": "ChartBook", "Producer": None, "CreationDate": None})
    lacking = sorted({chr(int(number)) for one in told for number in re.findall(r"^Glyph (\d+) ", str(one.message))})
    if lacking:
        title = ((layout.get("title") or {}).get("text") or "A chart").replace("<br>", " ")
        warnings.warn(f"{title}: its PDF has an empty box for {', '.join(lacking[:8])}{' and others' if len(lacking) > 8 else ''}, which the PDF's fonts do not have. Its page shows {'it' if len(lacking) == 1 else 'them'}. For a paper, write them in other letters: a series in its `label`, a name along the axis in the data.", stacklevel=2)
    return held.getvalue()


def _gap(places: int, named: bool) -> float:
    """What part of its place a group of bars leaves white: more where a few names would have slabs, and none where there are so many bars that it would flicker."""
    return 0.44 if named and places <= 4 else 0.34 if named and places <= 12 else 0.0 if places > 120 else 0.24


def _rows_within(text: str, room: float, wide: Callable[[str], float]) -> list[str]:
    """A text in rows that are at most *room* wide, broken between its words, and a word that is wider alone within it (``rowsOf`` in ``keep_apart.js``)."""
    rows: list[str] = []
    for word in text.split():
        longer = f"{rows[-1]} {word}" if rows else word
        if rows and wide(longer) <= room:
            rows[-1] = longer
            continue
        row = ""
        for letter in word:
            if row and wide(row + letter) > room:
                rows.append(row)
                row = ""
            row += letter
        rows.append(row)
    return rows or [text]


def _units_within(left: str, right: str, room: float, wide: Callable[[str], float]) -> tuple[str, str]:
    """What stands over the two axes, each in rows where one row has no room for both (``keepApart`` in ``keep_apart.js``)."""
    gap, widths = room / 30, (wide(left), wide(right))
    half = (room - gap) / 2
    if left and right and sum(widths) + gap > room:
        most = [own if own <= half else max(half, room - gap - min(widths)) for own in widths]
    else:
        most = [room, room]
    first, second = ("\n".join(_rows_within(text, one, wide)) if text else "" for text, one in zip((left, right), most))
    return first, second


def _names_under_bars(names: list[str], size: float) -> tuple[list[str], dict]:
    """The names under the bars of a PDF, whole, and how they stand: in one row, each in rows under its own bar, aslant, or upright."""
    if sum(map(len, names)) + 2 * len(names) <= 95:  # what fits in one row of the width
        return names, {}
    in_rows = [textwrap.wrap(one, max(90 // len(names), 1)) for one in names] if len(names) <= 7 else []
    if in_rows and max(map(len, in_rows)) <= 4:
        return ["\n".join(one) for one in in_rows], {}
    steep = len(names) > 26  # how many fit aslant; upright, 40
    # As many rows as there is room for between one bar and the next, and longer ones where that is not enough
    apart = 430 / min(len(names), 40) * (1 if steep else math.sin(math.radians(35)))
    most = max(1, int(apart / (1.25 * size)))
    letters = next((letters for letters in range(36, 200, 4) if all(len(textwrap.wrap(one, letters)) <= most for one in names)), 200)
    aslant = {"rotation": 90 if steep else 35, "ha": "right", "va": "center" if steep else "baseline", "rotation_mode": "anchor", "linespacing": 1.0}
    return ["\n".join(textwrap.wrap(one, letters)) for one in names], aslant


def _in_rows(names: list[str], size: float) -> tuple[list[int], int]:
    """The legend of a PDF: in which order matplotlib is to have its entries, and in how many columns, so that they fill one row, or as few as they need, from left to right."""
    room, wide = 6.4 * 72 / size, [1.9 + sum(1.0 if letter > "\u2e80" else 0.7 if letter.isupper() else 0.52 for letter in name) for name in names]  # in letters of this size: the sign and the gap after it, and the name
    columns = next((n for n in range(len(names), 1, -1) if sum(max(wide[i::n]) + 1.4 for i in range(n)) <= room), 1)
    # It fills one column after another, the first of them with one more where they are not even
    return [i for first in range(columns) for i in range(first, len(names), columns)], columns


#: The ink of a chart's words, the paler one of its numbers and units, and its grid's
_INK, _PALE, _RULE = "#2b2f36", "#5c636e", "#dfe3e8"
#: The letters of a chart's own page
_FACES = "Inter, system-ui, sans-serif"
#: The letters of ``font = "sans"``: Inter, which the React site has, under the SIL Open Font License beside it
_INTER = Path(__file__).parent / "fonts" / "Inter-Regular.ttf"

#: What lets a page that frames the chart show a part of it, where a claim has limits of its own (:mod:`chartbook.shown`):
#: ``yields.html#axes={"xaxis.range": ["2024-01-01", "2026-12-31"]}``
_AXES_ASKED = """<script>(function () {
  var asked = /^#axes=(.+)$/.exec(window.location.hash), axes, to = {}, tries = 0;
  if (!asked) { return; }
  try { axes = JSON.parse(decodeURIComponent(asked[1])); } catch (error) { return; }
  Object.keys(axes || {}).forEach(function (key) {
    var val = axes[key];
    if (/^(xaxis|yaxis2?)[.](range|nticks|tickvals|zeroline)$|^shapes[[][0-9]+][.](x0|x1|y0|y1|visible|showlegend)$|^showlegend$|^margin[.]t$/.test(key) && val !== null && (typeof val !== 'object' || Array.isArray(val))) {
      to[key] = val;
    }
  });
  var waiting = setInterval(function () {
    var chart = document.getElementById('ELEMENT');
    if (window.Plotly && chart && chart._fullLayout) { clearInterval(waiting); window.Plotly.relayout(chart, to); }
    if (++tries > 400) { clearInterval(waiting); }
  }, 50);
})();</script>
"""


#: What keeps the words of a chart's own page apart, whatever width it is opened at (``keep_apart.js``, in place of ``KEEP_APART``)
_KEPT_APART = """<script>(function () {
  KEEP_APART
  var TOP = 20, was = '', first = null, runs = 0, on = document.createElement('canvas').getContext('2d');
  function wide(text, size) { on.font = size + 'px FONT'; return on.measureText(text).width; }
  function joined(rows) { return rows.join('<br>'); }
  function whole(text) { return String(text || '').replace(/<br>/g, ' '); }
  function keep(chart) {
    var full = chart._fullLayout, size = full && full._size;
    if (!size || chart.clientWidth < 50) { return; }
    first = first || {
      names: chart.data.map(function (one) { return one.name; }), shapes: (chart.layout.shapes || []).map(function (one) { return one.name; }),
      title: whole((chart.layout.title || {}).text), under: whole(((chart.layout.xaxis || {}).title || {}).text), units: (chart.layout.annotations || []).map(function (one) { return one.text; }), height: chart.clientHeight
    };
    var lines = [], bands = [];
    if (full.showlegend) {
      chart.data.forEach(function (one, i) { if (one.showlegend !== false) { lines.push(i); } });
      (chart.layout.shapes || []).forEach(function (one, i) { if (one.showlegend && one.visible !== false) { bands.push(i); } });
    }
    var sides = ['yaxis', 'yaxis2'].map(function (axis) { return (chart.layout.annotations || []).findIndex(function (one) { return one.name === 'unit of ' + axis; }); });
    var found = keepApart({
      title: first.title, under: first.under, units: sides.map(function (i) { return i < 0 ? '' : first.units[i]; }),
      names: lines.map(function (i) { return first.names[i]; }).concat(bands.map(function (i) { return first.shapes[i]; }))
    }, size.w, wide);
    var high = found.high, under = TOP + high.title + 6, top = under + high.legend + (high.units ? high.units + 11 : 0);
    var tall = Math.max(first.height, top + Math.ceil(size.b) + 200);
    var now = JSON.stringify([found, tall, lines, bands, chart.clientWidth]);
    if (now === was || ++runs > 200) { return; }
    was = now;
    var to = {
      autosize: true, 'margin.t': top, 'title.text': joined(found.title), 'title.yref': 'container', 'title.y': 1, 'title.yanchor': 'top', 'title.pad.t': TOP + (found.title.length > 1 ? 10 : 0),
      'legend.yref': 'container', 'legend.y': 1 - under / tall, 'legend.yanchor': 'top', 'legend.maxheight': 10000, 'legend.traceorder': 'normal'
    };
    if (found.under.length) { to['xaxis.title.text'] = joined(found.under); }
    sides.forEach(function (i, side) { if (i >= 0) { to['annotations[' + i + '].text'] = joined(found.units[side]); to['annotations[' + i + '].align'] = side ? 'right' : 'left'; } });
    bands.forEach(function (i, at) { to['shapes[' + i + '].name'] = joined(found.names[lines.length + at]); });
    chart.style.height = tall + 'px';
    if (lines.length) { window.Plotly.update(chart, { name: lines.map(function (_, at) { return joined(found.names[at]); }) }, to, lines); } else { window.Plotly.relayout(chart, to); }
  }
  var tries = 0, waiting = setInterval(function () {
    var chart = document.getElementById('ELEMENT');
    if (window.Plotly && chart && chart._fullLayout && chart.on) { clearInterval(waiting); chart.on('plotly_afterplot', function () { keep(chart); }); keep(chart); }
    if (++tries > 2000) { clearInterval(waiting); }
  }, 10);
})();</script>
"""


@functools.lru_cache(maxsize=1)
def _kept_apart() -> str:
    """:data:`_KEPT_APART` with ``keep_apart.js`` in it, which the React site is built with too, as a page has it: without its comments."""
    source = (Path(__file__).parent / "keep_apart.js").read_text(encoding="utf-8")
    for comment in (r"(?s)/\*\*.*?\*/\s*", r"(?m)^\s*//.*\n", r"(?m)^export "):
        source = re.sub(comment, "", source)
    return _KEPT_APART.replace("KEEP_APART", source.strip()).replace("FONT", _FACES)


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
    return sorted(name for name, entry in (manifest.get("charts") or {}).items() if is_text(entry, name))


#: The figures made within one check (:func:`each_figure_once`), by their project, their name and what is written of them
_kept: "contextvars.ContextVar[Optional[dict]]" = contextvars.ContextVar("chartbook_figures_of_a_check", default=None)


@contextlib.contextmanager
def each_figure_once():
    """Make each chart's figure once for as long as one check lasts: it reads the points that the texts cite, and then holds the page against all of them."""
    token = _kept.set({} if _kept.get() is None else _kept.get())
    try:
        yield
    finally:
        _kept.reset(token)


def _figure_now(name: str, manifest: Mapping[str, Any], base: Path) -> dict:
    """The figure of a chart as its entry and its data make it now. Within a check it is not to be changed: the next that asks is given the same.

    :raises TextChartError: Naming the chart, and why it cannot be drawn.
    """
    kept = _kept.get()
    if kept is None:
        return _figure_from_its_data(name, manifest, base)
    by = (str(base), name, repr(manifest["charts"][name]))
    if by not in kept:
        kept[by] = _figure_from_its_data(name, manifest, base)
    return kept[by]


def _figure_from_its_data(name: str, manifest: Mapping[str, Any], base: Path) -> dict:
    from chartbook import data
    from chartbook.errors import AssetNotPinnedError
    from chartbook.sourcing import NotKnownError, entry_of
    from chartbook.store import StoreError

    entry = manifest["charts"][name]
    loading = entry.get("data")
    try:
        spec = read_spec(name, entry)
        loading = spec.data
        primary = data.load(spec.data, project_dir=base)
        primary_meta = entry_of(spec.data, manifest, base)
        shade_frames: dict[str, tuple[Any, Mapping[str, Any]]] = {}
        for band in spec.shade:
            if band.data and band.data not in shade_frames:
                loading = band.data
                shade_frames[band.data] = (data.load(band.data, project_dir=base), entry_of(band.data, manifest, base))
        figure = make_figure(name, entry, primary, primary_meta, shade_frames=shade_frames)
        figure["layout"]["meta"]["drawn_by"] = _asked(entry, spec, {spec.data: primary_meta, **{of: said for of, (_, said) in shade_frames.items()}})
        return figure
    except FileNotFoundError as error:
        raise DataNotThereError(f"chart/{name} is not drawn: {loading} is not built yet ({error.filename or error}).") from None
    except NotKnownError as error:
        raise DataNotThereError(f"chart/{name} is not drawn: what is declared of {loading}, such as the names and the units of its series, is not known here: {error}") from error
    except TextChartError as error:
        raise TextChartError(f"chart/{name} is not drawn: {error}") from error
    except Exception as error:  # noqa: BLE001 - whatever stops the read of its data is said by the chart's name
        said = f"chart/{name} is not drawn: {str(error.args[0]) if isinstance(error, KeyError) and error.args else error}"
        if isinstance(error, AssetNotPinnedError) and error.reason == "results_only":  # on no computer, until chartbook.toml says otherwise
            raise TextChartError(said) from error
        own = (manifest.get("dataframes") or {}).get(str(loading).removeprefix("dataframe/"))
        if isinstance(own, Mapping) and isinstance(own.get("path"), str) and (pointer := hashing.lfs_pointer([base / own["path"]])) is not None:
            raise DataNotThereError(f"chart/{name} is not drawn: {pointer} {hashing.LFS_SAID}.") from error
        raise (DataNotThereError if isinstance(error, (AssetNotPinnedError, OSError, StoreError)) else TextChartError)(said) from error


def _rect_geometry(rect: Mapping[str, Any]) -> tuple:
    meta = rect.get("meta") if isinstance(rect.get("meta"), Mapping) else None
    raw = (meta.get("raw_x"), meta.get("raw_y")) if meta else None
    return (rect.get("xref"), rect.get("yref"), rect.get("x0"), rect.get("x1"), rect.get("y0"), rect.get("y1"), raw, rect.get("visible", True))


def _rect_style(rect: Mapping[str, Any]) -> tuple:
    return (rect.get("name"), rect.get("fillcolor"), rect.get("showlegend"))


def _says(figure: Optional[Mapping[str, Any]]) -> tuple:
    """What a figure tells its reader: its points and data-backed band geometry, and then its titles and config. Not its look, which another ChartBook may draw otherwise."""
    figure = figure or {}
    layout = figure.get("layout") or {}

    def title(of: object) -> object:
        return ((of if isinstance(of, dict) else {}).get("title") or {}).get("text")

    drawn = figure.get("data") or []
    rects = [one for one in layout.get("shapes") or [] if isinstance(one, Mapping) and one.get("type") == "rect"]
    data_rects = [one for one in rects if isinstance(one.get("meta"), Mapping) and one["meta"].get("source") == "data"]
    inline_rects = [one for one in rects if not (isinstance(one.get("meta"), Mapping) and one["meta"].get("source") == "data")]
    return ([(one.get("meta"), one.get("x"), one.get("y")) for one in drawn], [_rect_geometry(one) for one in data_rects]), (
        [(one.get("name"), one.get("type"), one.get("yaxis")) for one in drawn],
        title(layout),
        title(layout.get("xaxis")),
        *(unit_over(layout, axis) for axis in ("yaxis", "yaxis2")),
        is_log(layout),
        [_rect_style(one) for one in data_rects],
        [(_rect_geometry(one), _rect_style(one)) for one in inline_rects],
    )


def figure_now(project_dir: Union[str, Path], name: str, manifest: Mapping[str, Any]) -> Optional[dict]:
    """A chart's figure as its data make it now; None where its data are not here to tell.

    :raises TextChartError: Where the data are here, and the chart cannot be drawn of them.
    """
    try:
        return _figure_now(name, manifest, Path(project_dir).resolve())
    except DataNotThereError:
        return None


#: How the word on a chart begins that no command draws
_CANNOT = "it cannot be drawn"


def draws_again(why: str) -> bool:
    """Whether a chart of which :func:`against_their_data` says this is put right by drawing it again. One that cannot be drawn is not."""
    return not why.startswith(_CANNOT)


def why_not_drawn(project_dir: Union[str, Path], name: str, manifest: Mapping[str, Any]) -> Optional[str]:
    """Why no command draws a chart here as things are; None where one does."""
    try:
        _figure_now(name, manifest, Path(project_dir).resolve())
    except TextChartError as error:
        return str(error)
    return None


def against_their_data(project_dir: Union[str, Path], manifest: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, str], dict[str, list[str]]]:
    """Each drawn chart held against its data and ``chartbook.toml`` as they are now: those that are not what these make now, each with what changed, and those that cannot be drawn; those whose data are not here to tell, each with why; and of any that can be drawn, what :func:`to_know_of` it.

    One that is not drawn yet, and can be, is in neither of the first two.
    """
    found: dict[str, str] = {}
    unknown: dict[str, str] = {}
    to_know: dict[str, list[str]] = {}
    names = list(names_in(manifest))
    if not names:
        return found, unknown, to_know  # a project without such a chart is not looked at for them
    base = Path(project_dir).resolve()
    for name in names:
        page = base / paths_of(name)[0]
        try:
            now = _figure_now(name, manifest, base)
        except DataNotThereError as error:
            if page.is_file():
                unknown[name] = str(error).partition(" is not drawn: ")[2] or str(error)
            continue
        except TextChartError as error:
            found[name] = f"{_CANNOT}: {str(error).partition(' is not drawn: ')[2] or error}"
            continue
        if said := to_know_of(now):
            to_know[name] = said
        if not page.is_file():
            continue
        drawn = figure_from_html(page.read_text(encoding="utf-8", errors="replace"))
        was, makes = _says(drawn), _says(now)
        if was != makes:
            then, asked = _asked_of(drawn), _asked_of(now)
            # The words of another project are kept apart from those of this one (:func:`_asked`)
            theirs = then is not None and then != asked and then.partition(".")[0] == asked.partition(".")[0]
            data_moved = was[0] != makes[0] and then == asked and then is not None
            either = was[0] != makes[0] and then is None  # a page that does not say what was asked of it
            found[name] = (
                "its data have changed since it was drawn." if data_moved
                else "its data, or what chartbook.toml says of it, have changed since it was drawn." if either
                else f"what {' or '.join(_others(name, manifest['charts'][name]))} says of its data, such as the name or the unit of a series, has changed since it was drawn." if theirs
                else "what chartbook.toml says of it has changed since it was drawn."
            )
    return found, unknown, to_know


def _asked_of(figure: Optional[Mapping[str, Any]]) -> Optional[str]:
    """What a figure was drawn by (:func:`_asked`), as its page keeps it; None where it does not."""
    meta = ((figure or {}).get("layout") or {}).get("meta")
    return meta.get("drawn_by") if isinstance(meta, Mapping) else None


def _asked(entry: Mapping[str, Any], spec: Spec, dataframes: Mapping[str, Mapping[str, Any]]) -> str:
    """The hash of what ``chartbook.toml`` says to draw: of the chart, and of each dataframe that it reads the ``date_col`` and the series it names.

    Kept in the page, it tells data that moved from an entry that was edited. What another project says of its dataframes has a hash of its own after a dot.
    """
    import hashlib

    from chartbook.refs import parse_asset_ref

    names = {spec.x, *((spec.pivot.on, spec.pivot.values) if spec.pivot else ())}
    for line in spec.lines:
        names.update(formulas.names(formulas.parse(line.formula)) if line.formula else [line.column])
    declared = {
        of: [said.get("date_col"), {
            str(key): [one.get("column", key), one.get("name"), one.get("unit")] for key, one in sorted((said.get("series") or {}).items())
            if isinstance(one, Mapping) and {str(key), one.get("column")} & (names | {said.get("date_col")})
        }]
        for of, said in dataframes.items()
    }
    theirs = {of: said for of, said in declared.items() if not parse_asset_ref(of).is_local}
    ours = [{key: entry[key] for key in ("name", *SPEC_KEYS) if key in entry}, {of: said for of, said in declared.items() if of not in theirs}]
    return ".".join(hashlib.sha256(json.dumps(one, default=str, allow_nan=True).encode("utf-8")).hexdigest()[:16] for one in ([ours, theirs] if theirs else [ours]))


def _others(name: str, entry: Mapping[str, Any]) -> list[str]:
    """The other projects whose dataframes a chart is drawn of, each once."""
    from chartbook.refs import parse_asset_ref

    spec = read_spec(name, entry)
    named = [parse_asset_ref(of) for of in (spec.data, *(band.data for band in spec.shade)) if of]
    return list(dict.fromkeys(one.pipeline_id for one in named if not one.is_local))


def not_as_drawn(project_dir: Union[str, Path], manifest: Mapping[str, Any]) -> dict[str, str]:
    """The charts whose drawn page is not what their data and ``chartbook.toml`` make now (:func:`against_their_data`)."""
    return against_their_data(project_dir, manifest)[0]


def is_ours(figure: Optional[Mapping[str, Any]]) -> bool:
    """Whether a figure is one that ChartBook drew of a few lines of text, and not a script."""
    meta = ((figure or {}).get("layout") or {}).get("meta")
    return isinstance(meta, Mapping) and meta.get("chartbook") == "text"


@looking.fetches()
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
            one = Drawn(name, html, pdf, to_know=to_know_of(figure))
            figure["layout"]["meta"].pop("to_know", None)  # said to who draws it, and no part of the page
            element = f"chartbook-{re.sub(r'[^A-Za-z0-9_-]', '-', name)}"
            page = plotly_html(figure, element) + (_kept_apart() + _AXES_ASKED).replace("ELEMENT", element)
            for path, content in ((html, page.encode("utf-8")), (pdf, pdf_of(figure))):
                if _write(path, content):
                    one.written.append(path)
        except ModuleNotFoundError:
            raise
        except Exception as error:  # noqa: BLE001 - whatever stops the drawing is said by the chart's name
            err = TextChartError(f"chart/{name} is not drawn: {error}")
            err.drawn = tuple(drawn)
            raise err from error
        drawn.append(one)
    if wrong:
        # Of several, the first line counts them, which is all that a program is told beside what to do
        error = wrong[0] if len(wrong) == 1 else (DataNotThereError if all(isinstance(one, DataNotThereError) for one in wrong) else TextChartError)(
            "\n".join([f"{len(wrong)} charts are not drawn.", *map(str, wrong)])
        )
        error.drawn = tuple(drawn)
        raise error
    return drawn
