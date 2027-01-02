"""A claim that shows a chart, with limits of its own.

::

    [claims.slope]
    body = "The curve has sloped upward since September 2024."
    shown_by = [{ asset = "chart/yields", x_range = ["2024-01", "2026-12"] }]

``shown_by`` is a short way to write a picture at the end of the claim's
text, ``![](cb:chart/yields?x_range=2024-01..2026-12)``, and a
manifest is read as if that stood there (:func:`expand`). So the chart is a
part of what the claim says: a review of the text covers the limits, and
none of the chart's own method does. With no ``caption`` of its own, the
title of the chart is shown under it, and is no part of the claim's text.

The limits are of a chart written as text (:mod:`chartbook.textcharts`): a
picture that a script drew is shown whole.
"""

from __future__ import annotations

import calendar
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import quote

from chartbook import jsonfile

if TYPE_CHECKING:
    from chartbook.chartstyle import Style

#: The limits an embed of a chart may have, each with the axis of the figure that it is of
LIMITS = {"x_range": "xaxis", "y_range": "yaxis", "y2_range": "yaxis2"}
_KEYS = ("asset", "caption", *LIMITS)
_EXAMPLE = 'shown_by = [{ asset = "chart/yields", x_range = ["2024-01", "2026-12"] }]'
#: The picture a claim's chart is drawn in for a paper, under the folder of the charts
DRAWN_IN = "_output/charts/claims"


class ShownError(ValueError):
    """What is wrong with how a claim shows a chart."""


@dataclass(frozen=True)
class Shown:
    """One chart as a claim's text shows it: its address as written, the words under it, and its limits."""

    asset: str
    caption: str = ""
    query: Mapping[str, str] = field(default_factory=dict)

    @property
    def limits(self) -> dict[str, str]:
        return {key: self.query[key] for key in LIMITS if key in self.query}


# --- What is written ------------------------------------------------------------------------


def expand(raw_manifest: dict) -> None:
    """Put the pictures that each claim's ``shown_by`` names at the end of its text, once.

    What is wrong is left as it is, for :func:`check_entry` to say as a
    manifest is loaded: this runs on whatever is read, a snapshot's too.
    """
    claims = raw_manifest.get("claims")
    for entry in claims.values() if isinstance(claims, dict) else ():
        if not isinstance(entry, dict) or "shown_by" not in entry or not isinstance(entry.get("body"), str) or not entry["body"].strip():
            continue
        try:
            pictures = [_picture(one) for one in _listed(entry["shown_by"])]
        except ShownError:
            continue
        body = entry["body"]
        last = "\n\n".join(pictures)
        if pictures and not body.endswith(last):
            entry["body"] = f"{body.rstrip()}\n\n{last}"


def check_entry(entry: Mapping[str, Any]) -> None:
    """Refuse a ``shown_by`` that is not read. :raises ShownError: Saying what to write."""
    if "shown_by" not in entry:
        return
    listed = _listed(entry["shown_by"])
    if "body_path" in entry:
        raise ShownError(
            f"`shown_by` adds to the claim's text, and this text is in {entry['body_path']}. Write the picture there, where it is to stand: "
            + _picture(listed[0])
        )
    for one in listed:
        _picture(one)


def _listed(given: object) -> list:
    if not isinstance(given, list) or not given:
        raise ShownError(f"`shown_by` is a list of charts, such as {_EXAMPLE}")
    return [{"asset": one} if isinstance(one, str) else one for one in given]


def _picture(one: object) -> str:
    """One entry of ``shown_by`` as the picture it stands for."""
    from chartbook.refs import parse_asset_ref

    if not isinstance(one, Mapping) or not isinstance(one.get("asset"), str):
        raise ShownError(f"`shown_by` names each chart by its `asset`, such as {_EXAMPLE}")
    other = next((key for key in one if key not in _KEYS), None)
    if other is not None:
        raise ShownError(f"`shown_by` has {other!r}, which is not read. It takes: {', '.join(_KEYS)}.")
    try:
        ref = parse_asset_ref(one["asset"], require_kind=True)
    except ValueError as error:
        raise ShownError(f"shown_by: {error}") from None
    if ref.kind not in ("chart", "table") or ref.part is not None:
        raise ShownError(f'shown_by: asset = "{one["asset"]}" is neither a chart nor a table. Write asset = "chart/<name>".')
    caption = one.get("caption")
    if caption is not None and not isinstance(caption, str):
        raise ShownError("shown_by: `caption` is text, in quotes.")
    limits = []
    for key in LIMITS:
        if key in one:
            if ref.kind != "chart":
                raise ShownError(f"shown_by: `{key}` is a limit of a chart, and {one['asset']} is a table.")
            limits.append(f"{key}={quote(_as_written(key, one[key]), safe=':.-+')}")
    words = re.sub(r"([\\\[\]*_`<>&$])", r"\\\1", " ".join((caption or "").split()))
    return f"![{words}](cb:{one['asset']}" + (f"?{'&'.join(limits)}" if limits else "") + ")"


def _as_written(key: str, given: object) -> str:
    """A limit as an address has it: ``2024-01..2026-12``, and ``2024-01..`` for one that is open at its end."""
    ends = given if isinstance(given, list) else None
    fits = ends is not None and len(ends) in (1, 2) and all(isinstance(one, (str, int, float, date)) and not isinstance(one, bool) for one in ends)
    if not fits:
        like = '["2024-01", "2026-12"]' if key == "x_range" else "[-1, 1]"
        raise ShownError(f"shown_by: `{key}` is where the axis begins and ends, such as {key} = {like}" + (', or ["2024-01"] for all since then.' if key == "x_range" else "."))
    written = [one.isoformat() if isinstance(one, date) else str(one).strip() for one in ends]
    said = "..".join([*written, ""] if len(written) == 1 else written)
    read_limit(key, said)
    return said


def typed(entry: object) -> dict[str, str]:
    """The addresses that a claim's ``shown_by`` has added to its text (``cb:chart/yields?x_range=2024..``), each with the asset as it is typed there."""
    given = entry.get("shown_by") if isinstance(entry, Mapping) else None
    if not isinstance(given, list):
        return {}
    found = {}
    for one in _listed(given):
        try:
            found[_picture(one).partition("](")[2][:-1]] = one["asset"]
        except ShownError:
            continue
    return found


def read_limit(key: str, said: str) -> tuple[str, str]:
    """The two ends of a limit as an address has it, either of which may be empty. :raises ShownError: Where it has no such form."""
    begins, dots, ends = said.partition("..")
    begins, ends = begins.strip(), ends.strip()
    if not dots or not (begins or ends):
        like = f"{begins}..{begins} for {begins} alone, or {key}={begins}.. for all since then" if key == "x_range" and re.fullmatch(r"\d{4}(-\d{2}){0,2}", begins) else "2024-01..2026-12" if key == "x_range" else "-1..1"
        raise ShownError(f"{key}={said} is not read. Write where the axis begins and ends, such as {key}={like}; one end may be left out.")
    return begins, ends


def of_claim(body: str) -> list[Shown]:
    """The charts that a claim's text shows, in order: those of ``shown_by``, and those written into it by hand."""
    from chartbook import crosslinks

    return [
        Shown(one.ref_text, one.caption.strip(), one.query)
        for one in crosslinks.extract_embeds(body) if one.is_block and not one.error and one.ref is not None and one.ref.kind == "chart"
    ]


# --- What is drawn --------------------------------------------------------------------------


def _moment(said: str, *, last: bool, timed: bool = False) -> datetime:
    """A date as a limit names it; of a year or a month, its first day or its last. Of a chart whose points have times, a last day is meant whole."""
    found = re.fullmatch(r"(\d{4})(?:-(\d{2}))?", said)
    try:
        if found is None:
            at = datetime.fromisoformat(re.sub(r"[Zz]$", "+00:00", said))  # Python 3.10 reads no Z
            day = re.fullmatch(r"\d{4}-\d{2}-\d{2}", said) is not None
        else:
            year, month = int(found[1]), int(found[2] or (12 if last else 1))
            at, day = datetime(year, month, calendar.monthrange(year, month)[1] if last else 1), True
    except (ValueError, IndexError):
        raise ShownError(f"{said!r} is no date. Write 2024, 2024-01 or 2024-01-31.") from None
    if at.tzinfo is not None:
        raise ShownError(f"{said!r} names a time zone. Write the time as the chart's own axis has it, without one.")
    return at + timedelta(days=1) - timedelta(microseconds=1) if last and timed and day else at


def _number(said: str) -> float:
    try:
        number = float(said)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise ShownError(f"{said!r} is no number.")
    return number


def ranges(figure: Mapping[str, Any], limits: Mapping[str, str]) -> dict[str, list]:
    """Where each axis of a figure begins and ends under *limits*: ``{"xaxis": ["2024-01-01", "2026-12-31"], "yaxis": [-1, 1]}``.

    Where the dates are limited and a vertical axis is not, it is fitted to
    what is left to see.

    :raises ShownError: Where a limit is not one of this figure, or nothing is left to see; and of a file that says it is a chart
        of ChartBook's and is not made as one, which whoever writes to a store may put there.
    """
    try:
        return _ranges(figure, limits)
    except ShownError:
        raise
    except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError) as error:
        raise ShownError(f"the file of the chart is not made as ChartBook makes one ({type(error).__name__}), so no limits fit it. Draw the chart again, where it is made.") from None


def _ranges(figure: Mapping[str, Any], limits: Mapping[str, str]) -> dict[str, list]:
    from chartbook.textcharts import even_axes, is_log, log_ends, log_ticks, middle_of

    layout, traces = figure.get("layout") or {}, figure.get("data") or []
    if (layout.get("meta") or {}).get("chartbook") != "text":
        raise ShownError("a script drew this chart, and only one that is written in chartbook.toml, with `data` and `y`, can be shown with limits. Leave them out, and it is shown whole.")
    kind = (layout.get("xaxis") or {}).get("type")
    found: dict[str, list] = {}
    points = {at for trace in traces for at in trace.get("x") or []} if kind != "category" else set()  # the lines of a chart stand at the same ones
    timed = kind == "date" and any("T" in str(at) for at in points)
    read = (lambda said, last: _moment(said, last=last, timed=timed)) if kind == "date" else (lambda said, last: _number(said))
    place = {at: read(str(at), False) for at in points}
    places = [[place[at] for at in trace.get("x") or []] if kind != "category" else [] for trace in traces]
    seen = [list(trace.get("y") or []) for trace in traces]
    # A bar stands in the middle of its month, and a line of days beside it at its days
    drawn = [[middle_of(at, trace["xperiod"]) for at in where] if trace.get("xperiod") else where for where, trace in zip(places, traces)]
    if "x_range" in limits:
        if kind == "category":
            years = all(re.fullmatch(r"\d{4}", str(at)) for trace in traces for at in trace.get("x") or [])
            raise ShownError(
                "its bars stand over names, which have no beginning and end, so x_range does not fit it."
                + (" For bars over years, give the chart an `x` of dates, such as 2024-12-31: each bar then stands over its whole year." if years else "")
            )
        begins, ends = read_limit("x_range", limits["x_range"])
        every = [at for one in places for at in one]
        low = read(begins, False) if begins else min(every)
        high = read(ends, True) if ends else max(every)
        if low >= high and begins and ends:
            raise ShownError(f"x_range={limits['x_range']} ends before it begins." if low > high else f"x_range={limits['x_range']} is one point, and an axis has two ends.")
        if not any(low <= at <= high and value is not None for one, trace in zip(places, traces) for at, value in zip(one, trace.get("y") or [])):
            first, last = (one.date().isoformat() if isinstance(one, datetime) else one for one in (min(every), max(every)))
            raise ShownError(f"the chart has no point in x_range={limits['x_range']}. Its points go from {first} to {last}.")
        half = _half_a_bar(drawn, traces)
        start, stop = _around_the_bars(places, drawn, traces, low, high, half) if half else (low, high)
        if start >= stop:  # open at one end, at the first point or the last
            raise ShownError(f"x_range={limits['x_range']} leaves the axis no width: {'the last' if begins else 'the first'} point of the chart is at {begins or ends}. Say both ends.")
        found["xaxis"] = [one.isoformat() if isinstance(one, datetime) else one for one in (start, stop)]
        # A bar that reaches into the axis from outside the limits is seen too
        seen = [
            [value for at, value in zip(where, trace.get("y") or []) if (start < at + half * 0.8 and at - half * 0.8 < stop if _is_bar(trace) else start <= at <= stop)]
            for where, trace in zip(drawn, traces)
        ]
    fitted = {}
    for key, axis, side in (("y_range", "yaxis", "y"), ("y2_range", "yaxis2", "y2")):
        mine = [number for number, trace in enumerate(traces) if trace.get("yaxis", "y") == side]
        values = [value for number in mine for value in seen[number] if value is not None]
        bars = any(_is_bar(traces[number]) for number in mine)
        if key in limits:
            if axis not in layout:
                raise ShownError("the chart has no axis on the right, so y2_range does not fit it.")
            found[axis] = _vertical(key, limits[key], values, bars, log=is_log(layout))
        elif "x_range" in limits and values:
            fitted[axis] = (values, bars)
    # Those that are not said have their numbers at the same lines, as in the whole chart
    if is_log(layout):
        found.update({axis: log_ends(values) for axis, (values, _) in fitted.items()})
        found.update({"yticks": log_ticks(found["yaxis"])} if "yaxis" in found else {})
    else:
        found.update(zip(fitted, even_axes(list(fitted.values())) if fitted else []))
    return found


def _is_bar(trace: Mapping[str, Any]) -> bool:
    return trace.get("type") == "bar"


def _vertical(key: str, said: str, values: list, bars: bool, *, log: bool = False) -> list:
    """A vertical axis as its limits say, an open end fitted to what is seen. :raises ShownError: Where it shows nothing, or cuts a bar off at its foot."""
    begins, ends = (_number(one) if one else None for one in read_limit(key, said))
    if begins is not None and ends is not None and begins >= ends:
        raise ShownError(f"{key}={said} ends before it begins." if begins > ends else f"{key}={said} is one point, and an axis has two ends.")
    if values and not any((begins is None or begins <= one) and (ends is None or one <= ends) for one in values):
        raise ShownError(f"the chart has no point in {key}={said}. Those it shows go from {min(values)} to {max(values)}.")
    if bars and (begins is not None and begins > 0 or ends is not None and ends < 0):
        raise ShownError(f"{key}={said} leaves out 0, where a bar begins, and a bar that is cut off says a wrong number. Take 0 in, or draw lines.")
    if log and any(one is not None and one <= 0 for one in (begins, ends)):
        raise ShownError(f"{key}={said} goes to zero or below, which a log axis never reaches. Begin it above zero.")
    from chartbook.textcharts import even_axes, log_ends

    fitted = ([0.1, 1.0] if log else [0.0, 1.0]) if not values else log_ends(values) if log else even_axes([(values, bars)])[0]
    low, high = fitted[0] if begins is None else begins, fitted[1] if ends is None else ends
    if low >= high:  # the limit is the highest or the lowest value there is
        raise ShownError(f"{key}={said} leaves the axis no height: the values it shows go from {min(values)} to {max(values)}. Say both ends.")
    return [low, high]


def _half_a_bar(places: list, traces: list):
    """Half of what a place along the axis has for its bars; None for lines alone."""
    at = sorted({one for where, trace in zip(places, traces) if _is_bar(trace) for one in where})
    return min((b - a for a, b in zip(at, at[1:])), default=timedelta(days=1) if at and isinstance(at[0], datetime) else 1) / 2 if at else None


def _around_the_bars(places: list, drawn: list, traces: list, low, high, half) -> tuple:
    """The axis with room for the whole of the first and the last bar within the limits, and for none outside them; and for every point of a line within them.

    :param places: The places of each trace, by which one is within the limits.
    :param drawn: Where each of them stands: the bar of a month in the middle of it.
    """
    bars = sorted({pair for where, stands, trace in zip(places, drawn, traces) if _is_bar(trace) for pair in zip(where, stands)})
    within = [stands for at, stands in bars if low <= at <= high]
    if not within:
        return low, high
    start, stop = min(low, within[0] - half), max(high, within[-1] + half)
    before, after = [stands for at, stands in bars if at < low], [stands for at, stands in bars if at > high]
    start, stop = max(start, before[-1] + half) if before else start, min(stop, after[0] - half) if after else stop
    lines = [stands for where, on, trace in zip(places, drawn, traces) if not _is_bar(trace) for at, stands in zip(where, on) if low <= at <= high]
    return min([start, *lines]), max([stop, *lines])


def _clip_indexed_rects(shapes: list[dict], x_ends: Optional[list], y_ends: Optional[list[float]], kind: Optional[str]) -> dict[int, dict]:
    """Clip shaded ``rect`` shapes to zoomed axis bounds, keyed by original index in *shapes*."""
    rect_entries = [(idx, dict(one)) for idx, one in enumerate(shapes) if one.get("type") == "rect"]
    if not rect_entries:
        return {}
    had_legend: set[str] = {
        str(one.get("legendgroup") or one.get("name") or "")
        for _, one in rect_entries
        if one.get("showlegend") or (isinstance(one.get("meta"), Mapping) and one["meta"].get("labeled"))
    }
    kept: dict[int, dict] = {}
    seen_legend: set[str] = set()
    for idx, rect in rect_entries:
        meta = rect.get("meta") if isinstance(rect.get("meta"), Mapping) else {}
        raw_x = meta.get("raw_x") if x_ends is not None else None
        if rect.get("visible") is False and raw_x is None and not (rect.get("yref") == "y" and y_ends is not None):
            continue
        if rect.get("xref") == "x" and x_ends is not None:
            if isinstance(raw_x, (list, tuple)) and len(raw_x) == 2:  # its own ends, where the data cut it off; None for one that is open
                rect["x0"], rect["x1"] = (end if own is None else own for own, end in zip(raw_x, x_ends))
            if kind == "date":
                x0, x1 = _moment(str(rect["x0"]), last=False), _moment(str(rect["x1"]), last=False)
                lo, hi = _moment(str(x_ends[0]), last=False), _moment(str(x_ends[1]), last=False)
                if x0 >= hi or x1 <= lo:
                    continue
                c0, c1 = max(x0, lo), min(x1, hi)
                if c0 >= c1:
                    continue
                timed = any((dt.hour or dt.minute or dt.second or dt.microsecond) for dt in (c0, c1))
                rect["x0"] = c0.isoformat() if timed else c0.date().isoformat()
                rect["x1"] = c1.isoformat() if timed else c1.date().isoformat()
            else:
                x0, x1 = float(rect["x0"]), float(rect["x1"])
                lo, hi = float(x_ends[0]), float(x_ends[1])
                if x0 >= hi or x1 <= lo:
                    continue
                c0, c1 = max(x0, lo), min(x1, hi)
                if c0 >= c1:
                    continue
                rect["x0"], rect["x1"] = c0, c1
        if rect.get("yref") == "y" and y_ends is not None:
            raw_y = meta.get("raw_y")
            if isinstance(raw_y, (list, tuple)) and len(raw_y) == 2:
                y0, y1 = float(raw_y[0]), float(raw_y[1])
            else:
                y0, y1 = float(rect["y0"]), float(rect["y1"])
            ylo, yhi = float(y_ends[0]), float(y_ends[1])
            if y0 >= yhi or y1 <= ylo:
                continue
            cy0, cy1 = max(y0, ylo), min(y1, yhi)
            if cy0 >= cy1:
                continue
            rect["y0"], rect["y1"] = cy0, cy1
        group = str(rect.get("legendgroup") or rect.get("name") or "")
        show = bool(rect.get("name")) and group in had_legend and group not in seen_legend
        rect["visible"] = True
        rect["showlegend"] = show
        if show:
            seen_legend.add(group)
        kept[idx] = rect
    return kept


def _clip_rects(shapes: list[dict], x_ends: Optional[list], y_ends: Optional[list[float]], kind: Optional[str]) -> list[dict]:
    """Clip shaded ``rect`` shapes to zoomed axis bounds and put ``showlegend`` on the first surviving rect per group."""
    return list(_clip_indexed_rects(shapes, x_ends, y_ends, kind).values())


def limited(figure: Mapping[str, Any], limits: Mapping[str, str]) -> dict:
    """The figure with its axes as *limits* say. The points are all in it still."""
    from chartbook import textcharts

    layout = dict(figure["layout"])
    axes = ranges(figure, limits)
    log = axes.pop("yticks", None) is not None or textcharts.is_log(layout)
    for axis, ends in axes.items():
        layout[axis] = {**layout[axis], "range": ends, **(textcharts.vertical(ends, log=log) if axis != "xaxis" else {}), **({"zeroline": False} if axis == "yaxis2" else {})}
    orig_shapes = list(layout.get("shapes") or [])
    y_linear = axes.get("yaxis") or (textcharts.ends_of(layout["yaxis"]) if "yaxis" in layout and "range" in layout["yaxis"] else None)
    top_shapes = textcharts.line_at_the_top(axes["yaxis"], log=log) if "yaxis" in axes else [one for one in orig_shapes if one.get("type") != "rect"]
    clipped_rects = _clip_rects(orig_shapes, axes.get("xaxis"), y_linear, (layout.get("xaxis") or {}).get("type"))
    layout["shapes"] = [*top_shapes, *clipped_rects]
    if any(one.get("type") == "rect" for one in orig_shapes):
        traces = figure.get("data") or []
        meta = layout.get("meta") if isinstance(layout.get("meta"), Mapping) else {}
        trace_legend = bool(meta.get("trace_legend", len(traces) > 1))
        layout["showlegend"] = trace_legend or any(one.get("showlegend") for one in clipped_rects)
    return {**figure, "layout": layout}


def in_words(limits: Mapping[str, str]) -> str:
    """The limits for a reader: ``2024-01 to 2026-12``, and of a vertical axis ``5,000 to 30,000``, as its ticks are written."""
    names = {"x_range": "", "y_range": "vertical axis ", "y2_range": "right axis "}
    said = []
    for key in LIMITS:
        if key in limits:
            begins, ends = read_limit(key, limits[key])
            if key != "x_range":
                begins, ends = (re.sub(r"^(-?)(\d{4,})(?=\.|$)", lambda n: f"{n[1]}{int(n[2]):,}", end or "") for end in (begins, ends))
            said.append(names[key] + (f"{begins} to {ends}" if begins and ends else f"from {begins}" if begins else f"to {ends}"))
    return ", ".join(said)


def said_of(query: Mapping[str, str]) -> str:
    """The limits that an address has, in words, for a chart that is not drawn in place; "" where it has none, or none that is read."""
    try:
        return in_words({key: query[key] for key in LIMITS if key in query})
    except ShownError:
        return ""


def in_address(axes: Mapping[str, list], *, figure: Optional[Mapping[str, Any]] = None, page: Optional[Path] = None) -> str:
    """The axes as the chart's own page reads them from its address (``textcharts._AXES_ASKED``), with the ticks and the lines that go with them."""
    from chartbook import textcharts

    asked: dict[str, Any] = {}
    log = "yticks" in axes
    for axis, ends in axes.items():
        if axis == "yticks":
            continue
        about = {"range": ends} if axis == "xaxis" else textcharts.vertical(ends, log=log)
        asked.update({f"{axis}.{key}": value for key, value in about.items() if (axis, key) != ("yaxis2", "zeroline")})
        if axis == "yaxis":
            (top,) = textcharts.line_at_the_top(ends, log=log)
            asked.update({f"shapes[0].{key}": top[key] for key in ("y0", "y1", "visible")})
    if figure is None and page is not None and page.suffix.lower() in (".html", ".htm"):
        try:
            figure = textcharts.figure_from_html(page.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            figure = None
    if isinstance(figure, Mapping):
        layout = figure.get("layout") if isinstance(figure.get("layout"), Mapping) else {}
        orig_shapes = list(layout.get("shapes") or [])
        if any(isinstance(one, Mapping) and one.get("type") == "rect" for one in orig_shapes):
            y_linear = axes.get("yaxis") or (textcharts.ends_of(layout["yaxis"]) if "yaxis" in layout and "range" in layout["yaxis"] else None)
            surviving = _clip_indexed_rects(orig_shapes, axes.get("xaxis"), y_linear, (layout.get("xaxis") or {}).get("type"))
            for idx, orig in enumerate(orig_shapes):
                if not isinstance(orig, Mapping) or orig.get("type") != "rect":
                    continue
                if idx not in surviving:
                    asked[f"shapes[{idx}].visible"] = False
                    if orig.get("showlegend"):
                        asked[f"shapes[{idx}].showlegend"] = False
                else:
                    clipped = surviving[idx]
                    if orig.get("visible") is False:
                        asked[f"shapes[{idx}].visible"] = True
                    for bound in ("x0", "x1", "y0", "y1"):
                        if bound in clipped and clipped[bound] != orig.get(bound):
                            asked[f"shapes[{idx}].{bound}"] = clipped[bound]
                    if bool(clipped.get("showlegend")) != bool(orig.get("showlegend")):
                        asked[f"shapes[{idx}].showlegend"] = bool(clipped.get("showlegend"))
            traces = figure.get("data") or []
            meta = layout.get("meta") if isinstance(layout.get("meta"), Mapping) else {}
            trace_legend = bool(meta.get("trace_legend", len(traces) > 1))
            showlegend = trace_legend or any(one.get("showlegend") for one in surviving.values())
            if showlegend != bool(layout.get("showlegend")):
                asked["showlegend"] = showlegend
                orig_t = (layout.get("margin") or {}).get("t") if isinstance(layout.get("margin"), Mapping) else None
                if isinstance(orig_t, (int, float)) and not isinstance(orig_t, bool):
                    asked["margin.t"] = max(0, orig_t + (30 if showlegend else -30))
    return f"#axes={quote(jsonfile.dumps(asked), safe='')}"


def figure_of(asset: str, base: Path, manifest: Mapping[str, Any]) -> Optional[dict]:
    """The figure of a chart by its address: of this project's own, as its data make it now; of another's, as its pinned version has it. None where it is not here to tell.

    :raises ShownError: Where it is here, and ChartBook did not draw it.
    """
    from chartbook import textcharts
    from chartbook.hashing import escapes
    from chartbook.refs import parse_asset_ref
    from chartbook.resolve import FileLocation, resolve
    from chartbook.store import StoreError

    ref = parse_asset_ref(asset, kind="chart")
    if ref.is_local:
        entry = (manifest.get("charts") or {}).get(ref.name)
        if not textcharts.is_text(entry, ref.name):
            if entry is None:
                return None
            # A published text chart whose backing dataframe had publish=false is staged as a static HTML file
            # that still carries layout.meta.chartbook == "text": read it so shown_by validation and export still work
            path_str = entry.get("path") if isinstance(entry, Mapping) else None
            if isinstance(path_str, str) and path_str.strip():
                page = base / path_str
                if escapes(page, base) is None and page.is_file() and page.suffix.lower() in (".html", ".htm"):
                    try:
                        return textcharts.figure_from_html(page.read_text(encoding="utf-8", errors="replace")) or {}
                    except OSError:
                        return {}
            return {}
        try:
            return textcharts.figure_now(base, ref.name, manifest)
        except textcharts.TextChartError:
            return None  # said of the chart itself
    try:
        where = resolve(ref, kind="chart", start_dirs=[base])
        page = Path(where.path) if isinstance(where, FileLocation) else None
        if page is None or not page.is_file():
            return None
        return textcharts.figure_from_html(page.read_text(encoding="utf-8", errors="replace")) or {} if page.suffix.lower() in (".html", ".htm") else {}
    except (LookupError, OSError, ValueError, StoreError):
        return None  # its store is away, or it is not pinned yet: said of the link itself


def problem(asset: str, query: Mapping[str, str], base: Path, manifest: Mapping[str, Any]) -> Optional[str]:
    """What is wrong with the limits of an embedded chart; None where nothing is, or its chart is not here to tell."""
    limits = {key: query[key] for key in LIMITS if key in query}
    if not limits:
        return None
    try:
        for key, said in limits.items():
            read_limit(key, said)
        figure = figure_of(asset, base, manifest)
        if figure is not None:
            ranges(figure, limits)
    except ShownError as error:
        return str(error)
    return None


def cut_off(asset: str, query: Mapping[str, str], parts: Iterable[str], base: Path, manifest: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The points among *parts* (``slope/2022-12-30``) that the limits of an embedded chart leave out of it, each with the limit that does. Empty where the chart is not here to tell, or the limits are wrong, which is said elsewhere."""
    from chartbook.textcharts import as_address

    limits = {key: query[key] for key in LIMITS if key in query}
    wanted = set(parts)
    if not limits or not wanted:
        return []
    try:
        figure = figure_of(asset, base, manifest)
        axes = ranges(figure, limits) if figure is not None else {}
    except ShownError:
        return []
    left_out = []
    for trace in (figure or {}).get("data") or []:
        about = trace.get("meta") if isinstance(trace.get("meta"), Mapping) else {}
        at_of = {f"{about.get('series')}/{as_address(at)}": (at, value) for at, value in zip(trace.get("x") or [], trace.get("y") or []) if value is not None}
        vertical, key = ("yaxis2", "y2_range") if trace.get("yaxis") == "y2" else ("yaxis", "y_range")
        for part in sorted(wanted & at_of.keys()):
            at, value = at_of[part]
            if "x_range" in limits and not _within(at, limits["x_range"], timed="T" in str(at)):
                left_out.append((part, "x_range"))
            elif key in limits and not axes[vertical][0] <= value <= axes[vertical][1]:
                left_out.append((part, key))
    return left_out


def _within(at: object, said: str, *, timed: bool) -> bool:
    """Whether a place along the axis is within an ``x_range``."""
    begins, ends = read_limit("x_range", said)
    if isinstance(at, str):
        here = _moment(at, last=False, timed=timed)
        return (not begins or _moment(begins, last=False, timed=timed) <= here) and (not ends or here <= _moment(ends, last=True, timed=timed))
    return (not begins or _number(begins) <= at) and (not ends or at <= _number(ends))  # type: ignore[operator]


def limits_of(query: Mapping[str, str], page: Optional[Path]) -> Optional[tuple[dict, str]]:
    """What a site draws of an embedded chart with limits, by the chart's *page*, the file it is drawn in: its axes, and the limits in words. None where it is shown whole."""
    from chartbook import textcharts

    limits = {key: query[key] for key in LIMITS if key in query}
    if not limits or page is None or page.suffix.lower() not in (".html", ".htm"):
        return None
    try:
        return ranges(textcharts.figure_from_html(page.read_text(encoding="utf-8", errors="replace")) or {}, limits), in_words(limits)
    except (OSError, ShownError):
        return None  # the check says what is wrong; the whole chart is shown


# --- In a paper -----------------------------------------------------------------------------


def named_in_a_paper(name: str) -> Optional[tuple[str, int]]:
    """The claim that ``\\cbfigure{claim/slope}`` names, and which of its charts, from 1: ``claim/slope/2`` is its second. None for the name of a chart."""
    found = re.fullmatch(r"claim/([^/]+)(?:/([1-9]\d*))?", name)
    return (found[1], int(found[2] or 1)) if found else None


def chart_in_a_paper(name: str, manifest: Mapping[str, Any], base: Path) -> Shown:
    """The chart that ``claim/slope`` names in a paper. :raises ShownError: Where there is no such claim, or it shows none."""
    from chartbook import _say
    from chartbook.hashing import claim_definition_dict

    claim, number = named_in_a_paper(name) or ("", 1)
    entry = (manifest.get("claims") or {}).get(claim)
    if not isinstance(entry, Mapping):
        raise ShownError(f"this pipeline declares no claim named {claim!r}. {_say.nearest(claim, sorted(manifest.get('claims') or {}), 'Its claims')}")
    try:
        found = of_claim(claim_definition_dict(dict(entry), base)["body"])
    except OSError as error:
        raise ShownError(f"the text of claim/{claim} cannot be read: {error}") from None
    if not found:
        raise ShownError(f"claim/{claim} shows no chart. Give it one, such as {_EXAMPLE}")
    if number > len(found):
        raise ShownError(f"claim/{claim} shows {_say.count(len(found), 'chart')}, and {name} is its number {number}. A table that it shows is not counted.")
    return found[number - 1]


def problem_in_a_paper(name: str, manifest: Mapping[str, Any], base: Path) -> Optional[str]:
    """What is wrong with ``\\cbfigure{claim/slope}``, as its claim is now; None where nothing is."""
    from chartbook import textcharts

    one = chart_in_a_paper(name, manifest, base)
    figure = figure_of(one.asset, base, manifest)
    if figure is None:
        return None  # said of the chart, or of the link in the claim's text
    if not textcharts.is_ours(figure):
        if ":" in one.asset:
            return f"{one.asset}, which the claim shows, is drawn by a script in another project, and a paper prints only those that ChartBook draws. Draw it here from the data of that project."
        return f"{one.asset}, which the claim shows, is drawn by a script, and a paper takes that from the chart: \\cbfigure{{{one.asset.rpartition('/')[2]}}}"
    return problem(one.asset, one.query, base, manifest)


def draw_for_a_paper(name: str, manifest: Mapping[str, Any], base: Path, style: Optional["Style"] = None) -> Path:
    """Draw the chart as the claim shows it, in *style* or else the project's own, and give its PDF. :raises ShownError: Where it cannot be drawn."""
    from chartbook import chartstyle, textcharts

    wrong = problem_in_a_paper(name, manifest, base)
    if wrong:
        raise ShownError(wrong)
    one = chart_in_a_paper(name, manifest, base)
    figure = figure_of(one.asset, base, manifest)
    if figure is None:
        raise ShownError(f"{one.asset} is not here to draw: build it first, or see what `chartbook run --check` says of it.")
    # Another project's chart too has the look of this paper's others
    figure = chartstyle.styled(limited(figure, one.limits), style or chartstyle.of_project(manifest, base))
    claim, number = named_in_a_paper(name) or ("", 1)
    path = base / DRAWN_IN / claim / f"{number}.pdf"
    textcharts._write(path, textcharts.pdf_of(figure))
    return path


def draw_again_for_a_paper(names: Iterable[str], manifest: Mapping[str, Any], base: Path, style: Optional["Style"] = None) -> Iterator[tuple[str, Path]]:
    """Draw again, each with its claim, the pictures that a paper has of the charts *names* as claims show them: a paper has one look. One that was never drawn is not."""
    wanted = {f"chart/{name}" for name in names}
    for claim, entry in (manifest.get("claims") or {}).items():
        body = entry.get("body") if isinstance(entry, Mapping) else None
        for number, one in enumerate(of_claim(body) if isinstance(body, str) else (), 1):
            if one.asset in wanted and (base / DRAWN_IN / claim / f"{number}.pdf").is_file():
                name = f"claim/{claim}" + (f"/{number}" if number > 1 else "")
                yield name, draw_for_a_paper(name, manifest, base, style)


def noted_in_a_paper(name: str, manifest: Mapping[str, Any], base: Path) -> str:
    """What the export notes of the picture it drew, which a check compares: ``chart/slope x_range=2024-01..2024-12 (drawn of 5f0c…)``, its limits and the hash of its points.

    Without the hash where the chart is not here to tell (:data:`DRAWN_OF`).
    """
    import hashlib

    from chartbook import textcharts

    one = chart_in_a_paper(name, manifest, base)
    figure = figure_of(one.asset, base, manifest)
    said = one.asset + "".join(f" {key}={limit}" for key, limit in one.limits.items())
    if not figure:
        return said
    says = jsonfile.dumps([textcharts._says(figure), ranges(figure, one.limits) if one.limits else {}])
    return f"{said} (drawn of {hashlib.sha256(says.encode('utf-8')).hexdigest()[:16]})"


#: The end of :func:`noted_in_a_paper` that says what was drawn
DRAWN_OF = re.compile(r" \(drawn of [0-9a-f]{16}\)$")


def words_in_a_paper(name: str, manifest: Mapping[str, Any], base: Path) -> tuple[str, Optional[str], Optional[str]]:
    """What a paper prints with the chart: its title, which is the claim's ``caption`` for it or the chart's name; the chart's note; and its line of sources."""
    one = chart_in_a_paper(name, manifest, base)
    title, note, sources = words_of(one.asset, manifest, base)
    return _plain(one.caption) or title, note, sources


def words_of(asset: str, manifest: Mapping[str, Any], base: Path) -> tuple[str, Optional[str], Optional[str]]:
    """What stands beside a chart, of this project or of another: its title, its note, and its line of sources."""
    from chartbook.refs import parse_asset_ref
    from chartbook.sourcing import NotKnownError, entry_of, sources_line

    ref = parse_asset_ref(asset, kind="chart")
    try:
        entry = entry_of(asset, manifest, base)
    except NotKnownError:
        entry = {}  # its words are then its name alone: that it is not here is said of the link
    title, sources = entry.get("name"), None
    if ref.is_local:
        sources = sources_line("chart", ref.name, manifest, base)
    elif isinstance(entry.get("sources_line"), str) and entry["sources_line"].strip():
        sources = entry["sources_line"].strip()  # as its owner has it
    else:
        # Of a snapshot from before it was recorded: as a chart of this project that is made from it alone
        sources = sources_line("chart", ref.name, {**manifest, "charts": {ref.name: {"depends_on": [asset]}}}, base)
    note = entry.get("caption")
    return title if isinstance(title, str) and title.strip() else ref.name, note if isinstance(note, str) and note.strip() else None, sources


def _plain(caption: str) -> str:
    """A caption as its words: a picture's text is Markdown."""
    from chartbook.crosslinks import text_shown

    return text_shown(caption)
