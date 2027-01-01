"""A chart written as a few lines of ``chartbook.toml``, which ChartBook draws.

::

    [charts.yields]
    name = "Treasury yields"
    caption = "Daily, constant maturity."
    data = "dataframe/treasury_yields"
    y = ["dgs10", "dgs2"]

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

import io
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional, Union

from chartbook import units

#: Where the charts are drawn, in the pipeline's folder
DRAWN_IN = "./_output/charts"
#: The most lines one chart has: the colours that are told apart
MOST_LINES = 8
#: The colours of the lines, in order: the site's own (``web/src/index.css``, ``--s1`` to ``--s8``)
COLORS = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948")
#: What a line's key is made of: what an address takes (:mod:`chartbook.refs`)
_KEY = re.compile(r"[A-Za-z0-9._-]+")
#: What a line's table may say
_LINE_KEYS = ("label", "column")
#: Fields that only a chart written as text has
SPEC_KEYS = ("data", "x", "y")

_UNIT_WORDS = {"pct": "Percent", "pp": "Percentage points", "bps": "Basis points", "decimal": "", "count": ""}
_SCALE_WORDS = {"k": "Thousands", "M": "Millions", "B": "Billions", "T": "Trillions"}
_PERIOD_WORDS = {"yr": "year", "qtr": "quarter", "mo": "month", "wk": "week", "day": "day"}


class TextChartError(ValueError):
    """What is wrong with a chart written as text, or with the data it names."""


class DataNotThereError(TextChartError):
    """The data of a chart are not on this computer, or not built yet: nothing is wrong with the chart."""


@dataclass(frozen=True)
class Line:
    """One line of a chart: its key (``#key/2026-12-31``), the series or column it is, and the name its chart gives it."""

    key: str
    column: str
    label: Optional[str] = None


@dataclass(frozen=True)
class Spec:
    """What the entry of a chart says to draw."""

    data: str
    lines: tuple[Line, ...]
    x: Optional[str] = None


@dataclass
class Drawn:
    """One chart as it was drawn: its two files, and which of them were written anew."""

    name: str
    html: Path
    pdf: Path
    written: list[Path] = field(default_factory=list)


def is_text(entry: object) -> bool:
    """Whether a chart's entry is one that ChartBook draws: it says what to draw (``y``) or of which dataframe (``data``)."""
    return isinstance(entry, Mapping) and ("y" in entry or isinstance(entry.get("data"), str))


#: Fields that somebody may try on a chart written as text, each with what to do. Left unsaid, a chart of bars would be one of lines
_NOT_READ = {
    "y2": "A second axis is not there yet. Make two charts, or draw this one with a script.",
    "kind": "ChartBook draws lines, and no other kind yet. Remove it, or draw this chart with a script.",
    "type": "ChartBook draws lines, and no other kind yet. Remove it, or draw this chart with a script.",
    "title": "The title of a chart is its `name`. Write it there.",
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
    if isinstance(data, list):
        raise TextChartError('`data` is a list, and a chart is drawn of one dataframe. Write data = "dataframe/<name>".')
    if not isinstance(data, str) or not data.strip():
        raise TextChartError(f"`y` says what to draw, and `data` of which dataframe is missing. Write both:\n{example}")
    if given is None:
        raise TextChartError(f"`data` names a dataframe, and `y`, what to draw of it, is missing. Write both:\n{example}")
    try:
        ref = parse_asset_ref(data, require_kind=True)
    except ValueError as error:
        raise TextChartError(f"data: {error}") from None
    if ref.kind != "dataframe" or ref.part is not None:
        raise TextChartError(f'data = "{data}" is not a dataframe. Write data = "dataframe/<name>".')
    for key, mine in zip(("path", "preview_path"), paths_of(name)):
        if entry.get(key) != mine:
            raise TextChartError(
                f"ChartBook draws this chart, at {mine}, so it has no `{key}` of its own. "
                f"Remove `{key}`; or, if a script draws the chart, remove `y` and `data`."
            )
    if isinstance(given, str):
        raise TextChartError(f'y = "{given}" is one word, and `y` is a list. Write y = ["{given}"].')
    if isinstance(given, list):
        if not all(isinstance(one, str) for one in given):
            raise TextChartError('`y` is a list of series, such as y = ["dgs10", "dgs2"].')
        if len(set(given)) < len(given):
            raise TextChartError(f"`y` names {next(one for one in given if given.count(one) > 1)!r} twice.")
        lines = [Line(one, one) for one in given]
    elif isinstance(given, Mapping):
        lines = [_read_line(str(key), said) for key, said in given.items()]
    else:
        raise TextChartError('`y` is a list of series, such as y = ["dgs10", "dgs2"].')
    if not lines:
        raise TextChartError("`y` is empty: name at least one series to draw.")
    if len(lines) > MOST_LINES:
        raise TextChartError(f"`y` names {len(lines)} lines, and a chart has at most {MOST_LINES}, whose colours can be told apart. Make two charts.")
    for line in lines:
        if not _KEY.fullmatch(line.key) or line.key in (".", ".."):
            raise TextChartError(
                f"{line.key!r} cannot be part of an address (#{line.key}/2026-12-31), which takes letters, digits, '.', '_' and '-'. "
                f'Give the line a short key: y.short_key = {{ column = "{line.column}" }}'
            )
    x = entry.get("x")
    if x is not None and (not isinstance(x, str) or not x.strip()):
        raise TextChartError('`x` is the name of one column, such as x = "date".')
    for key, why in _NOT_READ.items():
        if key in entry:
            raise TextChartError(f"`{key}` is not read. {why}")
    for key in ("caption", "sources_line"):
        check_text(key, entry.get(key))
    return Spec(data=data, lines=tuple(lines), x=x)


def check_text(key: str, value: object) -> None:
    """Refuse a ``caption`` or a ``sources_line`` that is no text. An empty ``sources_line`` is refused: a chart's sources are never left out without a word."""
    if value is None:
        return
    if not isinstance(value, str):
        raise TextChartError(f"`{key}` is text, in quotes.")
    if key == "sources_line" and not value.strip():
        raise TextChartError("`sources_line` is empty. Write the whole line, or remove it, and ChartBook makes it from the dataframes' `sources`.")


def _read_line(key: str, said: object) -> Line:
    if isinstance(said, str):
        if not re.fullmatch(r"\w+", said):
            raise TextChartError(f'y.{key} = "{said}" is a formula, and ChartBook draws no formulas yet. Make the column in your script, and name it here. If it is the name of a column, write y.{key} = {{ column = "{said}" }}')
        return Line(key, said)
    if not isinstance(said, Mapping):
        raise TextChartError(f'y.{key} takes a table, such as y.{key} = {{ label = "10-year" }}.')
    other = sorted(set(said) - set(_LINE_KEYS))
    if other:
        raise TextChartError(f"y.{key} has {other[0]!r}, which is not read. A line takes: {', '.join(_LINE_KEYS)}.")
    for one in _LINE_KEYS:
        if one in said and (not isinstance(said[one], str) or not said[one].strip()):
            raise TextChartError(f"y.{key}: `{one}` is text, in quotes.")
    return Line(key, said.get("column", key), said.get("label"))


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
    try:
        spec = units.parse_unit(unit)
    except units.UnitError:
        return unit
    if spec.custom:
        return unit
    base = spec.canonical.split("/", 1)[0]
    if spec.currency:
        scale = _SCALE_WORDS.get(base.partition(":")[2])
        words = f"{scale} of {spec.currency}" if scale else spec.currency
    else:
        words = _UNIT_WORDS.get(base, base)
    if not spec.period:
        return words
    return f"{words or 'Number'} per {_PERIOD_WORDS.get(spec.period, spec.period)}"


def _x_values(column, name: str, data: str) -> list:
    """The values along the axis, each as an address writes it: an ISO date, or a number."""
    import polars as pl

    if column.dtype == pl.String:
        for pattern in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%.f", "%Y-%m-%d %H:%M:%S%.f"):
            read = column.str.strptime(pl.Date if pattern == "%Y-%m-%d" else pl.Datetime, pattern, strict=False)
            if read.null_count() == 0:
                column = read
                break
        else:
            raise TextChartError(f"{name!r} of {data} is text, and not a date such as 2026-12-31: the axis of a line chart is dates or numbers.")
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
    raise TextChartError(f"{name!r} of {data} is {column.dtype}: the axis of a line chart is dates or numbers.")


def _numbers(column) -> list:
    """A column's numbers, with None for one that is missing; of a 32-bit one, the shortest number that is the same."""
    import polars as pl

    if column.dtype == pl.Float32:
        column = column.cast(pl.String).cast(pl.Float64)
    elif not column.dtype.is_integer():
        column = column.cast(pl.Float64)
    return [None if one is None or (isinstance(one, float) and math.isnan(one)) else one for one in column.to_list()]


def _without_lone_points(x: list, y: list) -> tuple[list, list]:
    """A line's points, without the empty ends. A gap stays a gap.

    Where no two rows side by side have a value, it is a series of a lower
    frequency than the frame's, a monthly one among daily ones: its points
    are joined, as no line could be seen otherwise.
    """
    held = [i for i, one in enumerate(y) if one is not None]
    if not held:
        return [], []
    if len(held) > 1 and all(b - a > 1 for a, b in zip(held, held[1:])):
        return [x[i] for i in held], [y[i] for i in held]
    return x[held[0]:held[-1] + 1], y[held[0]:held[-1] + 1]


def _lone(y: list) -> list[int]:
    """Where a value has a gap on both sides, or an end: a line passes through none of these, so each is drawn as a dot."""
    beside = [None, *y, None]
    return [i for i, one in enumerate(y) if one is not None and beside[i] is None and beside[i + 2] is None]


def make_figure(name: str, entry: Mapping[str, Any], frame, dataframe: Mapping[str, Any]) -> dict:
    """The Plotly figure of a chart.

    :param frame: The dataframe, lazy or not; the columns drawn are all that is read.
    :param dataframe: The dataframe's entry: its ``date_col``, and the name and the unit of each of its ``series``.
    """

    from chartbook.formats import _this_column

    spec = read_spec(name, entry)
    frame = frame.lazy()
    schema = frame.collect_schema()
    series = dataframe.get("series") if isinstance(dataframe.get("series"), Mapping) else {}
    x_name = spec.x or dataframe.get("date_col")
    if not x_name:
        raise TextChartError(f'{spec.data} names no date_col. Give it one, such as date_col = "date", or give the chart `x`, the column along its axis.')

    def column_of(said: str) -> tuple[str, Mapping[str, Any]]:
        table = series.get(said)
        if isinstance(table, Mapping):
            return str(table.get("column", said)), table
        return said, next((one for one in series.values() if isinstance(one, Mapping) and one.get("column") == said), {})

    found = {line.key: column_of(line.column) for line in spec.lines}
    for said, column in ((x_name, x_name), *((line.column, found[line.key][0]) for line in spec.lines)):
        if column not in schema:
            import difflib

            near = difflib.get_close_matches(said, [*schema, *map(str, series)], n=1)
            shown = ", ".join(list(schema)[:12]) + (", ..." if len(schema) > 12 else "")
            raise TextChartError(f"{spec.data} has no column {column!r}." + (f" Did you mean {near[0]!r}?" if near else "") + f" Its columns: {shown}.")
    rows = frame.select(list(dict.fromkeys([x_name, *(column for column, _ in found.values())]))).collect().drop_nulls(x_name)
    if rows.is_empty():
        raise TextChartError(f"{spec.data} has no rows to draw.")
    rows = rows.sort(_this_column(x_name))
    x = _x_values(rows[x_name], x_name, spec.data)
    twice = next((a for a, b in zip(x, x[1:]) if a == b), None)
    if twice is not None and getattr(rows[x_name].dtype, "time_zone", None) not in (None, "UTC"):
        raise TextChartError(
            f"{spec.data} has more than one row where {x_name} is {twice}, in the time of {rows[x_name].dtype.time_zone}. Where the clocks were set "
            f"back, an hour comes twice: write the column in UTC."
        )
    if twice is not None:
        raise TextChartError(
            f"{spec.data} has more than one row where {x_name} is {twice}, and a line has one value there. "
            f"If it has a row for each series or firm, write a dataframe with a column for each, and name that one."
        )
    traces, unit_of = [], {}
    for number, line in enumerate(spec.lines):
        column, table = found[line.key]
        dtype = rows[column].dtype
        if not dtype.is_numeric():
            raise TextChartError(f"{column!r} of {spec.data} is {dtype}, and a line is drawn of numbers.")
        y = _numbers(rows[column])
        endless = next((at for at, one in zip(x, y) if isinstance(one, float) and math.isinf(one)), None)
        if endless is not None:
            raise TextChartError(f"{column!r} of {spec.data} is infinite where {x_name} is {endless}, which cannot be drawn.")
        kept_x, kept_y = _without_lone_points(x, y)
        if not kept_y:
            raise TextChartError(f"{column!r} of {spec.data} has no value to draw.")
        unit = table.get("unit")
        unit_of[line.key] = units.parse_unit(unit).canonical if isinstance(unit, str) and unit.strip() else None
        label = line.label or (table.get("name") if isinstance(table.get("name"), str) else None) or line.column
        lone = _lone(kept_y) if len(kept_y) > 1 else []
        traces.append({
            "type": "scatter", "mode": "lines+markers" if lone else "lines" if len(kept_y) > 1 else "markers", "name": label, "x": kept_x, "y": kept_y,
            "line": {"color": COLORS[number], "width": 2},
            **({"marker": {"size": [6 if i in lone else 0 for i in range(len(kept_y))]}} if lone else {}),
            "meta": {"series": line.key, **({"unit": unit_of[line.key]} if unit_of[line.key] else {})},
        })
    said = {one for one in unit_of.values() if one}
    if len(said) > 1:
        a, b = [next(key for key, one in unit_of.items() if one == unit) for unit in sorted(said)[:2]]
        raise TextChartError(
            f"{a!r} is in {unit_of[a]} and {b!r} in {unit_of[b]}, and one axis has one unit. Make two charts, or write both in one unit."
        )
    bare = next((key for key, one in unit_of.items() if one is None), None)
    if said and bare is not None:
        other = next(key for key, one in unit_of.items() if one is not None)
        column = found[bare][0]
        plain = _KEY.fullmatch(column) is not None
        declared = f'series.{column if plain else bare} = {{ ' + ("" if plain else f'column = "{column}", ') + f'unit = "{unit_of[other]}" }}'
        raise TextChartError(
            f"{other!r} is in {unit_of[other]} and {bare!r} has no unit, and one axis has one unit. Say what it is in, where the dataframe is declared: {declared}"
        )
    title = entry.get("name")
    dated = isinstance(x[0], str)
    grid = {"gridcolor": "#e6e6e6", "gridwidth": 1, "zeroline": False, "linecolor": "#b5b5b5"}
    return {
        "data": traces,
        "layout": {
            "title": {"text": title if isinstance(title, str) else name, "x": 0, "xref": "paper", "font": {"size": 17}},
            "xaxis": {**grid, "type": "date" if dated else "linear", "showgrid": False, **({} if dated else {"title": {"text": x_name}})},
            "yaxis": {**grid, "title": {"text": unit_words(next(iter(said), None))}},
            "hovermode": "x unified", "showlegend": len(traces) > 1,
            "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom"},
            "margin": {"l": 60, "r": 20, "t": 90 if len(traces) > 1 else 60, "b": 45},
            "paper_bgcolor": "#ffffff", "plot_bgcolor": "#ffffff", "font": {"family": "system-ui, sans-serif", "color": "#333333"},
            "meta": {"chartbook": "text"},
        },
    }


def as_address(at: object) -> str:
    """A place along the axis as an address has it: ``2026-12-31``, and of a time ``2026-12-31T09-30-00``, since an address takes no colon (``web/src/chartPoint.ts`` too)."""
    return at.replace(":", "-") if isinstance(at, str) else _number_in_an_address(at)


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
        found[about["series"]] = ClaimVector({as_address(at): one for at, one in zip(x, y) if type(one) in (int, float)}, unit=unit)
    return found


# ---------------------------------------------------------------------------
# The PDF
# ---------------------------------------------------------------------------


def _along(x: list) -> list:
    return [datetime.fromisoformat(one) if "T" in one else date.fromisoformat(one) for one in x] if x and isinstance(x[0], str) else x


def pdf_of(figure: Mapping[str, Any]) -> bytes:
    """The figure as a PDF for a paper: no title, which the paper's caption gives, text in its size and a serif face, and the same bytes for the same figure.

    :raises ModuleNotFoundError: Where this ChartBook has no matplotlib, which the tool (``chartbook-cli``) brings.
    """
    try:
        import matplotlib
        from matplotlib.backends.backend_pdf import FigureCanvasPdf
        from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
        from matplotlib.figure import Figure
    except ModuleNotFoundError as error:
        raise ModuleNotFoundError(
            f"Drawing a chart needs matplotlib, which the chartbook command brings, and this environment has no {error.name}. "
            f"Draw it with the command: chartbook charts draw", name=error.name,
        ) from None

    layout, traces = figure["layout"], figure["data"]
    look = {
        # Faces that matplotlib itself brings, so that a chart is the same on every computer, and written whole into the PDF
        "font.family": ["STIXGeneral", "DejaVu Sans"], "font.size": 9, "pdf.fonttype": 42, "text.parse_math": False, "text.usetex": False,
        "axes.linewidth": 0.6, "axes.edgecolor": "#8a8a8a", "text.color": "#222222", "axes.labelcolor": "#222222", "xtick.color": "#8a8a8a",
        "ytick.color": "#8a8a8a", "xtick.labelcolor": "#222222", "ytick.labelcolor": "#222222", "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "path.simplify": True, "agg.path.chunksize": 0,
    }
    with matplotlib.rc_context():
        matplotlib.rcdefaults()  # a matplotlibrc of this computer's would draw another chart than a colleague's
        matplotlib.rcParams.update(look)
        drawn = Figure(figsize=(6.5, 3.1), layout="constrained")
        FigureCanvasPdf(drawn)
        axes = drawn.add_subplot()
        for trace in traces:
            y = [float("nan") if one is None else one for one in trace["y"]]
            axes.plot(
                _along(trace["x"]), y, color=trace["line"]["color"], linewidth=1.3, label=trace["name"], solid_capstyle="round",
                solid_joinstyle="round", marker="o" if len(y) == 1 else None, markersize=4,
            )
            lone = _lone(trace["y"]) if len(y) > 1 else []
            if lone:
                axes.plot(
                    _along([trace["x"][i] for i in lone]), [y[i] for i in lone], color=trace["line"]["color"], linestyle="none", marker="o", markersize=2.6,
                    label="_nolegend_",
                )
        axes.spines[["top", "right"]].set_visible(False)
        axes.grid(axis="y", color="#e3e3e3", linewidth=0.5)
        axes.set_axisbelow(True)
        axes.margins(x=0.01)
        if layout["xaxis"]["type"] == "date":
            locator = AutoDateLocator(minticks=3, maxticks=9)
            axes.xaxis.set_major_locator(locator)
            axes.xaxis.set_major_formatter(ConciseDateFormatter(locator))
        else:
            axes.set_xlabel(layout["xaxis"]["title"]["text"])
        axes.set_ylabel(layout["yaxis"]["title"]["text"])
        if len(traces) > 1:
            # Given by hand: matplotlib leaves out of a legend any name that begins with "_"
            named = [line for line in axes.get_lines() if line.get_label() != "_nolegend_"]
            drawn.legend(named, [trace["name"] for trace in traces], loc="outside upper left", ncols=2 if max(len(t["name"]) for t in traces) > 28 else 3, frameon=False, handlelength=1.6, columnspacing=1.6)
        held = io.BytesIO()
        # No time and no version in it: drawn again from the same data, it is the same file
        drawn.savefig(held, format="pdf", metadata={"Creator": "ChartBook", "Producer": None, "CreationDate": None})
    return held.getvalue()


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

    traces = [(one.get("meta"), one.get("x"), one.get("y")) for one in figure.get("data") or []]
    return traces, ([one.get("name") for one in figure.get("data") or []], title(layout), title(layout.get("xaxis")), title(layout.get("yaxis")))


def figure_now(project_dir: Union[str, Path], name: str, manifest: Mapping[str, Any]) -> Optional[dict]:
    """A chart's figure as its data make it now; None where its data are not here to tell.

    :raises TextChartError: Where the data are here, and the chart cannot be drawn of them.
    """
    try:
        return _figure_now(name, manifest, Path(project_dir).resolve())
    except DataNotThereError:
        return None


def not_as_drawn(project_dir: Union[str, Path], manifest: Mapping[str, Any]) -> dict[str, str]:
    """The charts whose drawn page is not what their data and ``chartbook.toml`` make now, each with what changed. One that is not drawn at all is not among them."""
    names = names_in(manifest)
    if not names:
        return {}
    base = Path(project_dir).resolve()
    found = {}
    for name in names:
        page = base / paths_of(name)[0]
        if not page.is_file():
            continue
        try:
            now = figure_now(base, name, manifest)
        except TextChartError as error:
            found[name] = f"its data have changed, and it cannot be drawn of them: {str(error).partition(' is not drawn: ')[2] or error}"
            continue
        if now is None:
            continue
        was, makes = _says(figure_from_html(page.read_text(encoding="utf-8", errors="replace"))), _says(now)
        if was != makes:
            found[name] = "its data have changed since it was drawn." if was[0] != makes[0] else "what chartbook.toml says of it has changed since it was drawn."
    return found


def draw(project_dir: Union[str, Path], names: Optional[list[str]] = None, *, manifest: Optional[Mapping[str, Any]] = None) -> list[Drawn]:
    """Draw a pipeline's charts that are written as text, or those of *names*: each as its page and its PDF, written where they changed.

    :raises TextChartError: Naming the chart that cannot be drawn, and why. Those before it are drawn.
    """
    from chartbook.manifest import load_manifest
    from chartbook.sitefiles import plotly_html

    base = Path(project_dir).resolve()
    manifest = manifest if manifest is not None else load_manifest(base)
    drawn = []
    for name in names_in(manifest) if names is None else names:
        figure = _figure_now(name, manifest, base)
        try:
            html, pdf = (base / one for one in paths_of(name))
            one = Drawn(name, html, pdf)
            page = plotly_html(figure, f"chartbook-{re.sub(r'[^A-Za-z0-9_-]', '-', name)}")
            for path, content in ((html, page.encode("utf-8")), (pdf, pdf_of(figure))):
                if _write(path, content):
                    one.written.append(path)
        except ModuleNotFoundError:
            raise
        except Exception as error:  # noqa: BLE001 - whatever stops the drawing is said by the chart's name
            raise TextChartError(f"chart/{name} is not drawn: {error}") from error
        drawn.append(one)
    return drawn
