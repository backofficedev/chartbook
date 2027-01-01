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
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from chartbook import jsonfile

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


def read_limit(key: str, said: str) -> tuple[str, str]:
    """The two ends of a limit as an address has it, either of which may be empty. :raises ShownError: Where it has no such form."""
    begins, dots, ends = said.partition("..")
    begins, ends = begins.strip(), ends.strip()
    if not dots or not (begins or ends):
        like = "2024-01..2026-12" if key == "x_range" else "-1..1"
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


def _moment(said: str, *, last: bool) -> datetime:
    """A date as a limit names it; of a year or a month, its first day or its last."""
    found = re.fullmatch(r"(\d{4})(?:-(\d{2}))?", said)
    try:
        if found is None:
            return datetime.fromisoformat(said).replace(tzinfo=None)
        year, month = int(found[1]), int(found[2] or (12 if last else 1))
        return datetime(year, month, calendar.monthrange(year, month)[1] if last else 1)
    except (ValueError, IndexError):
        raise ShownError(f"{said!r} is no date. Write 2024, 2024-01 or 2024-01-31.") from None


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

    :raises ShownError: Where a limit is not one of this figure, or nothing is left to see.
    """
    layout, traces = figure.get("layout") or {}, figure.get("data") or []
    if (layout.get("meta") or {}).get("chartbook") != "text":
        raise ShownError("a script drew this chart, and only one that is written in chartbook.toml, with `data` and `y`, can be shown with limits. Leave them out, and it is shown whole.")
    kind = (layout.get("xaxis") or {}).get("type")
    found: dict[str, list] = {}
    read = (lambda said, last: _moment(said, last=last)) if kind == "date" else (lambda said, last: _number(said))
    places = [[read(str(at), False) for at in trace.get("x") or []] if kind != "category" else [] for trace in traces]
    low = high = None
    if "x_range" in limits:
        if kind == "category":
            raise ShownError("its bars stand over names, which have no beginning and end, so x_range does not fit it.")
        begins, ends = read_limit("x_range", limits["x_range"])
        every = [at for one in places for at in one]
        low = read(begins, False) if begins else min(every)
        high = read(ends, True) if ends else max(every)
        if low >= high and begins and ends:
            raise ShownError(f"x_range={limits['x_range']} ends before it begins." if low > high else f"x_range={limits['x_range']} is one point, and an axis has two ends.")
        if not any(low <= at <= high and value is not None for one, trace in zip(places, traces) for at, value in zip(one, trace.get("y") or [])):
            first, last = (one.date().isoformat() if isinstance(one, datetime) else one for one in (min(every), max(every)))
            raise ShownError(f"the chart has no point in x_range={limits['x_range']}. Its points go from {first} to {last}.")
        beside = _half_a_bar(places, traces)
        found["xaxis"] = [one.isoformat() if isinstance(one, datetime) else one for one in ((low - beside, high + beside) if beside else (low, high))]
    for key, axis, side in (("y_range", "yaxis", "y"), ("y2_range", "yaxis2", "y2")):
        mine = [(one, trace) for one, trace in zip(places, traces) if trace.get("yaxis", "y") == side]
        if key in limits:
            if axis not in layout:
                raise ShownError("the chart has no axis on the right, so y2_range does not fit it.")
            begins, ends = (_number(one) if one else None for one in read_limit(key, limits[key]))
            fitted = _fitted(mine, None, None) or [0.0, 1.0]
            bottom, top = fitted[0] if begins is None else begins, fitted[1] if ends is None else ends
            if bottom >= top:
                raise ShownError(f"{key}={limits[key]} ends before it begins.")
            found[axis] = [bottom, top]
        elif low is not None and (fitted := _fitted(mine, low, high)):
            found[axis] = fitted
    return found


def _half_a_bar(places: list, traces: list):
    """What a bar at the end of the axis needs beside its place; nothing for lines."""
    at = sorted({one for where, trace in zip(places, traces) if trace.get("type") == "bar" for one in where})
    return min((b - a for a, b in zip(at, at[1:])), default=timedelta(days=1) if at and isinstance(at[0], datetime) else 1) / 2 if at else None


def _fitted(mine: list, low, high) -> Optional[list]:
    """An axis around the values that are seen, with a little room; from zero for bars."""
    seen = [
        value for where, trace in mine for at, value in zip(where or trace.get("x") or [], trace.get("y") or [])
        if value is not None and (low is None or low <= at <= high)
    ]
    if not seen:
        return None
    if any(trace.get("type") == "bar" for _, trace in mine):
        seen.append(0)
    bottom, top = min(seen), max(seen)
    room = (top - bottom) * 0.05 or abs(top) * 0.05 or 1
    return [0 if bottom == 0 and top > 0 and any(t.get("type") == "bar" for _, t in mine) else bottom - room, 0 if top == 0 and bottom < 0 else top + room]


def limited(figure: Mapping[str, Any], limits: Mapping[str, str]) -> dict:
    """The figure with its axes as *limits* say. The points are all in it still."""
    layout = dict(figure["layout"])
    for axis, ends in ranges(figure, limits).items():
        layout[axis] = {**layout[axis], "range": ends}
    return {**figure, "layout": layout}


def in_words(limits: Mapping[str, str]) -> str:
    """The limits for a reader: ``2024-01 to 2026-12``, and of a vertical axis ``-1 to 1``."""
    names = {"x_range": "", "y_range": "vertical axis ", "y2_range": "right axis "}
    said = []
    for key in LIMITS:
        if key in limits:
            begins, ends = read_limit(key, limits[key])
            said.append(names[key] + (f"{begins} to {ends}" if begins and ends else f"from {begins}" if begins else f"to {ends}"))
    return ", ".join(said)


def in_address(axes: Mapping[str, list]) -> str:
    """The axes as the chart's own page reads them from its address (``textcharts._AXES_ASKED``)."""
    return f"#axes={quote(jsonfile.dumps(dict(axes)), safe='')}"


def figure_of(asset: str, base: Path, manifest: Mapping[str, Any]) -> Optional[dict]:
    """The figure of a chart by its address: of this project's own, as its data make it now; of another's, as its pinned version has it. None where it is not here to tell.

    :raises ShownError: Where it is here, and ChartBook did not draw it.
    """
    from chartbook import textcharts
    from chartbook.refs import parse_asset_ref
    from chartbook.resolve import FileLocation, resolve
    from chartbook.store import StoreError

    ref = parse_asset_ref(asset, kind="chart")
    if ref.is_local:
        entry = (manifest.get("charts") or {}).get(ref.name)
        if not textcharts.is_text(entry):
            return {} if entry is not None else None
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


def limits_of(query: Mapping[str, str], record: Mapping[str, Any]) -> Optional[tuple[dict, str]]:
    """What a site draws of an embedded chart with limits, by the chart's *record*: its axes, and the limits in words. None where it is shown whole."""
    from chartbook import textcharts

    limits = {key: query[key] for key in LIMITS if key in query}
    path = (record.get("location") or {}).get("resolved_path")
    if not limits or not path:
        return None
    try:
        return ranges(textcharts.figure_from_html(Path(path).read_text(encoding="utf-8", errors="replace")) or {}, limits), in_words(limits)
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
        raise ShownError(f"claim/{claim} shows {_say.count(len(found), 'chart')}, and {name} is its number {number}.")
    return found[number - 1]


def problem_in_a_paper(name: str, manifest: Mapping[str, Any], base: Path) -> Optional[str]:
    """What is wrong with ``\\cbfigure{claim/slope}``, as its claim is now; None where nothing is."""
    one = chart_in_a_paper(name, manifest, base)
    figure = figure_of(one.asset, base, manifest)
    if figure is None:
        return None  # said of the chart, or of the link in the claim's text
    if (figure.get("layout") or {}).get("meta") != {"chartbook": "text"}:
        return f"{one.asset}, which the claim shows, is drawn by a script, and a paper takes that from the chart: \\cbfigure{{{one.asset.rpartition('/')[2]}}}"
    return problem(one.asset, one.query, base, manifest)


def draw_for_a_paper(name: str, manifest: Mapping[str, Any], base: Path) -> Path:
    """Draw the chart as the claim shows it, and give its PDF. :raises ShownError: Where it cannot be drawn."""
    from chartbook import textcharts

    wrong = problem_in_a_paper(name, manifest, base)
    if wrong:
        raise ShownError(wrong)
    one = chart_in_a_paper(name, manifest, base)
    figure = figure_of(one.asset, base, manifest)
    if figure is None:
        raise ShownError(f"{one.asset} is not here to draw: build it first, or see what `chartbook run --check` says of it.")
    figure = limited(figure, one.limits)
    claim, number = named_in_a_paper(name) or ("", 1)
    path = base / DRAWN_IN / claim / f"{number}.pdf"
    textcharts._write(path, textcharts.pdf_of(figure))
    return path


def words_in_a_paper(name: str, manifest: Mapping[str, Any], base: Path) -> tuple[str, Optional[str], Optional[str]]:
    """What a paper prints with the chart: its title, which is the claim's ``caption`` for it or the chart's name; the chart's note; and its line of sources."""
    from chartbook.refs import parse_asset_ref
    from chartbook.sourcing import sources_line

    one = chart_in_a_paper(name, manifest, base)
    ref = parse_asset_ref(one.asset, kind="chart")
    if ref.is_local:
        entry = (manifest.get("charts") or {}).get(ref.name) or {}
        note = entry.get("caption") if isinstance(entry.get("caption"), str) else None
        title, sources = entry.get("name"), sources_line("chart", ref.name, manifest, base)
    else:
        # As a chart of this project that is made from it alone: its sources are followed the same way
        figure = figure_of(one.asset, base, manifest) or {}
        title, note = ((figure.get("layout") or {}).get("title") or {}).get("text"), None
        sources = sources_line("chart", ref.name, {**manifest, "charts": {ref.name: {"depends_on": [one.asset]}}}, base)
    said = _plain(one.caption) or (title if isinstance(title, str) and title.strip() else ref.name)
    return said, note, sources


def _plain(caption: str) -> str:
    """A caption as its words: a picture's text is Markdown."""
    return re.sub(r"\\([\\\[\]*_`<>&$])", r"\1", caption)
