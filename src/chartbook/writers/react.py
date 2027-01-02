"""The React writer: a site from a prebuilt shell and the data the index gives.

The third site tool beside Sphinx and MkDocs (``docs_src/design/react-writer.md``).
Its pages are drawn in the reader's browser by a React app that is built once,
when ChartBook is released, and shipped in the wheel (``chartbook/web``). This
writer only writes data: ``site.js`` with every record the pages show, and one
script per chart and per notebook, loaded when that page opens. Nothing here
needs Node.

Its input rule is the other writers': the index and the files it names, read
at the paths the index gives (``docs_src/design/writer.md``). It is a
:class:`~chartbook.writers.sphinx.SphinxWriter` for what the two share (the
records as shown, the store's records made plain, the assistant file); its
pages are routes of the shell, ``index.html#/p/<pipeline>/<kind>/<name>``.

Every data file is a script, not JSON, so the site opens from ``file://`` as
the Sphinx sites do: a browser lets a page read a script beside it, never a
JSON file.
"""

from __future__ import annotations

import array
import ast
import base64
import hashlib
import html
import importlib.resources
import json
import math
import os
import posixpath
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from collections.abc import Callable, Iterable
from typing import Optional
from urllib.parse import quote, unquote

from chartbook import chartstyle, chartwords, code, jsonfile, textcharts
from chartbook.models import scores_said
from chartbook.shown import limits_of, said_of
from chartbook.snapshot import let_through_said
from chartbook.textcharts import NEW_PLOT as _NEW_PLOT
from chartbook.textcharts import figure_from_html, points
from chartbook.writers import react_nav
from chartbook.writers.sphinx import REACT_SEGMENT, SphinxWriter, _local_name, _slug, react_route

#: The shell's folder in the package: index.html, assets/ and vendor/, as the release build made them.
SHELL_DIR = "web"
#: The data file the shell's index.html reads first.
DATA_FILE = "site.js"
#: When the site was made, as one line of script beside :data:`DATA_FILE`: a page that is open reads it as it moves
#: to another page, and loads again where the site was built since (web/src/rebuilt.ts). The time is to the second,
#: and a build with nothing changed keeps it: a page does not load again for a build that changed nothing
STAMP_FILE = "stamp.js"
#: What the shell's index.html must hold for this writer to lay a site out with it.
SHELL_FILES = ("index.html", "vendor/myst.js", "vendor/plotly.min.js", "vendor/widgets.js")
#: A chart's figure or a notebook's cells over this many bytes of JSON is left out, with a note on its page.
MAX_DATA_BYTES = 40 * 1024 * 1024
#: How many of a files asset's files its page lists: the first, as the Sphinx page does
MAX_FILES_LISTED = 50
#: How many of a dataframe's newest rows its page previews, and of how many columns.
PREVIEW_ROWS, PREVIEW_COLUMNS = 12, 14
#: How many columns the coverage chart and the column sparklines show.
COVERAGE_COLUMNS, SPARK_COLUMNS = 60, 40
#: The most values of a dataframe that is held whole to describe it; and the most bytes of its file, where a text or a list in
#: it may be of any length
SMALL_FRAME, SMALL_FILE = 2_000_000, 2 << 20
#: How much of a notebook's markdown the site's search reads.
SEARCH_TEXT_CHARS = 20_000
#: Where the files a write-up links to are copied, under the site's root, by pipeline.
LINKED_FILES_DIR = "_files"
#: Where the site's logo and favicon are copied, under the site's root.
BRAND_DIR = "_static/brand"
#: The SHA-256 of the 4.6 MB logo ChartBook shipped through 0.8.0. A project may hold a copy of it.
FORMER_LOGO_SHA256 = "feabcdb9eef3175b215d7271e967541a9e6f1e2d8bfba0daa9a304457a83912b"
#: What a logo or favicon may be: a picture. The shell shows each with ``<img>`` or ``<link rel="icon">``,
#: where an SVG runs no script.
BRAND_PICTURES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico"})

#: Where a write-up names another file: a Markdown link or picture (``](path)``, ``](<a path>)``), a
#: reference (``[name]: path``), an HTML ``src`` or ``href``, and a MyST ``{image}`` or ``{figure}``.
_LINK_TARGETS = (
    re.compile(r"\]\(\s*<([^>\n]+)>"),
    re.compile(r"\]\(\s*([^)\s<][^)\s]*)"),
    re.compile(r"^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*<?([^\s>]+)", re.M),
    re.compile(r"""\b(?:src|href)\s*=\s*["']([^"'\n]+)["']""", re.I),
    re.compile(r"^[ \t]*(?:`{3,}|:{3,})[ \t]*\{(?:image|figure)\}[ \t]+(\S[^\n]*?)[ \t]*$", re.M),
)


#: What a write-up holds that is never a link the page shows: an HTML comment, a fenced block of code
#: (but a MyST directive's fence, ```{figure}), and code inline.
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_FENCE = re.compile(r"^([ \t]*)(`{3,}|~{3,})([^\n]*)\n.*?(?:^\1\2[`~]*[ \t]*$|\Z)", re.S | re.M)
_INLINE_CODE = re.compile(r"(`+)(?!\{)[^`\n].*?\1")


def _without_code(text: str) -> str:
    """A write-up without its comments and code: each fenced block of code goes whole; a directive's (```{figure}) stays."""
    text = _COMMENT.sub("", text)
    text = _FENCE.sub(lambda m: m.group(0) if m.group(3).lstrip().startswith("{") else "", text)
    return _INLINE_CODE.sub("", text)
#: A Markdown backslash escape: ``a\_b.png`` is ``a_b.png`` to the page.
_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")


def _blanked(match: re.Match) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def _code_blanked(text: str) -> str:
    """A write-up with its comments and code as blanks of the same length, so that what is found in it is where it is in the text."""
    text = _COMMENT.sub(_blanked, text)
    text = _FENCE.sub(lambda m: m.group(0) if m.group(3).lstrip().startswith("{") else _blanked(m), text)
    return _INLINE_CODE.sub(_blanked, text)


def link_spans(text: str) -> list:
    """Where each link and picture of a write-up is, as (start, end, the link as written); none from a comment or from code."""
    blanked = _code_blanked(text)
    spans = []
    for pattern in _LINK_TARGETS:
        for match in pattern.finditer(blanked):
            raw = match.group(1)
            target = raw.strip()
            if target:
                start = match.start(1) + (len(raw) - len(raw.lstrip()))
                spans.append((start, start + len(target), target))
    return list(dict.fromkeys(spans))  # in the order of the patterns, then of the text


def link_targets(text: str) -> list:
    """Every link and picture a write-up names, as written, each once; none from a comment or from code."""
    return list(dict.fromkeys(target for _, _, target in link_spans(text)))


def as_the_page_reads(target: str) -> str:
    """A link as the page's parser gives it: backslash escapes and HTML's character references undone."""
    return html.unescape(_ESCAPE.sub(r"\1", target))


def relative_target(target: str) -> Optional[tuple]:
    """A link's path and its ``#`` part, when it is a path relative to the write-up's folder.

    None for a web link or any other with a scheme (``https:``, ``mailto:``,
    ``data:``, a drive letter), an anchor on the page, and an absolute path,
    one written with escapes (``%2F%2Fserver/share``, ``%5C%5Cserver``)
    included: each is judged as decoded, so that no path on another machine
    is ever opened.
    """
    from urllib.parse import unquote

    path, _, fragment = target.partition("#")
    path = unquote(path.partition("?")[0])
    if not path or target.startswith("#") or path.startswith(("/", "\\")) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", path):
        return None
    if ":" in path or "\x00" in path:  # a drive letter or a stream on Windows; nothing a write-up's folder holds
        return None
    return path, fragment


#: How the title of a link ends, where what it names is not on the site
NOT_SHOWN = ", which this site does not show: not drawn here"


def _figure_key(of: str) -> str:
    """A name among the data files for a figure that no page of the site is about, by what it is *of*; its end is a hash, as in :meth:`ReactWriter.key`."""
    digest = hashlib.sha256(of.encode("utf-8")).hexdigest()[:10]
    return "of-" + re.sub(r"[^A-Za-z0-9._-]+", "--", of)[:180] + f"--{digest}"


def shell_path() -> Path:
    """Where this copy of ChartBook keeps the shell."""
    return Path(str(importlib.resources.files("chartbook"))) / SHELL_DIR


def is_installed(shell: Optional[Path] = None) -> bool:
    """Whether the shell is here: a wheel has it; a development checkout has it once ``npm run build`` has run in ``web/``."""
    shell = shell or shell_path()
    return all((shell / name).is_file() for name in SHELL_FILES)


NOT_INSTALLED = (
    "this site is built with the React shell ([site] writer = \"react\"), and this copy of ChartBook does not "
    "have it. A ChartBook installed from PyPI has it; in a development checkout, build it once: "
    "in its folder web/, `npm ci` and then `npm run build` (Node 24 or later)."
)


# --- small readers ---------------------------------------------------------------


#: The largest whole number a browser's JSON reader holds exactly (2**53 - 1): one past it is read as another number
_EXACT_IN_A_BROWSER = 2**53 - 1


def _jsonable(value):
    """A value as JSON can hold it, and a browser reads back as it is: no NaN, dates as ISO text.

    A whole number beyond what a browser reads exactly (an ID of 2**63) is
    text, which it shows as it is. A float keeps six decimals, and six
    significant digits where it is smaller than that (``1.234e-09`` was
    ``0``).
    """
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value if abs(value) <= _EXACT_IN_A_BROWSER else str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return float(f"{value:.6g}") if value and abs(value) < 1e-3 else round(value, 6)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _whole_numbers_kept(value):
    """*value*, tables and lists and all, with each whole number a browser would read as another one as text (:func:`_jsonable`)."""
    if isinstance(value, dict):
        return {k: _whole_numbers_kept(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_whole_numbers_kept(v) for v in value]
    return _jsonable(value) if type(value) is int else value


#: What a site laid out from a store may show from where: pictures and media of its own folder, and inline ones.
#: Whoever writes to a store writes its notebooks and write-ups; a picture at a web address in them, however
#: it is spelled (`http:host/x`, `<table background>`, an SVG `fill="url(…)"`, a frame's HTML), would tell them
#: who opened the page, and when. The page's own frames take it from the page.
UNTRUSTED_POLICY = "img-src 'self' data: blob: file:; media-src 'self' data: blob: file:"


def _fetch_nothing_from_elsewhere(index: Path) -> None:
    """Put :data:`UNTRUSTED_POLICY` in a store-built site's page, first in its head, as the browser reads it."""
    text = index.read_text(encoding="utf-8")
    if "Content-Security-Policy" in text:
        return
    meta = f'<meta http-equiv="Content-Security-Policy" content="{UNTRUSTED_POLICY}">'
    head = re.search(r"<head[^>]*>", text, re.IGNORECASE)
    at = head.end() if head is not None else 0  # a page with no head of its own: the browser makes one round it
    _put_text(index, text[:at] + meta + text[at:])


def _site_text(site: dict) -> str:
    """What ``site.js`` says."""
    return "window.__CHARTBOOK__=" + json.dumps(site, separators=(",", ":"), default=_jsonable, allow_nan=True) + ";\n"


def _put_text(path: Path, text: str) -> None:
    """Write *text* to *path*, unless it holds that text already: a file left as it was keeps its time, and a site built
    again copies none of what did not change (:func:`chartbook.incremental.same_as_copied`)."""
    data = text.encode("utf-8")
    try:
        if path.stat().st_size == len(data) and path.read_bytes() == data:
            return
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _script(path: Path, key: str, payload) -> int:
    """Write *payload* as a script that hands it to the shell under *key*; the bytes written."""
    text = f"window.__cb_load({json.dumps(key, allow_nan=True)},{json.dumps(payload, separators=(',', ':'), default=_jsonable, allow_nan=True)});\n"
    _put_text(path, text)
    return len(text.encode("utf-8"))


def _stamp(path) -> Optional[list]:
    """What says a file is as it was: its path, size and time of change. None for a file that is not there."""
    try:
        stat = Path(path).stat()
    except (OSError, ValueError, TypeError):
        return None
    return [str(path), stat.st_size, stat.st_mtime_ns]


_TYPECODES = {"f8": "d", "f4": "f", "i1": "b", "u1": "B", "i2": "h", "u2": "H", "i4": "i", "u4": "I", "i8": "q", "u8": "Q"}


def _decode(values):
    """Plotly's typed array (``{"dtype", "bdata"}``, as plotly.py 6 writes NumPy arrays) or a plain list, as a list."""
    if isinstance(values, dict) and "bdata" in values and values.get("dtype") in _TYPECODES:
        numbers = array.array(_TYPECODES[values["dtype"]])
        numbers.frombytes(base64.b64decode(values["bdata"]))
        if sys.byteorder == "big":
            numbers.byteswap()
        out = numbers.tolist()
        shape = [int(s) for s in str(values.get("shape", "")).split(",") if s.strip().isdigit()]
        if len(shape) == 2:
            out = [out[i * shape[1]:(i + 1) * shape[1]] for i in range(shape[0])]
        return out
    return values if isinstance(values, list) else None


#: A ``<script src="...">`` tag, whose script is on the web or in a file beside the chart: the frame of a chart from a store
#: runs neither, so a Plotly chart is drawn from its figure there
_EXTERNAL_SCRIPT_RE = re.compile(r'<script\b[^>]*(?<![\w-])src\s*=\s*["\']?\s*[^\s"\'>]', re.IGNORECASE)
#: A script that is a module and takes another from the web: ``import x from "https://..."``, ``import("https://...")``
_EXTERNAL_IMPORT_RE = re.compile(r"""\bimport\s{0,50}(?:[\w$\s{},*]{1,300}\bfrom\s{0,50})?\(?\s{0,50}["'](?:https?:|//)""")
_COMMENT_OR_SCRIPT = re.compile(r"<!--|<script\b", re.IGNORECASE)
_END_OF_SCRIPT = re.compile(r"</script", re.IGNORECASE)
#: A comment of a script, where one can begin: a line of its own, or a short one after a space or a sign. A long one is
#: left in, since a string may hold what looks like the beginning of one
_SCRIPT_COMMENT = re.compile(r"^[ \t]{0,200}//[^\n]*|(?:(?<=[\s;{}])|^)/\*(?:[^*]|\*(?!/)){0,2000}\*/", re.MULTILINE)


def _scripts_of(html: str) -> tuple[list[str], list[str]]:
    """The tags of a page's scripts and the text in them, none of a comment's; in one pass, since a store's file may be written to make a search slow."""
    tags, texts, at = [], [], 0
    while (found := _COMMENT_OR_SCRIPT.search(html, at)) is not None:
        if found.group() == "<!--":
            end = html.find("-->", found.end())
            if end < 0:
                break  # a browser takes all the rest for the comment
            at = end + 3
            continue
        opened = html.find(">", found.end())
        if opened < 0:
            break
        tags.append(html[found.start():min(opened + 1, found.start() + 5000)])
        ends = _END_OF_SCRIPT.search(html, opened)
        at = ends.end() if ends is not None else len(html)
        texts.append(html[opened + 1:ends.start() if ends is not None else len(html)])
    return tags, texts


def _from_the_web(html: str) -> bool:
    """Whether a page has a ``<script src="https://...">``."""
    return any(re.search(r"""\bsrc\s*=\s*["']?\s*(?:https?:|//)""", tag, re.IGNORECASE) for tag in _scripts_of(html)[0])


def _loads_scripts(html: str) -> bool:
    """Whether a page has a ``<script src="...">``: a script that is not in the page."""
    return any(_EXTERNAL_SCRIPT_RE.match(tag) for tag in _scripts_of(html)[0])


def draws_with_blocked_scripts(html: str) -> bool:
    """Whether an HTML chart needs scripts that a stored chart's frame does not run: those from the web, or from another file."""
    tags, texts = _scripts_of(html)
    if any(_EXTERNAL_SCRIPT_RE.match(tag) for tag in tags):
        return True
    for text in texts:
        if _EXTERNAL_IMPORT_RE.search(text) and _EXTERNAL_IMPORT_RE.search(_SCRIPT_COMMENT.sub("", text)):
            return True
    return False


def _number(x) -> Optional[float]:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        try:
            x = float(x)
        except OverflowError:  # an integer too large for a float
            return None
        return x if math.isfinite(x) else None
    if isinstance(x, str):
        try:
            # Python 3.10 reads a fraction of 3 or 6 digits alone, and pandas writes 9
            x = re.sub(r"\.(\d+)", lambda found: "." + found[1][:6].ljust(6, "0"), x, count=1)
            return datetime.fromisoformat(x.replace("Z", "").replace(" ", "T")).timestamp()
        except ValueError:
            return None
    return None


def _scale(values: Iterable[float]) -> Callable[[float], float]:
    """Each value's place between the smallest, 0, and the largest, 1. Values that are all one stand in the middle: on the bottom edge they were read as zero."""
    values = list(values)
    low, high = min(values), max(values)
    # The mean of a hundred 4.33s is not 4.33 to the last digit
    if high - low <= 1e-13 * max(abs(low), abs(high)):
        return lambda value: 0.5
    return lambda value: (value - low) / (high - low)


def thumbnail(figure: dict, points: int = 90) -> Optional[list]:
    """A chart card's picture: its first lines, each as at most *points* bucket means, scaled to 0..1."""
    import math

    log_y = ((figure.get("layout") or {}).get("yaxis") or {}).get("type") == "log"
    lines = []
    categories: dict[str, int] = {}
    for trace in [one for one in figure.get("data", []) if not textcharts.are_dots(one)][:8]:
        kind = trace.get("type", "scatter")
        if kind not in ("scatter", "scattergl", "bar"):
            continue
        if kind == "bar" and trace.get("orientation") == "h":
            ys = _decode(trace.get("x"))
            xs = _decode(trace.get("y"))
        else:
            ys = _decode(trace.get("y"))
            xs = _decode(trace.get("x"))
        if not ys:
            continue
        if not xs:
            xs = list(range(len(ys)))
        num_xs = [_number(x) for x in xs]
        if all(n is None for n in num_xs) and all(isinstance(x, str) for x in xs):
            num_xs = [float(categories.setdefault(x, len(categories))) for x in xs]
        pairs = [(x, _number(y)) for x, y in zip(num_xs, ys)]
        use_log = log_y and (trace.get("yaxis") or "y") == "y" and not (kind == "bar" and trace.get("orientation") == "h")
        pairs = [(x, math.log10(y) if use_log else y) for x, y in pairs if x is not None and y is not None and (not use_log or y > 0)]
        if len(pairs) < 2:
            continue
        mode = trace.get("mode", "lines")
        if len(pairs) > points and mode != "markers":
            size = len(pairs) / points
            buckets = (pairs[int(i * size):int((i + 1) * size)] for i in range(points))
            pairs = [(sum(p[0] for p in b) / len(b), sum(p[1] for p in b) / len(b)) for b in buckets if b]
        elif len(pairs) > points * 2:
            pairs = pairs[:: len(pairs) // (points * 2)]
        lines.append({"pts": pairs, "mode": mode, "bar": kind == "bar", "axis": trace.get("yaxis") or "y"})
    if not lines:
        return None
    xs = [p[0] for line in lines for p in line["pts"]]
    along = _scale(xs)
    beside = [line for line in lines if line["bar"]] if (figure.get("layout") or {}).get("barmode") == "group" else []
    # Two lines by the two vertical axes of one chart are each to the scale of its own; those of several panels stand as they did
    apart = {line["axis"] for line in lines} if "overlaying" in ((figure.get("layout") or {}).get("yaxis2") or {}) else {None}
    for axis in apart:
        mine = [line for line in lines if axis is None or line["axis"] == axis]
        ys = [p[1] for line in mine for p in line["pts"]]
        if any(line["bar"] for line in mine):
            ys.append(0)  # a bar is drawn from zero: scaled from the smallest value, the smallest bar has no height
        up = _scale(ys)
        for line in mine:
            line["pts"] = [[round(along(x), 4), round(up(y), 4)] for x, y in line["pts"]]
            if line["bar"]:
                line["base"] = round(up(0), 4)
    for number, line in enumerate(beside):
        if len(beside) > 1:
            line["beside"] = [number, len(beside)]
    for line in lines:
        del line["axis"]
    return lines


def _short_dtype(dtype) -> str:
    text = str(dtype)
    short = {"Float64": "f64", "Float32": "f32", "Int64": "i64", "Int32": "i32", "Int16": "i16", "Int8": "i8",
             "UInt64": "u64", "UInt32": "u32", "String": "str", "Utf8": "str", "Boolean": "bool", "Date": "date"}
    if text in short:
        return short[text]
    return "datetime" if text.startswith("Datetime") else text.lower()


def describe_frame(path: Path, date_col: Optional[str]) -> dict:
    """What a dataframe's page shows of its data: the newest rows, and where each column has values in time.

    The file is never held whole: a small file can hold very many rows, and
    one of 18 MB took 1.6 GB to describe. Each question is asked of the
    file by itself, and reads the columns it is about. One that is known to
    be small is read once, and each question is asked of what was read: with
    a read for each, a site of 120 dataframes took twice as long to build.
    """
    import polars as pl

    from chartbook.formats import _this_column

    table = pl.scan_parquet(path, glob=False, hive_partitioning=False)
    schema = table.collect_schema()
    names = schema.names()
    engine = "streaming"
    if _is_small(path, table, schema):
        table, engine = table.collect().lazy(), "in-memory"  # the other takes longer to start than to answer
    dated = bool(date_col) and date_col in names
    columns = names[:PREVIEW_COLUMNS]
    if dated and date_col not in columns:
        columns = [date_col, *columns[:-1]]  # rows with no date beside them say little
    newest = _newest_rows(table.select([_this_column(c) for c in columns]), date_col if dated else None, engine)
    out: dict = {
        "preview": {
            "columns": [{"name": c, "dtype": _short_dtype(schema[c])} for c in columns],
            "truncated": len(names) > len(columns),
            "rows": [[_jsonable(v) for v in row] for row in reversed(newest.rows())],  # polars before 1.36 cannot reverse a struct with no value in it
        }
    }
    if not (dated and schema[date_col].base_type() in (pl.Date, pl.Datetime)):
        return out
    dates = _this_column(date_col)
    # Each answer by its place: a column may have any name, one of ours too
    covered = [c for c in names if c != date_col][:COVERAGE_COLUMNS]
    asked = [pl.len(), dates.min(), dates.max()]
    for column in covered:
        present = _this_column(column).is_not_null()
        asked += [present.sum(), dates.filter(present).min(), dates.filter(present).max()]
    said = table.select([ask.alias(str(place)) for place, ask in enumerate(asked)]).collect(engine=engine).row(0)
    rows, first, last = said[:3]
    if first is None:
        return out  # a date column with no date in it
    span = (last - first).total_seconds() or 1
    coverage = []
    for column, values, start, end in zip(covered, said[3::3], said[4::3], said[5::3]):
        if start is None:  # no value, or only where there is no date
            coverage.append({"name": column, "start": None, "end": None, "fill": round(values / rows, 4)})
            continue
        coverage.append({
            "name": column,
            "start": round((start - first).total_seconds() / span, 4),
            "end": round((end - first).total_seconds() / span, 4),
            "fill": round(values / rows, 4),
            "last": end.isoformat(),
        })
    out["coverage"] = {"from": first.isoformat(), "to": last.isoformat(), "columns": coverage}
    sparks = {}
    drawn = [c for c in names[:SPARK_COLUMNS] if c != date_col and schema[c].is_numeric()]
    with_date = table.filter(dates.is_not_null())  # a row with no date has no place on the line
    counted = with_date.select(dates.n_unique().alias("dates"), pl.len().alias("rows")).collect(engine=engine).row(0) if drawn else (0, 0)
    if counted[0] < counted[1]:
        # Several rows a date (firms, towns): a line through every nth row would jump from one to another, so each date's mean
        means = [_this_column(name).cast(pl.Float64).fill_nan(None).mean() for name in drawn]
        with_date = with_date.group_by(_this_column(date_col)).agg(means).collect(engine=engine).lazy()
    for column in drawn:
        line = with_date.filter(_this_column(column).is_not_null()).select(_this_column(date_col), _this_column(column).cast(pl.Float64))
        values = line.sort(_this_column(date_col), maintain_order=True).collect(engine=engine).to_series(1).alias("values")
        if len(values) < 4:
            continue
        values = [v for v in values.gather_every(max(1, len(values) // 48)).to_list() if v is not None and math.isfinite(v)]
        if len(values) < 4:
            continue
        up = _scale(values)
        sparks[column] = [round(up(v), 3) for v in values]
    out["sparks"] = sparks
    return out


def _is_small(path: Path, table, schema) -> bool:
    """Whether all of a dataframe can be held: by its count of rows, which its file says, and by its file's size where not every value is of a size that its type fixes."""
    import polars as pl

    fixed = all(kind.is_numeric() or kind.is_temporal() or kind == pl.Boolean for kind in schema.dtypes())
    return (fixed or path.stat().st_size <= SMALL_FILE) and len(schema) * table.select(pl.len()).collect().item() <= SMALL_FRAME


def _newest_rows(table, date_col: Optional[str], engine: str):
    """The last :data:`PREVIEW_ROWS` rows by date, oldest first; those with no date come before all, and rows of one date stay in the file's order."""
    from chartbook.formats import _this_column

    if date_col is None:
        return table.tail(PREVIEW_ROWS).collect()
    dates = _this_column(date_col)
    # The date the rows begin at is asked first, of that column alone, so that only rows from it on are sorted
    latest = table.select(_this_column(date_col)).filter(dates.is_not_null()).top_k(PREVIEW_ROWS, by=dates).collect(engine=engine).to_series(0)
    if len(latest) < PREVIEW_ROWS or latest.dtype.is_nested():  # a list or a struct has an order, and no `>=`
        return table.sort(_this_column(date_col), maintain_order=True).tail(PREVIEW_ROWS).collect(engine=engine)
    return table.filter(dates >= latest.alias("dates").min()).sort(_this_column(date_col), maintain_order=True).tail(PREVIEW_ROWS).collect(engine=engine)


# --- notebooks ---------------------------------------------------------------------

#: Which of an output's representations the page shows: myst-nb's order for HTML,
#: with Plotly's own first (myst-nb skips it, so a Sphinx page loses the figure).
MIME_ORDER = (
    "application/vnd.plotly.v1+json",
    "text/html",
    "image/svg+xml",
    "image/png",
    "image/jpeg",
    "text/markdown",
    "text/latex",
    "text/plain",
)


def _text(value) -> str:
    return "".join(value) if isinstance(value, list) else str(value)


_CODE_ELEMENT = re.compile(r"<(script|style)\b", re.IGNORECASE)
_END_OF_CODE = {name: re.compile(f"</{name}", re.IGNORECASE) for name in ("script", "style")}


def _without_code(html: str) -> str:
    """An HTML output with no script or style element of it; in one pass, since a store's notebook may be written to make a search slow."""
    kept, at = [], 0
    while (found := _CODE_ELEMENT.search(html, at)) is not None:
        kept.append(html[at:found.start()])
        ends = _END_OF_CODE[found[1].lower()].search(html, found.end())
        closed = html.find(">", ends.end()) if ends is not None else -1
        if closed < 0:
            return "".join(kept)  # a browser takes all the rest for the script
        at = closed + 1
    kept.append(html[at:])
    return "".join(kept)


def _plotly_loader(html: str) -> bool:
    """Whether an HTML output is only Plotly's notebook loader (``init_notebook_mode``, the first ``fig.show()``
    of a notebook): scripts that load plotly.js and draw nothing, which a frame would show as an empty box."""
    return "plotly" in html.lower() and not _without_code(html).strip()


#: The first line of Plotly's library, in an output that holds all of it
_PLOTLY_ITSELF = re.compile(r"\* plotly\.js\b")
#: What runs once a figure is drawn, where it is an author's own (``post_script``): not an animation's frames and
#: start, nor what plotly.py's notebook renderer adds
_AUTHORS_SCRIPT = re.compile(
    r"\.then\(function\(\)\s{0,9}\{\s*(?=\S)(?!Plotly\.(?:addFrames|animate)\(|"
    r"var gd = document\.getElementById\([^)]{0,99}\);\s{0,99}var x = new MutationObserver)"
)
#: The height of the box a figure is drawn in, where it is in pixels
_BOX_HEIGHT = re.compile(r"""<div\b[^<>]{0,200}?\bstyle=["']height:\s?(\d{2,5})(?:\.\d{1,9})?px""", re.IGNORECASE)


def _figure_of_output(html: str) -> Optional[dict]:
    """The figure of an HTML output that is one Plotly chart whose library is not in it; else None, and it is drawn in its frame.

    ``fig.show()`` in a classic notebook takes the library from an output
    before it, through Jupyter's loader; ``to_html(include_plotlyjs=False)``
    from the page; ``"cdn"`` from the web. No frame has the first two, and one
    in a catalog loads nothing from the web: each was an empty box. In its
    frame stay one that holds the library; one with words, a picture or
    another chart beside it, which the figure alone would lose; and one from
    the web that runs a script of its author's.
    """
    if _PLOTLY_ITSELF.search(html) or (first := _NEW_PLOT.search(html)) is None or _NEW_PLOT.search(html, first.end()):
        return None
    around = _without_code(html)
    if re.search(r"<(?:img|svg|canvas|iframe|table|input|button|select)\b", around, re.IGNORECASE) or re.sub(r"<[^<>]*>", "", around).strip():
        return None
    if _AUTHORS_SCRIPT.search(html, first.end()) and _from_the_web(html):
        return None
    figure = figure_from_html(html)
    if figure is None or _deeper_than(figure, MAX_WIDGET_DEPTH):
        return None
    if _number(figure["layout"].get("height")) is None and (box := _BOX_HEIGHT.search(around)) is not None:
        figure["layout"]["height"] = int(box[1])
    return figure


def _output(output: dict) -> Optional[dict]:
    kind = output.get("output_type")
    if kind == "stream":
        return {"t": "stream", "name": output.get("name", "stdout"), "v": _text(output.get("text", ""))}
    if kind == "error":
        # the traceback keeps its ANSI colours; the page draws them
        return {"t": "error", "v": "\n".join(output.get("traceback") or [f"{output.get('ename')}: {output.get('evalue')}"])}
    data = output.get("data", {})
    for mime in MIME_ORDER:
        if mime not in data:
            continue
        value = data[mime]
        if mime == "application/vnd.plotly.v1+json":
            return {"t": "plotly", "v": value}
        if mime == "text/html":
            html = _text(value)
            if _plotly_loader(html):
                return None  # it shows nothing: the page draws each figure with its own Plotly
            figure = _figure_of_output(html)
            if figure is not None:
                return {"t": "plotly", "v": figure}
            # HTML that runs scripts (Altair, Bokeh, folium, widgets) is drawn in a sandboxed frame
            return {"t": "html", "v": html, "script": "<script" in html.lower()}
        if mime == "image/svg+xml":
            return {"t": "image", "mime": mime, "v": base64.b64encode(_text(value).encode("utf-8")).decode("ascii")}
        if mime in ("image/png", "image/jpeg"):
            return {"t": "image", "mime": mime, "v": _text(value).strip()}
        if mime == "text/markdown":
            return {"t": "md", "v": _text(value)}
        if mime == "text/latex":
            return {"t": "latex", "v": _text(value)}
        return {"t": "text", "v": _text(value)}
    return None


#: An output that is a widget, and the notebook's saved widget state ("Save Widget State" in Jupyter).
WIDGET_VIEW = "application/vnd.jupyter.widget-view+json"
WIDGET_STATE = "application/vnd.jupyter.widget-state+json"
#: The widget modules a page draws, with the major version of their models: ipywidgets 8's own. Any
#: other module's code would be fetched from the web, which a page never does, and ipywidgets 7's
#: controls are not carried (the shell's widgetModules.ts holds the same list).
BUILTIN_WIDGET_MODULES = {"@jupyter-widgets/base": "2", "@jupyter-widgets/controls": "2", "@jupyter-widgets/output": "1"}
#: A notebook page draws at most this many widget outputs, and gives their frames at most this many
#: bytes of saved state in all (each frame holds its own group's): over either, every widget shows its text.
MAX_WIDGET_OUTPUTS = 100
MAX_WIDGET_BYTES = 8 * 1024 * 1024
#: How deep a widget's saved state may nest (ipywidgets' own is a few levels). Deeper, every widget shows its
#: text: JSON of such depth cannot be written on every Python (3.10 and 3.11 stop at about 1,000 levels).
MAX_WIDGET_DEPTH = 64


def _deeper_than(value, limit: int) -> bool:
    """Whether *value* nests lists and maps more than *limit* levels deep; read without recursion."""
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, (list, dict)):
            if depth >= limit:
                return True
            stack.extend((child, depth + 1) for child in (item.values() if isinstance(item, dict) else item))
    return False


#: The views ipywidgets 8 pairs with a model whose view is not its own name with "View" for "Model"
#: (the shell's widgetSanitize.ts holds the same list).
OTHER_WIDGET_VIEWS = {
    "BoundedFloatTextModel": "FloatTextView",
    "BoundedIntTextModel": "IntTextView",
    "FloatProgressModel": "ProgressView",
    "IntProgressModel": "ProgressView",
    "NaiveDatetimeModel": "DatetimeView",
}


def paired_view(model_name, view_name) -> bool:
    """Whether a model is saved with the view ipywidgets pairs it with.

    The view is what draws: a TextModel saved with ``_view_name: "HTMLView"``
    would have its value inserted as HTML. The pair is the model's own name
    (``IntSliderModel``, ``IntSliderView``), ``StyleView`` for a style, one of
    ``OTHER_WIDGET_VIEWS``, or no view at all (a jslink has none).
    """
    if view_name in (None, ""):
        return True
    if not isinstance(model_name, str) or not isinstance(view_name, str) or not model_name.endswith("Model"):
        return False
    if view_name == model_name[: -len("Model")] + "View":
        return True
    if model_name.endswith("StyleModel") and view_name == "StyleView":
        return True
    return OTHER_WIDGET_VIEWS.get(model_name) == view_name


def _drawable_module(module, version) -> bool:
    if not isinstance(module, str) or module not in BUILTIN_WIDGET_MODULES or not isinstance(version, str):
        return False
    return version.lstrip("^~=v ").split(".")[0] == BUILTIN_WIDGET_MODULES[module]


def drawable_widget(model: dict) -> bool:
    """Whether a saved model, and its view when it has one, are of a module the page draws.

    Its class names must be ipywidgets' kind of name (``IntSliderModel``, ``IntSliderView``): ipywidgets
    writes them into an error's HTML, and a name such as ``constructor`` is no widget class.
    """
    if not _drawable_module(model.get("model_module"), model.get("model_module_version")):
        return False
    state = model.get("state")
    state = state if isinstance(state, dict) else {}
    names = [(model.get("model_name"), "Model"), (state.get("_model_name"), "Model"), (state.get("_view_name"), "View")]
    if not all(name in (None, "") or (isinstance(name, str) and re.fullmatch(rf"[A-Za-z][A-Za-z0-9_]*{end}", name)) for name, end in names):
        return False
    model_name = state.get("_model_name") or model.get("model_name")
    if model.get("model_name") not in (None, "", model_name) or not paired_view(model_name, state.get("_view_name")):
        return False
    view = state.get("_view_module")
    return view in (None, "") or _drawable_module(view, state.get("_view_module_version"))


def saved_widgets(notebook: dict) -> dict:
    """The notebook's saved widget models, by model ID; empty when it saved none."""
    widgets = (notebook.get("metadata") or {}).get("widgets")
    state = (widgets or {}).get(WIDGET_STATE) if isinstance(widgets, dict) else None
    models = (state or {}).get("state") if isinstance(state, dict) else None
    if not isinstance(models, dict):
        return {}
    return {key: model for key, model in models.items() if isinstance(key, str) and isinstance(model, dict)}


def _widget_links(value) -> set:
    """The model IDs a model's state names: ``IPY_MODEL_<id>`` references, and widget views in saved outputs."""
    found, todo = set(), [value]
    while todo:  # not recursive: a state nested deeper than Python's stack is read too
        value = todo.pop()
        if isinstance(value, str):
            if value.startswith("IPY_MODEL_"):
                found.add(value[len("IPY_MODEL_"):])
        elif isinstance(value, dict):
            model_id = _view_model(value)
            if model_id:
                found.add(model_id)
            todo.extend(value.values())
        elif isinstance(value, list):
            todo.extend(value)
    return found


def _view_model(output: dict) -> Optional[str]:
    """The model a widget output (or a saved output inside an Output widget) shows."""
    data = output.get("data")
    view = data.get(WIDGET_VIEW) if isinstance(data, dict) else output.get(WIDGET_VIEW)
    model_id = view.get("model_id") if isinstance(view, dict) else None
    return model_id if isinstance(model_id, str) else None


def widget_groups(models: dict) -> dict:
    """Each model's group: the models linked to it either way (a slider and its layout, two sliders and their jslink).

    A widget output is drawn with its model's group, or not at all: the group
    is None when one of its models is not of a module the page draws, or names
    a model the notebook did not save.
    """
    neighbours = {key: set() for key in models}
    whole = {}
    for key, model in models.items():
        found = _widget_links(model.get("state"))
        whole[key] = drawable_widget(model) and found.issubset(models)
        for other in found.intersection(models):
            neighbours[key].add(other)
            neighbours[other].add(key)
    groups: dict = {}
    for start in models:
        if start in groups:
            continue
        group, todo = {start}, [start]
        while todo:
            for other in neighbours[todo.pop()] - group:
                group.add(other)
                todo.append(other)
        shared = frozenset(group) if all(whole[key] for key in group) else None
        for key in group:
            groups[key] = shared
    return groups


def _with_attachments(source: str, attachments: Optional[dict]) -> str:
    """A markdown cell's ``attachment:name`` images, as data URLs."""
    for name, bundle in (attachments or {}).items():
        for mime, data in (bundle or {}).items():
            if mime.startswith("image/"):
                for written in dict.fromkeys((name, quote(name))):  # a name with a space is written my%20shot.png
                    source = source.replace(f"attachment:{written}", f"data:{mime};base64,{_text(data).strip()}")
                break
    return source


#: Where myst-nb's glue (and scrapbook's) keeps a value in an output: the value's MIME types under this prefix.
GLUE_PREFIX = "application/papermill.record/"


def glued(output: dict) -> tuple:
    """The name and value of an output that glues one (myst-nb's ``glue(name, value)``), else ``(None, None)``.

    The value is ``{"text": its text/plain, "out": the output it shows as}``,
    which the notebook's markdown pastes where a ``glue:text`` role, or
    another glue role or directive, names it.
    """
    scrapbook = (output.get("metadata") or {}).get("scrapbook") if isinstance(output, dict) else None
    data = output.get("data") if isinstance(output, dict) else None
    if not isinstance(scrapbook, dict) or not isinstance(data, dict) or not isinstance(scrapbook.get("name"), str):
        return None, None
    prefix = scrapbook.get("mime_prefix") if isinstance(scrapbook.get("mime_prefix"), str) else GLUE_PREFIX
    bundle = {mime[len(prefix):]: value for mime, value in data.items() if mime.startswith(prefix)} or data
    value: dict = {}
    if "text/plain" in bundle:
        value["text"] = _text(bundle["text/plain"])
    shown = _output({"output_type": "display_data", "data": bundle})
    if shown and shown.get("t") != "text":
        value["out"] = shown
    if "text/markdown" in bundle and (shown or {}).get("t") != "md":
        value["md"] = _text(bundle["text/markdown"])  # what {glue:md} pastes, when it shows as another
    return scrapbook["name"], value


#: A glue role that pastes a value as text: {glue:text}`name:spec`, as myst-nb reads it.
_GLUE_TEXT_ROLE = re.compile(r"\{glue:text\}(`+)(.+?)\1")
#: A glued text longer than this, or a format spec asking for a field wider than this, is shown as written.
_GLUE_TEXT_LIMIT = 10_000
_GLUE_FIELD_LIMIT = 1_000


def glue_reference(written: str, names) -> tuple:
    """The name and format spec a glue role names, as the shell reads them (``glued`` in ``web/src/sitePages.ts``).

    The whole text when something is glued by it (a name may hold ``:``),
    else the name before the last ``:`` and the spec after it, as written.
    """
    whole = written.strip()
    if whole in names:
        return whole, ""
    at = whole.rfind(":")
    return (whole[:at].strip(), whole[at + 1 :]) if at > 0 else (None, "")


def glue_plain_text(text: str, spec: str) -> Optional[str]:
    """A glued value's text as myst-nb pastes it: read as a Python literal, then formatted by *spec*.

    myst-nb's ``format_plain_text``: the literal's ``str`` (a string without its
    quotes), or the value made an ``int`` or ``float`` by the spec's type and
    passed to ``format``. None when it cannot be formatted, or the text or the
    field asked for is too large to try (store notebooks are not trusted).
    """
    if len(text) > _GLUE_TEXT_LIMIT or any(int(n) > _GLUE_FIELD_LIMIT for n in re.findall(r"\d+", spec)):
        return None
    try:
        value = ast.literal_eval(text)
    except (SyntaxError, ValueError, TypeError, MemoryError, RecursionError):
        value = text
    try:
        if spec == "":
            return str(value)
        kind = spec[-1]
        if kind == "s":
            value = str(value)
        elif kind in "bcdoxX":
            value = int(value)
        elif kind in "eEfFgGn%":
            value = float(value)
        return format(value, spec)
    except Exception:  # noqa: BLE001 - myst-nb warns and pastes nothing; the page shows the text as written
        return None


def _glue_formats(glue: dict, markdown: list) -> None:
    """Give each glued text value ``formats``: its text as myst-nb pastes it, by each spec the markdown asks for ("" for none)."""
    wanted: dict = {}
    for source in markdown:
        for match in _GLUE_TEXT_ROLE.finditer(source):
            name, spec = glue_reference(match.group(2), glue)
            if name in glue:
                wanted.setdefault(name, set()).add(spec)
    for name, value in glue.items():
        text = value.get("text")
        if not isinstance(text, str):
            continue
        formats = {}
        for spec in sorted(wanted.get(name, set()) | {""}):
            shown = glue_plain_text(text, spec)
            if shown is not None and (spec or shown != text):
                formats[spec] = shown
        if formats:
            value["formats"] = formats


def notebook_page(notebook: dict) -> dict:
    """What a notebook's page draws: its cells, and the saved state of the widgets they show.

    The cells have the tags myst-nb honours applied or passed on. A widget
    output is ``{"t": "widget", "id": <its model>, "g": <its group>, "v": <its
    text>}``, and ``widgets`` holds each group's saved state once (``g`` is its
    place there): the page's data grows with the notebook, however many
    outputs show one group. An output the state cannot draw shows its text.
    So does every widget when the page would draw more than
    ``MAX_WIDGET_OUTPUTS`` of them, or hand their frames more than
    ``MAX_WIDGET_BYTES`` of state in all.
    """
    from chartbook.sitefiles import settled_streams
    from chartbook.utils import current_notebook

    notebook = current_notebook(notebook)
    models = saved_widgets(notebook)
    groups = widget_groups(models) if models else {}
    places: dict = {}  # a group -> its place in `widgets`
    widgets: list = []
    as_text: dict = {}  # id() of each widget output -> the output as text

    def shown_output(output: dict) -> Optional[dict]:
        group = groups.get(_view_model(output)) if models else None
        if not group:
            return _output(output)
        if group not in places:
            places[group] = len(widgets)
            widgets.append({key: models[key] for key in sorted(group)})
        data = output.get("data")
        text = _text(data.get("text/plain", "")) if isinstance(data, dict) else ""
        shown = {"t": "widget", "id": _view_model(output), "g": places[group], "v": text}
        as_text[id(shown)] = _output(output)
        return shown

    cells = []
    glue: dict = {}
    for cell in notebook.get("cells", []):
        for output in cell.get("outputs", []) if cell.get("cell_type") == "code" else []:
            name, value = glued(output)
            if name:
                glue[name] = value
        tags = set((cell.get("metadata") or {}).get("tags") or [])
        if "remove-cell" in tags:
            continue
        source = _text(cell.get("source", ""))
        if cell.get("cell_type") == "markdown":
            cells.append({"t": "md", "src": _with_attachments(source, cell.get("attachments"))})
            continue
        if cell.get("cell_type") != "code":
            continue
        outputs = [] if "remove-output" in tags else [o for o in map(shown_output, settled_streams(cell.get("outputs", []))) if o]
        if "remove-stderr" in tags:
            outputs = [o for o in outputs if not (o["t"] == "stream" and o["name"] == "stderr")]
        shown = {"t": "code", "src": "" if "remove-input" in tags else source, "n": cell.get("execution_count"), "out": outputs}
        hide = sorted(tags & {"hide-input", "hide-output", "hide-cell"})
        if hide:
            shown["hide"] = hide
        cells.append(shown)
    shown_widgets = [o for cell in cells if cell["t"] == "code" for o in cell["out"] if o["t"] == "widget"]
    too_deep = any(_deeper_than(group, MAX_WIDGET_DEPTH) for group in widgets)
    sizes = [] if too_deep else [len(json.dumps(group, separators=(",", ":"), allow_nan=True)) for group in widgets]
    if too_deep or len(shown_widgets) > MAX_WIDGET_OUTPUTS or sum(sizes[o["g"]] for o in shown_widgets) > MAX_WIDGET_BYTES:
        for cell in cells:
            if cell["t"] == "code":
                cell["out"] = [o for o in (as_text[id(o)] if o["t"] == "widget" else o for o in cell["out"]) if o]
        widgets = []
    page = {"cells": cells, "widgets": widgets}
    if glue:
        _glue_formats(glue, [cell["src"] for cell in cells if cell["t"] == "md"])
        page["glue"] = glue
    return page


def notebook_cells(notebook: dict) -> list:
    """A notebook's cells as its page draws them (``notebook_page``, without the widgets' saved state)."""
    return notebook_page(notebook)["cells"]


# --- what each field may be, on a page ------------------------------------------

#: The fields a page shows as text; a field that is not text is left out.
_TEXT = ("name", "description", "caption", "sources_line", "frequency", "units", "observation_period", "release_lag", "release_timing",
         "pull_method", "maintainer", "glimpse", "date_col", "code_changed_at", "repo_url", "site_url", "collection", "format",
         "seasonal_adjustment", "start_date", "mnemonic", "excel_path", "license", "license_expiration", "restrictions",
         "provider_contact", "date_cleared_by_iv_and_v", "last_legal_clearance_date", "last_cleared_by")
#: The fields a page shows as a list of texts; what is not text in them is left out.
_TEXTS = ("tags", "sources", "providers", "provider_links", "contributors", "os_compatibility", "inputs",
          "stale_inputs", "links_out", "cited_by", "publications", "access_types", "contact_required", "pre_approved")
#: The fields a page shows as a count.
_COUNTS = ("row_count", "column_count", "size_bytes", "file_count")
#: The fields a page shows as a map of text to text.
_TEXT_MAPS = ("trained_with", "inputs_now", "pinned_inputs", "scripts")


def _is_text(value) -> bool:
    return isinstance(value, str)


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _score(value) -> bool:
    """Whether a model's score is one a page shows: a number, a word or two, or a yes or no."""
    return isinstance(value, (bool, str)) or (isinstance(value, (int, float)) and math.isfinite(value))


def _typed(view: dict) -> dict:
    """A view whose every field is what its pages take it to be: a page is drawn by code that trusts its data's types.

    In a catalog a record from the store says what its owner wrote, of any
    type (a number where a page reads text, a map where it reads a list):
    one such field would stop the page, or the whole site's search, from
    drawing. Each field is kept as it should be or left out.
    """
    for key in _TEXT:
        if key == "units" and view.get("kind") in ("Claim", "Table"):
            # On CSV Claim records, units is a per-column map[str, str], not free-text string
            if key in view:
                raw_u = view[key]
                view[key] = {k: v for k, v in raw_u.items() if _is_text(k) and _is_text(v)} if isinstance(raw_u, dict) else {}
            continue
        if key in view and not _is_text(view[key]):
            del view[key]
    for key in ("body", "spec_hash", "key_col"):
        if key in view and not _is_text(view[key]):
            del view[key]
    if "lead" in view and not isinstance(view["lead"], bool):
        del view["lead"]
    if "order" in view and (isinstance(view["order"], bool) or not isinstance(view["order"], (int, float)) or not math.isfinite(view["order"])):
        del view["order"]
    for key in ("values", "table", "bounds", "provenance"):
        if key in view:
            if isinstance(view[key], dict):
                view[key] = _whole_numbers_kept(view[key])
            else:
                del view[key]
    if "verified_by" in view:
        raw_vb = view["verified_by"]
        view["verified_by"] = [
            {k: v for k, v in item.items() if _is_text(k)}
            for item in (raw_vb if isinstance(raw_vb, list) else [])
            if isinstance(item, dict)
        ]
    for key in _TEXTS:
        if key in view:
            view[key] = [v for v in view[key] if _is_text(v)] if isinstance(view[key], list) else []
    for key in _COUNTS:
        if key in view and not _count(view[key]):
            del view[key]
    for key in _TEXT_MAPS:
        if key in view:
            value = view[key]
            view[key] = {k: v for k, v in value.items() if _is_text(k) and _is_text(v)} if isinstance(value, dict) else {}
    if "metrics" in view:
        value = view["metrics"]
        view["metrics"] = {
            k: v for k, v in (scores_said(value).items() if isinstance(value, dict) else ())
            if _is_text(k) and _score(v)
        }
    if "series" in view:
        # A chart names its series; of a dataframe it is how many columns are documented
        if isinstance(view["series"], list):
            view["series"] = [v for v in view["series"] if _is_text(v)]
        elif not _count(view["series"]):
            del view["series"]
    if "extensions" in view:
        # How many files of each type: {".txt": 3}
        value = view["extensions"]
        view["extensions"] = {k: v for k, v in value.items() if _is_text(k) and _count(v)} if isinstance(value, dict) else {}
    if "preview" in view:
        # The first lines of a files asset's file, as the build read them; no other kind's record has one
        value = view["preview"] if view.get("kind") == "File" else None
        if isinstance(value, dict) and value.get("kind") == "text" and _is_text(value.get("path")) and _is_text(value.get("text")):
            view["preview"] = {k: value[k] for k in ("path", "kind", "text")}
        else:
            del view["preview"]
    if "date_range" in view:
        value = view["date_range"]
        if not (isinstance(value, dict) and _is_text(value.get("first")) and _is_text(value.get("last"))):
            del view["date_range"]
    if "columns" in view:
        value = view["columns"] if isinstance(view["columns"], list) else []
        view["columns"] = [
            {"name": c["name"], "dtype": c.get("dtype") if _is_text(c.get("dtype")) else ""}
            for c in value if isinstance(c, dict) and _is_text(c.get("name"))
        ]
    if "files" in view:
        value = view["files"] if isinstance(view["files"], list) else []
        view["files"] = [
            {
                "path": f["path"], **{k: f[k] for k in ("size_bytes", "row_count") if _count(f.get(k))},
                **({"partitions": {k: v for k, v in f["partitions"].items() if _is_text(k) and _is_text(v)}}
                   if isinstance(f.get("partitions"), dict) else {}),
            }
            for f in value[:MAX_FILES_LISTED] if isinstance(f, dict) and _is_text(f.get("path"))
        ]
    if "trained_from" in view:
        value = view["trained_from"]
        view["trained_from"] = {
            k: {"commit": v["commit"], "made_at": v["made_at"]}
            for k, v in (value.items() if isinstance(value, dict) else ())
            if isinstance(v, dict) and _is_text(v.get("commit")) and _is_text(v.get("made_at"))
        }
    if "snapshots" in view:
        value = view["snapshots"] if isinstance(view["snapshots"], list) else []
        kept = []
        for entry in value:
            if not (isinstance(entry, dict) and all(_is_text(entry.get(k)) for k in ("commit", "made_at", "name"))):
                continue
            shown = {k: entry[k] for k in ("commit", "made_at", "name", "store", "words", "last", "content_hash", "no_index") if _is_text(entry.get(k))}
            shown.update({k: entry[k] for k in ("row_count", "size_bytes") if _count(entry.get(k))})
            shown.update({k: entry[k] for k in ("changed", "rendered", "present", "site", "details") if isinstance(entry.get(k), bool)})
            if _is_text(entry.get("changes")) or _count(entry.get("changes")):
                shown["changes"] = entry["changes"]
            if let_through := let_through_said(entry.get("let_through")):
                shown["let_through"] = let_through[0].upper() + let_through[1:]  # the one line that every site says of it
            kept.append(shown)
        view["snapshots"] = kept
    if "dependencies" in view:
        value = view["dependencies"] if isinstance(view["dependencies"], list) else []
        view["dependencies"] = [
            {"id": d["id"], "location": {"commit": (d.get("location") or {}).get("commit")}
             if isinstance(d.get("location"), dict) and _is_text(d["location"].get("commit")) else {}}
            for d in value if isinstance(d, dict) and _is_text(d.get("id"))
        ]
    return view


#: How many versions of a model, labels of a version and scores of one a page carries
VERSIONS_LISTED, LABELS_LISTED, SCORES_LISTED = 200, 20, 40


def model_versions(record: dict, snapshots: list) -> list:
    """A model's versions, newest first, for the table its page promises: name, when and by which commit, labels, scores.

    From what the index has: the record's own ``versions``, or in a catalog
    those of its newest snapshot's record. A snapshot's index is written
    before the snapshot is, so the version it makes is not in it: such a one
    is taken from the content hash of the first snapshot in *snapshots* (the
    view's, newest first) that has it. The labels are the newest
    ``[models.X.aliases]``, by the rule :func:`chartbook.models.versions_in`
    applies: each is the start of a content hash.
    """
    from chartbook.writers.sphinx import _is_commit, _is_moment

    source = record.get("stored") if isinstance(record.get("stored"), dict) else record
    aliases = source.get("aliases") if isinstance(source.get("aliases"), dict) else None

    def scores(metrics) -> dict:
        listed = [(k, v) for k, v in (scores_said(metrics).items() if isinstance(metrics, dict) else ()) if _is_text(k) and _score(v)]
        return dict(listed[:SCORES_LISTED])

    found: dict = {}
    for entry in source.get("versions") if isinstance(source.get("versions"), list) else []:
        if (
            isinstance(entry, dict) and _is_text(entry.get("version")) and _is_text(entry.get("content_hash"))
            and _is_moment(entry.get("made_at")) and _is_commit(entry.get("commit"))
        ):
            labels = entry.get("labels") if isinstance(entry.get("labels"), list) else []
            found[entry["content_hash"]] = {
                "version": entry["version"], "made_at": entry["made_at"], "commit": entry["commit"],
                "labels": [v for v in labels if _is_text(v)][:LABELS_LISTED], "metrics": scores(entry.get("metrics")),
            }
    for entry in reversed(snapshots):
        content_hash = entry.get("content_hash")
        if not content_hash or content_hash in found or not (_is_moment(entry.get("made_at")) and _is_commit(entry.get("commit"))):
            continue
        found[content_hash] = {
            "version": content_hash.rpartition(":")[2][:12], "made_at": entry["made_at"], "commit": entry["commit"], "labels": [],
            # the scores are the record's own only while its bytes are this version's
            "metrics": scores(record.get("metrics")) if content_hash == record.get("content_hash") else {},
        }
    for content_hash, version in found.items():
        if aliases is not None:
            digits = content_hash.rpartition(":")[2]
            starts = {k: v.strip().rpartition(":")[2] for k, v in aliases.items() if _is_text(k) and _is_text(v)}
            version["labels"] = sorted(label for label, start in starts.items() if start and digits.startswith(start))[:LABELS_LISTED]
        version["current"] = content_hash == record.get("content_hash")
    return sorted(found.values(), key=lambda v: v["made_at"], reverse=True)[:VERSIONS_LISTED]


# --- the writer ------------------------------------------------------------------

_SEGMENT = REACT_SEGMENT
#: A ref's kind (``table``) as a record names it (``Table``)
_KIND_OF_SEGMENT = {segment: kind for kind, segment in REACT_SEGMENT.items()} | {"dataframe": "Dataframe"}
#: The fields of a record from the store the pages show, beside those every record has.
_STORED_FIELDS = (
    "caption", "sources_line", "frequency", "units", "observation_period", "release_lag", "release_timing", "sources", "providers",
    "provider_links", "pull_method", "date_col", "glimpse", "metrics", "file_count", "extensions",
    "body", "spec_hash", "values", "table", "key_col", "key_cols", "tier", "data_format", "bounds", "verified_by", "provenance",
    "tex", "format", "collection", "lead", "order",
    "publications", "seasonal_adjustment", "start_date", "mnemonic", "excel_path", "license", "license_expiration", "restrictions",
    "access_types", "contact_required", "pre_approved", "provider_contact", "date_cleared_by_iv_and_v",
    "last_legal_clearance_date", "last_cleared_by", "files", "preview",
)
#: The fields of any record the pages show.
_SHOWN_FIELDS = (
    "kind", "id", "name", "description", "pipeline", "tags", "snapshots", "content_hash", "spec_hash", "size_bytes", "inputs",
    "current", "columns", "column_count", "row_count", "date_range", "date_col", "glimpse", "last_dates",
    "caption", "sources_line", "frequency", "units", "observation_period", "release_lag", "release_timing", "sources", "providers",
    "provider_links", "pull_method", "metrics", "stale_inputs", "trained_with", "trained_from", "inputs_now",
    "pinned_inputs", "maintainer", "contributors", "os_compatibility", "repo_url", "site_url", "code_changed_at",
    "scripts", "dependencies", "file_count", "extensions", "files", "series", "links_out", "cited_by",
    "body", "values", "table", "key_col", "key_cols", "tier", "data_format", "bounds", "verified_by", "provenance",
    "tex", "format", "collection", "lead", "order",
    "data_path", "preview_path",
    "publications", "seasonal_adjustment", "start_date", "mnemonic", "excel_path", "license", "license_expiration", "restrictions",
    "access_types", "contact_required", "pre_approved", "provider_contact", "date_cleared_by_iv_and_v",
    "last_legal_clearance_date", "last_cleared_by", "preview",
)

#: A store pipeline's words that sphinx._from_the_store writes as Markdown text, and the shell shows as plain text.
_STORE_WORDS = ("name", "description", "maintainer")
_STORE_WORD_LISTS = ("contributors", "os_compatibility")


def _is_notebook_note(record: dict) -> bool:
    if record.get("kind") != "Note":
        return False
    if record.get("format") == "notebook":
        return True
    loc = record.get("location") or {}
    path = loc.get("path") or loc.get("resolved_path") or ""
    return isinstance(path, str) and path.lower().endswith(".ipynb")


@dataclass
class ReactWriter(SphinxWriter):
    """A site for the React shell, from one index. The parameters are :class:`SphinxWriter`'s."""

    THEME_TEMPLATES_IN_SITE = False
    WORDS_AS_WRITTEN = True
    #: In a catalog, what its front page says was worked on lately (:func:`chartbook.build_docs._recent_work`)
    recent = None
    #: Where what the writer read from files is kept between builds (an incremental build's), or None
    memory_file = None
    #: The site that this one takes the place of, where its index is this one's in all but the time: that time is kept where nothing is new
    before: Optional[Path] = None
    #: The files of the site the last :meth:`write` laid out, relative to its folder, as POSIX paths
    produced = None
    #: The manifest the site is built from, whose ``[project]`` sets its logo, favicon and accent colour
    #: (:meth:`_brand`): a pipeline's own, or a catalog's. Never a record from a store.
    manifest = None
    #: The folder :meth:`write` lays the site out in, while and after it does: which snapshots' own sites are there
    _html_dir = None
    #: The points of each chart that a page links to, by its ID (:meth:`_with_its_points`)
    _points: dict = field(default_factory=dict)
    #: The page of each declared notebook and note, by its file (:meth:`_pages_by_file`)
    _files_with_pages: Optional[dict] = None

    # --- the link scheme: the shell's routes ---------------------------------------

    def pipeline_key(self, pipeline_id: str) -> str:
        """A pipeline's name in a route: its ID with ``/`` as ``--``, as the versions folder names it."""
        return _slug(pipeline_id)

    def key(self, record: dict) -> str:
        """A record's name among the data files: readable, and unique across pipelines and kinds.

        The end is a hash of the ID: IDs that read alike once ``/`` is ``--``
        (``p`` with chart ``q--chart--r``, ``p--chart--q`` with chart ``r``),
        or that differ only in letter case on a disk that ignores it, would
        otherwise share a file, and one page would show another's figure.
        """
        if record["kind"] == "Pipeline":
            return self.pipeline_key(record["id"])
        digest = hashlib.sha256(record["id"].encode("utf-8")).hexdigest()[:10]
        # A long ID and a long name each fit in a file's name, and may not together: the hash tells it, so its start will do
        readable = f"{self.pipeline_key(record['pipeline'])}--{_SEGMENT.get(record['kind'], 'x')}--{_local_name(record)}"[:200]
        return f"{readable}--{digest}"

    def page_path(self, record: dict) -> str:
        """A record's page: a route of the shell, relative to the site's root (the assistant file links it)."""
        return "index.html" + react_route(record)

    def versions_page(self, record: dict) -> tuple:
        """The shell has no versions page: a pipeline's versions are its page's Snapshots tab."""
        return self.page_path(record) + "?tab=snapshots", "its Snapshots tab"

    def own_page_paths(self) -> list:
        return []

    # --- what each page is given ----------------------------------------------------

    def _base_dir(self, record: dict) -> Optional[Path]:
        """The pipeline's folder, for a record of a pipeline built from a folder; None for one from the store."""
        pipeline = self.records.get(record["id"] if record["kind"] == "Pipeline" else record.get("pipeline"), {})
        location = pipeline.get("location") or {}
        return Path(location["value"]) if location.get("kind") != "store" and location.get("value") else None

    def _view(self, record: dict) -> dict:
        """A record as the shell reads it: the fields its pages show, links only when they are plain web links."""
        from chartbook.identity import web_link

        view = {k: record[k] for k in _SHOWN_FIELDS if k in record}
        stored = record.get("stored") if isinstance(record.get("stored"), dict) else None
        if stored:
            for k in _STORED_FIELDS:
                if k in stored and k not in view:
                    view[k] = stored[k]
        if view.get("kind") == "Chart":
            # The series it names: a catalog's own record of it counts documented columns, which a chart has none of
            view["series"] = (stored or record).get("series") or []
            from chartbook.provenance import sources_line

            view["sources_line"] = sources_line(record, self.records)
            view.update(chartwords.shown_of(stored or record))
        location = record.get("location") or {}
        view["location"] = {
            k: location[k]
            for k in ("kind", "data_format", "path", "body_path", "provenance_path", "modified_at", "sql", "backend", "source")
            if k in location
        }
        view["key"] = self.key(record)
        for k in ("repo_url", "site_url"):
            if k in view:
                view[k] = web_link(view[k]) or None
        if "provider_links" in view:
            view["provider_links"] = [link for link in map(web_link, view.get("provider_links") or []) if link]
        view["from_store"] = location.get("kind") == "store"
        if self.unpublished_ids and isinstance(record.get("inputs"), list):
            unpub_edges = [inp for inp in record["inputs"] if inp in self.unpublished_ids]
            if unpub_edges:
                view["unpublished_inputs"] = unpub_edges
        view = _typed(view)
        if view.get("kind") != "Pipeline" and (made_by := code.shown(record, self.records.get(record.get("pipeline")) or {})):
            view["code"] = made_by
        if (
            view.get("kind") in REACT_SEGMENT and isinstance((record.get("ref") or {}).get("name"), str)
            and not (_is_text(view.get("name")) and view["name"].strip())
        ):
            # An asset whose entry gives no name (a table or claim often has none) is shown by its key, never untitled;
            # the index keeps only what the entry said, as the policy's rules read it
            view["name"] = _local_name(record)
        if view["from_store"] and view.get("kind") == "Pipeline":
            # What a pipeline from the store says of itself came as Markdown that cannot be read as syntax
            # (sphinx._from_the_store: punctuation as &#NN;); the shell draws these as text, which React escapes
            for k in _STORE_WORDS:
                if _is_text(view.get(k)):
                    view[k] = html.unescape(view[k])
            for k in _STORE_WORD_LISTS:
                if isinstance(view.get(k), list):
                    view[k] = [html.unescape(v) for v in view[k]]
        return view

    #: What a page embeds in place: a chart, a table, a claim; anything else is a link to its page
    _EMBEDDED_KINDS = ("Chart", "Table", "Claim")

    def _embed_route(self, link, pipeline_id: str) -> Optional[dict]:
        """An embed's route (:meth:`_resolve_cb_route`) with the ID and kind of the record the shell draws; None when it has none."""
        payload = self._resolve_cb_route(link, pipeline_id)
        if payload is None or link.ref is None:
            return None
        from chartbook import crosslinks

        pipe_rec = self.records.get(pipeline_id) or {}
        deps = {d["id"]: d for d in (pipe_rec.get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        qref, err = crosslinks.qualify_ref(link.ref, pipeline_id, deps, self.pipeline_ids)
        if err or qref is None:
            return None
        whole = str(qref).split("#", 1)[0]
        target = self.records.get(whole)
        if target is None:
            if payload.get("dependency"):
                # a pinned dependency's asset the site has no record of: its caption, a link with a title saying why
                drawn = self._drawn_of_another(link, whole, pipeline_id)
                if "chart" in drawn and payload.get("tooltip"):
                    payload["tooltip"] = payload["tooltip"].removesuffix(NOT_SHOWN)
                return {**payload, "id": whole, "kind": _KIND_OF_SEGMENT.get(str(qref.kind), str(qref.kind).capitalize()), **drawn}
            return None
        if target.get("kind") not in self._EMBEDDED_KINDS:
            # a record with nothing to draw (a note): its picture is a link to it, never drawn
            return {**payload, "id": whole, "kind": target["kind"], "drawable": False}
        if payload.get("pinned") and target["kind"] == "Claim":
            # The claim as the citing pipeline pins it: an embed says a value too
            entry = self._pinned_entry(target, pipeline_id, deps)
            held = (target.get("_pinned") or {}).get((entry or {}).get("name")) or {}
            if held and not held.get("unpublished"):
                from chartbook.writers.stored import inert_markdown

                body = inert_markdown(held["body"], as_written=True) if _is_text(held.get("body")) else ""
                payload["held"] = {"body": body, **{k: held[k] for k in ("values", "table") if isinstance(held.get(k), dict)}}
        if target["kind"] == "Chart" and self._html_dir is not None and (limits := limits_of(link.query, self._chart_file(target, self._html_dir))):
            payload["axes"], payload["limits"] = limits
        if payload.get("pinned") and target["kind"] == "Chart":
            payload.update(self._drawn_as_pinned(target, self._pinned_entry(target, pipeline_id, deps), link.query))
        return {**payload, "id": whole, "kind": target["kind"]}

    def _drawn_of_another(self, link, whole: str, pipeline_id: str) -> dict:
        """What draws a chart of a pinned dependency on the project's own site, which has no record of it: its figure, copied into the site, and the words beside it.

        Only of one that is written as text, whose figure is ChartBook's own, and only for a project in a folder of the
        user's: a site laid out from a store, and any other asset, has the link, with the limits that it asks for.
        """
        from chartbook import shown
        from chartbook.config import untrusted_source
        from chartbook.resolve import reads_only

        said = said_of(link.query)
        left = {"drawable": False, **({"limits": said} if said else {})}
        base = self._base_dir(self.records.get(pipeline_id) or {"id": "", "kind": ""})
        if link.ref.kind != "chart" or self.theme != "pipeline" or untrusted_source() or base is None or not self.manifest or self._html_dir is None:
            return left
        with reads_only():
            figure = shown.figure_of(link.ref_text, base, self.manifest)
            if not textcharts.is_ours(figure):
                return left
            title, note, sources = shown.words_of(link.ref_text, self.manifest, base)
        key = self._put_figure(whole, figure)
        if key is None:
            return left
        limits = {key: link.query[key] for key in shown.LIMITS if key in link.query}
        drawn = {"chart": key, "name": title, **({"caption": note} if note else {}), **({"sources_line": sources} if sources else {})}
        try:
            return {**drawn, **({"axes": shown.ranges(figure, limits), "limits": said} if limits else {})}
        except shown.ShownError:
            return drawn  # the check says what is wrong; the whole chart is shown

    def _put_figure(self, of: str, figure: dict) -> Optional[str]:
        """Write a figure that is of no page of the site beside those that are; its key, and None for one too large."""
        key = _figure_key(of)
        file = self._html_dir / "data" / "charts" / f"{key}.js"
        if _script(file, f"chart:{key}", figure) > MAX_DATA_BYTES:
            file.unlink()
            return None
        self._beside.add(file.relative_to(self._html_dir).as_posix())
        return key

    def _drawn_as_pinned(self, target: dict, entry: Optional[dict], query: dict) -> dict:
        """What draws a chart of a catalog as the snapshot that the citing pipeline pins had it: a text that cites 4.51 stands beside a chart that ends there, and not at the newest 5.01.

        Of one written as text, where the catalog built that snapshot's site. Else nothing, and the newest is drawn and said to be.
        """
        from chartbook.shown import limits_of

        file = self._stored_chart_file({**target, "snapshots": [entry]}, self._html_dir, f"{_local_name(target)}.html") if entry and entry.get("name") and self._html_dir else None
        if file is None or file.stat().st_size > MAX_DATA_BYTES:
            return {}
        figure = figure_from_html(file.read_text(encoding="utf-8", errors="replace"))
        if not textcharts.is_ours(figure):
            return {}
        key = self._put_figure(f"{target['id']}-{entry['name']}", figure)
        limits = limits_of(query, file)
        return {} if key is None else {"chart": key, **({"axes": limits[0], "limits": limits[1]} if limits else {})}

    def _stored_cb(self, href: str, record: dict) -> Optional[str]:
        """A ``cb:`` href of a write-up from the store, canonical, when it names a record this site shows; else None, and it is words."""
        from chartbook import crosslinks

        pipe_id = record["id"] if record.get("kind") == "Pipeline" else record.get("pipeline", "")
        owner = _local_name(record) if record.get("kind") == "Claim" else None
        link = crosslinks.link_from_href(href, owner_claim=owner, require_kind=False)
        if link is None or self._resolve_cb_route(link, pipe_id) is None:
            return None
        pipe_rec = self.records.get(pipe_id) or {}
        deps = {d["id"]: d for d in (pipe_rec.get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        return crosslinks.canonical_cb(href, pipe_id, deps, self.pipeline_ids, owner_claim=owner, require_kind=False)

    def _resolve_cb_route(self, link, pipeline_id: str) -> Optional[dict]:
        """Resolve a ``ProseLink`` against the trusted index into a React route payload for ``site.js``."""
        from chartbook import crosslinks
        from chartbook.refs import AssetRef

        if link.error or link.ref is None:
            return None
        pipe_rec = self.records.get(pipeline_id) or {}
        deps = {d["id"]: d for d in (pipe_rec.get("dependencies") or []) if isinstance(d, dict) and d.get("id")}
        qref, err = crosslinks.qualify_ref(link.ref, pipeline_id, deps, self.pipeline_ids)
        if err or qref is None:
            return None
        qid = str(qref)
        if qid in self.unpublished_ids or qid.split("#", 1)[0] in self.unpublished_ids:
            return None
        target_rec = self.records.get(qid)
        part = qref.part
        if target_rec is None and part is not None:
            parent_ref = AssetRef(
                registry=qref.registry,
                scope=qref.scope,
                pipeline=qref.pipeline,
                kind=qref.kind,
                name=qref.name,
            )
            target_rec = self.records.get(str(parent_ref))
        if target_rec is None:
            return self._dependency_route(qref, pipeline_id, deps, self.pipeline_ids)
        kind = target_rec.get("kind")
        if kind == "Series":
            parent = self.records.get(target_rec.get("dataframe", ""))
            if parent is None:
                return None
            return {
                "to": "/p/$pipe/data/$name",
                "params": {"pipe": self.pipeline_key(parent["pipeline"]), "name": _local_name(parent)},
                "search": {"tab": "columns", "part": target_rec["ref"]["part"]},
                "part": target_rec["ref"]["part"],
                "tooltip": target_rec.get("unit") or target_rec.get("units") or target_rec.get("name") or target_rec["id"],
            }
        seg = _SEGMENT.get(kind)
        if not seg:
            return None
        payload: dict = {
            "to": f"/p/$pipe/{seg}/$name",
            "params": {"pipe": self.pipeline_key(target_rec["pipeline"]), "name": _local_name(target_rec)},
        }
        if part is not None:
            payload["part"] = part
            if kind == "Dataframe":
                payload["search"] = {"tab": "columns", "part": part}
            else:
                payload["search"] = {"part": part}
            if kind in ("Claim", "Table", "Chart"):
                tip = self._claim_part_tooltip(target_rec if kind != "Chart" else self._with_its_points(target_rec), part)
                if tip:
                    payload["tooltip"] = tip
        pinned = self._pinned_entry(target_rec, pipeline_id, deps)
        if pinned is not None:
            self._as_pinned(payload, target_rec, pinned, seg, part)
        return payload

    @staticmethod
    def _pinned_entry(target: dict, pipeline_id: str, deps: dict) -> Optional[dict]:
        """The line of *target*'s history that *pipeline_id* pins, where what it held differs from the newest; None where it does not.

        In a catalog alone: a pipeline's page there is of its newest
        snapshot, and another pipeline's citation of it is of the one its
        lockfile names. Where the catalog has no such snapshot, what it held
        cannot be told: ``{"commit": ..., "absent": True}``.
        """
        dep = deps.get(target.get("pipeline")) or {}
        commit, moment = (dep.get("location") or {}).get("commit"), dep.get("snapshot")
        if target.get("pipeline") == pipeline_id or not isinstance(commit, str) or not target.get("snapshots"):
            return None
        for entry in target["snapshots"]:
            if entry.get("commit") == commit and moment in (None, entry.get("made_at")):
                held = (target.get("_pinned") or {}).get(entry.get("name")) or {}
                if held:
                    return None if held.get("same") else entry
                # Its bytes where both have them: a chart whose tags alone changed is the same chart
                key = next((k for k in ("content_hash", "spec_hash") if entry.get(k) and target.get(k)), None)
                return entry if key and entry[key] != target[key] else None
        return {"commit": commit, "absent": True}

    def _as_pinned(self, payload: dict, target: dict, entry: dict, seg: str, part: Optional[str]) -> None:
        """Make a link's *payload* one to *entry*, the snapshot the citing pipeline pins: its title that value's, its page that snapshot's.

        The title says what the newest snapshot has where that differs; the
        page is the newest's where the catalog built no site of the pinned one.
        """
        from chartbook.versions import site_path
        from chartbook.writers import values

        if entry.get("absent"):
            payload["pinned"] = pin = entry["commit"][:7]
            now = values.part_value(target, part) if part else None
            payload["tooltip"] = (
                f"{f'{part} = {now} in the newest snapshot' if now else 'The newest snapshot'}. "
                f"This pipeline pins {pin}, which this catalog does not have, and may differ"
            )
            return
        made = f"{entry['commit'][:7]} ({str(entry.get('made_at') or '')[:10]})"
        held = (target.get("_pinned") or {}).get(entry.get("name")) or {}
        then, now = (values.part_value(held, part), values.part_value(target, part)) if part else (None, None)
        if then is not None:
            says = f". The newest snapshot says {now}" if now not in (None, then) else ("" if now else ". The newest snapshot does not have it")
            payload["tooltip"] = f"{part} = {then}, as pinned at {made}{says}"
        else:
            payload["tooltip"] = f"As pinned at {made}. The newest snapshot differs"
        payload["pinned"] = made
        if held.get("unpublished"):
            payload["tooltip"] = f"As pinned at {made}, where it was not published. The newest snapshot is shown"
            return  # that version's site has no page of it
        try:
            site = f"{site_path(target['pipeline'], entry['name'])}/index.html"
        except (ValueError, TypeError, KeyError):  # a name no version's site can have
            return
        if self._html_dir is None or not (self._html_dir / site).is_file():
            return
        search = "".join(f"{'&' if i else '?'}{k}={quote(v, safe='/')}" for i, (k, v) in enumerate((payload.get("search") or {}).items()))
        payload["href"] = f"{site}#/p/{payload['params']['pipe']}/{seg}/{quote(payload['params']['name'], safe='')}{search}"

    def _dependency_route(self, qref, pipeline_id: str, deps: dict, pipeline_ids: set) -> Optional[dict]:
        """A link to an asset of a pinned dependency this site has no record of; None for any other ref.

        It is a valid ref (``run --check`` reads it against the lockfile), so
        it is never a dead word: it links the dependency's page when the site
        has it, else the citing pipeline's page (where its dependencies are
        listed), with a title saying why nothing is drawn.
        """
        dep_id = qref.pipeline_id
        if dep_id is None or dep_id == pipeline_id or dep_id not in deps or pipeline_id not in self.records:
            return None
        whole = str(qref).split("#", 1)[0]
        shown_pipe = dep_id if dep_id in pipeline_ids and dep_id in self.records else pipeline_id
        commit = ((deps.get(dep_id) or {}).get("location") or {}).get("commit")
        pinned = f" at {commit[:12]}" if isinstance(commit, str) and commit else ""
        from chartbook import export_tex
        from chartbook.config import get_site_catalog_url, stored_version_build

        if self.theme == "pipeline" and not stored_version_build():
            catalog_url = get_site_catalog_url()
            if catalog_url:
                href = export_tex.catalog_asset_url(catalog_url, str(qref), default_kind=qref.kind, deps=deps)
                target_dep = (deps.get(dep_id) or {}).get("pinned_from") or dep_id
                return {
                    "href": href,
                    "tooltip": f"Open {whole} in the catalog ({target_dep}{pinned})",
                    "dependency": dep_id,
                }
        return {
            "to": "/p/$pipe",
            "params": {"pipe": self.pipeline_key(shown_pipe)},
            "tooltip": f"{whole} is in the pinned dependency {dep_id}{pinned}{NOT_SHOWN}",
            "dependency": dep_id,
        }

    def _with_its_points(self, record: dict) -> dict:
        """A chart's record with the points it was drawn from as ``values``, as a claim's record has them; as it is, for a chart that a script drew."""
        if record["id"] not in self._points:
            location = record.get("location") or {}
            path = Path(location["resolved_path"]) if location.get("kind") == "file" and location.get("resolved_path") else None
            if path is None and self._html_dir is not None:
                path = self._chart_file(record, self._html_dir)
            values: dict = {}
            if path is not None and path.suffix.lower() == ".html":
                try:
                    figure = figure_from_html(path.read_text(encoding="utf-8", errors="replace"))
                    values = {key: line.to_dict() for key, line in points(figure).items()} if figure is not None else {}
                except (OSError, ValueError):  # not built, or written by someone else: no title
                    values = {}
            self._points[record["id"]] = values
        return {**record, "values": self._points[record["id"]]}

    @staticmethod
    def _claim_part_tooltip(record: dict, part: str) -> Optional[str]:
        """A link's title for a claim's or table's #part: the value as stored, its unit and short hash (as the Sphinx site's)."""
        from chartbook.writers.values import part_title

        return part_title(record, part)

    def _write_up_text(self, record: dict) -> Optional[str]:
        """The write-up as MyST: read from the pipeline's folder, or, for a record from the store, made inert."""
        from chartbook.writers.stored import inert_markdown, without_front_matter

        if "write_up" in record:
            resolve = lambda href: self._stored_cb(href, record)  # noqa: E731
            return inert_markdown(record.get("write_up"), resolve_cb=resolve, resolve_cb_embed=resolve, as_written=True) or None
        base = self._base_dir(record)
        if base is None:
            return None
        try:
            if record["kind"] == "Pipeline":
                return "".join(self._readme_lines(record, base)) or None
            if record["kind"] == "Note":
                if _is_notebook_note(record):
                    return None
                loc = record.get("location") or {}
                rp = loc.get("resolved_path")
                if isinstance(rp, str) and Path(rp).is_file():
                    return without_front_matter(Path(rp).read_text(encoding="utf-8")) or None
            return self._write_up(record, base, None) or None
        except (OSError, UnicodeDecodeError):
            return None

    def _write_up_folder(self, record: dict) -> Optional[Path]:
        """The folder a write-up's relative links are read from: its file's, or the pipeline's for one written inline.

        None for a write-up from the store, whose files are not here.
        """
        from chartbook.snapshot import safe_relative

        base = self._base_dir(record)
        if base is None or "write_up" in record:
            return None
        path = (record.get("docs") or {}).get("path")
        plain = safe_relative(path) if path else None
        return (base / plain).parent if plain is not None else base

    def _pages_by_file(self) -> dict:
        """By a pipeline's ID, the page of each notebook and note it declares, by the file it is in; made once for all the write-ups of a site."""
        if self._files_with_pages is None:
            self._files_with_pages = {}
            for asset in self.records.values():
                named = (asset.get("location") or {}).get("path")
                if asset.get("kind") in ("Notebook", "Note") and isinstance(named, str):
                    pages = self._files_with_pages.setdefault(asset.get("pipeline"), {})
                    pages[posixpath.normpath(named.replace("\\", "/"))] = f"asset:{_SEGMENT[asset['kind']]}/{_local_name(asset)}"
        return self._files_with_pages

    def _linked_files(self, text: str, folder: Path, record: dict, html_dir: Path, targets: Optional[list] = None) -> dict:
        """What a write-up's relative links and pictures become in this site, by the link as written.

        A link to one of the pipeline's own site pages becomes ``page:<its
        path>``, which the shell opens as the page's tab. One to the file of a
        declared notebook or note becomes ``asset:<kind>/<name>``, its page. Either
        keeps its ``#`` part, the section to open it at. Any other file the
        link names, inside the pipeline's folder, is copied to
        ``_files/<pipeline>/<its path in the folder>`` and linked there, so
        that ``![](figures/a.png)`` shows its picture. A file outside the
        pipeline's folder, a hidden one (``.env``), a Markdown file that is
        no site page, and one over ``size_threshold`` is not copied. A link to
        one, or to a folder or a file that is not there, becomes ``asset:``: its
        words alone, where the link would leave the site for an error. A link that
        begins with ``/`` is read from the pipeline's folder, as GitHub reads it. A site laid out from a store
        (``untrusted_source()``) copies pictures only, and so does a notebook in any.

        :param targets: The links, when the caller has them already (a notebook's); else read from *text*.
        """
        from chartbook.config import untrusted_source
        from chartbook.sitefiles import PICTURES, UNTRUSTED_SITE_FILES

        pipeline = self.records.get(record["id"] if record["kind"] == "Pipeline" else record.get("pipeline"), {})
        root = self._base_dir(record)
        if root is None:
            return {}
        try:
            root = root.resolve()
        except OSError:
            return {}
        site_folder = (pipeline.get("site_dir") or {}).get("resolved_path")
        pages = {str(page) for page in pipeline.get("site_pages") or []}
        assets = self._pages_by_file().get(pipeline.get("id"), {})
        links = {}
        for written in (targets if targets is not None else link_targets(text)):
            # keyed both as written and as the page's parser gives it (a\_b.png is a_b.png, &amp; is &)
            target = as_the_page_reads(written)
            from_the_top = target.startswith("/") and not target.startswith("//")
            split = relative_target(target[1:] if from_the_top else target)
            if split is None:
                continue
            path, fragment = split
            section = f"#{fragment}" if fragment else ""
            links[written] = links[target] = "asset:"
            try:
                source = ((root if from_the_top else folder) / path).resolve()
                relative = source.relative_to(root)
            except (OSError, ValueError, RuntimeError):  # outside the pipeline's folder, or a loop of links
                continue
            if site_folder:
                try:
                    page = source.relative_to(Path(site_folder).resolve()).as_posix()
                except (OSError, ValueError):
                    page = None
                if page in pages and page.endswith(".md"):
                    links[written] = links[target] = "page:" + page.replace("#", "%23") + section
                    continue
            if relative.as_posix() in assets:
                links[written] = links[target] = assets[relative.as_posix()] + section
                continue
            if any(part.startswith(".") for part in relative.parts):
                continue
            if source.suffix.lower() == ".md" or (targets is not None and source.suffix.lower() not in PICTURES):
                continue
            if untrusted_source() and source.suffix.lower() not in UNTRUSTED_SITE_FILES:
                continue
            try:
                if not source.is_file() or source.stat().st_size > self.size_threshold * 1024 * 1024:
                    continue
                copy = html_dir / LINKED_FILES_DIR / _slug(pipeline.get("id", "")) / relative
                self._copy(source, copy)
            except OSError:
                continue
            # percent-encoded, as a link is read: fig#1.png's '#' or a?b.png's '?' would end its path
            href = quote(copy.relative_to(html_dir).as_posix(), safe="/!$&'()*+,;=:@~")
            links[written] = links[target] = href + section
        return links

    def _stored_pictures(self, record: dict, targets: list, html_dir: Path) -> dict:
        """What the pictures of a notebook read from the store become in this site, by the link as written.

        As :meth:`_linked_files`, of the pictures the notebook's snapshot keeps
        (:func:`chartbook.snapshot.stored_pictures`): a folder of the pipeline
        is not here. A link to anything else of it is its words alone (``asset:``).
        """
        from chartbook.snapshot import _read_regular_file, safe_relative

        held = record.get("_notebook_pictures")
        notebook = safe_relative((record.get("location") or {}).get("path"))
        if notebook is None:
            return {}
        held = held or {}
        links = {}
        for written in targets:
            target = as_the_page_reads(written)
            split = relative_target(target)
            if split is None:
                if target.startswith("/") and not target.startswith("//"):
                    links[written] = links[target] = "asset:"
                continue
            links[written] = links[target] = "asset:"
            path, fragment = split
            relative = posixpath.normpath(posixpath.join(posixpath.dirname(notebook), path))
            source = held.get(relative)
            if source is None:
                continue
            try:
                content = _read_regular_file(Path(source), int(self.size_threshold * 1024 * 1024))
                # By its bytes: another notebook, of an older snapshot, may show another picture that was at this path
                kept = hashlib.sha256(content).hexdigest()[:12]
                copy = html_dir / LINKED_FILES_DIR / _slug(record.get("pipeline", "")) / kept / relative
                if not copy.is_file() or copy.read_bytes() != content:
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(content)
            except OSError:
                continue
            href = quote(copy.relative_to(html_dir).as_posix(), safe="/!$&'()*+,;=:@~")
            links[written] = links[target] = href + (f"#{fragment}" if fragment else "")
        return links

    def _site_pages(self, pipeline: dict) -> dict:
        """The pipeline's own site pages (guides, methodology…), by their path in its site folder, as MyST text."""
        from chartbook.snapshot import safe_relative
        from chartbook.writers.stored import without_front_matter

        folder = (pipeline.get("site_dir") or {}).get("resolved_path")
        pages = {}
        for page in pipeline.get("site_pages") or []:
            plain = safe_relative(page)
            if not folder or plain is None or not str(page).endswith(".md") or Path(page).name.endswith("_toc.md"):
                continue  # a table of contents is Sphinx's; the shell makes its own
            path = Path(folder) / plain
            try:
                pages[str(page)] = without_front_matter(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
        return pages

    def _index_toc(self, pipeline: dict) -> Optional[str]:
        """The text of the pipeline's ``index_toc.md``, at the root of its site folder; None without one."""
        from chartbook.config import untrusted_source
        from chartbook.hashing import escapes

        folder = (pipeline.get("site_dir") or {}).get("resolved_path")
        if not folder:
            return None
        names = {str(p).lower(): str(p) for p in pipeline.get("site_pages") or [] if "/" not in str(p)}
        if react_nav.INDEX_TOC not in names:
            return None
        path = Path(folder) / names[react_nav.INDEX_TOC]
        if untrusted_source() and escapes(path, Path(folder)) is not None:
            return None
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def _write_ups_among_pages(self, pipeline: dict, pages: dict, site_folder: Path) -> set:
        """The site pages that are one of the pipeline's records' write-ups (a site folder of ``docs_src``): each shows on its record's page."""
        from chartbook.snapshot import safe_relative

        base = self._base_dir(pipeline)
        if base is None:
            return set()
        try:
            folder = site_folder.resolve()
        except OSError:
            return set()
        found = set()
        for record in self.records.values():
            if record.get("pipeline") != pipeline["id"] or record.get("kind") == "Pipeline":
                continue
            path = (record.get("docs") or {}).get("path")
            plain = safe_relative(path) if path else None
            if plain is None:
                continue
            try:
                page = (base / plain).resolve().relative_to(folder).as_posix()
            except (OSError, ValueError):
                continue
            if page in pages:
                found.add(page)
        return found

    @staticmethod
    def _site_notebook_files(site_folder: Path) -> list:
        """The notebooks kept in a site folder, by path there: what its ``index_toc.md`` may list."""
        from chartbook.sitefiles import site_pages

        try:
            return [page for page in site_pages(site_folder, notebooks=True) if page.endswith(".ipynb")]
        except OSError:
            return []

    def _site_navigation(self, pipeline: dict, view: dict, pages: dict, index_toc: Optional[str], site_folder: Path, html_dir: Path) -> None:
        """The pipeline's page list (``nav``), each page's toctrees' pages (``toc_children``) and the front page's text.

        Read from ``index_toc.md`` as Sphinx reads it (:mod:`chartbook.writers.react_nav`), and
        the syntax of each page the shell does not draw said once, by page and line.
        """
        import warnings

        notebooks = react_nav.notebook_names(
            _slug(pipeline.get("id", "")),
            [
                (r["id"], (r.get("location") or {}).get("resolved_path"), r.get("name"))
                for r in self.records.values()
                if r.get("kind") == "Notebook" and r.get("pipeline") == pipeline["id"]
            ],
            str(site_folder),
        )
        # even empty: an index_toc.md that lists no page leaves every page out of the list
        view["nav"] = react_nav.navigation(
            pages, index_toc, self._write_ups_among_pages(pipeline, pages, site_folder), notebooks
        )
        children = react_nav.toc_children(pages, notebooks)
        if children:
            view["toc_children"] = children
        if notebooks:
            view["site_notebooks"] = notebooks
        loose = react_nav.unshown_notebooks(index_toc, pages, notebooks, self._site_notebook_files(site_folder)) if index_toc else []
        if loose:
            warnings.warn(
                f"index_toc.md lists {', '.join(loose)}, a notebook that is not one of the pipeline's: "
                "the React site cannot show it. Declare it as a notebook in chartbook.toml to show it.",
                stacklevel=2,
            )
        unfound = react_nav.unfound_entries(index_toc, pages, notebooks, self._site_notebook_files(site_folder)) if index_toc else []
        if unfound:
            warnings.warn(
                f"index_toc.md lists {', '.join(unfound)}, and the site folder has no page of that name: it is left out of the list.",
                stacklevel=2,
            )
        front = react_nav.without_toctrees(index_toc) if index_toc is not None else ""
        if front:
            view["front_text"] = front
            links = self._linked_files(front, site_folder, pipeline, html_dir)
            if links:
                view["front_links"] = links
            # its cb: links and embeds, as a README's
            from chartbook import crosslinks

            front_cb = crosslinks.build_react_cb_links(front, lambda lnk: self._resolve_cb_route(lnk, pipeline["id"]))
            if front_cb:
                view["front_cb_links"] = front_cb
            front_embeds = crosslinks.build_react_cb_embeds(front, lambda lnk: self._embed_route(lnk, pipeline["id"]))
            if front_embeds:
                view["front_cb_embeds"] = front_embeds
        base = self._base_dir(pipeline)
        try:
            shown_folder = site_folder.resolve().relative_to(base.resolve()).as_posix() if base else ""
        except (OSError, ValueError):
            shown_folder = ""
        texts = dict(pages)
        if front:
            texts[react_nav.INDEX_TOC] = index_toc
        for page, text in texts.items():
            found = react_nav.not_drawn(text)
            if found:
                where = f"{shown_folder}/{page}" if shown_folder and shown_folder != "." else page
                warnings.warn(
                    f"{where} uses Sphinx syntax the React site does not draw: {react_nav.describe(found)}.",
                    stacklevel=2,
                )

    # --- laying the site out -------------------------------------------------------------

    def write(self, html_dir: Path, shell: Optional[Path] = None, site_name: str = "") -> dict:
        """Lay the site out in *html_dir*: the shell, then ``site.js`` and the data files.

        In a catalog, *html_dir* already holds ``versions/`` (each snapshot's
        own site), where a chart from the store is read.

        :returns: How many bytes each data file has, by its key.
        """
        shell = Path(shell) if shell else shell_path()
        if not is_installed(shell):
            raise FileNotFoundError(NOT_INSTALLED)
        html_dir.mkdir(parents=True, exist_ok=True)
        self._memory = self._recall()
        self._remembered = {}
        produced = set()
        self._not_framed = set()
        self._beside = set()
        self._html_dir = html_dir
        for item in shell.iterdir():
            if item.name.startswith("."):
                continue
            for source in ([item] if item.is_file() else [f for f in item.rglob("*") if f.is_file()]):
                relative = source.relative_to(shell)
                self._copy(source, html_dir / relative, keep_time=True)
                produced.add(relative.as_posix())
        from chartbook.config import untrusted_source

        if untrusted_source():
            _fetch_nothing_from_elsewhere(html_dir / "index.html")

        sizes: dict = {}
        views = []
        # each dataframe's documented columns, grouped once: a scan of every Series per dataframe grew with the square
        series = {}
        series_meta = {}
        reviews_by_asset: dict[str, list[dict]] = {}
        # The same reviews as the index has them, which the one rule of how reviews stand reads (chartbook.audit)
        reviews_as_recorded: dict[str, list[dict]] = {}
        # The pipelines with a review of anything: one that records none says nothing of reviews on its pages
        reviewing: set = set()
        from chartbook import audit
        from chartbook.hubs import kept_for_a_page
        from chartbook.identity import plain_line
        from chartbook.reviews import PIPELINE_SCOPE, kind_in, newest_first, called, is_of, why_in_short

        records = self.index.get("records", [])
        # Of two reviews of one moment or one day the later in the file is the later: what stands is asked in that order
        place = {id(r): i for i, r in enumerate(records)}
        for r in [*(r for r in records if r.get("kind") != "Review"), *newest_first([r for r in records if r.get("kind") == "Review"])]:
            if r.get("kind") == "Series":
                if r.get("description"):
                    series.setdefault(r.get("dataframe"), {})[r.get("column")] = r.get("description")
                meta = {k: r[k] for k in ("description", "unit", "units", "bounds", "range") if k in r}
                if meta:
                    series_meta.setdefault(r.get("dataframe"), {})[r.get("column")] = meta
            elif r.get("kind") == "Review" and isinstance(r.get("asset"), str):
                sanitized_fields = kept_for_a_page(r.get("fields") if isinstance(r.get("fields"), dict) else {})
                if not isinstance(sanitized_fields, dict):
                    sanitized_fields = {}
                # A review of a whole dependency is on the page of the pipeline that recorded it: whether it is
                # current is a question of what that pipeline pins
                shown_on = r.get("pipeline") if r.get("scope") == PIPELINE_SCOPE else r["asset"]
                reviewing.update(one for one in (r.get("pipeline"), r["asset"].rpartition(":")[0]) if one)
                reviews_as_recorded.setdefault(shown_on, []).append(r)
                reviews_by_asset.setdefault(shown_on, []).append(
                    {
                        "id": str(r.get("id") or "")[:200],
                        "asset": str(r.get("asset") or "")[:300],
                        "target_hash": str(r.get("target_hash") or "")[:200],
                        # What it is of, in the words of the audit's lines: `method`, `text`, `file`, or a whole pipeline
                        "scope": PIPELINE_SCOPE if r.get("scope") == PIPELINE_SCOPE else called(is_of(r), kind_in(r["asset"])),
                        "current": bool(r.get("current", False)),
                        "status": r.get("status") if r.get("status") in ("fresh", "stale", "unbuilt", "unmatched") else ("fresh" if r.get("current") else "stale"),
                        "source_path": str(r.get("source_path") or "")[:500],
                        # Why it is out of date, without the line that records it again: a reader of the page types nothing
                        **({"why": plain_line(why_in_short(r), 600)} if not r.get("current") and why_in_short(r) else {}),
                        "fields": sanitized_fields,
                    }
                )
        from chartbook import crosslinks

        # In a catalog, the pipelines that alone show no reviews (chartbook.reviews.hide_from_site), read from the
        # index as it is: a record from the store keeps only what its page shows, and this is not among it
        reviews_hidden = {
            r.get("id")
            for r in self.index.get("records", [])
            if isinstance(r, dict) and r.get("kind") == "Pipeline" and r.get("show_reviews") is False
        }
        of_a_pipeline = bool(self.manifest) and self.manifest["project"].get("type") != "catalog"
        cited_of_pins = {} if not of_a_pipeline else audit.reviews_of_pins(self.manifest, records, {
            asset for record in self.records.values() if record.get("kind") == "Note" for link in record.get("links_out") or ()
            if (asset := str(link).partition("#")[0]) not in self.records and kind_in(asset) in ("claim", "table")
        })
        for record in self.records.values():
            kind = record.get("kind")
            if kind not in ("Pipeline", "Dataframe", "Chart", "Table", "Model", "Notebook", "Note", "File", "Claim"):
                continue
            view = self._view(record)
            recorded = reviews_as_recorded.get(record["id"], [])
            as_written = sorted(recorded, key=lambda review: place[id(review)])
            if recorded:
                held = {id(review) for review in audit.in_force(as_written)}
                # A reviewer's later review of the same thing takes the place of the earlier: the page lists those after
                view["reviews"] = [{**shown, "in_force": id(review) in held} for shown, review in zip(reviews_by_asset[record["id"]], recorded)]
            if kind != "Pipeline" and record.get("pipeline") in reviewing:
                # How its reviews stand, as `chartbook audit` marks it: the badge beside its title and on a list's row
                view["review"] = audit.reviews_on_a_page(record, as_written)
            if kind == "Note" and cited_of_pins:
                # Of the numbers it cites from a dependency, which has no page here: how this project's own reviews of them stand
                cited = {asset: cited_of_pins[asset] for link in record.get("links_out") or () if (asset := str(link).partition("#")[0]) in cited_of_pins}
                if cited:
                    view["cited_reviews"] = cited
            if kind == "Pipeline":
                view["records_reviews"] = record["id"] in reviewing
            if kind == "Pipeline" and record["id"] in reviews_hidden:
                # Its assets have no reviews here, which is not to say that they have none
                view["show_reviews"] = False
            pipe_id = record["id"] if kind == "Pipeline" else record.get("pipeline", "")
            owner_claim = _local_name(record) if kind == "Claim" else None
            if kind == "Pipeline":
                self._snapshot_sites(record, view, html_dir)
            if kind == "Claim":
                body_text = view.get("body") or ""
                if body_text:
                    if view.get("from_store"):
                        from chartbook.writers.stored import inert_markdown

                        resolve = lambda href, rec=record: self._stored_cb(href, rec)  # noqa: E731
                        body_text = view["body"] = inert_markdown(
                            body_text, resolve_cb=resolve, resolve_cb_embed=resolve, as_written=True
                        )
                    from chartbook.config import stored_version_build

                    req_kind = not (view.get("from_store") or stored_version_build())
                    body_cb = crosslinks.build_react_cb_links(
                        body_text,
                        lambda lnk, pid=pipe_id: self._resolve_cb_route(lnk, pid),
                        owner_claim=owner_claim,
                        require_kind=req_kind,
                    )
                    if body_cb:
                        view["body_cb_links"] = body_cb
                    body_embeds = crosslinks.build_react_cb_embeds(
                        body_text, lambda lnk, pid=pipe_id: self._embed_route(lnk, pid), require_kind=req_kind,
                    )
                    if body_embeds:
                        view["body_cb_embeds"] = body_embeds
                # The numbers in its words that the check holds to the value each links to: a claim with none has words only
                said = [(record.get("stored") or record).get("body"), record.get("write_up") if "write_up" in record else self._write_up_text(record)]
                cited = sum(
                    crosslinks.label_is_checked(link)
                    for words in said if isinstance(words, str)
                    for link in crosslinks.extract_links(words, owner_claim=owner_claim, require_kind=False)
                )
                if cited:
                    view["numbers_cited"] = cited
            text =self._write_up_text(record)
            if text:
                from chartbook.config import stored_version_build

                req_kind = not (view.get("from_store") or stored_version_build())
                view["docs_text"] = text
                folder = self._write_up_folder(record)
                links = self._linked_files(text, folder, record, html_dir) if folder is not None else {}
                if links:
                    view["docs_links"] = links
                cb_map = crosslinks.build_react_cb_links(
                    text,
                    lambda lnk, pid=pipe_id: self._resolve_cb_route(lnk, pid),
                    owner_claim=owner_claim,
                    require_kind=req_kind,
                )
                if cb_map:
                    view["cb_links"] = cb_map
                embeds = crosslinks.build_react_cb_embeds(
                    text, lambda lnk, pid=pipe_id: self._embed_route(lnk, pid), require_kind=req_kind,
                )
                if embeds:
                    view["cb_embeds"] = embeds
            if kind == "Pipeline" and not view["from_store"]:
                pages = self._site_pages(record)
                index_toc = self._index_toc(record)
                if pages or index_toc is not None:
                    self._site_navigation(record, view, pages, index_toc, Path(record["site_dir"]["resolved_path"]), html_dir)
                if pages:
                    site_folder = Path(record["site_dir"]["resolved_path"])
                    view["pages"] = pages
                    page_links = {
                        page: links
                        for page, page_text in pages.items()
                        if (links := self._linked_files(page_text, (site_folder / page).parent, record, html_dir))
                    }
                    if page_links:
                        view["page_links"] = page_links
                    page_cb = {
                        page: cmap
                        for page, page_text in pages.items()
                        if (cmap := crosslinks.build_react_cb_links(
                            page_text, lambda lnk, pid=pipe_id: self._resolve_cb_route(lnk, pid)
                        ))
                    }
                    if page_cb:
                        view["page_cb_links"] = page_cb
                    page_embeds = {
                        page: emap
                        for page, page_text in pages.items()
                        if (emap := crosslinks.build_react_cb_embeds(
                            page_text, lambda lnk, pid=pipe_id: self._embed_route(lnk, pid)
                        ))
                    }
                    if page_embeds:
                        view["page_cb_embeds"] = page_embeds
            elif kind == "Dataframe":
                self._dataframe(record, view, series, html_dir)
                said = series_meta.get(record["id"]) or record.get("series_meta")  # a catalog's record has them itself (chartbook.hubs)
                if isinstance(said, dict):
                    view["series_meta"] = {
                        str(column): {k: v for k, v in meta.items() if _is_text(v) or (k == "range" and isinstance(v, dict))}
                        for column, meta in said.items() if isinstance(meta, dict)
                    }
            elif kind == "Chart":
                self._chart(record, view, html_dir, sizes)
            elif kind == "Table":
                self._table(record, view, html_dir)
                from chartbook import texir

                if "tex" in view and not texir.well_formed(view["tex"]):
                    del view["tex"]  # only the closed shape is drawn
                if "tex" in view:
                    # the words of its .tex table, for the search
                    words = " ".join(texir.plain_text(cell["runs"]) for row in view["tex"].get("rows", []) for cell in row.get("cells", []))
                    if words.strip():
                        view["search_text"] = words[:20000]
            elif kind == "Notebook" or _is_notebook_note(record):
                if kind == "Note":
                    view["format"] = "notebook"
                self._notebook(record, view, html_dir, sizes)
            elif kind == "Model":
                self._model(record, view)
            elif kind == "File":
                self._document(record, view, html_dir)
            views.append(view)

        catalog = next((r for r in self.records.values() if r.get("kind") == "Catalog"), None)
        from chartbook.config import get_site_catalog_url, stored_version_build, untrusted_source
        from chartbook.reviews import shown_on_sites

        catalog_url = None
        if self.theme == "pipeline" and not stored_version_build():
            catalog_url = get_site_catalog_url() or None

        site = {
            "mode": self.theme,
            "name": site_name or (catalog or {}).get("name") or next((v["name"] for v in views if v["kind"] == "Pipeline"), "ChartBook"),
            "generated_at": self.index.get("generated_at"),
            "generator": self.index.get("generator") or {},
            "catalog": {k: catalog[k] for k in ("name", "pipelines", "policy") if k in catalog} if catalog else None,
            "catalog_url": catalog_url,
            # The catalog's own: a pipeline's is on its page
            "maintainer": str(((self.manifest or {}).get("project") or {}).get("maintainer") or "") if catalog else "",
            # By name: a folder's path often holds a person's name, and no page shows it (as index.json, chartbook.index)
            "stores": [{k: v for k, v in e.items() if k != "url"} for e in self.index.get("stores") or [] if isinstance(e, dict)],
            "untrusted": untrusted_source(),
            "recent": self.recent,
            "diagnostics": self._diagnostics_view(catalog) if catalog else None,
            "brand": self._brand(html_dir),
            # Which of the shell's looks (web/src/index.css): the settings' [site] theme
            "look": self._look()["theme"],
            # Whether the site shows reviews at all: where it does not, no page says "Not reviewed" of an asset
            "reviews_shown": shown_on_sites(self.manifest or {}),
            # That STAMP_FILE is beside this, for a page that is open to read
            "stamped": True,
            "records": views,
        }
        produced.update(self._files_of(views, html_dir))
        produced.update(file for file in self._not_framed if not file.startswith("versions/"))
        produced.update(self._beside)
        produced.update(site["brand"][k] for k in ("logo", "favicon") if (site["brand"] or {}).get(k))
        text = _site_text(site)
        time_before = self._time_of_the_site_before()
        if time_before and time_before != site["generated_at"]:
            as_before = _site_text({**site, "generated_at": time_before})
            if self._is_the_site_before(as_before, produced, html_dir):
                text, self.index["generated_at"] = as_before, time_before
        _put_text(html_dir / DATA_FILE, text)
        sizes[DATA_FILE] = len(text)
        produced.add(DATA_FILE)
        # After the data, so that a page which sees the new stamp loads the new data
        _put_text(html_dir / STAMP_FILE, f"window.__cb_built&&window.__cb_built({json.dumps(self.index.get('generated_at'), allow_nan=True)});\n")
        produced.add(STAMP_FILE)
        self.produced = produced
        self._keep_memory()
        return sizes

    def _time_of_the_site_before(self) -> Optional[str]:
        """The time that site says it was made: its own, as its index keeps the time of the last change to the index alone."""
        if self.before is None:
            return None
        try:
            with open(self.before / DATA_FILE, encoding="utf-8") as f:
                # In a string of a name or a text, the quotes have a backslash before them
                said = re.search(r'"generated_at":"([^"\\]+)"', f.read())
        except (OSError, ValueError):
            return None
        return said[1] if said else None

    def _is_the_site_before(self, text: str, produced: set, html_dir: Path) -> bool:
        """Whether the site that is there now says *text*, and has the very files of this one: its pictures and data among them."""
        import filecmp

        try:
            if (self.before / DATA_FILE).read_text(encoding="utf-8") != text:
                return False
            # The snapshots' own sites are named in the text by their commit and time. `page:` and `asset:` are pages, not files
            files = [file for file in produced if not file.startswith(("versions/", "asset:", "page:"))]
            return all(filecmp.cmp(html_dir / file, self.before / file, shallow=False) for file in files)
        except (OSError, ValueError):
            return False

    # --- what is kept between builds ---------------------------------------------------

    def _recall(self) -> dict:
        """What an earlier build read from files, by what it read: nothing when there is no memory, or one of another ChartBook."""
        from chartbook.versions import fingerprint

        if self.memory_file is None:
            return {}
        try:
            kept = jsonfile.loads(Path(self.memory_file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(kept, dict) or kept.get("chartbook") != fingerprint() or not isinstance(kept.get("entries"), dict):
            return {}
        return kept["entries"]

    def _keep_memory(self) -> None:
        """Keep what this build read, for the next: only what it read, so that what is gone is forgotten."""
        from chartbook.versions import fingerprint

        if self.memory_file is None:
            return
        try:
            _put_text(Path(self.memory_file), json.dumps({"chartbook": fingerprint(), "entries": self._remembered}, default=_jsonable, allow_nan=True))
        except OSError:
            pass  # read again next time

    def _memo(self, name: str, sources: list, compute):
        """What *compute* gives, from the memory when *sources* are as they were then; computed, and kept, otherwise.

        *sources* are what it reads (:func:`_stamp`) and any settings it
        depends on. A file not there is never remembered as read.
        """
        key = json.dumps([name, sources], default=_jsonable, allow_nan=True)
        if any(source is None for source in sources):
            return compute()
        kept = self._memory.get(key)
        if kept is not None:
            self._remembered[key] = kept
            return kept
        value = jsonfile.loads(json.dumps(compute(), default=_jsonable, allow_nan=True))
        self._remembered[key] = value
        return value

    def _copy(self, source: Path, target: Path, keep_time: bool = False, plotly: Optional[str] = None) -> None:
        """Copy a file into the site, unless the copy there is of the file as it is now.

        The copy is remembered by the file's size and time of change. With
        *keep_time* (the shell's files, whose times are the release's), the
        copy keeps the file's time; otherwise it is as new as the copying.

        :param plotly: The address, from the copy, that a chart which ChartBook drew loads Plotly from.
        """
        stamp = _stamp(source)
        try:
            there = target.stat()
        except OSError:
            there = None
        from chartbook import framepolicy

        # whether the copy must start with the frame policy is part of what it is: a site built from a store
        # over one built from a folder copies again
        policy = not keep_time and framepolicy.needs_policy(target)
        key = json.dumps(["copy", target.as_posix(), *(["policy"] if policy else []), *([plotly] if plotly else [])], allow_nan=True)
        if there is not None and stamp is not None:
            if keep_time and there.st_size == stamp[1] and there.st_mtime_ns == stamp[2]:
                return
            if not keep_time and self._memory_of_copies.get(key) == [*stamp, there.st_size]:
                self._remembered[key] = self._memory_of_copies[key]
                return
        target.parent.mkdir(parents=True, exist_ok=True)
        if there is not None and target.name not in os.listdir(target.parent):
            # On a disk that ignores case the file there is spelled otherwise (a.png, now A.png): replaced, so that
            # the site has the name its pages link
            target.unlink()
        if policy:
            # an .html exhibit from a store, with the frame policy first in it: remembered by the size written
            framepolicy.copy_with_policy(source, target)
        elif plotly:
            from chartbook import sitefiles

            target.write_bytes(source.read_bytes().replace(sitefiles.PLOTLY_ADDRESS.encode(), plotly.encode()))
        else:
            (shutil.copy2 if keep_time else shutil.copyfile)(source, target)
        if not keep_time and stamp is not None:
            self._remembered[key] = [*stamp, target.stat().st_size]

    def _copy_exhibit(self, source: Path, target: Path, root: Optional[Path], inside: bool) -> Optional[str]:
        """Copy a chart's or table's file into the site; an HTML one with the scripts, styles and pictures it loads from files beside it.

        :param root: The pipeline's folder, which a script is taken from.
        :param inside: Whether the scripts go into the copy, and not beside it for several charts to share.
        :returns: ``missing`` where a script it names is not there, else ``beside`` where one went beside the copy.
        """
        from chartbook import framepolicy, sitefiles

        if source.suffix.lower() not in (".html", ".htm") or framepolicy.needs_policy(target):
            self._copy(source, target)
            return None
        stamp = _stamp(source)
        named, ours = self._memo("scripts and Plotly", [stamp], lambda: sitefiles.scripts_and_plotly(source))
        found, missing = sitefiles.scripts_beside(source, root, named)
        files, lacking = sitefiles.files_beside(source, root)
        missing = missing + lacking
        if not found and not files:
            # One that ChartBook drew asks the web for Plotly, which the site has: its page by itself needs no network
            self._copy(source, target, plotly=Path(os.path.relpath(self._html_dir / "vendor/plotly.min.js", target.parent)).as_posix() if ours else None)
            return "missing" if missing else None
        copies = {written: self._memo("script", [_stamp(script)], lambda script=script: sitefiles.script_copy(script)) for written, script in found.items()}
        beside = [] if inside else [target.parent / copy for copy in copies.values()]
        self._beside.update(copy.relative_to(self._html_dir).as_posix() for copy in beside)
        key = json.dumps(["copy", target.as_posix(), "inside" if inside else "beside", copies, [[file.as_posix(), _stamp(file)] for file in files]], allow_nan=True)
        there = _stamp(target)
        if there is None or self._memory_of_copies.get(key) != [*stamp, there[1]] or not all(copy.is_file() for copy in beside):
            target.parent.mkdir(parents=True, exist_ok=True)
            sitefiles.copy_with_scripts(source, target, found, copies, inside, root)
            there = _stamp(target)
        self._remembered[key] = [*stamp, there[1]]
        return "missing" if missing else None if inside else "beside"

    @property
    def _memory_of_copies(self) -> dict:
        return self.__dict__.setdefault("_memory", {})

    def __getattr__(self, name):
        # What one build reads and keeps, there before write() starts one: a method called on its own has none
        if name in ("_memory", "_remembered"):
            return self.__dict__.setdefault(name, {})
        if name in ("_not_framed", "_beside"):
            return self.__dict__.setdefault(name, set())
        raise AttributeError(name)

    @staticmethod
    def _files_of(views: list, html_dir: Path) -> set:
        """The files of the site the pages read, besides the shell and site.js: the data files and the copies."""
        files = set()
        for view in views:
            key = view.get("key")
            if view.get("figure"):
                files.add(f"data/charts/{key}.js")
            if view.get("cells"):
                files.add(f"data/notebooks/{key}.js")
            if isinstance(view.get("file"), str) and not view["file"].startswith("versions/"):
                files.add(view["file"])
            if isinstance(view.get("preview_file"), str) and not view["preview_file"].startswith("versions/"):
                files.add(view["preview_file"])
            if isinstance(view.get("download"), dict):
                files.add(view["download"]["href"])
            if isinstance(view.get("document"), dict) and not view["document"]["href"].startswith("versions/"):
                files.add(view["document"]["href"])
            # the front text's links (index_toc.md's) are copies too, and swept if left out here
            linked = [view.get("docs_links") or {}, view.get("front_links") or {}, *(view.get("page_links") or {}).values()]
            for links in linked:
                for target in links.values():
                    if not target.startswith("page:"):
                        files.add(unquote(target.split("#", 1)[0]))
        return files

    def _look(self) -> dict:
        """The shell's look and accent colour: the settings' ``[site]`` (:func:`chartbook.config.get_site_look`).

        Of the manifest's build when there is one, read once with it. A theme that is not one of the
        React site's (the writer was called directly, under settings that name another writer) is
        the React site's first.
        """
        from chartbook.config import WRITER_THEMES, get_site_look, site_look_of

        look = site_look_of(self.manifest) if self.manifest else get_site_look()
        themes = WRITER_THEMES["react"]
        return {"theme": look["theme"] if look["theme"] in themes else themes[0], "accent_color": look["accent_color"]}

    def _brand(self, html_dir: Path) -> Optional[dict]:
        """The site's logo and favicon, from the ``[project]`` of the manifest it is built from, and the accent colour.

        Only that manifest sets the logo and favicon (``self.manifest``): a
        pipeline's own, or a catalog's own. A record from a store never does.
        They are copied to ``_static/brand/``; one that is not set, or is
        ChartBook's own, is left out, and the shell keeps its own. The accent
        colour is the settings' ``[site] accent_color``, the same for every site.
        ``series`` are the colours of its charts, where they are not the
        shell's own (:func:`chartbook.chartstyle.of_site`).
        """
        from chartbook.config import ACCENT_COLOR
        from chartbook.manifest import get_default_branding_path

        manifest = self.manifest or {}
        project = manifest.get("project") or {}
        base = manifest.get("base_dir")
        brand = {}
        for key, default in (("logo", "logo.png"), ("favicon", "favicon.ico")):
            written = project.get(key)
            if base is None or not isinstance(written, str) or not written.strip():
                continue
            copy = self._brand_file(Path(base), written, key, get_default_branding_path(default), html_dir)
            if copy:
                brand[key] = copy
        accent = self._look()["accent_color"]
        if isinstance(accent, str) and ACCENT_COLOR.fullmatch(accent):
            brand["accent"] = accent.lower()
        style = chartstyle.of_site(manifest)
        if chartstyle.in_words(style):
            brand["series"], brand["series_dark"] = list(style.colors), list(style.dark_colors)
        return brand or None

    def _brand_file(self, base: Path, written: str, key: str, default: Path, html_dir: Path) -> Optional[str]:
        """A logo or favicon copied into the site, as the shell links it; None when it is not one to show.

        A picture only (:data:`BRAND_PICTURES`), no larger than
        ``size_threshold``. A site laid out from a store
        (``untrusted_source()``) reads none outside the project's folder,
        and no SVG: only the pictures a write-up may show there.
        """
        import warnings

        from chartbook.config import untrusted_source
        from chartbook.sitefiles import UNTRUSTED_SITE_FILES

        try:
            folder = base.resolve()
            source = (folder / written).resolve()
        except (OSError, RuntimeError):
            return None
        suffix = source.suffix.lower()
        if suffix not in BRAND_PICTURES:
            warnings.warn(
                f"[project] {key} = {written!r} is not a picture ({', '.join(sorted(BRAND_PICTURES))}); "
                f"the site keeps its own {key}.",
                stacklevel=2,
            )
            return None
        if untrusted_source() and (not source.is_relative_to(folder) or suffix not in UNTRUSTED_SITE_FILES | {".ico"}):
            return None
        try:
            if not source.is_file() or source.stat().st_size > self.size_threshold * 1024 * 1024:
                return None
            content = source.read_bytes()
            if default.is_file() and content == default.read_bytes():
                return None  # ChartBook's own: the shell draws its own
            if hashlib.sha256(content).hexdigest() == FORMER_LOGO_SHA256:
                return None  # a copy of the larger logo ChartBook shipped through 0.8.0
            copy = html_dir / BRAND_DIR / f"{key}{suffix}"
            self._copy(source, copy)
        except OSError:
            return None
        return copy.relative_to(html_dir).as_posix()

    def _diagnostics_view(self, catalog: dict) -> dict:
        """The catalog's diagnostics: each pipeline's and asset's fields the policy requires and it lacks.

        The rows are the Sphinx catalog's (:meth:`SphinxWriter._diagnostics`);
        each names its record by the key the shell finds it by, so that the
        page shows the record's name and links its page.
        """
        by_row = {}
        for record in self.records.values():
            if record.get("kind") == "Pipeline":
                by_row[("pipeline", record["id"], record["id"])] = record
            elif record.get("kind") in ("Dataframe", "Chart", "Model", "File", "Notebook") and record.get("pipeline"):
                by_row[(record["kind"].lower(), record["pipeline"], _local_name(record))] = record
        rows = []
        for row in self._diagnostics(catalog):
            record = by_row.get((row["Object Type"], row["Pipeline"], row["Identifier"]))
            shown = {
                "type": row["Object Type"],
                "pipeline": row["Pipeline"],
                "identifier": row["Identifier"],
                "missing": [field for field in row["Missing Fields"].split(", ") if field],
            }
            if record is not None:
                shown["key"] = self.key(record)
            rows.append(shown)
        return {"required": self._required_fields(catalog), "rows": rows}

    def _dataframe(self, record: dict, view: dict, series: dict, html_dir: Path) -> None:
        """*series*: each dataframe's documented columns, by its ID, as :meth:`write` groups them."""
        documented = dict(series.get(record["id"]) or {})
        if documented:
            view["series_docs"] = documented
        if self.enable_data_download:
            self._download(record, view, html_dir)
        location = record.get("location") or {}
        path = location.get("resolved_path")
        if location.get("kind") != "file" or not path or not str(path).endswith(".parquet"):
            return
        path = Path(path)
        try:
            if path.is_file() and path.stat().st_size <= self.size_threshold * 1024 * 1024:
                date_col = record.get("date_col")
                view.update(self._memo("frame", [_stamp(path), date_col], lambda: describe_frame(path, date_col)))
        except BaseException as error:  # noqa: BLE001 - an unreadable file: the page shows the glimpse the index has
            if not isinstance(error, Exception) and type(error).__name__ != "PanicException":
                raise  # a panic in polars is no Exception
            view["preview_error"] = f"{type(error).__name__}: {error}"[:300]

    def _download(self, record: dict, view: dict, html_dir: Path) -> None:
        """The dataframe's file, copied into the site for its page to offer, as the Sphinx site does (``enable_data_download``).

        Only a dataframe that is one file, built (:func:`sitefiles.downloadable`):
        a table, a query, a folder of parts or a glob has no one file to offer.
        """
        from chartbook.sitefiles import download_link, downloadable

        if not downloadable(record):
            return
        link = download_link(record)
        copy = html_dir / "_static" / _slug(record["pipeline"]) / "data" / link["download_file"]
        try:
            self._copy(Path(record["location"]["resolved_path"]), copy)
        except OSError as error:
            view["download_error"] = f"{type(error).__name__}: {error}"[:300]
            return
        view["download"] = {
            "href": copy.relative_to(html_dir).as_posix(),
            "format": link["download_format"],
            "size_bytes": copy.stat().st_size,
        }

    def _document(self, record: dict, view: dict, html_dir: Path) -> None:
        """A files asset that is one document (the paper as a PDF, a Word or PowerPoint file), copied into the site for its page to offer.

        ``document`` is where the copy is, the file's own name and its size.
        A site built from a folder, and each snapshot's own site, copies the
        file as that folder or snapshot has it; a catalog's own page offers
        the copy in its newest snapshot's site, as it shows a chart. Nothing
        for what is data and no document (:func:`chartbook.snapshot.is_document`:
        a folder of files, a glob, a file of another kind, one too large),
        nor for a file that a pipeline which is only read keeps outside its
        own folder.
        """
        from chartbook import hashing
        from chartbook.config import untrusted_source
        from chartbook.snapshot import MAX_DOCUMENT_BYTES, is_document

        location = record.get("location") or {}
        if not is_document(record):
            return
        declared = location["path"]
        suffix = Path(declared).suffix.lower()
        name = f"files/{_local_name(record)}{suffix}"
        if location.get("kind") == "store":
            copy = self._stored_chart_file(record, html_dir, name)
            if copy is None:
                return
        elif location.get("kind") == "file" and location.get("resolved_path"):
            source, base = Path(location["resolved_path"]), self._base_dir(record)
            try:
                if not source.is_file() or source.stat().st_size > MAX_DOCUMENT_BYTES:
                    return
                if (untrusted_source() or bool(view.get("from_store"))) and (base is None or hashing.escapes(source, base) is not None):
                    return
                copy = html_dir / "_static" / _slug(record["pipeline"]) / name
                self._copy(source, copy)
            except OSError:
                return
        else:
            return
        view["document"] = {"href": copy.relative_to(html_dir).as_posix(), "name": Path(declared).name, "size_bytes": copy.stat().st_size}

    def _snapshot_sites(self, record: dict, view: dict, html_dir: Path) -> None:
        """Each snapshot's own site, as a link, where the catalog built it (``versions/``): its notebooks and write-ups."""
        from chartbook.versions import site_path

        for entry in view.get("snapshots") or []:
            if entry.get("rendered") is not True:
                continue
            try:
                target = f"{site_path(record['id'], entry['name'])}/index.html"
            except (ValueError, TypeError):  # a name no version's site can have
                continue
            if (html_dir / target).is_file():
                entry["href"] = target

    #: A chart's or table's display file the shell shows: in a sandboxed frame, as a picture, or as a PDF in a frame
    _CHART_FILES = {".html": "html", ".htm": "html", ".png": "image", ".jpg": "image", ".jpeg": "image",
                    ".gif": "image", ".webp": "image", ".svg": "image", ".pdf": "pdf"}

    def _stored_chart_file(self, record: dict, html_dir: Path, filename: str) -> Optional[Path]:
        """A chart's or preview's file in the newest rendered snapshot's site under *html_dir*."""
        from chartbook.versions import site_path

        pipeline = self.records.get(record.get("pipeline"), {})
        for entry in record.get("snapshots") or []:
            if not entry.get("present"):
                continue
            built = next((p for p in pipeline.get("snapshots", []) if p.get("name") == entry.get("name")), {})
            if built.get("rendered") is not True:
                continue
            try:
                site = site_path(record["pipeline"], entry["name"])
            except (ValueError, TypeError):  # a name no version's site can have
                continue
            path = html_dir / site / "_static" / _slug(record["pipeline"]) / filename
            if path.is_file():
                return path
        return None

    def _chart_file(self, record: dict, html_dir: Path) -> Optional[Path]:
        """The chart's file: the file the index names, or, from the store, the copy in its newest version's site."""
        location = record.get("location") or {}
        if location.get("kind") == "file" and location.get("resolved_path"):
            return Path(location["resolved_path"])
        if location.get("kind") != "store":
            return None
        declared = location.get("path") or ""
        suffix = Path(declared).suffix.lower() if isinstance(declared, str) and declared else ".html"
        if suffix not in self._CHART_FILES:
            suffix = ".html"
        return self._stored_chart_file(record, html_dir, f"{_local_name(record)}{suffix}")

    def _chart(self, record: dict, view: dict, html_dir: Path, sizes: dict) -> None:
        from chartbook.config import untrusted_source
        from chartbook.hashing import escapes

        untrusted = untrusted_source() or bool(view.get("from_store"))
        path = self._chart_file(record, html_dir)
        if path is not None and path.is_file():
            suffix = path.suffix.lower()
            kind = self._CHART_FILES.get(suffix)
            if kind is None:
                view["not_shown"] = suffix or "a file with no ending"
            if kind is not None:
                view["file_kind"] = kind
                size = path.stat().st_size
                location = record.get("location") or {}
                copy = html_dir / "_static" / _slug(record["pipeline"]) / f"{_local_name(record)}{suffix}"
                if size > MAX_DATA_BYTES:
                    view["too_large"] = size
                elif suffix == ".svg" and untrusted:
                    view["withheld"] = "svg"
                else:
                    if location.get("kind") == "file":
                        if kind != "html":
                            self._copy(path, copy)
                        view["file"] = copy.relative_to(html_dir).as_posix()
                    else:
                        view["file"] = path.relative_to(html_dir).as_posix()
                if kind == "html" and size <= MAX_DATA_BYTES:
                    key = view["key"]
                    data_file = html_dir / "data" / "charts" / f"{key}.js"
                    sources = [_stamp(path), key, 6]
                    shown = self._memo("chart", sources, lambda: self._read_chart(path, data_file, key))
                    if shown.get("figure") and _stamp(data_file) is None:  # the data file is gone since: read again
                        shown = jsonfile.loads(json.dumps(self._read_chart(path, data_file, key), default=_jsonable, allow_nan=True))
                        self._remembered[json.dumps(["chart", sources], default=_jsonable, allow_nan=True)] = shown
                    view.update({k: v for k, v in shown.items() if k not in ("size", "scripts")})
                    if location.get("kind") == "file":
                        loaded = self._copy_exhibit(path, copy, self._base_dir(record), inside=not shown.get("figure"))
                        if loaded:
                            view["loads"] = loaded
                    if shown.get("figure"):
                        sizes[key] = shown["size"]
                    elif untrusted and shown.get("scripts"):
                        # Its frame runs none of what draws it (chartbook.framepolicy), so it would be an empty box.
                        # The copy stays: a catalog's page of the chart reads it in this version's site
                        view["withheld"] = "scripts"
                        self._not_framed.add(view.pop("file"))
        declared = (record.get("location") or {}).get("path")
        if path is None and untrusted and isinstance(declared, str) and Path(declared).suffix.lower() == ".svg":
            view["withheld"] = "svg"  # a catalog's own page: no version's site has the file
        # A record from the store keeps what it declared under "stored"
        preview = record.get("preview_path") or (record.get("stored") or {}).get("preview_path")
        if not isinstance(preview, str) or not preview:
            return
        p_suffix = Path(preview).suffix.lower()
        p_kind = self._CHART_FILES.get(p_suffix)
        if p_kind is None or (untrusted and p_suffix == ".svg"):
            return
        location = record.get("location") or {}
        if location.get("kind") == "store":
            stored_preview = self._stored_chart_file(record, html_dir, f"{_local_name(record)}.preview{p_suffix}")
            if stored_preview is not None and stored_preview.stat().st_size <= MAX_DATA_BYTES:
                view["preview_file"] = stored_preview.relative_to(html_dir).as_posix()
                view["preview_kind"] = p_kind
            return
        base = self._base_dir(record)
        if base is None:
            return
        preview_path = base / preview
        if not preview_path.is_file() or preview_path.stat().st_size > MAX_DATA_BYTES:
            return
        if untrusted and escapes(preview_path, base) is not None:
            return
        copy = html_dir / "_static" / _slug(record["pipeline"]) / f"{_local_name(record)}.preview{p_suffix}"
        self._copy(preview_path, copy)
        view["preview_file"] = copy.relative_to(html_dir).as_posix()
        view["preview_kind"] = p_kind

    #: A table's display file the shell shows: in a sandboxed frame, as a picture, or as a PDF in a frame
    _TABLE_FILES = {".html": "html", ".htm": "html", ".png": "image", ".jpg": "image", ".jpeg": "image",
                    ".gif": "image", ".webp": "image", ".svg": "image", ".pdf": "pdf"}
    #: What else a display file is, by its ending: drawn from its IR (``.tex``), its text (``.md``) or its data
    _TABLE_SOURCES = {".tex": "tex", ".md": "md", ".markdown": "md", ".csv": "csv", ".toml": "toml", ".json": "json"}
    #: The largest ``.md`` table whose text the shell renders
    MAX_MD_TABLE_BYTES = 1024 * 1024

    def _table(self, record: dict, view: dict, html_dir: Path) -> None:
        """A table's display file and its preview, copied into the site where the shell shows them.

        ``file_kind`` is what the display file (``path``) is, whatever its
        preview: ``html``, ``image`` or ``pdf`` (copied, as ``file``), ``tex``
        (drawn from its IR, ``tex``, :mod:`chartbook.texir`), ``md`` (its
        text, ``md_text``, rendered as Markdown by the shell's safe renderer)
        or the ending of a data file. A ``preview_path`` is copied apart, as
        ``preview_file`` and ``preview_kind``: shown when nothing else draws
        the table. In a site built from a store, an ``.html`` table is copied
        with the frame policy first in it (:mod:`chartbook.framepolicy`), an
        ``.svg`` one is not copied at all (a picture's file can hold a script
        that would run in the site's origin when the file is opened by its
        address), nor a preview outside the pipeline's folder. A catalog's own
        page of a table shows the copies in its newest version's site.
        """
        from chartbook.config import untrusted_source
        from chartbook.hashing import escapes

        location = record.get("location") or {}
        if location.get("kind") == "store":
            self._stored_table(record, view, html_dir)
            return
        if location.get("kind") != "file":
            return
        untrusted = untrusted_source()
        display = location.get("resolved_path")
        if isinstance(display, str) and display:
            path = Path(display)
            suffix = path.suffix.lower()
            kind = self._TABLE_FILES.get(suffix) or self._TABLE_SOURCES.get(suffix)
            if kind is not None and path.is_file():
                view["file_kind"] = kind
                size = path.stat().st_size
                if kind in ("html", "image", "pdf"):
                    if size > MAX_DATA_BYTES:
                        view["too_large"] = size
                    elif not (suffix == ".svg" and untrusted):
                        copy = html_dir / "_static" / _slug(record["pipeline"]) / "tables" / f"{_local_name(record)}{suffix}"
                        self._copy_exhibit(path, copy, self._base_dir(record), inside=True)
                        view["file"] = copy.relative_to(html_dir).as_posix()
                elif kind == "md":
                    if size > self.MAX_MD_TABLE_BYTES:
                        view["too_large"] = size
                    else:
                        view["md_text"] = path.read_text(encoding="utf-8", errors="replace")
                        # its cb: links go where a write-up's go (a cb: href is no address the shell follows)
                        from chartbook import crosslinks

                        md_cb = crosslinks.build_react_cb_links(
                            view["md_text"], lambda lnk: self._resolve_cb_route(lnk, record["pipeline"])
                        )
                        if md_cb:
                            view["md_cb_links"] = md_cb
                        if untrusted:  # a version's site: the catalog's own page of the table reads it there
                            copy = html_dir / "_static" / _slug(record["pipeline"]) / "tables" / f"{_local_name(record)}.md"
                            self._copy(path, copy)
                            self._beside.add(copy.relative_to(html_dir).as_posix())
        base = self._base_dir(record)
        preview = record.get("preview_path")
        if base is None or not isinstance(preview, str) or not preview:
            return
        path = base / preview
        suffix = path.suffix.lower()
        kind = self._TABLE_FILES.get(suffix)
        if kind is None or not path.is_file() or path.stat().st_size > MAX_DATA_BYTES:
            return
        if untrusted and (suffix == ".svg" or escapes(path, base) is not None):
            return
        copy = html_dir / "_static" / _slug(record["pipeline"]) / "tables" / f"{_local_name(record)}.preview{suffix}"
        self._copy(path, copy)
        view["preview_file"] = copy.relative_to(html_dir).as_posix()
        view["preview_kind"] = kind

    def _stored_table(self, record: dict, view: dict, html_dir: Path) -> None:
        """A catalog's own page of a table: its display file, or its preview, as its newest version's site has it."""
        from chartbook.writers.stored import inert_markdown

        def of_the_version(declared, preview: str = "") -> Optional[Path]:
            suffix = Path(declared).suffix.lower() if isinstance(declared, str) else ""
            suffix = ".md" if self._TABLE_SOURCES.get(suffix) == "md" else suffix
            if suffix != ".md" and suffix not in self._TABLE_FILES:
                return None
            found = self._stored_chart_file(record, html_dir, f"tables/{_local_name(record)}{preview}{suffix}")
            return found if found is not None and found.stat().st_size <= MAX_DATA_BYTES else None

        path = of_the_version((record.get("location") or {}).get("path"))
        if path is not None and path.suffix == ".md":
            view["file_kind"] = "md"
            resolve = lambda href: self._stored_cb(href, record)  # noqa: E731
            text = path.read_text(encoding="utf-8", errors="replace")
            view["md_text"] = inert_markdown(text, resolve_cb=resolve, resolve_cb_embed=resolve, as_written=True)
        elif path is not None:
            view["file_kind"] = self._TABLE_FILES[path.suffix]
            view["file"] = path.relative_to(html_dir).as_posix()
        # A record from the store keeps what it declared under "stored"
        preview = of_the_version(record.get("preview_path") or (record.get("stored") or {}).get("preview_path"), ".preview")
        if preview is not None and preview.suffix != ".md":
            view["preview_file"] = preview.relative_to(html_dir).as_posix()
            view["preview_kind"] = self._TABLE_FILES[preview.suffix]

    @staticmethod
    def _read_chart(path: Path, data_file: Path, key: str) -> dict:
        """A chart's card and figure, read from its HTML; the figure written to its data file."""
        shown: dict = {}
        figure = None
        html = path.read_text(encoding="utf-8", errors="replace")
        try:
            figure = figure_from_html(html)
            if figure is None:
                if draws_with_blocked_scripts(html):
                    shown["scripts"] = True  # it draws with scripts that are not in it
                return shown
            shown["thumb"] = thumbnail(figure)
        except Exception:  # noqa: BLE001 - a figure the card cannot draw is drawn on its page, or not at all
            shown.pop("thumb", None)
            if figure is None:
                return shown
        shown["traces"] = [t.get("name") for t in figure["data"] if isinstance(t.get("name"), str) and not textcharts.are_dots(t)]
        size = _script(data_file, f"chart:{key}", figure)
        if size > MAX_DATA_BYTES:
            data_file.unlink()
            shown["too_large"] = size
            return shown
        shown["figure"] = True
        if _loads_scripts(html):
            shown["external_script"] = True
        if textcharts.is_ours(figure):
            shown["points"] = True  # ChartBook drew it, so the figure is all there is, and its points have addresses
        shown["size"] = size
        return shown

    def _notebook(self, record: dict, view: dict, html_dir: Path, sizes: dict) -> None:
        from chartbook import crosslinks
        from chartbook.config import stored_version_build

        path = (record.get("location") or {}).get("resolved_path")
        raw_text = record.get("_notebook_text")
        key = view["key"]
        data_file = html_dir / "data" / "notebooks" / f"{key}.js"

        if path and Path(path).is_file():
            nb_path = Path(path)
            sources = [_stamp(nb_path), key, 2]
            shown = self._memo("notebook", sources, lambda: self._read_notebook(nb_path, data_file, key))
            if shown.get("cells") and _stamp(data_file) is None:  # the data file is gone since: read again
                shown = jsonfile.loads(json.dumps(self._read_notebook(nb_path, data_file, key), default=_jsonable, allow_nan=True))
                self._remembered[json.dumps(["notebook", sources], default=_jsonable, allow_nan=True)] = shown
            view.update({k: v for k, v in shown.items() if k not in ("size", "links")})
            if shown.get("cells"):
                sizes[key] = shown["size"]
            links = self._linked_files("", nb_path.parent, record, html_dir, targets=shown["links"]) if shown.get("links") else {}
            if links:
                view["docs_links"] = {**(view.get("docs_links") or {}), **links}
            markdown = "\n\n".join(text for _, text in crosslinks.extract_notebook_markdown(nb_path))
        elif isinstance(raw_text, str) and raw_text:
            shown = self._read_notebook_text(raw_text, data_file, key)
            view.update({k: v for k, v in shown.items() if k not in ("size", "links")})
            if shown.get("cells"):
                sizes[key] = shown["size"]
            links = self._stored_pictures(record, shown.get("links") or [], html_dir)
            if links:
                view["docs_links"] = {**(view.get("docs_links") or {}), **links}
            try:
                nb_obj = jsonfile.loads(raw_text)
                cells_raw = notebook_page(nb_obj)["cells"]
                markdown = "\n\n".join(c["src"] for c in cells_raw if c["t"] == "md")
            except (ValueError, TypeError, AttributeError, RecursionError):
                markdown = ""
        else:
            if record.get("_notebook_too_large"):
                view["too_large"] = record["_notebook_too_large"]
            return

        if "cb:" in markdown:
            req_kind = not (view.get("from_store") or stored_version_build())
            pipe_id = record.get("pipeline", "")
            cb_map = crosslinks.build_react_cb_links(markdown, lambda lnk: self._resolve_cb_route(lnk, pipe_id), require_kind=req_kind)
            if cb_map:
                view["cb_links"] = {**(view.get("cb_links") or {}), **cb_map}
            embeds = crosslinks.build_react_cb_embeds(markdown, lambda lnk: self._embed_route(lnk, pipe_id), require_kind=req_kind)
            if embeds:
                view["cb_embeds"] = {**(view.get("cb_embeds") or {}), **embeds}

    @classmethod
    def _read_notebook(cls, path: Path, data_file: Path, key: str) -> dict:
        try:
            raw_text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return {"unreadable": True}
        return cls._read_notebook_text(raw_text, data_file, key)

    @staticmethod
    def _read_notebook_text(raw_text: str, data_file: Path, key: str) -> dict:
        """A notebook's cells, read from its JSON text and written to its data file, and what its page and the search read of it."""
        view: dict = {}
        try:
            page = notebook_page(jsonfile.loads(raw_text))
            cells = page["cells"]
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            view["unreadable"] = True
            return view  # not a notebook this page can read: its page says so
        view["cell_count"] = len(cells)
        # What the site's search reads of it: the markdown, which says what the notebook is about
        # (a picture pasted into a cell is a data URL, which is no word)
        markdown = [cell["src"] for cell in cells if cell["t"] == "md"]
        # Each link of its markdown that is no web address, once; a picture pasted into a cell (a data URL) is none
        # (of the files they name, only pictures are published with it, as the Sphinx site and a snapshot take them)
        view["links"] = [
            t for t in dict.fromkeys(t for text in markdown for t in link_targets(text))
            if relative_target(as_the_page_reads(t).lstrip("/"))
        ]
        words = "\n\n".join(markdown)
        words = re.sub(r"\(data:[^)]*\)", "()", words)[:SEARCH_TEXT_CHARS]
        if words.strip():
            view["search_text"] = words
        size = _script(data_file, f"notebook:{key}", page)
        if size > MAX_DATA_BYTES:
            data_file.unlink()
            view["too_large"] = size
            return view
        view["cells"] = True
        view["size"] = size
        return view

    def _model(self, record: dict, view: dict) -> None:
        versions = model_versions(record, view.get("snapshots") or [])
        if versions:
            view["versions"] = versions
        if view.get("trained_with"):
            # The record names an input as the pipeline does (yields, or KEY:yields of a dependency): the page asks by its ID
            deps = (self.records.get(record["pipeline"]) or {}).get("dependencies") or []
            owners = {d["key"]: d["id"] for d in deps if isinstance(d, dict) and _is_text(d.get("key")) and _is_text(d.get("id"))}

            def whole(name: str) -> str:
                owner, _, local = name.rpartition(":")
                return f"{owners.get(owner, owner) or record['pipeline']}:{local}"

            view["trained_with"] = {whole(name): seen for name, seen in view["trained_with"].items()}
        location = record.get("location") or {}
        path = location.get("resolved_path")
        if location.get("kind") == "file" and path and str(path).endswith(".json"):
            path = Path(path)
            if path.is_file() and path.stat().st_size < 20_000:
                view["model_file"] = path.read_text(encoding="utf-8", errors="replace")
