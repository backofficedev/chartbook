"""The build that writes a site: the writer's pages, and the files beside them.

A site is a pure function of an index and the files the index names. The
Sphinx writer (:mod:`chartbook.writers.sphinx`) renders the pages from the
records; this module copies the files themselves into the Sphinx tree —
charts, notebooks, notes, data downloads, the theme's own files and a
pipeline's own site pages — driven by the same index, and :func:`write_site`
puts the two together. Nothing here reads a manifest to decide what to copy:
the index says what the site has.
"""

from __future__ import annotations

import base64
import contextlib
import html
import json
import math
import os
import re
import shutil
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

from chartbook import jsonfile
from chartbook.config import stored_version_build, untrusted_source
from chartbook.incremental import OWN_FILE

#: Files of the theme that are not copied to the root of the Sphinx tree:
#: generated folders and pages the writer renders, and the theme's charts
#: listing, which goes under ``cb/``.
THEME_FILES_NOT_AT_ROOT = (
    "charts",
    "dataframes",
    "notebooks",
    "index.md",
    "pipelines.md",
    "dataframes.md",
    "tables.md",
    "claims.md",
    "models",
    "models.md",
    "files",
    "files.md",
    "diagnostics.md",
    "charts.md",
    "versions.md",
    "site",
)


def _slug(pipeline_id: str) -> str:
    return pipeline_id.replace("/", "--")


def copy_plan(
    index: dict,
    docs_build_dir: Path,
    enable_data_download: bool = False,
    skip: Iterable[str] = (),
    reused: Iterable[str] = (),
    with_notes: bool = True,
) -> list[tuple[Path, Path]]:
    """Where each file the index names goes under the Sphinx tree, as (source, destination) pairs.

    A chart's HTML goes to ``cb/download_chart/<slug>/<name>.html`` and to
    ``_static/<slug>/<name>.html`` (the page embeds the latter); a notebook
    to ``cb/notebooks/<slug>/<its file name>``; a note to ``cb/<name>.md``;
    and, when downloads are enabled, a dataframe that is one file to
    ``cb/download_dataframe/<slug>/<name>.parquet``, or the ending of its
    format (``<name>.csv.gz``; :func:`download_link`). A table, a query or
    a folder of parts has no file to offer. A files asset's preview image
    goes to ``_static/<slug>/files/<name>.<ending>``, where its page shows it.

    :param skip: Pipelines the build leaves out: nothing of theirs is copied.
    :param reused: Pipelines an incremental build keeps from an earlier one:
        their charts, notebooks and downloads stay as they are, but their
        notes are copied again, since the front page that lists them is
        written on every build and the tree is synced to what was written.
    :param with_notes: Whether notes are copied at all: the pipeline theme's
        front page lists them; a catalog has no page that does.
    """
    root = Path(docs_build_dir)
    skipped, kept = set(skip), set(reused)
    folders = _pipeline_folders(index)
    plan: list[tuple[Path, Path]] = []
    notebooks: dict = {}
    for record in index.get("records", []):
        kind = record.get("kind")
        if kind == "Notebook" and record.get("pipeline") not in skipped:
            # Copied and linked by its file name: two of one pipeline named alike would be one page, the second over the first
            written = (record.get("location") or {}).get("path") or ""
            key = (record.get("pipeline"), Path(written).stem.casefold())
            other = notebooks.setdefault(key, record["ref"]["name"])
            if written and other != record["ref"]["name"]:
                raise ValueError(
                    f"Notebooks {other!r} and {record['ref']['name']!r} of {record.get('pipeline')} have one file name, "
                    f"{Path(written).stem!r} (letter case aside, as on macOS and Windows), and the site gives each a page by its file name: "
                    f"one would replace the other. "
                    f"Rename one of the files."
                )
        if kind not in ("Chart", "Notebook", "Note", "Dataframe", "File", "Table") or record.get("pipeline") in skipped:
            continue
        if kind == "Note" and not with_notes:
            continue
        if kind != "Note" and record.get("pipeline") in kept:
            continue
        location = record.get("location") or {}
        source = location.get("resolved_path")
        if not source or location.get("kind") != "file":
            continue
        if not_built(record):
            continue  # write_not_built stands in for it
        slug, name = _slug(record["pipeline"]), record["ref"]["name"]
        if kind == "Table":
            shown = table_display_file(record, folders.get(record["pipeline"]))
            if shown is not None:
                plan.append((shown[0], root / shown[1]))
            continue
        if kind == "Chart":
            path = Path(source)
            suffix = path.suffix.lower()
            shown = TABLE_FILES.get(suffix)
            if shown is None:
                continue
            if not (untrusted_source() and suffix == ".svg"):  # of that one, the preview alone
                plan.append((path, root / "cb" / "download_chart" / slug / f"{name}{suffix}"))
                plan.append((path, root / "_static" / slug / f"{name}{suffix}"))
            preview = record.get("preview_path")
            folder = folders.get(record["pipeline"])
            if folder is not None and isinstance(preview, str) and preview:
                from chartbook.hashing import escapes

                p_path = Path(folder) / preview
                p_suffix = p_path.suffix.lower()
                if p_suffix in TABLE_FILES and p_path.is_file() and not (untrusted_source() and (p_suffix == ".svg" or escapes(p_path, Path(folder)) is not None)):
                    plan.append((p_path, root / "_static" / slug / f"{name}.preview{p_suffix}"))
        elif kind == "Notebook":
            plan.append((Path(source), root / "cb" / "notebooks" / slug / Path(source).name))
        elif kind == "Note":
            plan.append((Path(source), root / "cb" / f"{name}.md"))
        elif kind == "File":
            from chartbook import hashing
            from chartbook.files import listing_root, preview_of

            # Only where the files are: an absent folder's listing root would be its parent
            preview = (
                preview_of(record.get("files") or [], listing_root(source))
                if hashing.is_pattern(source) or Path(source).exists()
                else None
            )
            if preview is not None and preview["kind"] == "image":
                plan.append((preview["file"], root / thumbnail_path(record, preview)))
        elif enable_data_download and downloadable(record):
            plan.append((Path(source), root / "cb" / "download_dataframe" / slug / download_link(record)["download_file"]))
    return plan


#: A table's display file a site shows, by its ending: in a sandboxed frame, as a picture, or as a PDF in a frame
TABLE_FILES = {".html": "html", ".htm": "html", ".png": "image", ".jpg": "image", ".jpeg": "image",
               ".gif": "image", ".webp": "image", ".svg": "image", ".pdf": "pdf"}

#: The largest display file a table's embed copies into a site
MAX_TABLE_FILE_BYTES = 40 * 1024 * 1024


def table_display_file(record: dict, folder: Optional[Path] = None) -> Optional[tuple[Path, str, str]]:
    """A table's own file a Sphinx or MkDocs page draws it from: ``(source, where in the site, how it is shown)``.

    Its file (``path``), or its ``preview_path`` in the pipeline's *folder*,
    when it is one of :data:`TABLE_FILES` and is there: copied to
    ``_static/<slug>/tables/<name><ending>``, and shown as ``html``, ``image``
    or ``pdf``, as the React site's ``ExhibitFile`` does. A ``.tex`` table is
    drawn from its IR instead, and a structured one from its values. In a site
    laid out from a store, an ``.svg`` file is never copied (a picture's file
    can hold a script that runs in the site's origin when opened by its
    address), nor a preview outside the pipeline's folder; an ``.html`` one
    is copied with the frame policy first in it (:func:`copy_files`).
    """
    from chartbook.hashing import escapes

    location = record.get("location") or {}
    if location.get("kind") != "file":
        return None
    candidates = [location.get("resolved_path")]
    if folder is not None and isinstance(record.get("preview_path"), str):
        candidates.append(str(Path(folder) / record["preview_path"]))
    untrusted = untrusted_source()
    for found in candidates:
        if not isinstance(found, str) or not found:
            continue
        path = Path(found)
        shown = TABLE_FILES.get(path.suffix.lower())
        if shown is None or not path.is_file():
            continue
        if untrusted and (path.suffix.lower() == ".svg" or (folder is not None and found != candidates[0] and escapes(path, Path(folder)) is not None)):
            continue
        if path.stat().st_size > MAX_TABLE_FILE_BYTES:
            return None
        return path, f"_static/{_slug(record['pipeline'])}/tables/{record['ref']['name']}{path.suffix.lower()}", shown
    return None


def thumbnail_path(record: dict, preview: dict) -> str:
    """Where a files asset's preview image is copied, under the site's root, and its page shows it from."""
    from chartbook.files import extension

    return f"_static/{_slug(record['pipeline'])}/files/{record['ref']['name']}{extension(preview['path'])}"


def downloadable(record: dict) -> bool:
    """Whether a dataframe is one file the build copies for download: its page links it only then.

    A table, a query, a folder of parts and a glob have no one file to
    offer, and one not built has none yet.
    """
    location = record.get("location") or {}
    source = location.get("resolved_path")
    if location.get("kind") != "file" or not source or not_built(record):
        return False
    from chartbook import hashing

    # The file itself: a version laid out from the store without its data has the record and no file to copy
    return not hashing.is_pattern(source) and Path(source).is_file()


def download_link(record: dict) -> dict:
    """What a dataframe's page offers for download: the file's name in the site, and its format's.

    ``download_file`` is ``<name>`` with the ending of the file's format,
    its own when it has one (``rates.csv.gz``) and the format's first
    otherwise (``rates.parquet``); ``download_format`` is what the page
    calls it, ``Parquet`` or ``CSV``.
    """
    from chartbook import formats

    location = record.get("location") or {}
    source = location.get("resolved_path") or location.get("path") or ""
    format = formats.format_of(source, record.get("format"))
    ending = formats.ending_of(Path(source).name)
    if formats.format_of_name(Path(source).name) != format:
        ending = formats.ENDINGS[format][0]
    name = formats.NAMES[format]
    return {
        "download_file": f"{record['ref']['name']}{ending}",
        "download_format": name[0].upper() + name[1:],
    }


def copy_files(plan: Iterable[tuple[Path, Path]], folders: Iterable[Path] = ()) -> None:
    """Copy each file to where the plan says, making the folders on the way.

    An ``.html`` chart or table in a site laid out from a store is copied with
    the frame policy first in it (:mod:`chartbook.framepolicy`), and a chart
    that the policy leaves undrawn has a page in its place that says why
    (:func:`withheld_chart_page`); in the pipeline's own site, with the
    scripts, styles and pictures it loads from files beside it. A chart that
    ChartBook drew has Plotly put into it, in both (:func:`with_plotly_inside`).

    :param folders: The folders of the pipelines, which a script is taken from (:func:`scripts_beside`).
    """
    from chartbook import framepolicy

    folders, plan = list(folders), list(plan)
    # Each chart's preview picture, by its pipeline's folder in _static and its name
    previews = {
        (destination.parent.name, destination.stem.removesuffix(".preview")): source
        for source, destination in plan
        if destination.stem.endswith(".preview") and TABLE_FILES.get(destination.suffix.lower()) == "image"
    }
    for source, destination in plan:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if framepolicy.needs_policy(destination):
            # _static/<pipeline>/<chart>.html and cb/download_chart/<pipeline>/<chart>.html; a table's is in tables/
            is_chart = destination.parent.parent.name in ("_static", "download_chart")
            page = withheld_chart_page(source, previews.get((destination.parent.name, destination.stem))) if is_chart else None
            destination.write_bytes(framepolicy.with_policy(with_plotly_inside(Path(source).read_bytes()) if page is None else page.encode("utf-8")))
        elif destination.suffix.lower() in (".html", ".htm"):
            root = next((folder for folder in folders if Path(source).is_relative_to(folder)), None)
            scripts = scripts_beside(source, root)[0]
            if scripts or _names_files(source):
                # In the file: a page frames it, and Sphinx gives it alone as a download
                copy_with_scripts(source, destination, scripts, inside=True, root=root)
            else:
                destination.write_bytes(with_plotly_inside(Path(source).read_bytes()))
        else:
            shutil.copyfile(source, destination)


#: Where a page that ChartBook writes for a Plotly figure loads Plotly from, and by what it is known as ChartBook's (:func:`plotly_html`)
PLOTLY_ADDRESS = "https://cdn.plot.ly/plotly-4.3.1.min.js"
_LOADS_PLOTLY = "data-chartbook-plotly"


def plotly_script() -> Optional[Path]:
    """ChartBook's own copy of Plotly's script, which the React site's pages draw with; else the one of plotly.py, where that is installed; else None."""
    import importlib.util

    from chartbook.writers.react import shell_path

    places = [shell_path() / "vendor" / "plotly.min.js"]
    with contextlib.suppress(ImportError, ValueError):
        found = importlib.util.find_spec("plotly")
        places += [Path(folder) / "package_data" / "plotly.min.js" for folder in (found.submodule_search_locations if found is not None else None) or ()]
    return next((place for place in places if place.is_file()), None)


def waits_for_plotly(data: bytes) -> bool:
    """Whether an HTML file is the page of a chart that ChartBook drew, which loads Plotly from the web."""
    return _LOADS_PLOTLY.encode() in data and PLOTLY_ADDRESS.encode() in data


def with_plotly_inside(data: bytes) -> bytes:
    """The page of a chart that ChartBook drew with Plotly in it, for a site; any other page as it is.

    The page in the pipeline's folder loads Plotly from the web, or each would
    be five megabytes. A site's page needs no network, and the frame of a site
    made from a store lets none of its scripts ask for any (:mod:`chartbook.framepolicy`).
    """
    script = plotly_script() if waits_for_plotly(data) else None
    if script is None:
        return data
    # Its characters are said before the script, which would else be what a browser guesses them from
    return b'<meta charset="utf-8">\n<script>' + _as_an_element(script.read_bytes()) + b"</script>\n" + data


def _as_an_element(script: bytes) -> bytes:
    """A script as the text of an element: no text in it ends the element, for `<\\/script` is the same string in JavaScript."""
    return re.sub(rb"</(script)", rb"<\\/\1", script, flags=re.IGNORECASE)


#: Why a chart is not drawn in a site made from a store, as the React site says it (``web/src/exhibit.ts``), by what it is
WITHHELD = {
    "svg": "This chart is an SVG file, which can hold a script, so a site made from a store, or from a folder that is not trusted, does not show it.",
    "scripts": (
        "This chart is drawn by scripts that are not in its file, which a site made from a store, or from a folder that is not trusted, does not run. A file with "
        'its scripts in it is shown (from Plotly: write_html("x.html"); from Altair: chart.save("x.html", inline=True)).'
    ),
}
#: What comes after it, where the chart's preview is shown, and where there is none
PREVIEW_SHOWN = "Its preview_path is shown in its place."
NAME_A_PREVIEW = "Where the chart names a preview_path (a .png), that picture is shown in its place."


#: A script that sets formulas, and draws no chart: Plotly's write_html(include_mathjax="cdn") names it beside its own, which is in the file
_SETS_FORMULAS = re.compile(r"""(?<![\w-])src\s*=\s*["']?[^"'\s>]*mathjax""", re.IGNORECASE)
_SCRIPT_TAG = re.compile(r"<script\b[^>]{0,1000}>", re.IGNORECASE)


def withheld_chart_page(source: Path, preview: Optional[Path] = None) -> Optional[str]:
    """What a site made from a store shows for an ``.html`` chart whose scripts its frame does not run; None for one that it draws.

    The frame reaches nothing outside the file (:mod:`chartbook.framepolicy`),
    so a chart that takes its scripts from the web, or from a file beside it,
    is an empty box. Its *preview*, a picture, is shown under the words. The
    picture is in the page: a sandboxed frame loads no file.
    """
    import base64
    import html
    import mimetypes

    from chartbook.writers.react import draws_with_blocked_scripts

    text = Path(source).read_text(encoding="utf-8", errors="replace")
    lacks_plotly = waits_for_plotly(text.encode("utf-8", "replace")) and plotly_script() is None
    if not lacks_plotly and not draws_with_blocked_scripts(_SCRIPT_TAG.sub(lambda tag: "<script>" if _SETS_FORMULAS.search(tag[0]) else tag[0], text)):
        return None
    picture = ""
    if preview is not None and Path(preview).is_file():
        kind = mimetypes.guess_type(f"x{Path(preview).suffix.lower()}")[0] or "image/png"
        data = base64.b64encode(Path(preview).read_bytes()).decode("ascii")
        picture = f'<img alt="The chart\'s preview" style="max-width: 100%" src="data:{kind};base64,{data}">'
    said = html.escape(f"{WITHHELD['scripts']} {PREVIEW_SHOWN if picture else NAME_A_PREVIEW}", quote=False)
    return (
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8"></head>\n'
        '<body style="margin: 0; padding: 1em; background: #fff; color: #57606a; font: 14px/1.5 system-ui, sans-serif">'
        f"<p>{said}</p>{picture}</body></html>\n"
    )


#: How much of an HTML file is read for the scripts it loads: they are named before the figure they draw
_SCRIPTS_WITHIN = 512 * 1024
_SCRIPT_SRC = re.compile(r"""(?<![\w-])src\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.IGNORECASE)
#: What a ``<script src>`` tag says where its script runs once the page is read, or is a module
_WAITS = re.compile(rb"""\s(?:defer(?=[\s=>/])|type\s*=\s*["']?module\b)""", re.IGNORECASE)
#: Where the scripts of a site's charts are kept, beside the charts, each in a folder named by its hash
SCRIPTS_DIR = "scripts"


def scripts_and_plotly(html_file: Path) -> list:
    """:func:`scripts_named` and :func:`waits_for_plotly` of an HTML file, which is read once for both."""
    try:
        data = Path(html_file).read_bytes()
    except OSError:
        return [[], False]
    return [scripts_named(html_file, data), waits_for_plotly(data)]


def scripts_named(html_file: Path, data: Optional[bytes] = None) -> list:
    """The scripts an HTML file loads from files, each ``src`` as written: none of the web's, and none that is in the file itself.

    ``write_html(include_plotlyjs="directory")`` makes a chart that loads
    ``plotly.min.js`` from its own folder.

    :param data: Its bytes, where who asks has read them.
    """
    from chartbook.writers.react import _scripts_of

    try:
        if data is None:
            with open(html_file, "rb") as file:
                data = file.read(_SCRIPTS_WITHIN)
    except OSError:
        return []
    head = data[:_SCRIPTS_WITHIN].decode("utf-8", "replace")
    named = []
    for tag in _scripts_of(head)[0]:
        src = _SCRIPT_SRC.search(tag)
        written = next((part for part in src.groups() if part is not None), "") if src else ""
        if written.strip() and not re.match(r"\s*(?://|[a-z][a-z0-9+.-]*:)", written, re.IGNORECASE) and written not in named:
            named.append(written)
    return named


def scripts_beside(html_file: Path, root: Optional[Path] = None, named: Optional[list] = None) -> tuple[dict, list]:
    """The files of the scripts an HTML file loads (:func:`scripts_named`), by each as written, and those that are not there.

    One is taken from the pipeline's folder, *root*, or from the file's own
    (which may be on another disk, by a link), and by where it really is: a
    ``../../elsewhere/x.js``, or a link to one, would put a file in the site
    that the pipeline does not have. It is as one that is not there.
    """
    import html
    from urllib.parse import unquote

    inside = [os.path.realpath(folder) for folder in (Path(html_file).parent, root) if folder is not None]
    found, missing = {}, []
    for written in scripts_named(html_file) if named is None else named:
        plain = unquote(re.split(r"[?#]", html.unescape(written).strip())[0])
        path = Path(html_file).parent / plain
        try:
            there = Path(plain).suffix.lower() in (".js", ".mjs", ".cjs") and not plain.startswith(("/", "\\")) and path.is_file()
            there = there and any(Path(os.path.realpath(path)).is_relative_to(folder) for folder in inside)
        except (OSError, ValueError):
            there = False
        if there:
            found[written] = path
        else:
            missing.append(written)
    return found, missing


#: An HTML file larger than this holds its pictures itself, and is not read for the files it names
_PAGE_WITHIN = 8 * 1024 * 1024
#: What of a file beside an exhibit goes into its copy, by its ending: a report's styles, pictures and fonts
_SHOWN_IN_A_PAGE = {
    ".css": "text/css", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml",
    ".webp": "image/webp", ".avif": "image/avif", ".ico": "image/x-icon", ".bmp": "image/bmp", ".woff": "font/woff", ".woff2": "font/woff2",
    ".ttf": "font/ttf", ".otf": "font/otf", ".eot": "application/vnd.ms-fontobject", ".mp4": "video/mp4", ".webm": "video/webm", ".mp3": "audio/mpeg", ".wav": "audio/wav",
}
#: A comment or a script, whose text is no part of the page; a style; or the tag of an element that may name a file to show
_PARTS_OF_A_PAGE = re.compile(
    r"""<!--.*?(?:-->|\Z)|<script\b.*?(?:</script\s*>|\Z)|(?P<style><style\b[^>]*>)(?P<css>.*?)(?=</style|\Z)"""
    r"""|<(?:link|img|image|source|input|video|audio|body|td|table)\b(?:[^>"']|"[^"]*"|'[^']*')*>""",
    re.IGNORECASE | re.DOTALL,
)
_NAMES_A_FILE = re.compile(r"""(?P<name>(?<![\w-])(?:src|srcset|href|poster|background))(?P<is>\s*=\s*)(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s"'>]+))""", re.IGNORECASE)
_NAMED_IN_CSS = re.compile(r"""/\*.*?(?:\*/|\Z)|url\(\s*(?:"([^"]*)"|'([^']*)'|([^"')\s]*))\s*\)|(@import\s+)(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE | re.DOTALL)


class _FilesOfAPage:
    """The styles, pictures and fonts that an HTML file names as files beside it, and the file with them in it.

    Quarto and R Markdown write a report as ``report.html`` and a folder,
    ``report_files/``. A site has a copy of the page alone, under another
    name, in a frame that loads no file from the disk: so what it names goes
    into the copy. A file is taken as a script is (:func:`scripts_beside`):
    from the pipeline's folder or the page's own, by where it really is.
    """

    def __init__(self, html_file: Path, root: Optional[Path]):
        self.page = Path(html_file)
        self.inside = [os.path.realpath(folder) for folder in (self.page.parent, root) if folder is not None]
        #: The files that are there, and what is named and is not
        self.found: list = []
        self.missing: list = []
        self._reading: list = []

    def with_files(self, text: str) -> str:
        """The page's text, with each file it names in the place of its name."""
        if re.search(r"<base\b", text, re.IGNORECASE):
            return text  # its addresses are from another place

        def part(found) -> str:
            if found["css"] is not None:
                return found["style"] + self._css(found["css"], self.page.parent)
            tag = found[0]
            if tag[:4] == "<!--" or tag[:7].lower() == "<script":
                return tag
            name = re.match(r"<(\w+)", tag)[1].lower()
            if name == "link" and not re.search(r"""rel\s*=\s*["']?[^"'>]*stylesheet""", tag, re.IGNORECASE):
                return tag  # to another page, or a hint to load what is named again
            return _NAMES_A_FILE.sub(lambda said: self._said(said, name), tag)

        return _PARTS_OF_A_PAGE.sub(part, text)

    def _said(self, said, element: str) -> str:
        written = next(said[kind] for kind in ("double", "single", "bare") if said[kind] is not None)
        attribute = said["name"].lower()
        if attribute == "href" and element not in ("link", "image"):
            return said[0]
        if attribute == "srcset":
            ways = [way.split() for way in written.split(",") if way.strip()]
            if any(way[0].lower().startswith("data:") for way in ways):
                return said[0]
            given = [" ".join([self._address(way[0], self.page.parent) or way[0], *way[1:]]) for way in ways]
            return f'{said["name"]}{said["is"]}"{", ".join(given)}"'
        address = self._address(written, self.page.parent)
        return said[0] if address is None else f'{said["name"]}{said["is"]}"{address}"'

    def _css(self, css: str, folder: Path) -> str:
        def named(found) -> str:
            written = next((part for part in (*found.groups()[:3], *found.groups()[4:]) if part), "")
            address = self._address(written, folder) if written else None
            return found[0] if address is None else f'{found[4] or ""}url("{address}")'

        return _NAMED_IN_CSS.sub(named, css)

    def _address(self, written: str, folder: Path) -> Optional[str]:
        """A file as an address that holds it; None for one of the web's, one that is not there, and a place in the page."""
        from urllib.parse import unquote

        said = html.unescape(written).strip()
        if not said or said[0] == "#" or re.match(r"//|[a-z][a-z0-9+.-]*:", said, re.IGNORECASE):
            return None
        plain, _, part = said.partition("#")
        plain = unquote(plain.split("?")[0])
        path = folder / plain
        kind = _SHOWN_IN_A_PAGE.get(Path(plain).suffix.lower())
        try:
            there = kind is not None and not plain.startswith(("/", "\\")) and path.is_file()
            there = there and any(Path(os.path.realpath(path)).is_relative_to(inside) for inside in self.inside)
        except (OSError, ValueError):
            there = False
        if not there:
            if written not in self.missing:
                self.missing.append(written)
            return None
        if path not in self.found:
            self.found.append(path)
        if path in self._reading:
            return None  # a style that imports itself
        data = path.read_bytes()
        if kind == "text/css":
            self._reading.append(path)
            data = self._css(data.decode("utf-8", "replace"), path.parent).encode("utf-8")
            self._reading.pop()
        return f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}" + (f"#{part}" if part else "")


def files_beside(html_file: Path, root: Optional[Path] = None) -> tuple[list, list]:
    """The styles, pictures and fonts that an HTML file shows from files beside it, with those its styles name, and the names of those that are not there."""
    if not _names_files(html_file):
        return [], []
    page = _FilesOfAPage(html_file, root)
    page.with_files(Path(html_file).read_bytes().decode("utf-8", "surrogateescape"))
    return page.found, page.missing


def _names_files(html_file: Path) -> bool:
    """Whether an HTML file shows anything from another file: asked once of each, until it changes."""
    try:
        stat = Path(html_file).stat()
        return stat.st_size <= _PAGE_WITHIN and _names_files_of(str(html_file), stat.st_size, stat.st_mtime_ns)
    except OSError:
        return False


@lru_cache(maxsize=4096)
def _names_files_of(html_file: str, *_stamp) -> bool:
    data = Path(html_file).read_bytes()
    if not _may_name_a_file(data):
        return False
    page = _FilesOfAPage(Path(html_file), None)
    page.with_files(data.decode("utf-8", "surrogateescape"))
    return bool(page.found or page.missing)


def _may_name_a_file(data: bytes) -> bool:
    """Whether an HTML file, its scripts and comments left out, has any word that a name of a file comes after.

    Asked before the page is read tag by tag: a chart is megabytes of script,
    and a table as many of cells, and sixty of them took ten seconds of each build.
    """
    text = data.lower()
    outside, at, places = [], 0, {b"<script": -1, b"<!--": -1}
    while True:
        for sign, place in places.items():
            if place is not None and place < at:  # looked for again only once it is passed: many comments and no script
                places[sign] = found if (found := text.find(sign, at)) >= 0 else None
        begins = min((place for place in places.values() if place is not None), default=None)
        ends = -1 if begins is None else text.find(b"</script" if begins == places[b"<script"] else b"-->", begins)
        if ends < 0:
            outside.append(text[at:])
            break
        outside.append(text[at:begins])
        at = ends + 3
    rest = b" ".join(outside)
    return any(word in rest for word in (b"src", b"poster", b"<link", b"<image", b"url(", b"@import")) or re.search(rb"background\s*=", rest) is not None


def script_copy(script: Path) -> str:
    """Where a script goes, beside the charts of a site that load it: two charts with one script share the copy."""
    import hashlib

    return f"{SCRIPTS_DIR}/{hashlib.sha256(Path(script).read_bytes()).hexdigest()[:12]}/{_plain_path(Path(script).name)}"


def copy_with_scripts(source: Path, destination: Path, scripts: dict, copies: Optional[dict] = None, inside: bool = False, root: Optional[Path] = None) -> None:
    """Copy an HTML file with the *scripts* it loads from files beside it (:func:`scripts_beside`), which the copy names where they went.

    The other files that it shows (:func:`files_beside`) go into the copy.

    :param copies: Where each goes (:func:`script_copy`), when the caller knows.
    :param inside: Put each in the copy itself: where a site is opened from the disk, a sandboxed frame loads no file. As
        the text of its element; one that waits for the page (``defer``), or is a module, as an address that holds it, since a
        browser runs the text of an element at once, and as no module.
    """
    data = Path(source).read_bytes()
    if _names_files(source):
        data = _FilesOfAPage(source, root).with_files(data.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")
    head, rest = data[:_SCRIPTS_WITHIN], data[_SCRIPTS_WITHIN:]
    for written, script in scripts.items():
        if inside:
            tag = re.compile(rb"<script\b[^>]*?(?<![\w-])src\s*=\s*([\"']?)" + re.escape(written.encode("utf-8")) + rb"(?=[\"'\s>])\1[^>]*>", re.IGNORECASE)
            content = Path(script).read_bytes()

            def put(found, content=content, address=written.encode("utf-8")):
                if _WAITS.search(found[0].replace(address, b"")):
                    return re.sub(
                        rb"""(\ssrc\s*=\s*)(?:"[^"]*"|'[^']*'|[^\s>]+)""",
                        lambda src: src[1] + b'"data:text/javascript;base64,' + base64.b64encode(content) + b'"', found[0], count=1, flags=re.IGNORECASE,
                    )
                return b"<script>" + _as_an_element(content)

            head = tag.sub(put, head)
            continue
        copy = copies[written] if copies is not None else script_copy(script)
        target = Path(destination).parent / copy
        if not target.is_file() or target.stat().st_size != Path(script).stat().st_size:  # part of one: a build was stopped
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(script, target)
        named = re.compile(rb"(<script\b[^>]*?(?<![\w-])src\s*=\s*[\"']?)" + re.escape(written.encode("utf-8")) + rb"(?=[\"'\s>])", re.IGNORECASE)
        head = named.sub(lambda found, copy=copy: found[1] + copy.encode("ascii"), head)
    Path(destination).write_bytes(head + rest)


#: What a chart, notebook or dataframe that is not built yet shows in its
#: place, with its declared path and the command marked up for where it is shown
NOT_BUILT = (
    "Not built yet. This is {path}, which the pipeline's build makes: "
    "{command} runs the build and renders the site again."
)

#: The same in a version's site, built from the store: the version is as it
#: was made, and nothing builds it now
NOT_BUILT_IN_VERSION = "Not built in this version. This is {path}, which was not built when this version was made."


def not_built(record: dict) -> bool:
    """Whether a record is of a declared file that is not there: not built yet.

    A file that is there and could not be read has no hash either, and is
    not this: copying it fails, and says why.
    """
    from chartbook import hashing

    location = record.get("location") or {}
    # A table or query a version shows from its index has a definition_hash and no file laid out
    if location.get("kind") != "file" or "content_hash" in record or "definition_hash" in record or not location.get("resolved_path"):
        return False
    found = hashing.find_files(location["resolved_path"])
    return found is None or not found.files


def not_built_text(path: str, command: str) -> str:
    """What stands in for an output that is not built, with *path* and *command* already marked up."""
    if stored_version_build():  # not any folder that is not trusted: a clone just made is one, and is built with that command
        return NOT_BUILT_IN_VERSION.format(path=path)
    return NOT_BUILT.format(path=path, command=command)


def write_not_built(index: dict, docs_build_dir: Path, skip: Iterable[str] = ()) -> None:
    """Put a short file saying "not built yet" where each unbuilt chart and notebook would go.

    A pipeline that has built nothing yet is rendered all the same (see
    ``build_docs.generate_docs``), and its pages link to its charts and
    notebooks: each link then goes to this, rather than nowhere. The
    index has the record and no hash, so its provenance panel says "not
    built" too.
    """
    import html

    root = Path(docs_build_dir)
    skipped = set(skip)
    for record in index.get("records", []):
        kind = record.get("kind")
        if kind not in ("Chart", "Notebook") or record.get("pipeline") in skipped:
            continue
        location = record.get("location") or {}
        if not location.get("path") or not not_built(record):
            continue
        slug, name = _slug(record["pipeline"]), record["ref"]["name"]
        if kind == "Chart":
            text = not_built_text(
                path=f"<code>{html.escape(location['path'])}</code>", command="<code>chartbook run</code>"
            )
            page = f'<!DOCTYPE html>\n<html><head><meta charset="utf-8"></head><body><p>{text}</p></body></html>\n'
            suffix = Path(location["path"]).suffix.lower()
            # Both places copy_plan would put an HTML chart: the full-screen link, and what the page embeds
            if suffix in ("", ".html", ".htm"):
                out_ext = suffix or ".html"
                for destination in (
                    root / "cb" / "download_chart" / slug / f"{name}{out_ext}",
                    root / "_static" / slug / f"{name}{out_ext}",
                ):
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_text(page, encoding="utf-8", newline="\n")
        else:
            title = " ".join(str(record.get("name", name)).split())
            # One code span on one line, whatever the manifest wrote
            path = " ".join(location["path"].replace("`", "'").split())
            notebook = {
                "cells": [
                    {
                        "cell_type": "markdown",
                        "metadata": {},
                        "source": [
                            f"# {title}\n",
                            "\n",
                            not_built_text(path=f"`{path}`", command="`chartbook run`") + "\n",
                        ],
                    }
                ],
                "metadata": {},
                "nbformat": 4,
                "nbformat_minor": 4,
            }
            destination = root / "cb" / "notebooks" / slug / Path(location["path"]).name
            destination.parent.mkdir(parents=True, exist_ok=True)
            _write_notebook(notebook, destination)


def _read_notebook(copied: Path, record: dict) -> dict:
    """A copied notebook's JSON, refused in one line that names the notebook where it is no Jupyter notebook.

    A file that is not notebook JSON (a jupytext ``.ipynb.py``, a JSON list) ended the build with
    ``Expecting value: line 1 column 1`` or a traceback, naming no file. The copy of one from
    before nbformat 4 is written again as the site tools read it (:func:`chartbook.utils.current_notebook`).
    """
    from chartbook.utils import current_notebook

    def refused(why: str) -> ValueError:
        named = (record.get("location") or {}).get("path") or copied.name
        return ValueError(
            f"{named} ([notebooks.{record.get('ref', {}).get('name', copied.stem)}] of {record.get('pipeline')}) is not a "
            f"Jupyter notebook ({why}). A notebook's path names its .ipynb file, as Jupyter saves it; a jupytext "
            f"script is converted first (jupytext --to ipynb)."
        )

    try:
        with open(copied, "r", encoding="utf-8") as file:
            written = jsonfile.load(file)
    except UnicodeDecodeError:
        raise refused("not UTF-8 text") from None
    except ValueError as error:
        raise refused(f"not JSON: {error}") from None
    notebook = current_notebook(written)
    if not isinstance(notebook, dict) or not isinstance(notebook.get("cells", []), list) or not all(
        isinstance(cell, dict) for cell in notebook.get("cells", [])
    ):
        raise refused("JSON, with no list of cells")
    if notebook is not written:  # an old one, which the notebook plugin of MkDocs stopped the whole build at
        _write_notebook(notebook, copied)
    return notebook


def _write_notebook(notebook: dict, copied: Path) -> None:
    """Write the copy of a notebook, each letter as itself; or as its escape, where the text holds half of a character, which no file takes."""
    text = json.dumps(notebook, indent=1, ensure_ascii=False, allow_nan=True)
    try:
        content = text.encode("utf-8")
    except UnicodeEncodeError:
        content = json.dumps(notebook, indent=1, allow_nan=True).encode("utf-8")
    copied.write_bytes(content + b"\n")


def _whole_notebook(copied: Path) -> Optional[dict]:
    """A copied notebook with all of its cells, as nbformat 4 has them; None for a file that is no notebook. :func:`read_notebook` keeps its text alone."""
    from chartbook.utils import current_notebook

    try:
        notebook = current_notebook(jsonfile.loads(Path(copied).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    cells = notebook.get("cells") if isinstance(notebook, dict) else None
    return notebook if isinstance(cells, list) and all(isinstance(cell, dict) for cell in cells) else None


def ensure_notebook_titles(index: dict, docs_build_dir: Path, skip: Iterable[str] = ()) -> None:
    """Give each copied notebook a title cell if its first cell is not a heading.

    Sphinx needs a title for every document, and skips one without saying
    so. The title is the notebook's ``name``, or its key.
    """
    root = Path(docs_build_dir)
    skipped = set(skip)
    for record in index.get("records", []):
        if record.get("kind") != "Notebook" or record.get("pipeline") in skipped:
            continue
        location = record.get("location") or {}
        if not location.get("path"):
            continue
        copied = root / "cb" / "notebooks" / _slug(record["pipeline"]) / Path(location["path"]).name
        if not copied.exists():
            continue
        notebook = _read_notebook(copied, record)
        cells = notebook.get("cells", [])
        if cells and cells[0].get("cell_type") == "markdown":
            if "".join(cells[0].get("source", [])).lstrip().startswith("#"):
                continue
        title = record.get("name", record["ref"]["name"])
        notebook.setdefault("cells", []).insert(
            0, {"cell_type": "markdown", "metadata": {}, "source": [f"# {title}\n"]}
        )
        _write_notebook(notebook, copied)


#: The MIME type Plotly saves a figure under in a notebook's output, when the renderer writes no HTML
PLOTLY_MIME = "application/vnd.plotly.v1+json"


def plotly_html(figure: dict, element_id: str) -> str:
    """HTML that draws a Plotly figure saved as JSON: an element, and a script that loads Plotly once and draws.

    Plotly is loaded from its CDN, at the version plotly.py bundles, as
    Plotly's own HTML files load it, once a page. Where the page has an AMD
    loader (the Sphinx themes load require.js), Plotly is asked of it, as
    Plotly's own connected renderer does: plotly.js 2 (plotly.py 5) defines
    itself as a module there, and a plain script would leave no
    ``window.Plotly``. Animation frames are added as Plotly's ``to_html``
    adds them. The figure is written into the script as JSON with every
    ``<`` escaped, so no text in it (a trace's name, a title) can end the
    script.
    """
    def as_script(value) -> str:
        return json.dumps(value, ensure_ascii=False, allow_nan=True).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")

    layout = figure.get("layout") if isinstance(figure.get("layout"), dict) else {}
    height = layout.get("height")
    if not (isinstance(height, (int, float)) and not isinstance(height, bool) and math.isfinite(height) and 0 < height < 100_000):
        height = 450
    # Without Plotly's button that uploads the chart, with its data, to its servers, unless the figure asks for it
    config = {"responsive": True, "showSendToCloud": False, **(figure.get("config") if isinstance(figure.get("config"), dict) else {})}
    frames = figure.get("frames") if isinstance(figure.get("frames"), list) else []
    source = PLOTLY_ADDRESS
    then = f".then(function () {{ return Plotly.addFrames({as_script(element_id)}, {as_script(frames)}); }})" if frames else ""
    return (
        f'<div id="{element_id}" class="plotly-graph-div" style="height:{int(height)}px; width:100%;"></div>\n'
        "<script>(function () {\n"
        "  window.PlotlyConfig = window.PlotlyConfig || {MathJaxConfig: 'local'};\n"
        f"  var draw = function () {{ Plotly.newPlot({as_script(element_id)}, {as_script(figure.get('data') or [])}, "
        f"{as_script(layout)}, {as_script(config)}){then}; }};\n"
        "  if (window.Plotly) { draw(); return; }\n"
        "  if (typeof define === 'function' && define.amd && typeof require === 'function') {\n"
        f"    require([{as_script(source)}], function (Plotly) {{ window.Plotly = window.Plotly || Plotly; draw(); }});\n"
        "    return;\n"
        "  }\n"
        f"  var loading = document.querySelector('script[{_LOADS_PLOTLY}]');\n"
        "  if (!loading) {\n"
        "    loading = document.createElement('script');\n"
        f"    loading.src = {as_script(source)};\n"
        f"    loading.setAttribute('{_LOADS_PLOTLY}', '');\n"
        "    document.head.appendChild(loading);\n"
        "  }\n"
        "  loading.addEventListener('load', draw);\n"
        "})();</script>\n"
    )


def draw_plotly_outputs(notebook: dict, name: str) -> int:
    """Give each Plotly figure a notebook saved as JSON alone an HTML form that draws it; how many were given one.

    myst-nb (Sphinx) and mkdocs-jupyter (MkDocs) render no
    ``application/vnd.plotly.v1+json`` output, and leave it out of the page
    without a word: a notebook run with Plotly's default renderer outside
    Jupyter (``nbconvert --execute``, ``doit``) saves only that, and its
    page showed none of its figures. An output that has HTML already is left
    as it is. *name* makes each figure's element id its own on the page.
    """
    import hashlib

    given = 0
    cells = notebook.get("cells") if isinstance(notebook, dict) else None
    for c, cell in enumerate(cells if isinstance(cells, list) else []):
        outputs = cell.get("outputs") if isinstance(cell, dict) else None
        for o, output in enumerate(outputs if isinstance(outputs, list) else []):
            data = output.get("data") if isinstance(output, dict) else None
            figure = data.get(PLOTLY_MIME) if isinstance(data, dict) else None
            if "text/html" in (data or {}) or not (isinstance(figure, dict) and isinstance(figure.get("data", []), list)):
                continue
            element = "chartbook-plotly-" + hashlib.sha256(f"{name}:{c}:{o}".encode("utf-8")).hexdigest()[:12]
            data["text/html"] = plotly_html(data[PLOTLY_MIME], element)
            given += 1
    return given


#: A thematic break (a horizontal rule) in Markdown: three or more of one of - * _, spaces allowed between.
_RULE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*\Z")
#: A line that opens or closes a fenced code block.
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _edge_rules(lines: list) -> list:
    """The rules of a Markdown text at its start and its end: the runs of rules and blank lines there.

    A ``---`` under a line of text is that line's heading underline, and a
    rule inside a code block left open is code: neither is one.
    """
    plain = [line.rstrip("\r") for line in lines]
    rules = []
    for i, line in enumerate(plain):  # from the start
        if not line.strip():
            continue
        if not _RULE.match(line):
            break
        rules.append(i)
    fences = 0
    for line in plain:
        fences += bool(_FENCE.match(line))
    if fences % 2:
        return rules  # its end is inside a code block
    for i in range(len(plain) - 1, -1, -1):  # from the end
        line = plain[i]
        if not line.strip():
            continue
        underline = line.strip().startswith("-") and i > 0 and plain[i - 1].strip() and not _RULE.match(plain[i - 1])
        if not _RULE.match(line) or underline:
            break
        rules.append(i)
    return sorted(set(rules))


def name_the_language(notebook: dict) -> int:
    """Say that a notebook which names no language is in Python; 1 where that was added.

    ``jupytext --to ipynb`` writes none for a script with no header. myst-nb then showed its code
    with no colours, and said ``No source code lexer found`` once for each cell.
    """
    metadata = notebook.setdefault("metadata", {}) if isinstance(notebook, dict) else None
    if not isinstance(metadata, dict) or metadata.get("language_info") or metadata.get("kernelspec"):
        return 0
    jupytext = metadata.get("jupytext")
    language = jupytext.get("main_language") if isinstance(jupytext, dict) else None
    metadata["language_info"] = {"name": language if isinstance(language, str) and language else "python"}
    return 1


def edge_rules_as_html(notebook: dict) -> int:
    """Write the horizontal rules at the start and the end of a Markdown output as ``<hr>``; how many were written so.

    docutils keeps no rule (a *transition*) at the start or the end of what
    holds it. With myst-nb 1.2 and docutils 0.20, one at the end of a
    Markdown output stopped the whole Sphinx build (``KeyError:
    'mime_type'``), and one at its start too (an ``AssertionError`` in
    docutils): a notebook that displayed ``Markdown("...\n\n---")`` had no
    page. As HTML, the rule is drawn the same and moved by nobody. Each
    ``<hr>`` is followed by a blank line: a line starting ``<hr`` begins an
    HTML block, which would hold the text after it as HTML up to the next
    blank line.
    """
    written = 0
    cells = notebook.get("cells") if isinstance(notebook, dict) else None
    for cell in cells if isinstance(cells, list) else []:
        outputs = cell.get("outputs") if isinstance(cell, dict) else None
        for output in outputs if isinstance(outputs, list) else []:
            data = output.get("data") if isinstance(output, dict) else None
            text = data.get("text/markdown") if isinstance(data, dict) else None
            if isinstance(text, list) and all(isinstance(t, str) for t in text):
                text = "".join(text)
            if not isinstance(text, str):
                continue
            lines = text.split("\n")
            rules = _edge_rules(lines)
            if not rules:
                continue
            for i in rules:
                lines[i] = "<hr>\n"
            data["text/markdown"] = "\n".join(lines)
            written += len(rules)
    return written


def _settled(text: str) -> str:
    """Text printed to a terminal as it stands there at the end: a carriage return goes back to the start of its line,
    and what is printed after it is over what was there."""
    if "\r" not in text:
        return text
    lines = []
    for line in re.sub(r"\r+\n", "\n", text).split("\n"):
        shown = ""
        for part in reversed(line.split("\r")):  # from the last, each earlier one only where it reaches further
            shown += part[len(shown):]
        lines.append(shown)
    return "\n".join(lines)


def settled_streams(outputs: list) -> list:
    """A cell's outputs with its printed text as Jupyter shows it: each progress bar once, as it ended.

    A bar is drawn by a carriage return and the whole line again, in one output or in one for each step, so streams
    of one name that follow each other are one. A page showed every step of it, one after another.
    """
    shown: list = []
    for output in outputs:
        if isinstance(output, dict) and output.get("output_type") == "stream":
            text = output.get("text", "")
            text = "".join(str(part) for part in text) if isinstance(text, list) else str(text)
            before = shown[-1] if shown else None
            if isinstance(before, dict) and before.get("output_type") == "stream" and before.get("name") == output.get("name"):
                before["text"].append(text)
                continue
            output = {**output, "text": [text]}
        shown.append(output)
    for output in shown:
        if isinstance(output, dict) and output.get("output_type") == "stream":
            output["text"] = _settled("".join(output["text"]))
    return shown


def settle_progress_bars(notebook: dict) -> int:
    """Give each cell of a notebook that printed over its own lines the text as it ended (:func:`settled_streams`); how many cells were changed."""
    changed = 0
    cells = notebook.get("cells") if isinstance(notebook, dict) else None
    for cell in cells if isinstance(cells, list) else []:
        outputs = cell.get("outputs") if isinstance(cell, dict) else None
        if not isinstance(outputs, list):
            continue
        printed = [o.get("text") for o in outputs if isinstance(o, dict) and o.get("output_type") == "stream"]
        if any("\r" in str(part) for text in printed for part in (text if isinstance(text, list) else [text])):
            cell["outputs"] = settled_streams(outputs)
            changed += 1
    return changed


#: What a notebook's markdown may show as a picture from the pipeline's folder; an SVG, which can
#: hold a script, not in a site laid out from a store
PICTURES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"})

#: The most of a notebook read for the pictures its markdown names
_NOTEBOOK_READ_LIMIT = 64 * 1024 * 1024


def markdown_cells(notebook: dict) -> list:
    """The text of each markdown cell of a notebook, with its index among the cells."""
    found = []
    cells = notebook.get("cells") if isinstance(notebook, dict) else None
    for number, cell in enumerate(cells if isinstance(cells, list) else []):
        if not isinstance(cell, dict) or cell.get("cell_type") != "markdown":
            continue
        source = cell.get("source", "")
        text = "".join(part for part in source if isinstance(part, str)) if isinstance(source, list) else source
        if isinstance(text, str) and text:
            found.append((number, text))
    return found


def notebook_pictures(notebook: dict, notebook_path: Path, root: Path, untrusted: bool = False) -> dict:
    """The pictures a notebook's markdown names by a path relative to it, inside the pipeline's folder.

    ``![Figure 4](../assets/figure_4.png)`` in ``_output/summary.ipynb``
    names ``assets/figure_4.png``. Each is given by the link as written,
    with its path in *root* (``/``-separated). Left out: a web link or an
    absolute path, a file outside *root* (through a link too), a hidden one,
    one that is not there, and anything that is not a picture
    (:data:`PICTURES`; no SVG when *untrusted*).
    """
    return markdown_pictures([text for _, text in markdown_cells(notebook)], notebook_path, root, untrusted)


def markdown_pictures(texts: Iterable[str], path: Path, root: Path, untrusted: bool = False) -> dict:
    """The pictures markdown read from *path* names by a path relative to it, inside *root*: :func:`notebook_pictures`, for any markdown."""

    from chartbook.writers.react import as_the_page_reads, link_targets, relative_target

    allowed = PICTURES - {".svg"} if untrusted else PICTURES
    try:
        real_root = Path(os.path.realpath(root))
        folder = Path(os.path.relpath(Path(path).parent, root))
    except (OSError, ValueError):
        return {}
    found = {}
    for text in texts:
        for written in link_targets(text):
            split = relative_target(as_the_page_reads(written))
            if split is None:
                continue
            relative = Path(os.path.normpath(folder / split[0]))
            if relative.is_absolute() or relative.parts[:1] == ("..",) or not relative.parts or relative.parts == (".",):
                continue
            if relative.suffix.lower() not in allowed or any(part.startswith(".") for part in relative.parts):
                continue
            source = Path(root) / relative
            try:
                if not source.is_file() or not Path(os.path.realpath(source)).is_relative_to(real_root):
                    continue
            except OSError:
                continue
            found[written] = relative.as_posix()
    return found


def read_notebook(path: Path) -> Optional[dict]:
    """A notebook's markdown cells, as a notebook, or None for a file that is not one, or is too large to read for its pictures.

    Only the markdown is kept, and the last one read is remembered by its
    size and time, so that a snapshot, which asks twice, reads it once.
    """
    from chartbook.utils import current_notebook

    try:
        stat = Path(path).stat()
    except OSError:
        return None
    if stat.st_size > _NOTEBOOK_READ_LIMIT:
        return None
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if _last_read.get("key") == key:
        return _last_read["notebook"]
    try:
        notebook = current_notebook(jsonfile.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(notebook, dict):
        return None
    cells = notebook.get("cells") if isinstance(notebook.get("cells"), list) else []
    kept = {"cells": [c if isinstance(c, dict) and c.get("cell_type") == "markdown" else {} for c in cells]}
    _last_read.update(key=key, notebook=kept)
    return kept


_last_read: dict = {}


def _rewritten(text: str, moved: dict) -> str:
    """Markdown with each link as written that *moved* names put where it went: at the very places the links were found (:func:`~chartbook.writers.react.link_spans`), never in code."""
    from chartbook.writers.react import link_spans

    for start, end, written in sorted(link_spans(text), reverse=True):
        if written in moved:
            text = text[:start] + moved[written] + text[end:]
    return text


#: Where a notebook's pictures are copied, beside the notebook in the site
NOTEBOOK_FILES_DIR = "_files"


def _plain_path(relative: str) -> str:
    """*relative* with each part a plain name: a space, ``%`` or a letter past ASCII made ``_``, and a
    short hash of the part as written so two names never meet. Sphinx reads a link's ``%20`` or ``ü``
    percent-encoded and finds no file by that name; a plain name it finds."""
    import hashlib
    import re

    parts = []
    for part in relative.split("/"):
        plain = re.sub(r"[^A-Za-z0-9._-]", "_", part)
        if plain != part:
            stem, dot, suffix = plain.rpartition(".") if "." in plain.lstrip(".") else (plain, "", "")
            digest = hashlib.sha1(part.encode("utf-8")).hexdigest()[:8]
            plain = f"{stem}-{digest}{dot}{suffix}" if dot else f"{plain}-{digest}"
        parts.append(plain)
    return "/".join(parts)


def _copy_pictures(pictures: dict, copied: Path, root: Path, size_threshold: float, under: str = NOTEBOOK_FILES_DIR) -> dict:
    """Copy each picture to ``_files/<its path in root>`` beside *copied* (*under* names the folder), each part a plain name; the links as written, to what they are now."""
    moved = {}
    for written, relative in pictures.items():
        plain = _plain_path(relative)
        target = copied.parent / under / plain
        try:
            if (Path(root) / relative).stat().st_size > size_threshold * 1024 * 1024:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(root) / relative, target)
        except OSError:
            continue
        moved[written] = f"{under}/{plain}"
    return moved


def _pipeline_folders(index: dict) -> dict:
    """Each pipeline's folder, by its ID: of a pipeline on disk, not one shown from a store."""
    return {
        record["id"]: Path(record["location"]["value"])
        for record in index.get("records", [])
        if record.get("kind") == "Pipeline"
        and (record.get("location") or {}).get("kind") != "store"
        and (record.get("location") or {}).get("value")
    }


def copy_note_pictures(index: dict, docs_build_dir: Path, skip: Iterable[str] = (), size_threshold: float = 50, writer=None) -> None:
    """Copy the pictures each copied note names from the pipeline's folder beside it, and point its links there.

    A note is copied to ``cb/<name>.md``, away from the folder its links were
    written from: ``![](../_output/plot.png)`` in ``docs_src/method.md``
    would name nothing there. As for a notebook (:func:`copy_notebook_pictures`),
    each picture inside the pipeline's folder goes to ``cb/_files/<its path
    there>``, and the copy, never the note, links it there.
    """
    from chartbook.writers.sphinx import SphinxWriter

    root = Path(docs_build_dir)
    skipped = set(skip)
    folders = _pipeline_folders(index)
    cb_writer = writer or SphinxWriter(index)
    for record in index.get("records", []):
        if record.get("kind") != "Note" or record.get("pipeline") in skipped or record.get("pipeline") not in folders:
            continue
        source = (record.get("location") or {}).get("resolved_path")
        copied = root / "cb" / f"{record['ref']['name']}.md"
        if not source or not copied.is_file():
            continue
        text = copied.read_text(encoding="utf-8", errors="replace")
        folder, page = folders[record["pipeline"]], f"cb/{record['ref']['name']}.md"
        pictures = markdown_pictures([text], Path(source), folder, untrusted=untrusted_source())
        linked = cb_writer.linked_pages([text], Path(source), cb_writer.records.get(record["pipeline"]) or {}, folder, page)
        again = _rewritten(text, {**linked, **_copy_pictures(pictures, copied, folder, size_threshold)}) if pictures or linked else text
        again = cb_writer.rewrite_cb(again, page, record["pipeline"])
        # What links to the note, as every other page of an asset says it
        again += cb_writer.cited_by_section(record, f"cb/{record['ref']['name']}.md")
        if again != text:
            copied.write_text(again, encoding="utf-8", newline="\n")


def copy_write_up_pictures(record: dict, page: Path, folder: Path, size_threshold: float = 50, writer=None) -> None:
    """Copy the pictures an asset's write-up names from the pipeline's folder beside its page, and point the page's links there.

    So do its links to the file of a note, a notebook or a site page (*writer*'s ``linked_pages``).

    The write-up (``docs_path``) is read into the asset's page, at
    ``cb/charts/<id>.md`` say, away from the folder its links were written
    from; one written inline (``docs``) is read from the pipeline's folder.
    As for a note (:func:`copy_note_pictures`), each picture goes to
    ``_files/<its path in the pipeline's folder>`` beside the page.
    """
    from chartbook.snapshot import safe_relative

    docs = record.get("docs") or {}
    if "write_up" in record or not page.is_file():
        return  # a write-up from the store, whose files are not here
    if isinstance(docs.get("text"), str) and docs["text"]:
        write_up, written_in = docs["text"], Path(folder) / "chartbook.toml"  # inline: read from the pipeline's folder
    else:
        plain = safe_relative(docs.get("path")) if isinstance(docs.get("path"), str) and docs.get("path") else None
        if plain is None:
            return
        written_in = Path(folder) / plain
        try:
            write_up = written_in.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
    pictures = markdown_pictures([write_up], written_in, folder, untrusted=untrusted_source())
    linked = writer.linked_pages([write_up], written_in, writer.records.get(record["pipeline"]) or {}, folder, writer.page_path(record)) if writer else {}
    if not pictures and not linked:
        return
    text = page.read_text(encoding="utf-8")
    # The chart pages of every pipeline share a folder: each pipeline's pictures have one of their own
    under = f"{NOTEBOOK_FILES_DIR}/{_slug(record['pipeline'])}" if record.get("kind") == "Chart" else NOTEBOOK_FILES_DIR
    again = _rewritten(text, {**linked, **_copy_pictures(pictures, page, folder, size_threshold, under)})
    if again != text:
        page.write_text(again, encoding="utf-8", newline="\n")


def copy_readme_pictures(pictures: dict, page: Path, folder: Path, size_threshold: float = 50) -> None:
    """Copy the pictures a pipeline's README shows beside its page, where the writer linked them.

    *pictures* is the writer's ``readme_pictures`` of the pipeline: each link
    the page has (``_files/<pipeline>/...``) to the picture's path in *folder*.
    One over *size_threshold* MB, or gone, is not copied.
    """
    for linked, relative in pictures.items():
        source, target = Path(folder) / relative, page.parent / linked
        try:
            if source.stat().st_size > size_threshold * 1024 * 1024:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        except OSError:
            continue


def copy_notebook_pictures(notebook: dict, source: Path, copied: Path, root: Path, size_threshold: float = 50) -> int:
    """Copy the pictures a notebook's markdown names (:func:`notebook_pictures`) beside its copy in the site, and point its links there.

    Each goes to ``_files/<its path in the pipeline's folder>`` beside the
    copy, and the markdown of the copy (*notebook*, changed in place) links
    it there; one over *size_threshold* MB is left as it was. A link
    written with escapes (``my%20figure.png``) keeps them.

    :returns: How many links were changed.
    """
    pictures = notebook_pictures(notebook, source, root, untrusted=untrusted_source())
    if not pictures:
        return 0
    moved = _copy_pictures(pictures, copied, root, size_threshold)
    changed = 0
    for number, text in markdown_cells(notebook):
        again = _rewritten(text, moved)
        if again != text:
            notebook["cells"][number]["source"] = again
            changed += 1
    return changed


#: What a picture pasted into a notebook's cell is saved as, by its MIME type
_PASTED = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp", "image/svg+xml": ".svg"}


def write_pasted_pictures(notebook: dict, copied: Path) -> int:
    """Write the pictures pasted into a notebook's markdown (``![](attachment:image.png)``) beside its copy, and point its links there.

    Jupyter keeps such a picture in the cell. Sphinx reads ``attachment:`` as
    any other address, and showed a broken picture. Each goes to
    ``_files/+pasted/<the notebook>/<the cell>/<its name>``; how many links were changed.
    """
    from urllib.parse import unquote

    from chartbook.writers.react import as_the_page_reads, link_targets

    changed = 0
    for number, text in markdown_cells(notebook):
        attached = notebook["cells"][number].get("attachments")
        moved: dict = {}
        used: dict = {}  # the name each picture of the cell has here: image.png and image.jpg may both be PNGs
        for written in link_targets(text) if isinstance(attached, dict) else []:
            target = as_the_page_reads(written)
            name = target[len("attachment:"):]
            bundle = attached.get(name, attached.get(unquote(name))) if target.startswith("attachment:") else None
            kinds = [kind for kind in _PASTED if kind in bundle] if isinstance(bundle, dict) else []
            if not kinds or (untrusted_source() and kinds[0] == "image/svg+xml"):
                continue
            data = bundle[kinds[0]]
            try:
                content = base64.b64decode("".join(data) if isinstance(data, list) else data)
            except (TypeError, ValueError):
                continue
            named = Path(_plain_path(unquote(name).replace("\\", "/").replace("/", "_"))).stem.lstrip(".")[:80] or "picture"
            plainly, again = named, 1
            while used.setdefault(f"{named}{_PASTED[kinds[0]]}".casefold(), content) != content:
                again += 1
                named = f"{plainly}-{again}"
            plain = f"{NOTEBOOK_FILES_DIR}/+pasted/{_plain_path(copied.stem)}/{number}/{named}{_PASTED[kinds[0]]}"
            target_file = copied.parent / plain
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(content)
            moved[written] = plain
        if moved:
            notebook["cells"][number]["source"] = _rewritten(text, moved)
            changed += len(moved)
    return changed


#: A picture written as HTML, and the address it names
_PICTURE_IN_HTML = re.compile(r"""<(?:img|source)\b[^<>]{0,2000}?\ssrc\s*=\s*(?:"([^"<>]*)"|'([^'<>]*)'|([^\s"'<>]+))""", re.IGNORECASE)


def copy_pictures_in_html(docs_dir: Path, html_dir: Path) -> None:
    """Copy into a built Sphinx site each picture that its pages name in HTML of their own (``<p><img src="_files/a.png"></p>``).

    Sphinx copies the pictures of its own nodes alone, and leaves a block of
    HTML as it is: the picture was in the sources of the site, and the page
    showed none. One that no page names since, or that is gone, is taken away.
    """
    from urllib.parse import unquote

    from chartbook.versions import VERSIONS_DIR

    said = Path(html_dir).parent / "pictures_in_html.json"  # what the build before this one copied
    try:
        before = [str(name) for name in jsonfile.loads(said.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        before = []
    for name in before:
        (Path(html_dir) / name).unlink(missing_ok=True)
    allowed = PICTURES - {".svg"} if untrusted_source() else PICTURES
    copied: list = []
    for page in sorted(Path(html_dir).rglob("*.html")):
        folder = page.relative_to(html_dir).parent
        if folder.parts[:1] in ((VERSIONS_DIR,), ("_static",)):
            continue  # each version's site is built on its own, and a chart's own file, often of megabytes, is no page
        for found in _PICTURE_IN_HTML.finditer(page.read_text(encoding="utf-8", errors="replace")):
            split = html.unescape(next(group for group in found.groups() if group is not None)).split("#")[0].split("?")[0]
            name = os.path.normpath(folder / unquote(split)) if split and ":" not in split and "\x00" not in split else ".."
            relative = Path(name)
            if relative.is_absolute() or relative.parts[:1] in ((), ("..",)) or relative.suffix.lower() not in allowed:
                continue
            source, target = Path(docs_dir) / relative, Path(html_dir) / relative
            if os.path.exists(target) or not os.path.isfile(source):  # which say no for a name no disk takes, and a Path raises
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied.append(relative.as_posix())
    if copied or before:
        said.write_text(jsonfile.dumps(copied), encoding="utf-8", newline="\n")


def _as_the_site_shows_it(notebook: dict, copied: Path, name: str, source: Optional[Path], folder: Optional[Path], pipeline: str, page: str, writer, size_threshold: float) -> bool:
    """Change the copy of a notebook, *notebook*, into what a Sphinx or MkDocs site shows; whether anything changed.

    Each notebook goes through here, one the manifest names and one of the site folder: what was mended for the
    first alone left the second with dead links and empty charts.

    :param source: The pipeline's own file, and *folder* the pipeline's, for what it names beside it; None where either is not here.
    :param page: Where the copy is in the site's sources, from its root.
    """
    from chartbook.crosslinks import EmbedBudget

    # Each of them, every time: `or` would skip the second once the first changed something
    changed = [draw_plotly_outputs(notebook, name), edge_rules_as_html(notebook), settle_progress_bars(notebook), name_the_language(notebook), write_pasted_pictures(notebook, copied)]
    if source is not None and folder is not None:
        changed.append(copy_notebook_pictures(notebook, source, copied, folder, size_threshold))
    budget = EmbedBudget()  # the cells are one page: it draws so many embeds in all
    for number, cell_text in markdown_cells(notebook):
        rewritten = cell_text
        if source is not None and folder is not None:
            rewritten = _rewritten(cell_text, writer.linked_pages([cell_text], source, writer.records.get(pipeline) or {}, folder, page))
        rewritten = writer.rewrite_cb(rewritten, page, pipeline, budget=budget)
        if rewritten != cell_text:
            notebook["cells"][number]["source"] = rewritten
            changed.append(1)
    return any(changed)


def draw_notebook_figures(index: dict, docs_build_dir: Path, skip: Iterable[str] = (), size_threshold: float = 50, writer=None) -> None:
    """In each copied notebook, an HTML form for each Plotly figure saved as JSON alone (:func:`draw_plotly_outputs`),
    each rule at the edge of a Markdown output as HTML (:func:`edge_rules_as_html`), each progress bar as it
    ended (:func:`settle_progress_bars`), its language where it names none
    (:func:`name_the_language`), the pictures pasted into it as files
    (:func:`write_pasted_pictures`), and the pictures its
    markdown names from the pipeline's folder copied beside it (:func:`copy_notebook_pictures`).

    The copy in the build tree is changed, never the pipeline's notebook.

    :param writer: The site's own writer, which knows how its tool reads a link in a notebook: MkDocs' differs from Sphinx's.
    """
    from chartbook.writers.sphinx import SphinxWriter

    root = Path(docs_build_dir)
    skipped = set(skip)
    folders = _pipeline_folders(index)
    cb_writer = writer or SphinxWriter(index)
    for record in index.get("records", []):
        if record.get("kind") != "Notebook" or record.get("pipeline") in skipped:
            continue
        location = record.get("location") or {}
        if not location.get("path"):
            continue
        nb_rel = f"cb/notebooks/{_slug(record['pipeline'])}/{Path(location['path']).name}"
        copied = root / nb_rel
        if not copied.exists():
            continue
        notebook = _read_notebook(copied, record)
        source = location.get("resolved_path")
        if _as_the_site_shows_it(
            notebook, copied, record["id"], Path(source) if source else None, folders.get(record.get("pipeline")), record["pipeline"], nb_rel, cb_writer, size_threshold,
        ):
            _write_notebook(notebook, copied)


def copy_theme_files(docs_src_dir: Path, docs_build_dir: Path, charts: bool = True, templates: bool = True) -> None:
    """Copy the theme's own files to the root of the site tree, and its charts listing under ``cb/``.

    Everything under the theme's ``docs_src`` but what the writer renders and
    the generated folders (:data:`THEME_FILES_NOT_AT_ROOT`); the folder
    structure is kept, and only file contents are copied.

    :param charts: Whether the theme's static ``charts.md`` goes under ``cb/``;
        not when the writer renders that page itself.
    :param templates: Whether the theme's ``_templates`` folder is copied;
        Sphinx reads its HTML templates from there, MkDocs would render them
        as pages.
    """
    docs_src_dir, docs_build_dir = Path(docs_src_dir), Path(docs_build_dir)
    docs_build_dir.mkdir(parents=True, exist_ok=True)
    for source in docs_src_dir.rglob("*"):
        # The parts under the theme folder, not of the machine's path to it:
        # a project in a folder named `models` still gets its theme
        relative = source.relative_to(docs_src_dir)
        if any(part in THEME_FILES_NOT_AT_ROOT for part in relative.parts) or not source.is_file():
            continue
        if relative.name == OWN_FILE:
            continue  # the build's own mark on the copy of the theme: no file of the theme's
        if not templates and relative.parts[0] == "_templates":
            continue
        destination = docs_build_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    # One of the site's own pages under cb/ (chartbook.writers.PIPELINE_SITE_PAGES), which no note may be named as
    listing = docs_src_dir / "charts.md"
    if charts and listing.exists():
        (docs_build_dir / "cb").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(listing, docs_build_dir / "cb" / "charts.md")


#: What a site page of a build of files from a store may be: pages and pictures.
UNTRUSTED_SITE_FILES = frozenset({".md", ".png", ".jpg", ".jpeg", ".gif", ".webp"})


def _a_site_page(relative: Path) -> bool:
    """Whether a file of a site folder may be copied into the site: not the build's own configuration or templates."""
    parts = relative.parts
    if parts and parts[0].lower() in ("_templates", "_build"):
        return False
    lower_name = relative.name.lower()
    if len(parts) == 1 and (lower_name.startswith("conf.py") or lower_name in ("docutils.conf", "mkdocs.yml")):
        return False
    return True


def site_notebook(site_folder: str, relative: str) -> Optional[str]:
    """The page of a notebook of the site folder, by its path there: that path, or None where the site has no such page (:func:`copy_site_pages`)."""
    try:
        here = not relative.startswith("../") and _a_site_page(Path(relative)) and (Path(site_folder) / relative).is_file()
    except (OSError, ValueError):
        return None
    return relative if here and not untrusted_source() else None


#: The pages Sphinx writes at a site's root itself; a site page by one of these names would be replaced.
SPHINX_OWN_PAGES = frozenset({"search", "genindex", "py-modindex"})


def built_sites(folder: Path) -> list:
    """The sites ChartBook built inside a pipeline's site folder (`docs build ./docs_src/site/out`), each by its folder.

    Their files are not the pipeline's pages: listed (a Sphinx site's ``_sources/*.md``) or
    copied as pages, MkDocs, which publishes every file of its pages' folder, nested the
    site in each build again.
    """
    from chartbook.incremental import OWN_FILE

    return sorted({marker.parent for marker in Path(folder).rglob(OWN_FILE)})


def site_pages(folder: Path, notebooks: bool = False) -> list:
    """The Markdown files of a site folder that are pages of the site, by their path there, sorted; its notebooks too if *notebooks*.

    A site that ChartBook built in the folder is no page of it (:func:`copy_site_pages`).
    """
    built = built_sites(folder)
    found = [*folder.rglob("*.md"), *(folder.rglob("*.ipynb") if notebooks else ())]
    return sorted(
        page.relative_to(folder).as_posix()
        for page in found
        if page.is_file() and _a_site_page(page.relative_to(folder)) and ".ipynb_checkpoints" not in page.relative_to(folder).parts
        and not any(page.is_relative_to(site) for site in built)
    )


def copy_site_pages(index: dict, docs_build_dir: Path, reserved: frozenset = SPHINX_OWN_PAGES, writer=None, size_threshold: float = 50) -> None:
    """Copy a pipeline's own site pages (its `site_dir`) to the root of the Sphinx tree.

    Every file under the folder, but ``index_toc.md`` at its root, which the
    writer merges into the front page instead. A pipeline site's one
    pipeline supplies them; the catalog theme has no front page that lists
    them, so a catalog copies none.
    """
    root = Path(docs_build_dir)
    cb_writer = writer
    for record in index.get("records", []):
        if record.get("kind") != "Pipeline":
            continue
        folder = (record.get("site_dir") or {}).get("resolved_path")
        if not folder:
            continue
        folder = Path(folder)
        if root.resolve() == folder.resolve() or root.resolve().is_relative_to(folder.resolve()):
            # Every file in it is copied into the build, which is in it: a copy into itself until the path was too
            # long, .git and _data on the way. The React site reads only its pages, and is not stopped
            raise ValueError(
                f"[project] site_dir of {record.get('id')} is {folder}, which holds the site's build folder ({root}): "
                f"every file in a site folder is copied into the site, the build folder with them. Put the site's "
                f'pages in a folder of their own, e.g. site_dir = "./docs_src/site/".'
            )
        built = built_sites(folder)
        for site in built:
            warnings.warn(
                f"Leaving out '{site}': it is a site ChartBook built, inside the site folder {folder}. "
                f"Build the site elsewhere, e.g. `chartbook docs build ./docs`.",
                stacklevel=2,
            )
        for source in folder.rglob("*"):
            if not source.is_file() or any(source.is_relative_to(site) for site in built):
                continue
            if untrusted_source():
                from chartbook.hashing import escapes

                if escapes(source, folder) is not None:
                    continue
            relative = source.relative_to(folder)
            if relative.parent == Path(".") and relative.name.lower() == "index_toc.md":
                continue
            if not _a_site_page(relative):
                warnings.warn(
                    f"Ignoring '{source}': a site page may not be {relative.as_posix()}, which the build "
                    f"writes or reads as its own configuration or templates.",
                    stacklevel=2,
                )
                continue
            if untrusted_source() and source.suffix.lower() not in UNTRUSTED_SITE_FILES:
                continue  # from a store: pages and pictures, nothing a tool might run
            if relative.parent == Path(".") and relative.name.lower() == "index.md":
                warnings.warn(
                    f"Ignoring '{source}': a root index.md in site_dir would replace the "
                    f"site's front page. Put what it should show in index_toc.md instead.",
                    stacklevel=2,
                )
                continue
            if relative.parent == Path(".") and relative.stem.lower() in reserved:
                warnings.warn(
                    f"Ignoring '{source}': {relative.stem}.html is Sphinx's own page, which would replace "
                    f"it without a word. Give the page another name.",
                    stacklevel=2,
                )
                continue
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            if source.suffix.lower() == ".ipynb":
                written = _whole_notebook(destination)
                if written is None:
                    continue  # no notebook that can be read: left as it is, for the site's tool to name
                if cb_writer is None:
                    from chartbook.writers.sphinx import SphinxWriter

                    cb_writer = SphinxWriter(index)
                pipeline_folder = (record.get("location") or {}).get("value")
                _as_the_site_shows_it(
                    written, destination, relative.as_posix(), source, Path(pipeline_folder) if pipeline_folder else None, record["id"], relative.as_posix(), cb_writer, size_threshold,
                )
                _write_notebook(written, destination)
            if source.suffix.lower() == ".md" and (record.get("location") or {}).get("value"):
                _plain_site_pictures(source, destination, folder, Path(record["location"]["value"]))
            if source.suffix.lower() == ".md":
                try:
                    raw_md = destination.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    raw_md = ""
                # Only a page with a link of these needs the writer, which needs the full index
                if "cb:" in raw_md or ".md" in raw_md or ".ipynb" in raw_md:
                    if cb_writer is None:
                        from chartbook.writers.sphinx import SphinxWriter

                        cb_writer = SphinxWriter(index)
                    pipeline_folder = (record.get("location") or {}).get("value")
                    linked = cb_writer.linked_pages([raw_md], source, record, Path(pipeline_folder), relative.as_posix()) if pipeline_folder else {}
                    rewritten = cb_writer.rewrite_cb(_rewritten(raw_md, linked), relative.as_posix(), record["id"])
                    if rewritten != raw_md:
                        destination.write_text(rewritten, encoding="utf-8", newline="\n")


def _plain_site_pictures(source: Path, copied: Path, site_folder: Path, pipeline_folder: Path) -> None:
    """Point a copied site page's pictures that Sphinx would not find at plain-named copies beside it.

    A picture whose name has a space, ``%`` or a letter past ASCII is read by
    Sphinx percent-encoded, and found by no name (:func:`_plain_path`); one
    outside the site folder, in the pipeline's folder, is not copied with
    the pages. Each goes to ``_files/+site/<its path in the pipeline's folder>``
    beside the copy (the front page has ``_files/<pipeline>/``); the rest are left as written.
    """
    try:
        text = copied.read_text(encoding="utf-8")
        site = Path(os.path.relpath(site_folder, pipeline_folder)).as_posix()
    except (OSError, UnicodeDecodeError, ValueError):
        return
    pictures = {
        written: relative
        for written, relative in markdown_pictures([text], source, pipeline_folder, untrusted=untrusted_source()).items()
        if _plain_path(relative) != relative or not (site == "." or relative.startswith(site.rstrip("/") + "/"))
    }
    if pictures:
        # In a folder of their own: the front page's README pictures are under _files/<pipeline>/
        again = _rewritten(text, _copy_pictures(pictures, copied, pipeline_folder, float("inf"), f"{NOTEBOOK_FILES_DIR}/+site"))  # "+": in no pipeline ID
        if again != text:
            copied.write_text(again, encoding="utf-8", newline="\n")


def older_of(ids: list, index: dict) -> str:
    """Of pipelines an index shows, the one whose newest snapshot is the oldest: of two that cannot both be shown, the one to leave out."""
    made = {
        record["id"]: max((str(one.get("made_at") or "") for one in record.get("snapshots") or ()), default="")
        for record in index.get("records", []) if record.get("kind") == "Pipeline" and record.get("id") in ids
    }
    return min(sorted(ids), key=lambda one: made.get(one, ""))


def refuse_pages_that_would_collide(index: dict, check_charts: bool = True) -> None:
    """Stop a site two pipelines, or two charts, would share a page of.

    A page's path writes a pipeline's ID with ``--`` for ``/``, and a chart's page is
    ``<pipeline>.<chart>``: so pipelines ``a/b`` and ``a--b`` have one set of pages, and
    pipeline ``x``'s chart ``y.z`` and pipeline ``x.y``'s chart ``z`` one chart page. The
    second would overwrite the first without a word. Names are compared without letter case:
    ``Acme/Upper`` and ``acme/upper`` are one file on macOS and Windows.

    :param check_charts: Whether chart pages are checked too: not for the React site, whose chart
        routes are separate path segments and never meet.
    :raises ValueError: Naming both, and what to change.
    """
    pipelines: dict = {}
    charts: dict = {}
    for record in index.get("records", []):
        if record.get("kind") == "Pipeline":
            # Without case: a page named `Acme--Upper` is `acme--upper`'s too on macOS and Windows, and a link
            # to the one 404s on a host that tells them apart
            pipelines.setdefault(record["id"].replace("/", "--").casefold(), []).append(record["id"])
        elif check_charts and record.get("kind") == "Chart" and record.get("pipeline") and (record.get("ref") or {}).get("name"):
            page = f"{record['pipeline'].replace('/', '--')}.{record['ref']['name']}"
            charts.setdefault(page.casefold(), []).append((record["pipeline"], f"{record['pipeline']}:chart/{record['ref']['name']}"))
    for page, ids in sorted(pipelines.items()):
        if len(set(ids)) > 1:
            first, second = sorted(set(ids))[:2]
            raise ValueError(
                f"Pipelines {first!r} and {second!r} would share one set of pages ({page}): the site writes a "
                f"'/' in an ID as '--', and a page's name is the same file in other letter case on macOS and Windows. Leave out the one whose snapshots are "
                f"older (`chartbook catalog disable {older_of([first, second], index)}`), or give one of them another ID with [project] id."
            )
    for page, found in sorted(charts.items()):
        ids = [chart for _, chart in found]
        # Two of one pipeline that letter case alone tells apart: refused as its manifest is read, and built
        # with a warning from a snapshot nobody can change (manifest._as_a_stored_version_has_it)
        if len(set(ids)) > 1 and len({pipeline for pipeline, _ in found}) > 1:
            first, second = sorted(set(ids))[:2]
            raise ValueError(
                f"{first} and {second} would share one chart page (cb/charts/{page}): a chart's page is its "
                f"pipeline's ID, a dot, and its key, the same file in other letter case on macOS and Windows. Rename one of the charts (a key without a dot), or give one "
                f"pipeline another ID."
            )


def write_site(
    docs_build_dir: Path,
    base_dir: Path,
    pipeline_theme: str = "pipeline",
    docs_src_dir: Optional[Path] = None,
    size_threshold: float = 50,
    skip_pipelines: Optional[Iterable[str]] = None,
    reuse_pipelines: Optional[Iterable[str]] = None,
    code_times: Optional[dict] = None,
    hash_cache=None,
    built_index: Optional[dict] = None,
) -> dict:
    """Write the Sphinx tree of a site: the index first, then its pages and files.

    The index is built once, before any page, so that every page is a
    reader of it and says what it says. Then the writer renders a page for
    every record of a pipeline this build generates — a pipeline the build
    skips, or an incremental build keeps, has none written — plus the
    catalog's own pages, and the files the index names are copied beside
    them: charts, notebooks, notes, downloads, the theme's files and, in
    the pipeline theme, the pipeline's own site pages. A chart or notebook
    that is not built yet gets a short file saying so in its place.

    :param code_times: Code-change times already known, by pipeline ID (see
        ``manifest.apply_code_change_times``). Others are worked out here.
    :param built_index: The index, when the caller built it already.
    :returns: The index the site was written from.
    """
    from chartbook import hashing
    from chartbook import index as index_module
    from chartbook.manifest import apply_code_change_times, load_manifest
    from chartbook.writers import writer_class
    from chartbook.writers.sphinx import check_front_matter

    docs_build_dir = Path(docs_build_dir)
    docs_build_dir.mkdir(parents=True, exist_ok=True)
    not_generated = set(skip_pipelines or ()) | set(reuse_pipelines or ())
    docs_src_dir = Path(docs_src_dir) if docs_src_dir is not None else Path(base_dir) / "_docs_src"

    manifest = load_manifest(base_dir=base_dir)
    # Pages say when the code changed according to git, not the file system
    apply_code_change_times(manifest, known=code_times)
    if built_index is None:
        cache = hash_cache if hash_cache is not None else hashing.HashCache(docs_build_dir / hashing.CACHE_FILE)
        built_index = index_module.build_site_index(
            manifest,
            cache=cache,
            skip_pipelines=skip_pipelines or (),
            size_threshold=size_threshold,
        )
        cache.save()
    from chartbook.config import site_look_of

    # The React site's chart routes are path segments of their own, which never meet
    refuse_pages_that_would_collide(built_index, check_charts=site_look_of(manifest)["writer"] != "react")
    enable_data_download = bool(manifest["project"].get("enable_data_download", False))


    writer = writer_class(site_look_of(manifest)["writer"])(
        built_index,
        theme=pipeline_theme,
        docs_src_dir=docs_src_dir,
        size_threshold=size_threshold,
        enable_data_download=enable_data_download,
    )
    folders = _pipeline_folders(built_index)
    for record in built_index["records"]:
        kind = record.get("kind")
        if kind not in ("Dataframe", "Chart", "Model", "File", "Claim", "Table", "Pipeline"):
            continue
        owner = record["id"] if kind == "Pipeline" else record.get("pipeline")
        # A pipeline site's front page is the site's, written whatever is reused
        site_wide = kind == "Pipeline" and pipeline_theme == "pipeline"
        if owner in not_generated and not site_wide:
            continue
        page = docs_build_dir / writer.page_path(record)
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(writer.page(record), encoding="utf-8", newline="\n")
        if kind == "Chart" and (record.get("location") or {}).get("kind") != "store":
            check_front_matter(page, owner, record["ref"]["name"])
        if kind == "Pipeline" and owner in folders:
            copy_readme_pictures(getattr(writer, "readme_pictures", {}).get(owner) or {}, page, folders[owner], size_threshold)
        elif owner in folders:
            copy_write_up_pictures(record, page, folders[owner], size_threshold, writer)

    copy_files(
        copy_plan(
            built_index,
            docs_build_dir,
            enable_data_download,
            skip=set(skip_pipelines or ()),
            reused=set(reuse_pipelines or ()),
            with_notes=pipeline_theme == "pipeline",
        ),
        folders.values(),
    )
    if pipeline_theme == "pipeline":
        # Notes are copied again on every build, so their pictures are too
        copy_note_pictures(built_index, docs_build_dir, skip=set(skip_pipelines or ()), size_threshold=size_threshold, writer=writer)
    write_not_built(built_index, docs_build_dir, skip=not_generated)
    ensure_notebook_titles(built_index, docs_build_dir, skip=not_generated)
    draw_notebook_figures(built_index, docs_build_dir, skip=not_generated, size_threshold=size_threshold, writer=writer)
    own_pages = writer.own_page_paths()
    copy_theme_files(docs_src_dir, docs_build_dir, charts="cb/charts.md" not in own_pages, templates=writer.THEME_TEMPLATES_IN_SITE)
    if pipeline_theme == "pipeline":
        copy_site_pages(built_index, docs_build_dir, getattr(writer, "RESERVED_PAGES", SPHINX_OWN_PAGES), writer, size_threshold)
    # The site's own pages last: the theme's static copy of a page the writer renders would overwrite it
    for page_path in own_pages:
        page = docs_build_dir / page_path
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(writer.own_page(page_path), encoding="utf-8", newline="\n")
    return built_index
