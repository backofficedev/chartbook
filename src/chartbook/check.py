"""The CI gate: metadata and path checks over a loaded manifest.

``chartbook run --check`` runs everything here and exits nonzero when any problem
is found. It looks at *metadata and paths* only — required fields under the
active policy, the files a manifest points at, the pipelines it depends on,
and license expiration dates. It never opens a data file; data-quality
checks (row counts, null rates, schema assertions) are a separate concern.

The checks are thin wrappers over machinery the build already uses:
:func:`chartbook.conf_validation.validate_source_files` for paths and
:func:`chartbook.diagnostics.build_diagnostics` for required fields.
"""

from __future__ import annotations

import contextlib
import fnmatch
import functools
import glob
import math
import os
import posixpath
import re
import warnings
from dataclasses import dataclass, replace
from dataclasses import field as _listed
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Optional, Union

from chartbook import _say, looking, shown, tomlfile
from chartbook.conf_validation import OUTPUT_FILE_TYPES, built_nothing, validate_source_files
from chartbook.diagnostics import build_diagnostics
from chartbook.errors import DECLARED_FILES
from chartbook.identity import get_git_remote_url, strip_url_credentials
from chartbook.manifest import (
    _parse_toml_file,
    _read_manifest_file,
    _resolve_policy,
    get_pipeline_dirs,
    _working_pipeline_ids,
    get_pipeline_manifest,
    resolve_project_type,
)
from chartbook.resolve import declared_assets, known_as, locate_pipeline, undeclared_said
from chartbook.utils import is_glob_pattern

#: Default window, in days, inside which an unexpired license still fails.
DEFAULT_WITHIN_DAYS = 30


def _withdrawn(error: BaseException) -> None:
    """A store this version does not open stops the command. Every other failure is the caller's to say."""
    from chartbook.store import StoreNotAvailableError

    if isinstance(error, StoreNotAvailableError):
        raise error

#: ``license_expiration`` values that mean "this license does not expire".
#: Compared case-insensitively. Anything else must parse as a date.
NO_EXPIRATION_VALUES = frozenset({"", "n/a", "na", "none", "never"})


#: How :func:`check_paths` begins the message for an output of a pipeline that has built nothing yet
NOT_BUILT_YET = "not built yet"


def _kept(manifest: dict, missing) -> bool:
    """Whether the manifest marks a missing output ``keep = true``."""
    section = DECLARED_FILES[missing.file_type][0]
    try:
        entries = get_pipeline_manifest(manifest, missing.pipeline_id).get(section) or {}
    except (KeyError, ValueError):
        return False
    entry = entries.get(missing.item_id)
    return isinstance(entry, dict) and entry.get("keep") is True


def not_built_hint(manifest: dict, there: str = "") -> str:
    """What to run when :func:`check_paths` found a lone pipeline that has built nothing yet.

    `chartbook run` is named only when there is a build script for it to
    run, as `chartbook docs build` names it, or a chart for it to draw.

    :param there: `` --project-dir FOLDER`` where the pipeline is not in the
        folder the check was typed in (:func:`chartbook.run.in_its_folder`).
    """
    if manifest["project"].get("build"):
        return f"Nothing is built yet. To build it:\n  chartbook run{there}"
    from chartbook import textcharts

    if textcharts.names_in(manifest):
        return f"Nothing is built yet. To draw its charts:\n  chartbook run{there}"
    return "Nothing is built yet, and there is no build script for `chartbook run` to run."


@dataclass(frozen=True)
class Problem:
    """One finding, addressed by the file and field that needs editing.

    Attributes:
        file: The ``chartbook.toml`` that declares the offending entry.
        table: The TOML table within it, e.g. ``dataframes.repo_public``.
        field: The key within that table, e.g. ``license_expiration``.
        message: What is wrong with it.
    """

    file: Path
    table: str
    field: str
    message: str
    #: The line of ``file`` it is on, counted from 1, where the file is one of text and the line is known
    line: Optional[int] = None
    #: Where only that is known, the line within the text it is in: a claim's body, a notebook's cell
    text_line: Optional[int] = None
    # Of a value cited from a claim or a table (the rest are None for any other problem):
    #: What the citation names, in full: ``acme/rates:claim/peak#y``
    ref: Optional[str] = None
    #: The characters of the text that cite it: ``4.26%``, ``4.26\\%``, ``**December 31, 2025**``
    cited: Optional[str] = None
    #: Those characters with the stored value in place of the written one; None where none would be right
    expected: Optional[str] = None
    stored_value: Any = None
    stored_unit: Optional[str] = None
    #: What is wrong, in a word: a key of :data:`chartbook.units.FAULTS`
    fault: Optional[str] = None
    #: The citation as the file has it, ``[4.26%](#y)`` or ``\\cbcheck{4.26\\%}``: what :func:`placed` looks for on the line
    snippet: Optional[str] = None
    #: Where on its line ``cited`` starts, counted from 1 in characters (:func:`placed`); None where the line does not have it as written
    position: Optional[int] = None

    def __post_init__(self) -> None:
        # An error that names the file it is of, which each finding does by itself
        said = self.message.removeprefix(f"{self.file}: ")
        unread = f"Cannot read {self.file}: "
        object.__setattr__(self, "message", f"cannot be read: {said[len(unread):]}" if said.startswith(unread) else said)

    def format(self, relative_to: Optional[Path] = None) -> str:
        """Render on one line, as every command says it: ``file:line: message`` where the line is known, else ``file: [table] field: message``.

        ``file:line:`` is what an editor and a terminal open. Text that is in
        a manifest keeps its table beside the line,
        ``chartbook.toml:12: [claims.peak] body: ...``, and a notebook's its
        cell, ``nb.ipynb:57: cell[2]: ...``.

        :param relative_to: If given, the file is shown relative to this
            directory when it lies beneath it (shorter CI logs).
        """
        shown = shown_file(self.file, relative_to)
        if self.line is not None:
            section = f"[{self.table}] {self.field}: " if self.file.suffix.lower() == ".toml" and self.field else ""
            if self.field.startswith("cell["):  # a notebook is read by its cells: nb.ipynb:57: cell[2]: ...
                section = f"{self.field}: "
            return f"{shown}:{self.line}: {section}{self.message}"
        if self.message.startswith(f"[{self.table}] "):  # it says where by itself: [project] tex_files[0] = ...
            return f"{shown}: {self.told()}"
        if self.table == "reviews" and not self.field:  # a review file has no such table: it says review[0]
            return f"{shown}: {self.told()}"
        if not self.field:  # a fault of the whole table: no key to name
            return f"{shown}: [{self.table}] {self.told()}"
        return f"{shown}: [{self.table}] {self.field}: {self.told()}"

    def told(self) -> str:
        """What is wrong, after the line of its text where the file's own line is not known: ``line 2: ...`` of a claim's body."""
        return f"line {self.text_line}: {self.message}" if self.line is None and self.text_line is not None else self.message

    def in_order(self) -> tuple:
        """What problems are sorted by, in every command: chartbook.toml, then the notes and pages, then the paper, each in the order of the file.

        ``chartbook.toml`` first, then the manifests it includes and the
        other TOML files; then every other file by its path; then the
        LaTeX files of the paper. Within a file: what has no line by its
        table, then each line as a number and each place on it.
        """
        part = 3 if self.table == "tex" else 2 if self.file.suffix.lower() != ".toml" else 0 if self.file.name == "chartbook.toml" else 1
        return (part, str(self.file), self.line is not None, self.line or 0, self.position or 0, self.table, self.field, self.text_line or 0)


#: The fields whose text is a whole file, so that a line of the text is a line of the file
_WHOLE_FILE_FIELDS = frozenset({"readme", "path", "docs_path", "body_path", "preview_path"})
_TOML_HEADER = re.compile(r"\s*\[\[?\s*([A-Za-z0-9_.\"'\- ]+?)\s*\]\]?\s*(?:#.*)?")


#: What is wrong with a page or a paper that a merge left unfinished
_CONFLICT_MARKS = "Git's conflict marks are in it: edit it to what it should say, and take them out."


def _lines_of(path: Path) -> list[str]:
    """The lines of a file of text, as an editor counts them; none of a file that cannot be read."""
    return _lines_and_tables(path)[0]


def _lines_and_tables(path: Path) -> tuple[list[str], dict]:
    """The lines of a file, and where the lines of each table of a manifest are.

    Read once for as long as the file is as it was: each number of a manifest is looked for in it, and a manifest of 800 claims
    was read and gone through 1600 times, which took ``chartbook claims unlinked`` half a minute.
    """
    try:
        now = os.stat(path)
        return _lines_and_tables_of(path, now.st_mtime_ns, now.st_size, now.st_ino)
    except (OSError, UnicodeDecodeError):
        return [], {}


@functools.lru_cache(maxsize=8)
def _lines_and_tables_of(path: Path, *_as_it_is) -> tuple[list[str], dict]:
    """The lines of *path*; and by the first part of a header, and by the first two, the spans of lines below such headers."""
    lines = [line.rstrip("\r") for line in path.read_bytes().decode("utf-8").split("\n")]
    spans: dict = {}
    if path.suffix.lower() == ".toml":
        headers = [(number, header) for number, line in enumerate(lines, start=1) if (header := _TOML_HEADER.fullmatch(line)) is not None]
        for (number, header), (after, _) in zip(headers, [*headers[1:], (len(lines) + 1, None)]):
            parts = tuple(part.strip("\"' ") for part in header.group(1).split("."))
            for names in {parts[:1], parts[:2]}:
                spans.setdefault(names, []).append((number + 1, after))
    return lines, spans


def placed(problems: list) -> list:
    """The same problems, each number that is cited with where on its line it is written.

    Two citations on a line can write the same characters and name two
    values (``[5.47 bps](#ar1)`` beside ``[5.47 bps](#no_change)``), and
    only one of them be wrong: the line alone does not say which to change.
    The place does. Citations that are the same to the letter are the same
    value, and are taken in the order they stand.

    The place is that of the number a reader sees, and not of the same
    characters in the address of an HTML anchor, which stands before it
    (``<a href="cb:claim/fit_10#k">10</a>``). Where the file writes the text
    with escapes (``\\"`` in a manifest or a notebook), it is looked for as
    it is written there.
    """
    import dataclasses
    import json

    out: list = []
    lines_of: dict[Path, list[str]] = {}
    after: dict[tuple, int] = {}
    for one in problems:
        inside = -1
        if one.snippet and one.cited:
            inside = one.snippet.rfind(one.cited) if one.snippet.startswith("<") else one.snippet.find(one.cited)
        if one.line is None or inside < 0:
            out.append(one)
            continue
        if one.file not in lines_of:
            lines_of[one.file] = _lines_of(one.file)
        lines = lines_of[one.file]
        text = lines[one.line - 1] if 0 < one.line <= len(lines) else ""
        key = (one.file, one.line, one.snippet)
        snippet = one.snippet
        start = text.find(snippet, after.get(key, 0))
        if start < 0 and one.file.suffix.lower() in (".toml", ".ipynb"):
            before, snippet = (json.dumps(part, ensure_ascii=False, allow_nan=True)[1:-1] for part in (snippet[:inside], snippet))  # a string of JSON or TOML
            inside = len(before)
            start = text.find(snippet, after.get(key, 0)) if snippet.startswith(one.cited, inside) else -1
        if start < 0:
            out.append(one)
            continue
        after[key] = start + len(snippet)
        out.append(dataclasses.replace(one, position=start + inside + 1))
    return out


def _line_of_text(path: Path, table: str, field: str, text_line: int, snippet: str) -> Optional[int]:
    """The line of *path* that *snippet* is on, where a look says so: text that is in a manifest, or in a notebook's cell.

    In a manifest, among the lines of *table* (``claims.peak``); in a
    notebook, as JSON writes it. Where several lines have it, the one that
    *text_line* of the text is: counted from where a text of several lines
    opens in the manifest, or from where the cell's source does in the
    notebook. None unless the snippet is there.
    """
    lines, tables = _lines_and_tables(path)
    if path.suffix.lower() == ".ipynb":
        import json

        sought = json.dumps(snippet, ensure_ascii=False, allow_nan=True)[1:-1]  # a person's notebook, as it writes a text
        found = [number for number, line in enumerate(lines, start=1) if sought in line]
        cell = re.fullmatch(r"cell\[(\d+)\]", field)
        if len(found) > 1 and cell is not None:
            # As Jupyter writes a notebook: a line for each line of a cell's source, under `"source": [`
            sources = [number for number, line in enumerate(lines, start=1) if line.strip() == '"source": [']
            which = int(cell.group(1))
            found = [number for number in found if 0 < which <= len(sources) and number == sources[which - 1] + text_line]
        return found[0] if len(found) == 1 else None
    names = tuple(part.strip("\"' ") for part in table.split(".", 1))
    found = []
    opens: Optional[int] = None
    #: The line of a text written on one line, `body = "..."`: where the snippet is, however TOML's escapes write it
    on_one_line: Optional[int] = None
    for first, last in tables.get(names, ()):
        for number, line in enumerate(lines[first - 1:last - 1], start=first):
            if snippet in line:
                found.append(number)
            opened = re.match(rf"\s*{re.escape(field)}\s*=\s*(\"\"\"|\'\'\')(.*)", line)
            if opened is not None and opens is None:
                # A text of several lines: its first line is the one after the quotes, where nothing follows them
                # (a backslash alone takes the line break out, and the text begins on the next line)
                opens = number - 1 if opened.group(2).strip() not in ("", "\\") else number
            elif opens is None and on_one_line is None and re.match(rf"\s*{re.escape(field)}\s*=\s*[\"']", line):
                on_one_line = number
    if on_one_line is not None and opens is None:
        # Its line is known, whatever other text of the table has the snippet too (a description, and the write-up under it), and
        # whether the line has it as it is or with escapes (\" for a quote, \\ for a backslash)
        return on_one_line
    if len(found) > 1 and opens is not None:
        found = [number for number in found if number == opens + text_line]
    return found[0] if len(found) == 1 else None


def _at(kind, file: Path, table: str, field: str, where, message: str, **more):
    """A problem on a line of a text, with the file's own line where the text is the file, or where the link is found on one line of it.

    :param where: The link or the embed (its ``line`` and its ``raw_href``),
        or the line in the text and the address written there.
    """
    if isinstance(where, tuple):
        text_line, snippet = where
    else:
        text_line = where.line
        label = getattr(where, "label", None)
        snippet = f"[{label}]({where.raw_href})" if label is not None and getattr(where, "style", "inline") == "inline" else where.raw_href
        snippet = getattr(where, "written", "") or snippet  # an HTML anchor, as the text has it
    line: Optional[int] = text_line if field in _WHOLE_FILE_FIELDS or (table == "site" and file.suffix.lower() != ".ipynb") else None
    if line is None and snippet and file.suffix.lower() in (".toml", ".ipynb"):
        line = _line_of_text(file, table, field, text_line, snippet)
    more["snippet"] = snippet
    return kind(file, table, field, message, line=line, text_line=None if line is not None else text_line, **more)


#: What is said of a file that git has and the folder does not
_DELETED = " is deleted (`git checkout HEAD -- "


def deleted_said(shown: str, file: Path, git_status) -> str:
    """That a declared file which git tracks was deleted, and what brings it back; empty where git does not have it, as before a first build.

    :param shown: The file as it is said and typed, from its project's folder.
    :param git_status: The folder's :class:`chartbook.identity.GitFileStatus`.
    """
    from chartbook.missing import _quoted

    if not git_status.tracked_names() or git_status.status(file) != "tracked":
        return ""
    return f"{shown}{_DELETED}{_quoted(shown)}` brings it back)"


def without_repeats(problems: list) -> list:
    """The same problems, one for each mistake.

    A link to an asset that is not there, or of a project that is no dependency, is broken, and is not said again as a value that cannot be loaded. A claim
    whose data file is not there (before the first build) is said once, and not again for each number of its sentence.
    """
    gone = {one.message for one in problems if one.fault == "load"}
    broken = [one for one in problems if one.fault is None and one.snippet and (one.message.startswith("broken ") or one.message in gone)]
    no_data = {
        (one.file, one.table) for one in problems
        if one.field == "data_path" and (one.message.startswith("file does not exist") or _DELETED in one.message)
    }
    if not broken and not no_data:
        return problems

    def said_already(load) -> bool:
        if (load.file, load.table) in no_data:
            return True
        return any(
            (one.file, one.table, one.field, one.line, one.text_line) == (load.file, load.table, load.field, load.line, load.text_line)
            and one.snippet in (load.snippet or "")
            for one in broken
        )

    return [one for one in problems if not (one.fault == "load" and said_already(one))]


def as_listed(problems: list) -> list:
    """Problems as every command lists them: one for each mistake, in the order of the file, each number with its place on the line."""
    return sorted(placed(without_repeats(problems)), key=Problem.in_order)


def as_read(problems: list, relative_to: Optional[Path] = None) -> list[str]:
    """The lines of problems as a person reads them (:meth:`Problem.format`)."""
    return _say.advice_once([problem.format(relative_to) for problem in problems])


def _in_its_marks(link, shown: str, written: str) -> Optional[str]:
    """The label of *link* with *written* in place of what it shows, its marks kept: ``**4.37%**`` for ``**4.26%**``; None where that cannot be told.

    Where a mark is within the value (``**3.4**%``, ``&minus;4.4``, ``4\\.4``),
    its number is replaced, if the label then shows *written*.
    """
    import dataclasses

    from chartbook import crosslinks

    label = link.label
    found = label.find(shown)
    if found >= 0:
        after = found + len(shown)
        if found > 0 and label[found - 1] == "\\" and written[:1].isalnum():
            found -= 1  # [\\-3.1], once it is 5.5: the backslash was the minus's
        return label[:found] + written + label[after:]
    old, new = (re.search(r"\d[\d,]*(?:\.\d+)?", one) for one in (shown, written))
    if old is None or new is None:
        return None
    typed = r"\\?".join(re.escape(ch) for ch in old[0])
    for sign in ("", r"(?:&minus;|&#8722;|\\?-|\u2212)"):
        places = list(re.finditer(sign + typed, label))
        if len(places) == 1:
            tried = label[: places[0].start()] + new[0] + label[places[0].end():]
            if crosslinks.text_of(dataclasses.replace(link, label=tried)) == written:
                return tried
    return None


def tex_problem(result) -> "Problem":
    """A ``\\cbcheck`` that does not hold (:class:`chartbook.claims.TexCheckResult`), as the problem every command says and gives."""
    hit = result.hit
    # A citation that could not be read (an \input of nothing) is said as it is; one typed over two lines, on one
    said = result.message if hit.problem is not None else f"\\cbcheck{{{' '.join(hit.written.split())}}}{{{hit.raw_ref}}}: {result.message}"
    return (Problem if hit.problem is not None else GoneNumber if result.gone else WrongNumber)(
        hit.file, "tex", "", said, line=hit.line,
        ref=result.resolved_ref or (hit.raw_ref if hit.problem is None else None), cited=hit.written if hit.problem is None else None,
        expected=result.expected, stored_value=result.stored_value, stored_unit=result.stored_unit, fault=result.fault,
        snippet=f"\\cbcheck{{{hit.written}}}" if hit.problem is None else None,
    )


@dataclass(frozen=True)
class WrongNumber(Problem):
    """A number cited in the text of a page, by a link to its value, that is not the stored one."""


@dataclass(frozen=True)
class GoneNumber(Problem):
    """A number cited in the text of a page whose stored value there is no more, or cannot be read (:func:`chartbook.claims.is_gone`). Where it is only not built or not fetched here, it is a plain :class:`Problem`, or none."""


@dataclass
class Reading:
    """What :func:`check_claims` read as it checked the numbers: each text, and each citation of one value with the value stored for it.

    Given to the check, it is filled as the check reads, so that a report
    over the same text (:mod:`chartbook.unlinked`) reads what the check
    reads, and no more.
    """

    #: Each Markdown text: its file, the table and field it is declared by (as a :class:`Problem` names them), the text, the claim whose body it is
    pages: list = _listed(default_factory=list)
    #: Each link to one value that could be loaded: the file, table and field, the link (:class:`chartbook.crosslinks.ProseLink`), the reference in full, the stored value and its unit
    cited: list = _listed(default_factory=list)
    #: Each link to one value of a dependency that was compared with nothing, since it is not pinned or not fetched here: a :class:`Problem` at its place, that says so
    not_compared: list = _listed(default_factory=list)
    #: Each page that could not be read: a notebook cut short, a note that is not UTF-8
    unread: list = _listed(default_factory=list)
    #: The LaTeX files read, those read in among them, in reading order
    tex_files: list = _listed(default_factory=list)
    #: The pipeline and each ``\\cbcheck`` of its files (:class:`chartbook.claims.TexCheckResult`)
    tex_results: list = _listed(default_factory=list)


class NotLookedAt(UserWarning):
    """What a check could not hold against its data, with why: a check with one of these does not end in OK.

    The one way to say it. Whatever else a check warns of is a :class:`Remark` or :class:`Recommended`
    (``tests/test_an_ok_is_of_all_of_it.py`` holds each warning of this module to one of the three).
    """


class Remark(UserWarning):
    """What is worth knowing of something that was looked at: the check can still end in OK."""


class UnreadInputs(NotLookedAt):
    """What is said of the files a paper reads in that were not read: to a person the cause of many once, and ``each`` a text for every note, as ``--json`` lists them."""

    def __init__(self, said: str, each: list):
        super().__init__(said)
        self.each = list(each)


class Recommended(UserWarning):
    """A field that the policy recommends and an entry does not have: one warning each, which a person is shown an entry a line."""

    def __init__(self, file, table: str, field: str):
        super().__init__(f"{file}: [{table}] {field}: recommended, but missing or empty")
        self.table = table
        self.field = field


def display_path(path: Path, relative_to: Optional[Path] = None) -> Path:
    """For a path that a person types; in a message, :func:`shown_file`. Return *path* relative to *relative_to* when it lies beneath it, by that folder's name or by its real one.

    On Windows a person who came to a folder through a link stands in the
    link, by the system's own word, and what ChartBook resolved is not
    beneath it by name.
    """
    if relative_to is None:
        return path
    for folder in (os.path.abspath, os.path.realpath):
        try:
            relative = Path(os.path.relpath(path, folder(relative_to)))
        except (OSError, ValueError):  # different drive on Windows
            continue
        if relative.parts[:1] != ("..",):
            return relative
    return path


def shown_file(path: Path, relative_to: Optional[Path] = None) -> str:
    """The file that something is wrong in, as every command names it: with forward slashes on every system where it is within the project, ``paper/main.tex``.

    A path that a person types is another matter, and is written as the
    system quotes it. One answer named one file ``notes\\outlook.md`` on
    Windows where the problem had no line, and ``notes/outlook.md`` where
    it had one and in the line that counts them.
    """
    shown = display_path(path, relative_to)
    return str(shown) if shown.is_absolute() else shown.as_posix()


def _manifest_file(manifest: dict, pipeline_id: str, base_dir: Path) -> Path:
    """The chartbook.toml that declares *pipeline_id*'s entries."""
    pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
    pipeline_dir = pipeline_manifest.get("pipeline_base_dir", base_dir)
    return Path(pipeline_dir) / "chartbook.toml"


def load_policy(path: Union[str, Path]) -> dict:
    """Read the resolved ``[policy]`` of a catalog's catalog.toml.

    Only the policy table is read — the catalog's member pipelines are not
    loaded and need not exist on this machine, so a pipeline's own CI can
    check itself against the policy of a catalog it is published to.

    :param path: A catalog ``catalog.toml`` or the directory holding one.
    :returns: Dict with ``mode`` and per-object-type ``required`` field lists.
    :raises FileNotFoundError: If there is no such file.
    :raises ValueError: If the file is not valid TOML or its policy is invalid.
    """
    return read_policy(path)[0]


def read_policy(path: Union[str, Path]) -> tuple[dict, bool]:
    """Read the resolved ``[policy]`` of a file, and whether it has one.

    A file with no ``[policy]`` table resolves to the default lists, as
    :func:`load_policy` gives them; the second value says it had none, so
    that ``chartbook run --check --policy`` on a catalog that sets no policy
    gives none.

    :param path: A catalog ``catalog.toml`` or the directory holding one.
    :returns: The policy, and True if the file has a ``[policy]`` table.
    :raises FileNotFoundError: If there is no such file.
    :raises ValueError: If the file is not valid TOML or its policy is invalid.
    """
    path = Path(path)
    if path.is_dir():
        path = path / ("catalog.toml" if (path / "catalog.toml").is_file() else "chartbook.toml")
    if not path.is_file():
        raise FileNotFoundError(f"No policy file found at {path}")
    raw = _parse_toml_file(path)  # a syntax error names the file
    return _resolve_policy(raw, source=str(path)), "policy" in raw


#: Fields of a pipeline's project that a manifest writes in another table,
#: with the table a missing one is said to go in. The build script is
#: ``[scripts] build``; ``[project] build``, the old place, is still read as
#: the same thing, so either satisfies a policy's ``project = ["build"]``.
PROJECT_FIELDS_WRITTEN_IN = {"build": "scripts"}


def active_policy(manifest: dict, policy_path: Union[str, Path, None] = None) -> tuple[Optional[dict], str]:
    """The policy that holds for a project: ``--policy``, else its own ``[policy]``, else the one of this machine's catalog.

    Every command that says whether a rule is met asks here, so that none says "Nothing to review" where another fails.

    :returns: The resolved policy (None for ChartBook's default), and how to name it in a message.
    """
    from chartbook.config import get_default_catalog_path

    if policy_path is not None:
        return read_policy(policy_path)[0], f"the policy in {policy_path}"
    if manifest["project"]["type"] == "catalog":
        return manifest.get("policy"), "the catalog policy"
    if manifest["_policy_declared"]:
        return manifest.get("policy"), "the pipeline's policy"
    machine_catalog = get_default_catalog_path()
    if machine_catalog is not None:
        try:
            policy, given = read_policy(machine_catalog)
            return policy, (f"the policy in {machine_catalog}" if given else "the default policy")
        except FileNotFoundError:
            pass
    return manifest.get("policy"), "the default policy"


def check_required_fields(
    manifest: dict,
    base_dir: Path,
    policy_label: str = "the active policy",
) -> list[Problem]:
    """Report every field the active policy requires that is missing or empty, and warn of recommended ones.

    The policy is the manifest's resolved ``policy``, or ChartBook's default
    (:func:`chartbook.diagnostics.get_active_policy`), which requires that a
    chart names its dataframes and recommends ChartBook's other fields. A field ``[policy.required]`` lists is
    a problem; one ``[policy.recommended]`` lists (or ChartBook recommends,
    for a kind the policy leaves out) is a warning. A missing write-up is a
    problem whatever the policy: the format requires one for each dataframe
    and chart.

    :param policy_label: How to name the policy in messages, so a reader of
        a CI log knows who required the field.

    A missing build script is said to belong in ``[scripts] build``
    (:data:`PROJECT_FIELDS_WRITTEN_IN`), where a manifest writes it now.
    """

    def missing(lists):
        for row in build_diagnostics(manifest, lists=lists):
            if row.metadata_complete:
                continue
            table = "project" if row.object_type == "pipeline" else f"{row.object_type}s.{row.identifier}"
            toml_file = _manifest_file(manifest, row.pipeline_id, base_dir)
            # DiagnosticRow carries the missing fields ", "-joined for the CSV
            for field in row.missing_fields.split(", "):
                yield toml_file, PROJECT_FIELDS_WRITTEN_IN.get(field, table) if table == "project" else table, field

    problems = []
    for toml_file, table, field in missing(("required",)):
        said = f"required by {policy_label}, but missing or empty"
        if table.startswith("charts.") and field == "depends_on":
            said = (
                'a chart names the dataframes it is drawn from, and this one names none. Write depends_on = ["dataframe/<name>"], '
                "or depends_on = [] where it is drawn from no data"
            )
        problems.append(Problem(toml_file, table, field, said))
    for toml_file, table, field in missing(("recommended",)):
        warnings.warn(Recommended(shown_file(toml_file, base_dir), table, field), stacklevel=2)
    return problems


def check_paths(
    manifest: dict, base_dir: Path, skip_outputs: bool = False, not_built: Optional[list] = None
) -> list[Problem]:
    """Report every declared file that does not exist on disk.

    :param skip_outputs: If True, do not report missing data files, charts
        or notebooks. These are what a pipeline builds, so a checkout that
        has not run it has none of them. Files kept in the repository are
        still checked: write-ups, notes, the README, the logo and favicon.
    :param not_built: A list that each output that is not there is added
        to, as a :class:`Problem` whose message begins :data:`NOT_BUILT_YET`,
        and not reported: what ``chartbook run --check`` lists, and does not
        count. The files kept in the repository are checked as ever.
    """
    from chartbook.conf_validation import FolderNotFileError
    from chartbook.identity import GitFileStatus

    problems = []
    try:
        missing_files = validate_source_files(manifest, base_dir)
    except FolderNotFileError as error:
        # Listed as a finding, as a path not there is; the rest of the paths are checked once it names its file
        return [Problem(error.file, error.table, "path", error.said)]
    gathered = not_built is not None
    # A lone pipeline that has built nothing yet (a project just made, a
    # fresh clone) lacks every output, which is not a mistake in its
    # manifest; told as `chartbook docs build` tells it
    unbuilt = (
        not skip_outputs
        and not gathered
        and manifest["project"].get("type") == "pipeline"
        and built_nothing(manifest, missing_files)
    )
    git_of: dict = {}  # git's answers for each folder, asked once
    for missing in missing_files:
        output = missing.file_type in OUTPUT_FILE_TYPES
        if output and skip_outputs and not gathered:
            continue
        if missing.file_type in ("logo", "favicon"):
            toml_file = Path(base_dir) / "chartbook.toml"
            table, field = "project", missing.file_type
        elif missing.file_type == "readme":
            toml_file = _manifest_file(manifest, missing.pipeline_id, base_dir)
            table, field = "project", "readme"
        else:
            section, field = DECLARED_FILES[missing.file_type]
            toml_file = _manifest_file(manifest, missing.pipeline_id, base_dir)
            table = f"{section}.{missing.item_id}"

        try:
            rel_missing = str(Path(missing.file_path).relative_to(toml_file.parent))
        except ValueError:
            rel_missing = str(missing.file_path)
        # Said from the project's folder, as an output's is: a note's, a write-up's and the README's came whole, from the disk's root
        shown = _from_its_folder(missing.file_path, toml_file.parent)

        if unbuilt or (output and gathered):
            message = f"{NOT_BUILT_YET}: {shown}"
        elif is_glob_pattern(rel_missing):
            message = f"no files match {shown}"
        elif Path(missing.file_path).is_dir() and missing.file_type != "model_metrics":
            # A directory of scores is not the scores file. Every other output directory is empty of files that count
            message = f"the folder holds no file: {shown}"
        else:
            message = f"file not found: {shown}"
            if not output:  # kept in git, and not built
                at = toml_file.parent
                git_of.setdefault(at, GitFileStatus(at))
                message = deleted_said(shown, Path(missing.file_path), git_of[at]) or message
        if missing.file_type == "readme" and not _declares_a_readme(toml_file):
            message += " (the default: [project] readme names no other)"
        if field == "path" and missing.file_type in DECLARED_FILES and _kept(manifest, missing):
            # A costly output: the store may have it (docs_src/design/keep.md)
            message += "; it is marked keep = true, and `chartbook restore` puts it back where the store has a version of it"
        (not_built if output and gathered else problems).append(Problem(toml_file, table, field, message))

    # A kept output where a `chartbook restore` was cut short, or is running now: the files there may not be all of
    # it, and it is not on disk, as `chartbook run` and `chartbook snapshot` count it
    if not skip_outputs or gathered:
        from chartbook import built
        from chartbook.hashing import cut_short, find_files
        from chartbook.snapshot import cut_short_said, files_gone, gone_said
        from chartbook.store import PathTooLongError

        noted: dict = {}  # what the last build of each pipeline's folder left

        listed = {(missing.pipeline_id, DECLARED_FILES[missing.file_type][0], missing.item_id)
                  for missing in missing_files if missing.file_type in DECLARED_FILES}
        for pipeline_id in _working_pipeline_ids(manifest):
            pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
            pipeline_dir = Path(pipeline_manifest.get("pipeline_base_dir", base_dir))
            for section in ("dataframes", "models", "files", "charts", "notebooks"):
                for item_id, entry in (pipeline_manifest.get(section) or {}).items():
                    declared = entry.get("path") if isinstance(entry, dict) and entry.get("keep") is True else None
                    if not isinstance(declared, str) or not declared.strip() or (pipeline_id, section, item_id) in listed:
                        continue
                    full_path = Path(os.path.normpath(pipeline_dir / declared))
                    left = cut_short(full_path)
                    if left is not None:
                        (not_built if gathered else problems).append(Problem(
                            _manifest_file(manifest, pipeline_id, base_dir), f"{section}.{item_id}", "path",
                            (f"{NOT_BUILT_YET}: " if gathered else "") + cut_short_said(str(full_path), left),
                        ))
                        continue
                    # And one that has lost some of the files the last build here left: the next build would make those again
                    try:
                        found = find_files(full_path)
                    except (OSError, PathTooLongError):
                        continue  # said by what reads the output
                    if found is None or not found.files or found.single:
                        continue
                    if pipeline_dir not in noted:
                        noted[pipeline_dir] = built.left(pipeline_dir) or {}
                    gone = files_gone(full_path, found, noted[pipeline_dir], directory=pipeline_dir)
                    if gone is not None and gone.files:
                        (not_built if gathered else problems).append(Problem(
                            _manifest_file(manifest, pipeline_id, base_dir), f"{section}.{item_id}", "path",
                            (f"{NOT_BUILT_YET}: " if gathered else "")
                            + f"{gone_said(declared, gone)}, which the last build here left; it is marked keep = true, and "
                            f"`chartbook restore` puts them back where the store has them",
                        ))

    # A series' write-up. The build does not render these yet, so nothing
    # else notices when one is missing.
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        pipeline_dir = Path(pipeline_manifest.get("pipeline_base_dir", base_dir))
        for dataframe_id, dataframe in (pipeline_manifest.get("dataframes") or {}).items():
            for key, series in (dataframe.get("series") or {}).items():
                docs_path = series.get("docs_path")
                if docs_path and not (pipeline_dir / docs_path).is_file():
                    problems.append(
                        Problem(
                            pipeline_dir / "chartbook.toml",
                            f"dataframes.{dataframe_id}.series.{key}",
                            "docs_path",
                            f"file not found: {_from_its_folder(pipeline_dir / docs_path, pipeline_dir)}",
                        )
                    )
    return problems


def _from_its_folder(path, folder) -> str:
    """A file of a project as a finding names it: from the project's folder, with ``/``, where it is inside it; else as it is."""
    try:
        return Path(os.path.abspath(path)).relative_to(os.path.abspath(folder)).as_posix()
    except ValueError:
        pass
    try:  # by another spelling of the folder: a link, or macOS's /private
        return Path(path).resolve().relative_to(Path(folder).resolve()).as_posix()
    except (ValueError, OSError):
        return str(path)


def _declares_a_readme(toml_file) -> bool:
    """Whether a manifest says ``[project] readme`` itself: ``README.md`` is looked for where it does not."""
    from chartbook.manifest import _parse_toml_file

    try:
        project = _parse_toml_file(Path(toml_file)).get("project")
    except (OSError, ValueError):
        return True  # said of the file by what reads it
    declared = project.get("readme") if isinstance(project, dict) else None
    return isinstance(declared, str) and bool(declared.strip())


def check_model_metrics(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report every model metrics file that is there and is not well formed.

    A metrics file is one flat JSON object of scores. A missing file is
    :func:`check_paths`'s business, not this function's.
    """
    from chartbook.models import read_metrics

    problems = []
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        pipeline_dir = Path(pipeline_manifest.get("pipeline_base_dir", base_dir))
        for model_id, model in (pipeline_manifest.get("models") or {}).items():
            declared = model.get("metrics_path")
            if not declared or not (pipeline_dir / declared).is_file():
                continue
            try:
                read_metrics(pipeline_dir / declared)
            except (OSError, ValueError) as error:
                problems.append(
                    Problem(
                        pipeline_dir / "chartbook.toml",
                        f"models.{model_id}",
                        "metrics_path",
                        str(error),
                    )
                )
    return problems


def check_glob_names(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report an asset's path that names a file or folder with a glob character in its name.

    Its files are found as they are named, but a reader takes the declared
    path for a pattern (:func:`chartbook.hashing.glob_named`), so
    ``chartbook snapshot`` refuses it. A folder above the pipeline's own,
    such as ``Research [2026]/``, is not part of the path and is fine.
    """
    from chartbook.hashing import glob_named, glob_named_said

    problems = []
    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for section in _DECLARING:
            for name, entry in (pipeline_manifest.get(section) or {}).items():
                path = entry.get("path") if isinstance(entry, dict) else None
                if not isinstance(path, str) or not path.strip():
                    continue
                named = glob_named(path, os.path.normpath(os.path.join(pipeline_dir, path)))
                if named is not None:
                    problems.append(
                        Problem(pipeline_dir / "chartbook.toml", f"{section}.{name}", "path", glob_named_said(path, named))
                    )
    return problems


def _names_apart_by_capitals(names) -> list[list[str]]:
    """The groups of names that are one name but for their capitals: ``[["Beta", "beta"]]``."""
    groups: dict = {}
    for name in names:
        groups.setdefault(str(name).casefold(), []).append(str(name))
    return [group for group in groups.values() if len(group) > 1]


def check_index_columns(manifest: dict, base_dir: Path, skip_outputs: bool = False) -> list[Problem]:
    """Warn of a dataframe whose parquet file has the column pandas makes of an index, or a level of one, with no name.

    pandas writes a frame's index into a parquet file, and one with no name
    becomes the column ``__index_level_0__``. Where it holds row positions
    left from an earlier step, they shift when a pull has more rows, and
    the rows a pin of the dataframe names are then in no rebuild
    (``docs_src/design/pins-and-rebuilds.md``, "The pandas index column").
    It cannot be left out by its name: a frame indexed by date writes its
    dates there. So this is a warning and no problem, with the two ways
    out. A file that is not built, or cannot be read, is passed over:
    other checks say that. So is every file when *skip_outputs* is set: a
    check that is not to look at what a build writes opens none of it.

    Columns that differ only in their capitals are said from the same look
    at the file: DuckDB takes ``beta`` for ``Beta`` and says nothing.
    """
    from chartbook import formats, rowhash

    if skip_outputs:
        return []
    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for name, entry in (pipeline_manifest.get("dataframes") or {}).items():
            path = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(path, str) or not path.strip():
                continue
            try:
                reading = formats.declared(entry)
                table = rowhash.Table(
                    os.path.normpath(os.path.join(pipeline_dir, path)), reading.get("format"), reading.get("read_options")
                )
                found = rowhash.index_columns_of(table)
                alike = _names_apart_by_capitals(table.schema().names())
            except Exception:  # noqa: BLE001 - whatever a file that is no table raises: said elsewhere
                continue
            if alike:
                warnings.warn(
                    f"{pipeline_dir / 'chartbook.toml'}: [dataframes.{name}] has columns whose names differ only in capitals: "
                    f"{'; '.join(', '.join(repr(column) for column in group) for group in alike[:5])}. ChartBook and polars keep "
                    f"them apart, but SQL (`data.sql`, DuckDB) does not: a query for one may be given the other, with no error. "
                    f"Rename one of them.",
                    Remark,
                    stacklevel=2,
                )
            if found:
                warnings.warn(
                    f"{pipeline_dir / 'chartbook.toml'}: [dataframes.{name}] path: {rowhash.index_column_said(found)}.",
                    Remark,
                    stacklevel=2,
                )
    return []


def check_tables_are_read(manifest: dict, base_dir: Path, skip_outputs: bool = False) -> list[Problem]:
    """Whether each dataframe that is on disk can be read as the table ``chartbook.toml`` says it is.

    A file cut short, a page of HTML saved as parquet, a CSV with its
    columns separated by semicolons: ``chartbook run`` said Built, and
    nothing said more until something loaded it. The columns alone are
    read, of each parquet file of a folder too. One that is not built is
    passed over, and one that this machine will not open now, which says
    nothing of the table.
    """
    from chartbook import formats, hashing, rowhash

    problems = []
    for pipeline_id, pipeline_dir in {} if skip_outputs else get_pipeline_dirs(manifest).items():
        for name, entry in (get_pipeline_manifest(manifest, pipeline_id).get("dataframes") or {}).items():
            path = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(path, str) or not path.strip():
                continue
            full, found = os.path.normpath(os.path.join(pipeline_dir, path)), None
            try:
                found = hashing.find_files(Path(full))
                if found is None or not found.files:
                    continue  # not built: said elsewhere
                reading = formats.declared(entry)
                read = formats.reading(full, reading.get("format"), reading.get("read_options"))
                opened = formats.files_of(full, read)  # not Spark's _SUCCESS, nor a README beside the parts
                if formats.is_another_programs(full, read, opened or found.files):
                    continue  # another program's (a workbook, a map, a database), which that program may read
                parts = opened if len(opened) > 1 and read.format == "parquet" else ()
                for one in (*parts, full):  # the reader takes the columns of the first part for those of all
                    rowhash.Table(str(one), reading.get("format"), reading.get("read_options")).schema()
            except rowhash.NotRead as error:
                said = str(error)
            except OSError:
                # The system maps no file with nothing in it, and says no more than that; any other is this machine's trouble
                empty = [file.name for file in found.files if file.stat().st_size == 0] if found is not None else []
                if not empty:
                    continue
                said = f"{empty[0]} is empty, which is no table."
            except (rowhash.NotHashed, MemoryError, RuntimeError, ValueError):
                continue  # not a word of the table: its footer is very large, or the entry is wrong
            else:
                continue
            if hashing.lfs_pointer(found.files) is not None:
                continue  # not fetched: said elsewhere
            problems.append(Problem(Path(pipeline_dir) / "chartbook.toml", f"dataframes.{name}", "path", said))
    return problems


#: A run of digits, or a date with ``-`` or ``_`` between its parts
#: (``2026``, ``2026-10``, ``20261027``, ``2026_10``): what tells one file
#: of a set from the others
_NUMBER_OR_DATE = re.compile(r"[0-9]+(?:[-_][0-9]+)*")

#: The sections and fields whose files belong to an asset already
_DECLARING = ("dataframes", "charts", "notebooks", "notes", "models", "files")
_DECLARING_FIELDS = ("path", "docs_path", "metrics_path", "excel_path")


def _counts(run: str) -> bool:
    """Whether a run can tell one file of a set from another: a date, or a number of two digits or more.

    ``v2`` beside ``v1``, or ``.h5`` beside ``.h4``, is more often a version
    or a format than a part.
    """
    return len(run) - run.count("-") - run.count("_") >= 2


class _Declared:
    """Which files the manifest's paths name, asked one folder at a time.

    A path to a file names that file, and one to a folder every file under
    it. A glob is matched only when its root is the folder asked about or
    holds it, so a check does not walk folders it has no question about.
    A folder is known by what the disk says it is (its device and inode),
    so a link to it, or its name in another case on macOS or Windows, is
    the same folder. A file's name is compared without regard to case:
    two names that differ only in it are one file on those disks, and on
    the others the warning is the one left unsaid.
    """

    def __init__(self, manifest: dict):
        from chartbook.hashing import is_pattern, split_glob

        self._ids: dict = {}
        self._files: dict = {}  # a folder: the names of the files named in it
        self._folders: list = []  # folders named, and so everything under them
        self._globs: list = []  # (the folder a glob starts in, the glob)
        self._asked: dict = {}
        for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
            pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
            for section in _DECLARING:
                for entry in (pipeline_manifest.get(section) or {}).values():
                    for field in _DECLARING_FIELDS:
                        path = entry.get(field) if isinstance(entry, dict) else None
                        if not isinstance(path, str) or not path.strip():
                            continue
                        full = os.path.join(pipeline_dir, path)
                        if is_pattern(full):
                            root, pattern = split_glob(full)
                            self._globs.append((self.id(root), pattern))
                        elif os.path.isdir(full):
                            self._folders.append(self.id(full))
                        else:
                            folder, name = os.path.split(os.path.abspath(full))
                            self._files.setdefault(self.id(folder), set()).add(name.casefold())

    def id(self, folder) -> tuple:
        """What a folder is, whatever it is called: its device and inode, or its path if it is not there."""
        key = str(folder)
        if key not in self._ids:
            try:
                found = os.stat(key)
            except OSError:
                found = None
            # A file system that gives no inode (some network shares) is known by the path
            self._ids[key] = (
                (found.st_dev, found.st_ino) if found and found.st_ino else (None, os.path.normcase(os.path.realpath(key)))
            )
        return self._ids[key]

    def names_in(self, folder: str) -> Optional[set]:
        """The names, case folded, of the files in *folder* that some path names; None if a folder named holds them all."""
        asked = self.id(folder)
        if asked not in self._asked:
            real = Path(os.path.realpath(folder))
            above = {self.id(each) for each in (real, *real.parents)}
            if any(named in above for named in self._folders):
                names = None
            else:
                names = set(self._files.get(asked, ()))
                for root, pattern in self._globs:
                    if root in above:
                        for match in glob.glob(pattern, recursive=True):
                            parent, name = os.path.split(match)
                            if self.id(parent) == asked:
                                names.add(name.casefold())
            self._asked[asked] = names
        return self._asked[asked]


def check_siblings(manifest: dict, base_dir: Path) -> list[Problem]:
    """Warn about a dataframe whose path names one file of a set.

    ``transcripts_2026.parquet``, beside ``transcripts_2014.parquet`` to
    ``transcripts_2025.parquet``, is most likely one year of a dataset
    that is all of them. Only the dataframe's own folder is looked at. A
    sibling is a file named as it is but for its runs of digits or dates,
    each of the same shape as the file's, with as many digits in each part
    (``2026-10`` stands beside ``2025-12``, not beside ``2025`` or
    ``2026-9``; ``yields_10y`` beside ``yields_30y``, not beside
    ``yields_2y``). One run that differs must be a date or a number of two
    digits or more. A file that some path of the manifest names already (a
    dataframe's, a model's, a glob's) is not one, and it takes two. The
    warning gives the glob that names them all, each run that differs
    written ``*``, or ``[0-9]`` for each digit where a ``*`` would take in
    a file that is not one of them. It is a warning and not a problem: the
    one file may be what was meant.

    Models are not looked at: a model's path cannot be a glob, and a number
    in a model's name more often marks an old version than a part.
    """
    from chartbook.hashing import is_ignored

    declared: Optional[_Declared] = None  # read once some dataframe has siblings
    listed: dict = {}  # a folder: the names of its files
    matched: dict = {}  # (a folder, a pattern): the names that match, with their runs
    undeclared: dict = {}  # (a folder, a pattern): those of them that no path of the manifest names

    def matches(folder: str, head: str, pattern: str, tail: str) -> list:
        if (folder, pattern) not in matched:
            if folder not in listed:
                try:
                    with os.scandir(folder) as entries:
                        listed[folder] = [e.name for e in entries if e.is_file() and not is_ignored(e.name)]
                except OSError:
                    listed[folder] = []
            fullmatch = re.compile(pattern).fullmatch
            matched[folder, pattern] = [
                (name, found.groups())
                for name in listed[folder]
                if name.startswith(head) and name.endswith(tail) and (found := fullmatch(name))
            ]
        return matched[folder, pattern]

    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        toml_file = shown_file(pipeline_dir / "chartbook.toml", base_dir)
        for dataframe_id, dataframe in (pipeline_manifest.get("dataframes") or {}).items():
            path = dataframe.get("path")
            if not isinstance(path, str) or not path.strip() or is_glob_pattern(path):
                continue
            folder, name = os.path.split(os.path.join(pipeline_dir, path))
            runs = list(_NUMBER_OR_DATE.finditer(name))
            if not any(_counts(run.group()) for run in runs) or not os.path.isfile(os.path.join(folder, name)):
                continue
            # The name with each run as a group of its own shape
            pattern, last = "", 0
            for run in runs:
                shape = re.sub("[0-9]+", lambda digits: "[0-9]{%d}" % len(digits.group()), re.escape(run.group()))
                pattern += re.escape(name[last : run.start()]) + f"({shape})"
                last = run.end()
            head, tail = name[: runs[0].start()], name[last:]
            pattern += re.escape(tail)
            found = matches(folder, head, pattern, tail)
            if all(other == name for other, _ in found):
                continue
            declared = declared or _Declared(manifest)
            named = declared.names_in(folder)
            if named is None:
                continue
            if (folder, pattern) not in undeclared:
                undeclared[folder, pattern] = [(other, groups) for other, groups in found if other.casefold() not in named]
            siblings = [(other, groups) for other, groups in undeclared[folder, pattern] if other != name]
            differ = {i for i, run in enumerate(runs) if any(groups[i] != run.group() for _, groups in siblings)}
            if len(siblings) < 2 or not any(_counts(runs[i].group()) for i in differ):
                continue

            # Each run that differs a *, unless that would take in a file that is
            # not one of them (transcripts_sample.parquet): then a digit for a digit
            glob_name, exact, last = "", "", 0
            for i, run in enumerate(runs):
                between = name[last : run.start()]
                glob_name += between + ("*" if i in differ else run.group())
                exact += between + (re.sub("[0-9]", "[0-9]", run.group()) if i in differ else run.group())
                last = run.end()
            ours = {name, *(other for other, _ in found)}
            takes = re.compile(fnmatch.translate(glob_name + tail)).match
            if any(takes(other) and other not in ours for other in listed[folder]):
                glob_name = exact
            cut = max(path.rfind("/"), path.rfind("\\")) + 1
            # Written with / on any system: a \ in a TOML string starts an escape
            suggested = (path[:cut] + glob_name + tail).replace("\\", "/").replace('"', '\\"')
            names = [other for other, _ in siblings]
            if len(names) <= 3:
                shown = ", ".join(sorted(names))
            else:
                shown = f"{min(names)} … {max(names)}"  # all of one length, so in the order of their numbers
            but_for = "a number or date" if len(differ) == 1 else "numbers or dates"
            warnings.warn(
                f"{toml_file}: [dataframes.{dataframe_id}] path: {path} may be one file of a set: no asset "
                f"declares the {len(names)} files beside it named the same but for {but_for} ({shown}). "
                f"If they are one dataset, write path = \"{suggested}\".",
                Remark,
                stacklevel=2,
            )
    return []


def _dependency_table(key: str) -> str:
    """A dependency's table as TOML writes it: ``dependencies."scope/name"``."""
    bare = all(c.isascii() and (c.isalnum() or c in "_-") for c in key)
    return f"dependencies.{key}" if bare else f'dependencies."{key}"'


def _pipeline_at(directory: Path) -> Optional[str]:
    """What is wrong with *directory* as a pipeline; None if nothing is."""
    if not directory.is_dir():
        return f"directory not found: {directory}"
    toml_file = directory / "chartbook.toml"
    if not toml_file.is_file():
        return (
            f"no chartbook.toml in {directory}; a dependency is a pipeline, "
            f"and its chartbook.toml is what says what it has"
        )
    try:
        raw = _read_manifest_file(directory)
        project_type = resolve_project_type(raw, source=str(toml_file))
    except (ValueError, OSError) as error:
        return str(error)  # these name the file themselves, a syntax error included
    if project_type != "pipeline":
        return (
            f"{directory} is a catalog, not a pipeline; depend on the "
            f"pipelines it lists"
        )
    return None


def _lockfile_for(pipeline_dir: Path, dependencies: Optional[dict]):
    """A pipeline's lockfile; with its *dependencies*, as `chartbook lock inputs` will take it, each pin under the key the manifest gives it now."""
    from chartbook import lock

    return lock.read_lock(pipeline_dir) if dependencies is None else lock.read_for(pipeline_dir, dependencies)


def _fetched_checkout(pipeline_dir: Path, key: str, entry: dict, dependencies: Optional[dict] = None) -> Optional[Path]:
    """Where a ``git`` dependency's files are on this disk, if it was fetched.

    That is the checkout of the commit ``chartbook.lock`` names, in the git
    cache. Nothing is fetched here: a check does not use the network.
    """
    from chartbook import lock
    from chartbook.gitcache import default_git_cache, local_url

    try:
        locked = _lockfile_for(pipeline_dir, dependencies)
    except lock.LockError:
        return None
    for listed in locked.dependencies if locked is not None else []:
        commit = listed.get("location", {}).get("commit")
        if listed.get("id") == key and commit:
            try:
                url = local_url(entry["git"], pipeline_dir)
                return default_git_cache().find(url, commit)
            except ValueError:
                return None
    return None


def _cloned_here(pipeline_dir: Path, entry: dict) -> bool:
    """Whether the git cache has the clone of a ``git`` dependency, with a checkout of it or not."""
    from chartbook.gitcache import default_git_cache, local_url

    try:
        return default_git_cache().repo_path(local_url(entry["git"], pipeline_dir)).is_dir()
    except ValueError:
        return False


@functools.lru_cache(maxsize=256)
def _repository_top(directory: str) -> Optional[Path]:
    """The top of the git repository a directory is in, a submodule's superproject's if it is one; None if in none."""
    import subprocess

    from chartbook.identity import _git_environment

    try:
        found = subprocess.run(
            ["git", "-C", directory, "rev-parse", "--show-superproject-working-tree", "--show-toplevel"],
            capture_output=True, text=True, check=True, env={**_git_environment(), "GIT_OPTIONAL_LOCKS": "0"},
            # A path: its bytes as they are, as the file system takes them back
            encoding="utf-8", errors="surrogateescape"
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    lines = [line for line in found.stdout.splitlines() if line.strip()]
    return Path(lines[0]).resolve() if lines else None


def _elsewhere(pipeline_dir: Path, other: Path) -> str:
    """Where a path dependency is, when that makes it work on this machine only: in another git repository than the pipeline's own, or in none; empty otherwise."""
    mine = _repository_top(str(Path(pipeline_dir).resolve()))
    if mine is None:
        return ""
    theirs = _repository_top(str(Path(other).resolve()))
    if theirs is None:
        return "in no git repository"
    return "" if theirs == mine else "in another git repository"


def _id_at(directory: Path) -> Optional[str]:
    """The ID the pipeline in a directory gives itself, if it can be worked out."""
    try:
        from chartbook.identity import derive_pipeline_id

        raw = tomlfile.read(directory / "chartbook.toml")
        project = raw.get("project") or {}
        # A [project] that is not a table gives no ID: the manifest is broken there
        return derive_pipeline_id(project, directory) if isinstance(project, dict) else None
    except (OSError, ValueError):
        return None


def _quoted(key: str) -> str:
    return f'"{key}"'


def _names_a_dependency_declares(dep_dir: Path, kind: str) -> set[str]:
    """The names of the assets of *kind* the pipeline in *dep_dir* declares (merging ``[project] includes``)."""
    from chartbook.refs import KIND_TABLES
    from chartbook.resolve import declared_assets

    return set(declared_assets(dep_dir).get(KIND_TABLES.get(kind, ""), []))


def _columns_of_a_dependency_dataframe(dep_dir: Path, name: str) -> set[str]:
    """The series a dependency's dataframe declares and the columns its built file has; empty where neither can be told."""
    from chartbook import formats
    from chartbook.manifest import read_merged_manifest

    raw, _ = read_merged_manifest(dep_dir)
    entry = (raw.get("dataframes") or {}).get(name)
    if not isinstance(entry, dict):
        return set()
    series = entry.get("series") if isinstance(entry.get("series"), dict) else {}
    columns = set(series)
    path = entry.get("path")
    if isinstance(path, str) and path.strip():
        full = Path(os.path.normpath(os.path.join(dep_dir, path)))
        if full.exists():
            try:
                reading = formats.declared(entry)
                columns |= set(
                    formats.scan(str(full), format=reading.get("format"), read_options=reading.get("read_options"))
                    .collect_schema()
                    .names()
                )
            except Exception:  # noqa: BLE001 - its declared series are what can be told
                pass
    return columns


def _dependency_dir(pipeline_dir: Path, key: str, entry: dict) -> Optional[Path]:
    """The directory a dependency's files are in; None if they are not here."""
    if entry.get("_store"):
        return None  # named by its ID alone: its snapshots are in the store, no folder of it
    if "git" in entry:
        return _fetched_checkout(pipeline_dir, key, entry)
    return Path(entry["_resolved_path"])


def _pinned_asset_names(pipeline_dir: Path, key: str) -> Optional[set[str]]:
    """The assets ``chartbook.lock`` pins of the dependency *key*, by their name in it (``claim/peak``, ``rates``).

    None where the lockfile pins nothing of it (not pinned yet, or no lockfile):
    then nothing can be said of a link into it.
    """
    from chartbook import lock

    try:
        locked = lock.read_lock(pipeline_dir)
    except lock.LockError:
        return None
    listed = next((listed for listed in locked.dependencies if listed.get("id") == key), None) if locked is not None else None
    prefix = f"{key}:"
    pinned = {asset_id: record for asset_id, record in locked.assets.items() if asset_id.startswith(prefix)} if listed is not None else {}
    if listed is None or not lock.holds_a_pin(listed, pinned):
        return None  # listed and not pinned: no store had a snapshot of it yet
    return {asset_id[len(prefix):] for asset_id in pinned}


def _and_not_locked(pipeline_dir: Path, key: str, kind: str, pinned: set[str], manifest: dict) -> set[str]:
    """*pinned*, and with it the assets of *kind* in the pinned snapshot that a lockfile does not list.

    A chart, a note or a table to show is in the lockfile only where its
    owner says ``lock = true``, and is read from the snapshot all the same.
    """
    from chartbook import sourcing
    from chartbook.lock import LOCKED_KINDS

    if kind in LOCKED_KINDS or _pinned_in_results_mode(pipeline_dir, key):
        return pinned
    return pinned | {name for name in sourcing._stored_elsewhere(key, manifest, pipeline_dir) if name.startswith(f"{kind}/")}


def _not_told_of_the_pin(pipeline_dir: Path, key: str, qref, raw_href: str, pinned: set[str], manifest: dict) -> Optional[str]:
    """What is wrong with a link to an asset of a dependency that the lockfile does not list; None where nothing is, or where that cannot be told here, which is warned of."""
    from chartbook.sourcing import NotKnownError

    try:
        names = _and_not_locked(pipeline_dir, key, qref.kind, pinned, manifest)
    except NotKnownError as error:
        warnings.warn(NotLookedAt(f"whether {key} has the {qref.kind} {qref.name!r} that {raw_href!r} names was not checked: {error}"), stacklevel=2)
        return None
    return None if f"{qref.kind}/{qref.name}" in names else _gone_from_the_pin(pipeline_dir, key, qref, names)


def _linked_dir(pipeline_dir: Path, key: str) -> Optional[Path]:
    """The folder that ``chartbook link`` has reads of a dependency follow, whose pin is then not in use; None where it is not linked."""
    from chartbook import links

    try:
        link = links.link_of(pipeline_dir, key)
    except (ValueError, OSError):
        return None  # said by what reads the links
    return Path(link[1]) if link else None


def _uncompared(pipeline_dir: Path, key: str, entry: dict, pinned: Optional[set[str]]) -> str:
    """What a warning that *key* is not pinned, or not fetched here, adds of the numbers cited from it.

    Nothing of a linked folder, whose values are read, pinned or not. Nor
    of one that is pinned: its values are read from the store, and one that
    is not there is a problem. But with ``mode = "results"`` that one is
    passed over, where git here does not have the commit pinned.
    """
    if _linked_dir(pipeline_dir, key) is not None:
        return ""
    if key not in (pinned or ()):
        return f" {NOT_COMPARED}"
    return f" {COMPARED_FROM_THE_STORE}" if entry.get("mode") == "results" else ""


def _pinned_keys(pipeline_dir: Path, dependencies: Optional[dict] = None) -> Optional[set[str]]:
    """The dependency keys a pipeline's lockfile pins something of; empty with no lockfile.

    One that is listed with nothing of it pinned, as `chartbook lock inputs` leaves one that has no snapshot yet, is not among them.

    None if there is a lockfile and it cannot be read: a warning says so,
    and no dependency is then said to be unpinned on its account.
    """
    from chartbook import lock

    lock_path = pipeline_dir / lock.LOCK_FILE
    try:
        locked = _lockfile_for(pipeline_dir, dependencies)
    except lock.LockError as error:
        detail = str(error).removeprefix(f"Cannot read {lock_path}: ").partition("\n")[0]  # what to do is with the problem that names the lockfile
        warnings.warn(NotLookedAt(f"{lock_path}: not checked. {detail[:1].upper()}{detail[1:]}"), stacklevel=3)
        return None
    if locked is None:
        return set()
    return {
        listed["id"] for listed in locked.dependencies
        if listed.get("id") and (lock.holds_a_pin(listed, {**locked.assets_of(listed["id"]), **locked.earlier_of(listed["id"])}) or (listed.get("location") or {}).get("commit"))
    }


def _asks_for_too_little(pipeline_dir: Path, toml_file: Path) -> Optional[Problem]:
    """A manifest whose ``requires_chartbook`` admits a ChartBook that cannot read the pipeline's lockfile; None where it does not.

    A lockfile of this version (:data:`chartbook.lock.SCHEMA`) is read
    by ChartBook :data:`chartbook.lock.SINCE` and later. An earlier one
    says only which version it reads, unless the manifest tells it that it
    is too old: then it says what to install. ``chartbook lock inputs`` raises the
    line when it writes such a lockfile; this is for one that was put back,
    merged, or could not be written. A manifest without the key says
    nothing of versions, and is not held to any; nor is one whose lockfile
    git ignores, which reaches no one else.
    """
    from chartbook import lock

    try:
        locked = lock.read_lock(pipeline_dir)
    except lock.LockError:
        return None  # said already, by _pinned_keys
    if locked is None or locked.read_as != lock.SCHEMA:
        return None
    found = lock.floor_wanted(pipeline_dir)
    if found is None:
        return None
    text, was, now = found
    # Only where `chartbook lock inputs` can: a line it cannot rewrite in place, or a file it cannot write, is the user's
    by_lock = "" if lock.cannot_be_raised(toml_file, text, now) else " (`chartbook lock inputs` does)"
    return Problem(
        toml_file, "project", "requires_chartbook",
        f'"{was}" admits a ChartBook that cannot read {lock.LOCK_FILE}, which is of a version that began with '
        f'{lock.SINCE}: such a one says only which version it reads. Write "{now}"{by_lock}, and it '
        f"is told to upgrade, and how",
    )


def _not_on_this_machine(pipeline_dir: Path, key: str, entry: dict, directory: Path, dependencies: Optional[dict] = None) -> tuple[str, bool]:
    """What to say of a ``path`` dependency whose folder is not here, and whether the pipeline builds without it.

    It builds when the lockfile pins it from that path, and the store has
    every pin whole (``chartbook run --frozen`` reads nothing else). The
    store is looked in only when it is a folder: a check uses no network,
    and with a bucket the lockfile is taken at its word, which ``chartbook
    lock inputs --check`` checks.
    """
    from chartbook import lock, snapshot
    from chartbook.config import without_credentials
    from chartbook.store import StoreError, default_store

    try:
        locked = _lockfile_for(pipeline_dir, dependencies)
    except lock.LockError:
        locked = None  # said already, by _pinned_keys
    from chartbook import standins

    from chartbook.multi_store import with_dependencies

    pinned = next((e for e in (locked.dependencies if locked else []) if e.get("id") == key), None)
    try:
        store, unopened = with_dependencies(pipeline_dir, default_store()), None
    except (OSError, ValueError, StoreError) as error:  # a URL no store is made from
        _withdrawn(error)
        store, unopened = None, error
    folder = store if standins.reads_here(store) else None
    advice = lock.name_it_by_its_id(key, pinned, lambda: snapshot.readable_snapshots(folder)[0] if folder else [])
    records = [r for r in locked.assets_of(key).values() if r.get("content_hash")] if pinned else []
    if pinned and locked.earlier and folder is not None:
        # What a lockfile of an earlier version held of it, and still pins where it is written again
        try:
            records += list(
                lock.still_pinned(locked.earlier_of(key), pinned, folder, lambda: snapshot.readable_snapshots(folder)[0]).values()
            )
        except (StoreError, OSError, ValueError, snapshot.SnapshotError) as error:
            _withdrawn(error)
    # A record kept of an earlier lockfile is a pin only where its bytes are (lock.still_pinned)
    try:
        records = [r for r in records if lock.in_lockfile(r) or folder is None or folder.has(r["content_hash"], lock.pinned_pipeline(pinned))]
    except (StoreError, OSError, ValueError, snapshot.SnapshotError) as error:
        _withdrawn(error)
        return (
            f"directory not found: {directory}, and the store cannot be read "
            f"({without_credentials(str(error))}). {advice}",
            False,
        )
    # Pinned, too, by the snapshot its entry names, with none of its assets in the lockfile
    if not (records or lock.names_a_snapshot(pinned)) or lock._declared_elsewhere(pinned, lock._dependency_entry(key, entry)):
        return (
            f"directory not found: {directory}. Nothing of it is pinned from there, so nothing of it "
            f"can be read on this machine. {advice}",
            False,
        )
    if unopened is not None:
        return (
            f"directory not found: {directory}, and the store cannot be opened "
            f"({without_credentials(str(unopened))}). {advice}",
            False,
        )
    try:
        whole = folder is None or _held_whole(pinned, records, folder)
    except (StoreError, OSError, ValueError, snapshot.SnapshotError) as error:  # a store that cannot be read, a half-synced store.json
        _withdrawn(error)
        # What the system says names the store's path, which may carry a password (//user:pw@host)
        return (
            f"directory not found: {directory}, and the store cannot be read "
            f"({without_credentials(str(error))}). {advice}",
            False,
        )
    if not whole:
        return (
            f"directory not found: {directory}, and the store does not have all that the lockfile "
            f"pins of it (`chartbook lock inputs --check` says what). {advice}",
            False,
        )
    return (
        f"there is no folder at {directory} on this machine (another machine's folder, or one that has "
        f"moved). It is pinned from there, with its pins in the store, so this pipeline builds here "
        f"(`chartbook run --frozen`), and only `chartbook lock inputs --update` needs the folder. {advice}",
        True,
    )


def _held_whole(pinned: dict, records: list[dict], folder) -> bool:
    """Whether the store *folder* has all that the lockfile pins of a dependency: its entry *pinned*, and the *records* of its assets."""
    from chartbook import lock, snapshot

    of = lock.pinned_pipeline(pinned)
    if not records:  # pinned by its entry alone: what is read of it is read from a snapshot, as a read finds one
        return bool(lock.read_from(pinned, snapshot.readable_snapshots(folder)[0]))
    if all(folder.has(one["content_hash"], of) and not lock._incomplete(folder, one, of) for one in records):
        return True
    # A snapshot of yours of the pinned commit that meets every pin stands in, as for `chartbook lock inputs --check`
    stood = lock.your_build(pinned, {one["id"]: one for one in records}, folder, lambda: snapshot.readable_snapshots(folder)[0])
    return stood is not None and stood.stands_in


def _pins_not_here(pipeline_dir: Path, keys: Iterable[str], dependencies: dict) -> Optional[str]:
    """What to say of those among *keys* whose pinned version the store does not have here: nothing that is read of them is looked at. None where it has each.

    As in :func:`_not_on_this_machine`, a store that is no folder is not asked, and the lockfile is taken at its word.
    """
    from chartbook import lock, snapshot, standins
    from chartbook.config import without_credentials
    from chartbook.multi_store import with_dependencies
    from chartbook.run import in_its_folder
    from chartbook.store import StoreError

    away = []
    try:
        locked = _lockfile_for(pipeline_dir, dependencies)
        entries = {one.get("id"): one for one in locked.dependencies} if locked is not None else {}
        asked = [key for key in keys if key in entries and (entries[key].get("location") or {}).get("kind") in ("store", "path", "git")]
        store = with_dependencies(pipeline_dir) if asked else None
        if store is None or not standins.reads_here(store):
            return None
        with store.reading():  # each snapshot's record once
            for key in asked:
                records = [one for one in locked.assets_of(key).values() if one.get("content_hash") and lock.in_lockfile(one)]
                if (records or lock.names_a_snapshot(entries[key])) and not _held_whole(entries[key], records, store):
                    away.append(key)
    except lock.LockError:
        return None  # said already, by _pinned_keys
    except (StoreError, OSError, ValueError, snapshot.SnapshotError) as error:
        _withdrawn(error)
        return f"what {lock.LOCK_FILE} pins was not checked: the store cannot be read ({without_credentials(str(error))})."
    if not away:
        return None
    return (
        f"the store here does not have all that {lock.LOCK_FILE} pins of {_say.a_few(away)}, so what reads {'it' if len(away) == 1 else 'them'} was not checked. "
        f"To see what to do:\n  chartbook lock inputs --check{in_its_folder(pipeline_dir)}"
    )


#: Of a dependency that is not pinned: the check ends in OK, and a reader took that for the numbers too
NOT_COMPARED = "Until then, no number that the text cites from it is checked."
#: Of results that are pinned, at a commit that git here does not have
COMPARED_FROM_THE_STORE = "Until then, a number that the text cites from it is checked only where the store has its value."


def check_dependencies(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report every declared dependency that cannot be found.

    A ``path`` dependency must be a directory with a pipeline's
    ``chartbook.toml`` in it, and not the pipeline's own. Nothing in it is
    built, read or copied. A ``git`` dependency is looked at where
    ``chartbook lock inputs`` has fetched it, at the commit the lockfile names. A
    check never uses the network, so one that has not been fetched draws a
    warning that says so, not a problem.

    In a catalog, a dependency whose key is one of the catalog's own
    pipelines must be that pipeline. One ID that means two directories in
    one build is reported, naming both.

    A dependency named by its ID, or a ``path`` dependency that is there,
    with no pin in ``chartbook.lock`` draws a warning too: it is not pinned
    yet, and ``chartbook lock inputs`` (or ``chartbook run``) pins its newest
    snapshot, as the first read of it does. That is a warning and not a
    problem because a fresh clone is in that state on purpose, and
    ``chartbook lock inputs --check`` and ``run --frozen`` are the gates that fail on it.
    """
    from chartbook.run import in_its_folder

    problems = []
    in_build = get_pipeline_dirs(manifest)
    is_catalog = manifest["project"]["type"] == "catalog"
    for pipeline_id, pipeline_dir in in_build.items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        toml_file = pipeline_dir / "chartbook.toml"
        there = in_its_folder(pipeline_dir)
        dependencies = pipeline_manifest.get("dependencies") or {}
        pinned = _pinned_keys(pipeline_dir, dependencies)
        too_little = _asks_for_too_little(pipeline_dir, toml_file)
        if too_little is not None:
            problems.append(too_little)
        problems += _left_by_a_merge(pipeline_dir, dependencies)
        #: Those whose pinned version is read from the store, and of which nothing else is said
        from_the_store = [key for key, entry in dependencies.items() if key in (pinned or ()) and entry.get("mode") != "results" and _linked_dir(pipeline_dir, key) is None]
        for key, entry in dependencies.items():
            table = _dependency_table(key)
            location = locate_pipeline(key, dependencies={key: entry})
            if location.kind == "store":
                # Named by its ID alone: there is no folder to look at here,
                # only whether it is pinned
                if location.pipeline in (pipeline_id, pipeline_manifest["project"].get("id")):
                    problems.append(
                        Problem(toml_file, table, "id", f"{location.pipeline} is this pipeline itself; a pipeline cannot depend on itself")
                    )
                    continue
                if pinned is not None and key not in pinned:
                    warnings.warn(
                        NotLookedAt(
                            f"{toml_file}: [{table}] not pinned yet. `chartbook lock inputs{there}` pins the newest "
                            f"snapshot of {location.pipeline} in the store, as the first read of it does, "
                            f"and so does `chartbook run{there}` (the build). With a rev, it takes the newest "
                            f"at or before it; with no snapshot and a [resolve] default_host set, its "
                            f"repository there.{_uncompared(pipeline_dir, key, entry, pinned)}"
                        ),
                        stacklevel=2,
                    )
                continue
            if location.kind == "git":
                checkout = _fetched_checkout(pipeline_dir, key, entry, dependencies)
                if checkout is None and pinned is None:
                    continue  # the lockfile could not be read, and that was said
                if checkout is None and entry.get("mode") == "results" and key in (pinned or ()) and _cloned_here(pipeline_dir, entry):
                    continue  # its results are read from the clone: no checkout of it is ever made
                if checkout is None:
                    warnings.warn(
                        NotLookedAt(
                            f"{toml_file}: [{table}] git: not checked. "
                            f"{strip_url_credentials(location.url)} has not been "
                            f"fetched here; `chartbook lock inputs{there}` fetches it.{_uncompared(pipeline_dir, key, entry, pinned)}"
                        ),
                        stacklevel=2,
                    )
                    from_the_store = [other for other in from_the_store if other != key]
                    continue
                wrong = _pipeline_at(checkout)
                if wrong is not None:
                    problems.append(Problem(toml_file, table, "git", wrong))
                continue

            if not location.path.exists():
                # Not on this machine: another machine's folder, perhaps, which
                # is a problem only if nothing of it can be built from here
                from_the_store = [other for other in from_the_store if other != key]
                said, builds = _not_on_this_machine(pipeline_dir, key, entry, location.path, dependencies)
                if builds:
                    warnings.warn(f"{toml_file}: [{table}] path: {said}", Remark, stacklevel=2)
                else:
                    problems.append(Problem(toml_file, table, "path", said))
                continue
            wrong = _pipeline_at(location.path)
            if wrong is None and location.path.samefile(pipeline_dir):
                wrong = (
                    "this is the pipeline's own directory; a pipeline cannot "
                    "depend on itself"
                )
            if wrong is not None:
                problems.append(Problem(toml_file, table, "path", wrong))
                continue

            claimed = in_build.get(key) if is_catalog else None
            if claimed is not None and not location.path.samefile(claimed):
                problems.append(
                    Problem(
                        toml_file,
                        table,
                        "path",
                        f"{key!r} is {location.path} here, and {claimed} in "
                        f"this catalog: one ID for two pipelines. Point both "
                        f"at one directory, or give this dependency another "
                        f"key (a key in [dependencies] is a local name)",
                    )
                )
                continue
            elsewhere = _elsewhere(pipeline_dir, location.path)
            if elsewhere and entry.get("mode") == "results":
                # Read from git, never from a store: named by its repository, it is read the same on any machine
                remote = strip_url_credentials(get_git_remote_url(location.path) or "") or "<its repository's address>"
                warnings.warn(
                    f"{toml_file}: [{table}] path: {entry['path']} is {elsewhere}, so this works on "
                    f'this machine only. Name it by its repository, "{key}" = {{ git = "{remote}", mode = "results" }}, '
                    f"and its results are read from git at the commit pinned on any machine.",
                    Remark,
                    stacklevel=2,
                )
            elif elsewhere:
                found_id = _id_at(location.path) or key
                instead = (
                    f'"{key}" = {{}}' if found_id == key else f'"{key}" = {{ id = "{found_id}" }}'
                )
                warnings.warn(
                    f"{toml_file}: [{table}] path: {entry['path']} is {elsewhere}, so this works on "
                    f"this machine only. Name it by its ID, {instead}, and it is read from the store "
                    f"on any machine.",
                    Remark,
                    stacklevel=2,
                )
            if pinned is not None and key not in pinned:
                # A results dependency is pinned from its last commit, with no snapshot
                what = (
                    'pins its claims and tables with data from its last commit (mode = "results")'
                    if entry.get("mode") == "results" else "pins its newest snapshot"
                )
                warnings.warn(
                    NotLookedAt(
                        f"{toml_file}: [{table}] path: not pinned yet. `chartbook lock inputs{there}` {what}, "
                        f"as the first read of it does, and so does `chartbook run{there}` (the build).{_uncompared(pipeline_dir, key, entry, pinned)}"
                    ),
                    stacklevel=2,
                )
            elif pinned is not None and entry.get("mode") == "results":
                # Its results are read from the folder's git at the commit pinned: one git there lacks is not fetched
                missing = _results_commit_not_here(pipeline_dir, key, location.path, dependencies)
                if missing is not None:
                    warnings.warn(NotLookedAt(f"{toml_file}: [{table}] path: not checked. {missing}{_uncompared(pipeline_dir, key, entry, pinned)}"), stacklevel=2)
        away = _pins_not_here(pipeline_dir, from_the_store, dependencies)
        if away is not None:
            warnings.warn(NotLookedAt(f"{toml_file}: {away}"), stacklevel=2)
    return problems


def _left_by_a_merge(pipeline_dir: Path, dependencies: dict) -> list[Problem]:
    """The pins that only the other side of an unfinished merge moved, and that the lockfile does not have yet; what else a merge left of the pins is a warning (:func:`chartbook.lock.of_a_merge`)."""
    from chartbook import lock
    from chartbook.run import in_its_folder

    try:
        locked = lock.read_lock(pipeline_dir) if dependencies else None
    except lock.LockError:
        return []  # said by the check of the outputs
    if locked is None:
        return []
    waiting, said = lock.of_a_merge(pipeline_dir, locked, dependencies)
    lockfile = pipeline_dir / lock.LOCK_FILE
    for key, message in said.items():
        warnings.warn(_say.ended(f"{lockfile}: [{_dependency_table(key)}] {message}"), Remark, stacklevel=3)
    then = f"chartbook lock inputs{in_its_folder(pipeline_dir)}"
    return [Problem(lockfile, _dependency_table(key), "", _say.then(f"{message}\nTo take it:", then)) for key, message in waiting.items()]


def _results_commit_not_here(pipeline_dir: Path, key: str, folder: Path, dependencies: Optional[dict] = None) -> Optional[str]:
    """What a check says of a ``path`` dependency in ``mode = "results"`` whose pinned commit git in its folder lacks; None if it has it."""
    from chartbook import lock
    from chartbook.missing import _quoted  # noqa: F811 - a word of a command, not a TOML key

    try:
        locked = _lockfile_for(pipeline_dir, dependencies)
    except lock.LockError:
        return None
    entry = next((listed for listed in (locked.dependencies if locked else []) if listed.get("id") == key), None)
    if not lock.results_from_path(entry):
        return None
    commit = entry["location"]["commit"]
    top = _repository_top(str(folder))
    if top is None or lock._has_commit_in(top, commit):
        return None
    return (
        f"Its results are pinned at {commit[:7]}, and git in {folder} does not have that commit; a check fetches "
        f"nothing. `git -C {_quoted(str(folder), batch=False)} fetch` gets it, or "
        f"`chartbook lock inputs --update {_quoted(key)}` pins the commit it is at."
    )


def check_dependency_cycles(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report a pipeline that depends, through what it depends on, on itself.

    Dependencies between pipelines must form a directed acyclic graph:
    ``chartbook run`` and ``chartbook snapshot`` refuse
    a cycle, and this says so without building. The graph is walked as
    :func:`chartbook.lineage.cycle` walks it: through the folders on this
    machine, and through the pins in the store when the store is a folder
    on this disk. A check uses no network, so a store at a URL is not read,
    and a cycle that only its snapshots would show is not seen here. The
    problem is addressed to the pipeline's own dependency that is in the
    cycle, or that leads to one among the pipelines it depends on. A
    pipeline that depends on itself directly, by its own folder or its own
    ID, is reported by :func:`check_dependencies`, not here.
    """
    from chartbook import lineage
    from chartbook.snapshot import SnapshotError
    from chartbook.store import StoreError, default_store

    store: list = []  # the user's store, read once some pipeline here has dependencies

    def folder_store():
        from chartbook import standins

        if not store:
            try:
                found = default_store()
                store.append(found if standins.reads_here(found) else None)
            except (StoreError, OSError, ValueError) as error:
                _withdrawn(error)
                store.append(None)
        return store[0]

    problems = []
    in_build = get_pipeline_dirs(manifest)
    # A catalog's pipelines, by ID: one named by its ID is walked through its folder
    members = {(_id_at(folder) or key): folder for key, folder in in_build.items()}
    shared: dict = {}  # the store read once for every pipeline's walk
    for pipeline_id, pipeline_dir in in_build.items():
        dependencies = get_pipeline_manifest(manifest, pipeline_id).get("dependencies") or {}
        if not dependencies:
            continue
        readable = folder_store()
        try:
            found = lineage.cycle(
                pipeline_dir, readable, follow_pins=readable is not None, members=members, shared=shared
            )
        except (SnapshotError, ValueError, OSError):
            continue  # said by the checks of the manifest itself
        if found is None:
            continue
        first = (found.way_in or found.edges)[0]
        entry = dependencies.get(first.key) or {}
        if len(found.edges) == 1 and not found.way_in:
            there = Path(entry["_resolved_path"]) if entry.get("_resolved_path") else None
            own_ids = (pipeline_id, get_pipeline_manifest(manifest, pipeline_id)["project"].get("id"))
            if entry.get("_store") in own_ids or (there is not None and there.exists() and there.samefile(pipeline_dir)):
                continue  # its own folder or its own ID: check_dependencies says so
        if found.way_in:
            lead = (
                "a pipeline this one depends on depends on itself" if len(found.edges) == 1
                else "pipelines this one depends on depend on each other"
            )
        else:
            lead = "this pipeline depends on itself" if len(found.edges) == 1 else "these pipelines depend on each other"
        field = "git" if "git" in entry else "path" if "path" in entry else "id"
        around = " -> ".join([edge.pipeline for edge in found.edges] + [found.edges[0].pipeline])
        if found.two_places is not None:
            remedy = lineage.two_places_said(*found.two_places).rstrip(".")
        else:
            remedy = "Take one of these out of its [dependencies]"
        problems.append(
            Problem(
                pipeline_dir / "chartbook.toml",
                _dependency_table(first.key),
                field,
                f"{around}: {lead}, so there is no order to build in. {remedy}",
            )
        )
    return problems


def check_build_tool(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report a build task that still calls the removed ``chartbook build``.

    A task that renders documentation must use ``chartbook docs build -f``.
    Check the declared build tool's task file, or warn about known task
    files when the manifest has no build command.
    """
    from chartbook.manifest import _read_manifest_file
    from chartbook.run import build_tool_runs_chartbook_build

    problems = []
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        directory = Path(pipeline_manifest.get("pipeline_base_dir", base_dir))
        command = str((pipeline_manifest.get("project") or {}).get("build") or "").strip()
        # With a build command, the task file of the tool it runs; with none, any tool's
        clash = build_tool_runs_chartbook_build(directory, command or None)
        if clash is None:
            continue
        name, number, line = clash
        if command:
            try:
                raw = _read_manifest_file(directory)
                table = "scripts" if (raw.get("scripts") or {}).get("build") else "project"
            except (OSError, ValueError):
                table = "scripts"
            problems.append(
                Problem(
                    directory / "chartbook.toml",
                    table,
                    "build",
                    f"{name}, line {number}, runs `chartbook build` ({line}), which was removed in 0.4.0; "
                    f"the command that renders the site is `chartbook docs build -f`: say that in {name}",
                )
            )
        else:
            warnings.warn(
                f"{shown_file(directory / name, Path.cwd())}, line {number}: `chartbook build` was removed "
                f"in 0.4.0; use `chartbook docs build -f` to render the site",
                Remark,
                stacklevel=2,
            )
    return problems


#: The keys of ``[project]`` that are written into the site's configuration, in the order they are checked.
SITE_TEXT_KEYS = ("name", "maintainer", "copyright")


def site_writer() -> str:
    """The writer a build here would use; the default where the settings name none ChartBook has, which the check says itself."""
    from chartbook.config import get_site_look

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # said where the look is checked
            return get_site_look()["writer"]
    except ValueError:
        return "react"


def site_text_refused(project: dict) -> list:
    """The ``[project]`` values this user's site writer does not take: each key, with the error `chartbook docs build` stops on.

    ``name``, ``maintainer`` and ``copyright`` are written into the site's
    configuration, and the docs build validates them first
    (:func:`chartbook.conf_validation.validate_conf_py_values`). That
    function is asked here, one key at a time, so that every one of them
    is named, and so that what is said is the rule the build applies,
    whatever it becomes: the Sphinx and MkDocs writers put the values in a
    configuration file, and the React writer does not. A key that is not there, or not a string (which
    loading the manifest refuses), is passed over.

    :param project: A ``[project]`` table, or values that are to become one.
    :returns: ``[(key, ValidationError), ...]``; empty when the build would take them all.
    """
    from chartbook.conf_validation import validate_conf_py_values
    from chartbook.errors import ValidationError

    writer = site_writer()
    refused = []
    for key in SITE_TEXT_KEYS:
        value = project.get(key)
        if not isinstance(value, str) or not value:
            continue
        try:
            validate_conf_py_values({"project": {key: value}}, "pipeline", writer)
        except ValidationError as error:
            refused.append((key, error))
    return refused


def check_site_text(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report a ``[project]`` name, maintainer or copyright that `chartbook docs build` stops on.

    The check said OK of a manifest whose name held a parenthesis, and the
    build then stopped on it: for a project `chartbook init` had just made,
    at its first command. What is said is the build's own error and hint
    (:func:`site_text_refused`).
    """
    problems = []
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        project = pipeline_manifest.get("project")
        for key, error in site_text_refused(project if isinstance(project, dict) else {}):
            hint = f" {error.hint}" if error.hint else ""
            problems.append(
                Problem(
                    _manifest_file(manifest, pipeline_id, base_dir),
                    "project",
                    key,
                    f"{project[key]!r}: {error}, and `chartbook docs build` stops on it.{hint}",
                )
            )
    return problems


def _site_setting_problem(said: str) -> Problem:
    """A fault of the look's settings (:func:`chartbook.config.get_site_look`) as one line of the check: the file or variable, the key, and what is wrong, each once."""
    import re

    from chartbook.config import SITE_ENV_VARS, get_global_settings_path

    end = " Every `chartbook docs build` stops on it."
    for key, variable in SITE_ENV_VARS.items():
        found = re.match(rf"{variable}=(\S*) (.*)", said, re.S)
        if found:
            return Problem(Path(f"${variable}"), "site", key, f'"{found.group(1)}" {found.group(2)}{end}')
    found = re.match(r'(.*?): \[site\] (\w+) = "([^"]*)" (.*)', said, re.S)
    if found:
        return Problem(Path(found.group(1)), "site", found.group(2), f'"{found.group(3)}" {found.group(4)}{end}')
    found = re.match(r"(.*?): \[site\] has no key '([^']*)'; (.*)", said, re.S)
    if found:
        return Problem(Path(found.group(1)), "site", found.group(2), f"is not a key of [site]; {found.group(3)}{end}")
    found = re.match(r"(.*?): \[site\] (must be a table.*)", said, re.S)
    if found:
        return Problem(Path(found.group(1)), "site", "", f"{found.group(2)}{end}")
    found = re.match(r"(.*?): \[site\] (\w+) (must be .*)", said, re.S)
    if found:
        return Problem(Path(found.group(1)), "site", found.group(2), f"{found.group(3)}{end}")
    return Problem(get_global_settings_path(), "site", "", f"{said}{end}")


def check_site_look(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report what `chartbook docs build` stops on about the site's look, before a build does.

    A manifest's ``[project] writer``, ``theme`` or ``accent_color``, or a ``[site]`` table in it,
    belongs in the settings (:func:`chartbook.manifest._site_keys_said`); and a value of the
    environment or the user's settings that ChartBook cannot use stops every build
    (:func:`chartbook.config.get_site_look`). The check said OK of both, and the build then stopped.
    """
    from chartbook.config import get_global_settings_path, get_site_chart_style, get_site_look, get_site_show_reviews
    from chartbook.manifest import SITE_KEYS, _is_look_table, _read_manifest_file

    problems = []
    file = Path(base_dir) / ("catalog.toml" if (Path(base_dir) / "catalog.toml").is_file() else "chartbook.toml")
    if manifest.get("_site_keys_said"):
        try:
            raw = _read_manifest_file(base_dir)
        except (OSError, ValueError):
            raw = {}
        project_raw = raw.get("project") if isinstance(raw.get("project"), dict) else {}
        keys = [("project", key) for key in SITE_KEYS if key in project_raw]
        if _is_look_table(raw.get("site")):
            keys += [("site", key) for key in SITE_KEYS if key in raw["site"]]
        for table, key in keys:
            problems.append(
                Problem(
                    file,
                    table,
                    key,
                    f"how a site looks is a setting, the same for every project: "
                    f"{'move the line to' if table == 'project' else 'move this table to'} "
                    f"{get_global_settings_path()} (or the organization's settings file); `chartbook docs build` "
                    f"stops on it here.",
                )
            )
    try:
        get_site_look()
        get_site_show_reviews()
        get_site_chart_style()
    except ValueError as error:
        problems.append(_site_setting_problem(str(error)))
    return problems


def check_ids(manifest: dict, base_dir: Path) -> list[Problem]:
    """Warn where a pipeline is named by an ID its folder no longer gives itself, or will be named by another repository's.

    A pipeline's ID can change: it gets a git remote, and so a scope; it is
    given ``[project] id``. Its snapshots are then made under the new ID,
    while a catalog entry keyed by the old one shows only the old ID's
    snapshots, and a dependency named by the old one stays at the last of
    them. Each is a warning, naming the key to write: the old snapshots are
    still there, and nothing fails.

    A catalog's entry is compared with what its folder calls itself now. A
    dependency named by its ID (with no ``commit``, which keeps it where it
    is) is compared with the folders of it on this machine: the catalog's
    own, under that ID, and the folders a store on this disk notes its
    newest snapshots were made in, each one only if it is in the
    repository those snapshots record. If any of them still calls itself
    by the dependency's ID, nothing is said.

    A pipeline whose ``repo_url`` names another repository than its git
    remote is named after ``repo_url``'s: a project copied into a new
    repository with its manifest would claim the original's ID.
    """
    from chartbook.identity import get_git_remote_url, repository_key
    from chartbook.manifest import dependency_line

    in_build = get_pipeline_dirs(manifest)
    if manifest["project"]["type"] == "catalog":
        catalog_toml = Path(base_dir) / "chartbook.toml"
        for pipeline_id, pipeline_dir in in_build.items():
            current = _id_at(pipeline_dir)
            if current and current != pipeline_id:
                warnings.warn(
                    f"{catalog_toml}: [{_pipelines_table(pipeline_id)}] the pipeline in {pipeline_dir} calls itself "
                    f"{current} now, and its new snapshots are made under that ID; under {pipeline_id}, this "
                    f"catalog shows only those made before. Name the entry {_quoted(current)} to show them.",
                    Remark,
                    stacklevel=2,
                )
    made_in = _snapshot_folders()
    for pipeline_id, pipeline_dir in in_build.items():
        _check_repo_url(pipeline_dir)
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for key, entry in (pipeline_manifest.get("dependencies") or {}).items():
            named = entry.get("_store")
            if not named or entry.get("commit"):
                continue
            folders = ([in_build[named]] if named in in_build else []) + made_in(named)
            ids = {folder: _id_at(folder) for folder in dict.fromkeys(folders)}
            if not ids or named in ids.values():
                continue  # a folder of it still calls itself by this ID
            folder, current = next(((f, i) for f, i in ids.items() if i), (None, None))
            if current is None:
                continue
            kept = {name: entry[name] for name in ("rev", "repository") if name in entry}
            if "repository" in kept and repository_key(kept["repository"]) != repository_key(get_git_remote_url(folder)):
                del kept["repository"]  # its snapshots are not made at that address now
            line = dependency_line(key, kept if key == current else {"id": current, **kept})
            warnings.warn(
                f"{pipeline_dir / 'chartbook.toml'}: [{_dependency_table(key)}] {named} is the pipeline in "
                f"{folder}, which calls itself {current} now: its new snapshots are made under that ID, and "
                f"this dependency stays at the last one made as {named}. Write {line} to follow it, then "
                f"`chartbook lock inputs --update {key}`.",
                Remark,
                stacklevel=2,
            )
    return []


def _check_repo_url(pipeline_dir: Path) -> None:
    """Warn when a pipeline's ``repo_url`` and its git remote name two repositories: its ID is ``repo_url``'s."""
    from chartbook.identity import derive_pipeline_id, get_git_remote_url, repository_key, remote_to_web_url

    try:
        project = _read_manifest_file(pipeline_dir).get("project")
    except (OSError, ValueError):
        return
    if not isinstance(project, dict) or project.get("id") or not isinstance(project.get("repo_url"), str):
        return
    remote = get_git_remote_url(pipeline_dir)
    written, actual = repository_key(project["repo_url"]), repository_key(remote)
    if not written or not actual or written == actual:
        return
    try:
        named, own = derive_pipeline_id(project, pipeline_dir), derive_pipeline_id({}, pipeline_dir)
    except ValueError:
        return
    if named == own:
        return
    warnings.warn(
        f"{pipeline_dir / 'chartbook.toml'}: [project] repo_url: {remote_to_web_url(project['repo_url'])} is "
        f"not this folder's git remote, {remote_to_web_url(remote)}, and the pipeline is named after repo_url's "
        f"repository: {named}. If this is a copy of that project in a repository of its own, take repo_url out "
        f"(or write this repository's) and it is {own}; to keep {named}, write [project] id = \"{named}\".",
        Remark,
        stacklevel=2,
    )


def _pipelines_table(key: str) -> str:
    """A catalog entry's table as TOML writes it: ``pipelines."scope/name"``."""
    return _dependency_table(key).replace("dependencies", "pipelines", 1)


#: How many of a pipeline's newest snapshots ``check`` looks at for the folders they were made in
_SNAPSHOTS_LOOKED_AT = 5


def _snapshot_folders():
    """What gives the folders on this machine that a pipeline's newest snapshots were made in, by its ID; newest first.

    Only a store that is a folder on this disk is read, and only if some
    pipeline names a dependency by its ID: ``check`` uses no network, so
    for a store at a URL it gives no folder, and says nothing. Of the
    snapshots of an ID, the newest few commits are looked at, and a folder
    noted for one is given only if it is a checkout of the repository the
    snapshot records: its remote's address, or its first commit where
    either has no address or where no folder of that commit has the
    recorded address any more (a clone set to the repository's new
    address).
    """
    from chartbook import snapshot
    from chartbook.identity import checkout_of, get_git_remote_url, repository_key
    from chartbook.store import StoreError, default_store

    read: list = []

    def folders(pipeline_id: str) -> list:
        from chartbook import standins

        if not read:
            try:
                store = default_store()
                found = snapshot.readable_snapshots(store)[0] if standins.reads_here(store) else []
            except (StoreError, OSError, ValueError) as error:
                _withdrawn(error)
                store, found = None, []
            read.append((store, found))
        store, found = read[0]
        seen, looked = [], set()
        for taken in sorted((t for t in found if t.pipeline == pipeline_id), key=lambda t: t.made_at, reverse=True):
            moment = (taken.commit, taken.subdirectory)
            if moment in looked:
                continue
            looked.add(moment)
            if len(looked) > _SNAPSHOTS_LOOKED_AT:
                break
            try:
                tops = snapshot.origins(store, taken)
            except (StoreError, OSError) as error:
                _withdrawn(error)
                continue
            recorded = repository_key(taken.repository)
            now = {top: repository_key(get_git_remote_url(top)) for top in tops}
            # A clone whose remote was set to a new address (the repository
            # moved, or changed owner) is still that repository, when no
            # folder of the commit has the address the snapshot recorded
            moved = bool(recorded) and recorded not in now.values()
            for top, address in now.items():
                folder = top / taken.subdirectory if taken.subdirectory else top
                if folder in seen or not os.path.isfile(folder / "chartbook.toml"):  # one that may not be opened is none to go by
                    continue
                if recorded and address and not moved:
                    same = recorded == address
                else:
                    checkout = checkout_of(top)
                    same = bool(taken.first_commit) and checkout is not None and checkout.first_commit == taken.first_commit
                if same:
                    seen.append(folder)
        return seen

    return folders


def check_depends_on_lineage(manifest: dict, base_dir: Path) -> list[Problem]:
    """Report ``depends_on`` references to another pipeline's asset that is known not to exist.

    Checks all 8 asset kinds uniformly. Where the dependency's ``chartbook.toml``
    (+ ``[project] includes``) can be read, an undeclared target is reported.
    """
    from chartbook.refs import KIND_TABLES

    problems = []
    in_build = get_pipeline_dirs(manifest)
    for pipeline_id, pipeline_dir in in_build.items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        dependencies = pipeline_manifest.get("dependencies") or {}
        source_map = pipeline_manifest.get("_source_map") or {}
        for section in KIND_TABLES.values():
            for asset_id, entry in (pipeline_manifest.get(section) or {}).items():
                if not isinstance(entry, dict):
                    continue
                src_toml = Path(source_map.get((section, asset_id)) or (pipeline_dir / "chartbook.toml"))
                for reference in entry.get("_depends_on", []):
                    if reference.is_local:
                        continue  # the loader has already checked it
                    try:
                        location = locate_pipeline(
                            reference.pipeline_id,
                            dependencies=dependencies,
                            catalog=in_build,
                        )
                    except (KeyError, ValueError):
                        continue
                    # One that is linked is read in the folder the link names, whatever its entry says
                    linked = _linked_dir(pipeline_dir, location.id) if location.found_in == "dependencies" else None
                    directory = linked or location.path
                    if directory is None and location.found_in == "dependencies":
                        # A git dependency: its checkout, if it has been fetched
                        directory = _dependency_dir(
                            pipeline_dir, location.id, dependencies[location.id]
                        )
                    if directory is None:
                        # Named by its ID alone: the lockfile holds what its pinned snapshot has, of the kinds it locks
                        said = _not_pinned_said(pipeline_dir, location.id, dependencies.get(location.id), reference)
                        if said:
                            problems.append(Problem(src_toml, f"{section}.{asset_id}", "depends_on", said))
                        continue
                    try:
                        dep_table = KIND_TABLES[reference.kind]
                        declared_names = declared_assets(directory).get(dep_table, [])
                    except (OSError, ValueError):
                        continue  # check_dependencies says what is wrong there
                    if reference.name not in declared_names:
                        problems.append(
                            Problem(
                                src_toml,
                                f"{section}.{asset_id}",
                                "depends_on",
                                f"{reference.explicit_str()!r} names a {reference.kind} that the "
                                f"pipeline {known_as(location, in_build)!r} does "
                                f"not declare. Its {dep_table} are: "
                                f"{', '.join(declared_names) or '(none)'}",
                            )
                        )
    return problems


def _not_pinned_said(pipeline_dir: Path, key: str, entry: Any, reference) -> str:
    """Why a ``depends_on`` names nothing the snapshot pinned of a dependency has; empty where it does, or where that cannot be told.

    Told of the kinds a lockfile always holds (:data:`chartbook.lock.LOCKED_KINDS`):
    a chart or a note is in it only where its owner says so. A dependency
    read in ``results`` mode has its claims and tables pinned, and no dataframe.
    """
    from chartbook.lock import LOCKED_KINDS

    if reference.kind not in LOCKED_KINDS or (isinstance(entry, dict) and entry.get("mode") and reference.kind != "claim"):
        return ""
    pinned = _pinned_asset_names(pipeline_dir, key)
    if pinned is None or (reference.kind != "claim" and _pinned_in_results_mode(pipeline_dir, key)):
        return ""
    names = _of_a_kind(pinned, reference.kind)
    if reference.name.partition("@")[0] in {name.partition("@")[0] for name in names}:
        return ""
    return f"{reference.explicit_str()!r}: {_gone_from_the_pin(pipeline_dir, key, reference, pinned)}"


def _of_a_kind(pinned: Iterable[str], kind: str) -> list[str]:
    """The names of the assets of one kind among those a lockfile pins of a dependency, where a dataframe's has no kind before it."""
    prefix = "" if kind == "dataframe" else f"{kind}/"
    return sorted(name[len(prefix):] for name in pinned if name.startswith(prefix) and (prefix or "/" not in name))


def _gone_from_the_pin(pipeline_dir: Path, key: str, reference, pinned: Iterable[str]) -> str:
    """That the snapshot pinned of a dependency has no asset of a name: the nearest one or those it has, and the snapshot that has it, if one does."""
    from chartbook.refs import KIND_TABLES
    from chartbook.resolve import _read_raw_manifest, results_mode_said, which_snapshot_has_it

    if reference.kind not in ("claim", "table") and _pinned_in_results_mode(pipeline_dir, key):
        declared = (_read_raw_manifest(pipeline_dir / "chartbook.toml").get("dependencies") or {}).get(key)
        first, to_do = results_mode_said(key, declared if isinstance(declared, dict) else {}, pipeline_dir / "chartbook.toml")
        return f"{first}, for its claims and tables alone, and {reference.kind}/{reference.name} is neither. {to_do}"
    return "\n".join([
        f"the snapshot of {key!r} pinned in chartbook.lock has no {reference.kind} {reference.name!r}. "
        + _say.nearest(reference.name, _of_a_kind(pinned, reference.kind), f"Its {KIND_TABLES[reference.kind]}"),
        *which_snapshot_has_it(reference, key, pipeline_dir),
    ])


def _pinned_in_results_mode(pipeline_dir: Path, key: str) -> bool:
    """Whether the pin in the lockfile was made with ``mode = "results"``, whatever the manifest says now: it holds no dataframe or model."""
    from chartbook import lock

    try:
        locked = lock.read_lock(pipeline_dir)
    except lock.LockError:
        return False
    return locked is not None and any(listed.get("id") == key and listed.get("mode") for listed in locked.dependencies)


#: Backward-compatible alias for :func:`check_depends_on_lineage`.
check_model_lineage = check_depends_on_lineage


def parse_expiration(value: Any) -> Optional[date]:
    """Interpret a ``license_expiration`` value.

    :param value: A TOML date or datetime, or a string. Strings must be ISO
        dates (``YYYY-MM-DD``) unless they are one of
        :data:`NO_EXPIRATION_VALUES`.
    :returns: The expiration date, or None when the license does not expire.
    :raises ValueError: If the value cannot be read as a date.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in NO_EXPIRATION_VALUES:
            return None
        if not re.match(r"\d{4}-\d{2}-\d{2}", text):  # `20301231`, which Python reads from 3.11 on
            raise ValueError(f"{text!r} is not YYYY-MM-DD")
        try:
            return date.fromisoformat(text)
        except ValueError:
            return datetime.fromisoformat(text).date()
    raise ValueError(f"unsupported type {type(value).__name__}")


def check_licenses(
    manifest: dict,
    base_dir: Path,
    within_days: int = DEFAULT_WITHIN_DAYS,
    today: Optional[date] = None,
) -> list[Problem]:
    """Report the licenses of dataframes and files assets that are expired or expire within the window.

    :param within_days: A license expiring this many days from *today* or
        sooner is reported. ``0`` reports only licenses already expired or
        expiring today.
    :param today: The date to measure from. Defaults to the current date.
    """
    today = today or date.today()  # noqa: DTZ011 - the day it is here
    problems = []
    for pipeline_id in _working_pipeline_ids(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        toml_file = _manifest_file(manifest, pipeline_id, base_dir)
        licensed = [
            (table, key, entry)
            for table in ("dataframes", "files")
            for key, entry in (pipeline_manifest.get(table) or {}).items()
        ]
        for table, key, entry in licensed:
            raw = entry.get("license_expiration")
            try:
                expires = parse_expiration(raw)
            except ValueError:
                message = (
                    f"cannot read {raw!r} as a date; use YYYY-MM-DD, or remove "
                    f"the field if the license does not expire"
                )
            else:
                if expires is None:
                    continue
                days_left = (expires - today).days
                if days_left > within_days:
                    continue
                if days_left < 0:
                    message = f"license expired on {expires} ({-days_left} days ago)"
                elif days_left == 0:
                    message = f"license expires today ({expires})"
                else:
                    message = (
                        f"license expires on {expires} (in {days_left} days, "
                        f"inside the {within_days}-day window)"
                    )
            problems.append(
                Problem(
                    toml_file,
                    f"{table}.{key}",
                    "license_expiration",
                    message,
                )
            )
    return problems


def check_sources(
    manifest: dict, base_dir: Path, skip_outputs: bool = False, not_built: Optional[list] = None
) -> list[Problem]:
    """Report a source that is not there: a DuckDB file that does not exist.

    A source's file is something the pipeline builds, so with
    *skip_outputs* it is not reported, and with *not_built* it is added to
    that list and not reported (:func:`check_paths`). Whether the engine
    *connects* is not checked, as the data-access design says: a source has
    to resolve, and whether a table or query in it runs is found out when
    it is read.
    """
    if skip_outputs and not_built is None:
        return []
    problems = []
    for toml_file, name, path in duckdb_files(manifest):
        if Path(path).is_file():
            continue
        if not_built is not None:
            not_built.append(Problem(toml_file, f"sources.{name}", "url", f"{NOT_BUILT_YET}: {path}"))
            continue
        problems.append(
            Problem(
                toml_file,
                f"sources.{name}",
                "url",
                f"the DuckDB file is not there: {path}. The pipeline builds it.",
            )
        )
    return problems


def duckdb_files(manifest: dict) -> list[tuple[Path, str, str]]:
    """Each DuckDB source of a manifest that is a file: the chartbook.toml that declares it, its name, and the file's path."""
    from chartbook.backends import duckdb_path

    found = []
    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for name, source in (pipeline_manifest.get("sources") or {}).items():
            if source.get("backend") != "duckdb":
                continue
            path = duckdb_path(source["_resolved_url"], pipeline_dir)
            if path != ":memory:":
                found.append((Path(pipeline_dir) / "chartbook.toml", name, path))
    return found


def nothing_is_built(manifest: dict, base_dir: Path) -> bool:
    """Whether a lone pipeline has built none of what a build of it writes: no output with a path, and no DuckDB source's file.

    A project just made, a fresh clone. One that declares no such thing
    has nothing to build, and is not this.
    """
    from chartbook.conf_validation import declared_outputs

    if manifest["project"].get("type") != "pipeline":
        return False
    sources = duckdb_files(manifest)
    if any(Path(path).is_file() for _, _, path in sources):
        return False
    declared = sum(declared_outputs(get_pipeline_manifest(manifest, pid)) for pid in _working_pipeline_ids(manifest))
    if not declared:
        return bool(sources)
    from chartbook.conf_validation import FolderNotFileError

    try:
        missing = [found for found in validate_source_files(manifest, base_dir) if found.file_type in OUTPUT_FILE_TYPES]
    except FolderNotFileError:
        return False  # something is there, named wrongly: what the check says
    return built_nothing(manifest, missing)


def check_model_staleness(manifest: dict, base_dir: Path) -> list[Problem]:
    """Warn about a model trained on inputs that have since moved.

    The model file's bytes are a version; the snapshot that first held them
    recorded what each input in its ``depends_on`` was then. An input that is
    something else now, a local dataframe rebuilt or another pipeline's
    pinned elsewhere by ``chartbook lock inputs --update``, makes the model out of date.
    That is a warning and not a problem: a model may be kept on purpose,
    and retraining is the pipeline's build to run.
    """
    from chartbook.config import without_credentials
    from chartbook.models import staleness
    from chartbook.store import StoreError

    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for model_id, model in (pipeline_manifest.get("models") or {}).items():
            try:
                found = staleness(pipeline_dir, model_id, model)
            except (StoreError, OSError, ValueError) as error:  # a store of 0.2, or one that cannot be read
                _withdrawn(error)
                warnings.warn(
                    NotLookedAt(
                        f"{shown_file(pipeline_dir / 'chartbook.toml', base_dir)}: [models.{model_id}] "
                        f"depends_on: not checked. {without_credentials(str(error))}"
                    ),
                    stacklevel=2,
                )
                continue
            if found is None or not found.stale:
                continue
            moved = "; ".join(
                f"{key} was {found.trained_with[key][:19]}… and is {found.now[key][:19]}…"
                for key in found.stale
            )
            # A build leaves a kept file that is there, so a plain run does not retrain it
            again = (
                "It is kept (`keep = true`). To retrain it, delete its file and run `chartbook run --remake`"
                if model.get("keep") is True
                else "`chartbook run` retrains it"
            )
            warnings.warn(
                f"{shown_file(pipeline_dir / 'chartbook.toml', base_dir)}: [models.{model_id}] "
                f"depends_on: out of date: version {found.version} was trained on inputs that "
                f"have since moved ({moved}). {again}; if that gives the same "
                f"bytes, the version keeps the inputs it was first made with.", Remark,
                stacklevel=2,
            )
    return []


def check_model_labels(manifest: dict, base_dir: Path) -> list[Problem]:
    """Look at each model's labels: does each point at a version that is here?

    A label points at a version by the start of its content hash, and a
    version is made by a snapshot, which is kept in the store of the
    machine that made it. So a label can be right and its version not be
    on this machine. That is a warning, as a git dependency that has not
    been fetched is: nothing can be said, and that is said.

    A label that matches more than one version is a problem: it does not
    say which.
    """
    from chartbook.config import without_credentials
    from chartbook.models import versions_in
    from chartbook.store import StoreError

    problems = []
    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        toml_file = Path(pipeline_dir) / "chartbook.toml"
        for model_id, model in (pipeline_manifest.get("models") or {}).items():
            aliases = model.get("aliases")
            if not isinstance(aliases, dict) or not aliases:
                continue
            try:
                kept = versions_in(pipeline_dir, model_id, aliases)
            except (StoreError, OSError, ValueError) as error:  # a store of 0.2, or one that cannot be read
                _withdrawn(error)
                warnings.warn(
                    NotLookedAt(
                        f"{toml_file}: [models.{model_id}.aliases] not checked. {without_credentials(str(error))}"
                    ),
                    stacklevel=2,
                )
                continue
            for label, points_at in aliases.items():
                digits = str(points_at).split(":", 1)[-1]
                matches = [
                    version.name
                    for version in kept
                    if version.content_hash.split(":", 1)[-1].startswith(digits)
                ]
                if len(matches) > 1:
                    problems.append(
                        Problem(
                            toml_file,
                            f"models.{model_id}.aliases",
                            label,
                            f"{points_at} is the start of {len(matches)} versions "
                            f"({', '.join(matches)}). Give more digits.",
                        )
                    )
                elif not matches:
                    warnings.warn(
                        NotLookedAt(
                            f"{toml_file}: [models.{model_id}.aliases] {label}: not "
                            f"checked. No version {points_at} of model/{model_id} is "
                            f"on this machine; a version is made by a snapshot, in "
                            f"the store of the machine that made it."
                        ),
                        stacklevel=2,
                    )
    return problems


def _shortest_float32(value):
    """The shortest decimal that is the same float32 as *value* (``None`` stays ``None``)."""
    import struct

    if value is None or not math.isfinite(value):
        return value
    as32 = struct.unpack("<f", struct.pack("<f", value))[0]
    for digits in range(1, 10):
        candidate = float(f"{as32:.{digits}g}")
        if struct.unpack("<f", struct.pack("<f", candidate))[0] == as32:
            return candidate
    return value


def check_series_bounds(
    manifest: dict,
    base_dir: Path,
    skip_outputs: bool = False,
    size_threshold_mb: float = 50.0,
) -> list[Problem]:
    """Check declared ``bounds`` and ``range`` on built dataframe series columns.

    Polars ``null`` values (missing observations) are skipped so staggered time
    series do not fail spuriously; IEEE ``NaN`` and ``±Inf`` always fail a
    declared bound check. Files above *size_threshold_mb* are skipped with a
    warning, matching data glimpses.
    """
    import polars as pl

    from chartbook import formats
    from chartbook.units import UnitError, check_bounds, parse_unit

    if skip_outputs:
        return []

    problems: list[Problem] = []
    threshold_bytes = int(size_threshold_mb * 1024 * 1024)
    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        toml_file = pipeline_dir / "chartbook.toml"
        for df_name, entry in (pipeline_manifest.get("dataframes") or {}).items():
            if not isinstance(entry, dict):
                continue
            series_map = entry.get("series") or {}
            bounded = {
                key: s
                for key, s in series_map.items()
                if isinstance(s, dict) and ("bounds" in s or "range" in s)
            }
            if not bounded:
                continue
            path = entry.get("path")
            if not isinstance(path, str) or not path.strip():
                if entry.get("source"):
                    warnings.warn(
                        NotLookedAt(
                            f"{shown_file(toml_file, base_dir)}: [dataframes.{df_name}] is read from a source, so its "
                            f"series' bounds/range were not checked: they are checked on a file."
                        ),
                        stacklevel=2,
                    )
                continue
            resolved = Path(os.path.normpath(os.path.join(pipeline_dir, path)))
            # A glob (data/part-*.parquet) is read as one frame, as data.load reads it: its
            # files' sizes together count against the threshold
            matched = formats._files(str(resolved)) if not resolved.exists() and is_glob_pattern(path) else None
            if matched is not None and not matched:
                continue  # unbuilt: said by the other checks
            if resolved.is_file() or matched:
                try:
                    size = sum(os.path.getsize(file) for file in matched) if matched else resolved.stat().st_size
                    if size > threshold_bytes:
                        warnings.warn(
                            NotLookedAt(
                                f"{shown_file(toml_file, base_dir)}: [dataframes.{df_name}] "
                                f"skipping series bounds check (file exceeds {size_threshold_mb:.0f} MB)."
                            ),
                            stacklevel=2,
                        )
                        continue
                except OSError:
                    continue
            elif not resolved.exists():
                continue

            try:
                reading = formats.declared(entry)
                lf = formats.scan(
                    str(resolved),
                    format=reading.get("format"),
                    read_options=reading.get("read_options"),
                )
                schema = lf.collect_schema()
            except Exception as error:  # noqa: BLE001 - a file there that cannot be read vouches for no bound
                first = next(iter(bounded))
                problems.append(
                    Problem(
                        toml_file,
                        f"dataframes.{df_name}.series.{first}",
                        "bounds" if "bounds" in bounded[first] else "range",
                        f"{path} cannot be read, so its bounds/range were not checked: {error}",
                    )
                )
                continue

            for key, s in bounded.items():
                col = s.get("column", key)
                if col not in schema.names():
                    problems.append(
                        Problem(
                            toml_file,
                            f"dataframes.{df_name}.series.{key}",
                            "column" if "column" in s else ("bounds" if "bounds" in s else "range"),
                            f"column {col!r} is not in {path}, so its bounds/range cannot be checked.",
                        )
                    )
                    continue
                dtype = schema[col]
                if not dtype.is_numeric():
                    problems.append(
                        Problem(
                            toml_file,
                            f"dataframes.{df_name}.series.{key}",
                            "bounds" if "bounds" in s else "range",
                            f"column {col!r} has non-numeric dtype {dtype} and cannot be checked against bounds/range.",
                        )
                    )
                    continue
                unit_raw = s.get("unit") if "unit" in s else s.get("units")
                try:
                    unit_spec = parse_unit(unit_raw) if isinstance(unit_raw, str) else None
                except UnitError as error:  # said at its table, not as a check that could not run
                    problems.append(Problem(toml_file, f"dataframes.{df_name}.series.{key}", "unit", str(error)))
                    continue
                exprs = [
                    formats._this_column(col).drop_nulls().min().alias("_min"),
                    formats._this_column(col).drop_nulls().max().alias("_max"),
                ]
                if dtype.is_float():
                    exprs.append(formats._this_column(col).is_nan().any().alias("_has_nan"))
                    exprs.append(formats._this_column(col).is_infinite().any().alias("_has_inf"))
                try:
                    stats = lf.select(exprs).collect(engine="streaming").row(0, named=True)
                except Exception as error:  # noqa: BLE001 - a column that cannot be read vouches for no bound
                    problems.append(
                        Problem(
                            toml_file, f"dataframes.{df_name}.series.{key}", "bounds" if "bounds" in s else "range",
                            f"column {col!r} cannot be read, so its bounds/range were not checked: {error}",
                        )
                    )
                    continue
                table_name = f"dataframes.{df_name}.series.{key}"
                field_name = "bounds" if "bounds" in s else "range"
                if stats.get("_has_nan"):
                    problems.append(
                        Problem(
                            toml_file,
                            table_name,
                            field_name,
                            f"column {col!r} contains NaN, which fails declared bound check.",
                        )
                    )
                    continue
                if stats.get("_has_inf"):
                    problems.append(
                        Problem(
                            toml_file,
                            table_name,
                            field_name,
                            f"column {col!r} contains ±Inf, which fails declared bound check.",
                        )
                    )
                    continue
                lo, hi = stats.get("_min"), stats.get("_max")
                if lo is None and hi is None:
                    continue  # all-null column
                if dtype == pl.Float32:
                    # A float32 0.1 is 0.10000000149011612 as a float64: compared as the shortest decimal
                    # that is the same float32, as it was written, so a value at its limit is within it
                    lo, hi = _shortest_float32(lo), _shortest_float32(hi)
                for extreme in (lo, hi):
                    if extreme is None:
                        continue
                    err = check_bounds(
                        extreme,
                        unit_spec,
                        bounds=s.get("bounds"),
                        range_spec=s.get("range"),
                    )
                    if err:
                        problems.append(Problem(toml_file, table_name, field_name, f"column {col!r}: {err}"))
                        break
    return problems


def _is_a_picture(text: str, start: int) -> bool:
    """Whether the link of a write-up that begins at *start* is of a picture shown there, and not of one linked to."""
    before = text[:start].rstrip().removesuffix("<").rstrip()
    if before.endswith("]("):
        depth, at = 0, len(before) - 2
        while at >= 0:
            depth += {"]": 1, "[": -1}.get(before[at], 0)
            if depth == 0:
                return before[max(at - 1, 0)] == "!"
            at -= 1
        return False
    label = re.search(r"\[([^\]\n]+)\]:$", before)
    if label:
        named = re.escape(label[1])
        return re.search(rf"!\[[^\]]*\]\[{named}\]|!\[{named}\](?![(\[:])", text) is not None
    return re.search(r"<img\b[^<>]*$|\{(?:image|figure)\}$", before) is not None


def warn_of_picture_files(manifest: dict, base_dir: Path) -> None:
    """Say which pictures of the notes and write-ups only the project's own site shows: a catalog has their words alone.

    A catalog shows the text of a snapshot, and takes no file that it names
    (:mod:`chartbook.writers.stored`). A chart it cites is shown.
    """
    from chartbook.resolve import ASSET_TABLES
    from chartbook.sitefiles import markdown_pictures
    from chartbook.writers.react import link_spans

    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        declared = {}
        for name, entry in (pipeline_manifest.get("charts") or {}).items():
            if not isinstance(entry, dict) or entry.get("publish") is False:
                continue  # one that is not published can be embedded nowhere
            for field in ("path", "preview_path"):
                if isinstance(entry.get(field), str):
                    declared.setdefault(posixpath.normpath(entry[field].replace("\\", "/")), (name, entry))
        for table in ASSET_TABLES:
            for entry in (pipeline_manifest.get(table) or {}).values():
                if not isinstance(entry, dict) or entry.get("publish") is False:
                    continue
                for field in ("docs_path", "path") if table == "notes" else ("docs_path",):
                    written = entry.get(field)
                    if not isinstance(written, str) or not written.lower().endswith(".md"):
                        continue
                    file = Path(pipeline_dir) / written
                    try:
                        text = file.read_text(encoding="utf-8")
                        named = markdown_pictures([text], file, Path(pipeline_dir))
                    except (OSError, ValueError):
                        continue
                    pictures = {target for start, _, target in link_spans(text) if _is_a_picture(text, start)}  # and not a plain link to one
                    shown = sorted({Path(picture).as_posix() for target, picture in named.items() if target in pictures})
                    if not shown:
                        continue
                    ways = [f"`![Caption](cb:chart/{declared[picture][0]})` for {picture}" for picture in shown if picture in declared]
                    if len(ways) < len(shown):
                        ways.append(f"{'for the others, ' if ways else ''}`![Caption](cb:chart/NAME)`, with NAME a chart you declare under [charts]")
                    # A catalog shows no .svg, which can hold a script
                    svg = any(
                        picture.lower().endswith(".svg")
                        and not str(declared.get(picture, ("", {}))[1].get("preview_path") or ".svg").lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))
                        for picture in shown
                    )
                    warnings.warn(
                        f"{shown_file(file, base_dir)} shows {', '.join(shown[:3])}{f' and {len(shown) - 3} more' if len(shown) > 3 else ''} as a "
                        f"picture file. This project's own site shows it, and a catalog only its caption. For both, write "
                        + "; ".join(ways[:3])
                        + (". A catalog shows no .svg: give that chart a `preview_path` that is a .png" if svg else "")
                        + ".",
                        Remark,
                        stacklevel=2,
                    )


def warn_of_charts_with_no_source(manifest: dict, base_dir: Path) -> None:
    """Say which charts written as text have no line of sources under them, since no dataframe behind them names one, and which have a project in it in the place of its sources."""
    from chartbook.sourcing import sources_behind, sources_line
    from chartbook.textcharts import names_in

    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for name in names_in(pipeline_manifest):
            entry = pipeline_manifest["charts"][name]
            data = entry["data"]
            _, unknown, not_read = ([], [], {}) if entry.get("sources_line") else sources_behind("chart", name, pipeline_manifest, pipeline_dir)
            if not_read:
                warnings.warn(
                    f"[charts.{name}]: the sources of {' and '.join(not_read)} are not known here, so the chart's line of sources has "
                    f"{', '.join(f'data of {one}' for one in not_read)!r}. You can give the chart a sources_line. {next(iter(not_read.values()))}",
                    NotLookedAt, stacklevel=2,
                )
            if unknown:
                warnings.warn(
                    f"[charts.{name}]: {' and '.join(unknown)} does not say where its data are from, so the chart's line of sources has "
                    f"{', '.join(f'data of {one}' for one in unknown)!r}. Its owner can add `sources`, or you can give the chart a sources_line.",
                    Remark, stacklevel=2,
                )
            elif not not_read and sources_line("chart", name, pipeline_manifest, pipeline_dir) is None:
                warnings.warn(
                    f"[charts.{name}]: nothing says where its data are from, so it has no line of sources. Give {data} its sources, "
                    f'such as sources = ["FRED"], or the chart a sources_line.', Remark, stacklevel=2,
                )


def warn_of_points_cut_off(manifest: dict, base_dir: Path) -> None:
    """Say which claims cite a point of a chart that they show, and give the chart limits that leave the point out."""
    from chartbook import crosslinks

    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for name, claim in (pipeline_manifest.get("claims") or {}).items():
            text, written = (claim.get("body"), claim.get("body_path")) if isinstance(claim, dict) else (None, None)
            if isinstance(written, str):
                with contextlib.suppress(OSError, UnicodeDecodeError):  # said where its links are checked
                    text = (Path(pipeline_dir) / written).read_text(encoding="utf-8")
            if not isinstance(text, str) or "_range=" not in text:
                continue
            cited: dict = {}  # of each chart, its points that the text cites, with what the text says there
            for link in crosslinks.extract_links(text, owner_claim=name):
                if link.ref is not None and link.ref.kind == "chart" and crosslinks.names_a_value(link):
                    cited.setdefault(str(replace(link.ref, part=None).in_pipeline(pipeline_id)), {})[link.ref.part] = crosslinks.text_of(link)
            for one in crosslinks.extract_embeds(text):
                labels = {} if one.error or one.ref is None else cited.get(str(one.ref.in_pipeline(pipeline_id)), {})
                for part, key in shown.cut_off(one.ref_text, one.query, labels, pipeline_dir, pipeline_manifest) if labels else ():
                    warnings.warn(
                        f"[claims.{name}]: the text cites “{labels[part]}”, the point {part} of {one.ref_text}, and the chart that it shows leaves the point out: {key}={one.query[key]}. "
                        f"Widen the limit, so that a reader finds the point there.", Remark, stacklevel=2,
                    )


def warn_of_chart_scripts(manifest: dict, base_dir: Path) -> None:
    """Say which HTML charts and tables load a script, a style or a picture from a file that is not there, and which show files that a catalog does not have."""
    from chartbook.sitefiles import files_beside, scripts_beside

    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        for table in ("charts", "tables"):
            for name, entry in (pipeline_manifest.get(table) or {}).items():
                written = entry.get("path") if isinstance(entry, dict) else None
                if not isinstance(written, str) or not written.lower().endswith((".html", ".htm")):
                    continue
                file = Path(pipeline_dir) / written
                missing = scripts_beside(file, Path(pipeline_dir))[1]
                if missing:
                    warnings.warn(
                        f"[{table}.{name}]: {shown_file(file, base_dir)} loads {', '.join(missing[:3])}, which is not there, or is outside "
                        f"the pipeline's folder, so it may show an empty box. Have the build write the script beside it, or in it: for Plotly, `write_html(..., include_plotlyjs=True)`.",
                        Remark,
                        stacklevel=2,
                    )
                beside, lacking = files_beside(file, Path(pipeline_dir))
                if lacking:
                    warnings.warn(
                        f"[{table}.{name}]: {shown_file(file, base_dir)} shows {', '.join(lacking[:3])}{f' and {len(lacking) - 3} more' if len(lacking) > 3 else ''}, "
                        f"which is not there, or is outside the pipeline's folder, so a site shows it without its styles or pictures.",
                        Remark,
                        stacklevel=2,
                    )
                if beside:
                    first = shown_file(beside[0], base_dir)
                    warnings.warn(
                        f"[{table}.{name}]: {shown_file(file, base_dir)} shows {_say.count(len(beside), 'file')} beside it, as {first}. This project's own site and `chartbook publish` "
                        f"have them, and a catalog, which has the one file that is declared, shows it without them. For both, write the report as one file: "
                        f"`embed-resources: true` in Quarto, `self_contained: true` in R Markdown.",
                        Remark,
                        stacklevel=2,
                    )


def warn_of_tags_alike(manifest: dict, base_dir: Path) -> None:
    """Say which tags of a pipeline differ only in their capitals: they are two tags, which is seldom meant."""
    from chartbook.refs import KIND_TABLES

    for pipeline_id in get_pipeline_dirs(manifest):
        pipeline_manifest = get_pipeline_manifest(manifest, pipeline_id)
        spelled: dict = {}  # each tag, by its letters alone, and the first asset that has it
        for kind, table in KIND_TABLES.items():
            for name, entry in (pipeline_manifest.get(table) or {}).items():
                for tag in (entry.get("tags") or []) if isinstance(entry, dict) else []:
                    if isinstance(tag, str):
                        spelled.setdefault(tag.casefold(), {}).setdefault(tag, f"{kind}/{name}")
        for ways in spelled.values():
            if len(ways) > 1:
                said = " and ".join(f"{tag!r} ({asset})" for tag, asset in ways.items())
                warnings.warn(
                    f"{_manifest_file(manifest, pipeline_id, base_dir)}: the tags {said} differ only in their capitals, "
                    f"so they are {len(ways)} tags, each with its own list. Write them one way if they are one.",
                    Remark,
                    stacklevel=2,
                )


def warn_of_files_declared_twice(manifest: dict, base_dir: Path) -> None:
    """Say which file is declared twice under ``[files]`` with a different ``publish``: it is not published."""
    for pipeline_id in get_pipeline_dirs(manifest):
        for name, entry in (get_pipeline_manifest(manifest, pipeline_id).get("files") or {}).items():
            if isinstance(entry, dict) and entry.get("_kept_back_by"):
                warnings.warn(
                    f"{_manifest_file(manifest, pipeline_id, base_dir)}: [files.{name}] and [files.{entry['_kept_back_by']}] declare one file, "
                    f"{Path(entry['path']).as_posix()}, with a different publish: it is not published, as publish = false says.",
                    Remark,
                    stacklevel=2,
                )


def warn_of_unread_endings(manifest: dict, base_dir: Path) -> None:
    """Say which dataframes are files no read takes, by their endings: a workbook, a Stata file.

    ``chartbook run`` locks the bytes of such a file and says it is built,
    and the first to learn otherwise was whoever loaded it.
    """
    from chartbook import formats

    for pipeline_id in get_pipeline_dirs(manifest):
        for name, entry in (get_pipeline_manifest(manifest, pipeline_id).get("dataframes") or {}).items():
            path = entry.get("path") if isinstance(entry, dict) else None
            said = formats.unread(path, entry.get("format")) if isinstance(path, str) else None
            if said:
                warnings.warn(f"{_manifest_file(manifest, pipeline_id, base_dir)}: [dataframes.{name}] path: {said}", Remark, stacklevel=2)


def check_crosslinks(manifest: dict, base_dir: Path) -> list[Problem]:
    """Validate every ``cb:<ref>`` link across prose surfaces and notebooks.

    Scans ``[notes.*]``, ``docs_src/site/*.md``, asset ``docs`` / ``docs_path``
    (including project README), and ``[notebooks.*]`` Markdown cells. Checks
    link syntax, query keys, cross-pipeline ``[dependencies]`` declarations,
    and target asset/series existence.
    """
    from chartbook import claims as claims_mod
    from chartbook import crosslinks
    from chartbook.refs import KIND_TABLES
    from chartbook.reviews import with_pinned_ids

    problems: list[Problem] = []

    def _not_text(page: crosslinks.Prose) -> None:
        """A file that is not UTF-8 text is a problem said at its table. Said here alone: check_claims reads the same pages."""
        if isinstance(page.error, UnicodeDecodeError):
            kind = claims_mod.not_latex_source(page.file)  # by its ending: a PDF, a Word file
            problems.append(Problem(page.file, page.table, page.field, (
                f"is {kind}, and only Markdown and notebooks are read, so its links and numbers are not checked. Declare it under [files]."
                if kind else
                f"is not UTF-8 text ({page.error.reason} at byte {page.error.start}), so its links and numbers are not checked. Save it as UTF-8."
            )))

    pipeline_dirs = get_pipeline_dirs(manifest)
    known_pipeline_ids = set(pipeline_dirs.keys())

    # Pre-index local declared assets, unpublished assets, and series per pipeline for fast lookup
    declared_assets_by_pipe: dict[str, dict[str, set[str]]] = {}
    unpublished_by_pipe: dict[str, set[tuple[str, str]]] = {}
    declared_series_by_pipe: dict[str, dict[str, set[str]]] = {}
    deps_by_pipe: dict[str, dict] = {}
    #: The same with each dependency's pipeline ID, which a link may name it by as well as by its key
    named_by_pipe: dict[str, dict] = {}
    for pid, pdir in pipeline_dirs.items():
        pm = get_pipeline_manifest(manifest, pid)
        deps_by_pipe[pid] = pm.get("dependencies") or {}
        named_by_pipe[pid] = with_pinned_ids(deps_by_pipe[pid], pdir)
        by_kind: dict[str, set[str]] = {}
        unpub: set[tuple[str, str]] = set()
        for kind, table in KIND_TABLES.items():
            entries = pm.get(table) or {}
            by_kind[kind] = set(entries.keys())
            for ename, edata in entries.items():
                if isinstance(edata, dict) and edata.get("publish") is False:
                    unpub.add((kind, ename))
        declared_assets_by_pipe[pid] = by_kind
        unpublished_by_pipe[pid] = unpub
        ser_map: dict[str, set[str]] = {}
        for df_name, df_entry in (pm.get("dataframes") or {}).items():
            if isinstance(df_entry, dict):
                ser_map[df_name] = set((df_entry.get("series") or {}).keys())
        declared_series_by_pipe[pid] = ser_map

    def _check_text(
        source_file: Path,
        table: str,
        field: str,
        text: str,
        pipeline_id: str,
        *,
        owner_claim: Optional[str] = None,
        source_publish: bool = True,
    ) -> None:
        def _validate_target(ref, raw_href: str, line: int, *, is_embed: bool) -> None:
            qref, qerr = crosslinks.qualify_ref(
                ref, pipeline_id, named_by_pipe.get(pipeline_id), known_pipeline_ids
            )
            if qerr or qref is None:
                problems.append(_at(Problem, source_file, table, field, (line, raw_href), str(qerr)))
                return
            target_pipe = qref.pipeline_id
            assert target_pipe is not None
            if is_embed and qref.kind not in ("chart", "table", "claim"):
                problems.append(
                    _at(Problem, source_file, table, field, (line, raw_href), f"invalid live embed '{raw_href}' — only chart, table, or claim assets "
                        f"can be embedded with ![...](cb:...); use a regular link [...](cb:...) for a {qref.kind}.",
                    )
                )
                return
            if is_embed and qref.part is not None:
                # An embed draws the whole asset, whatever #part says: the value is a link's to give
                whole = raw_href.split("#", 1)[0]
                problems.append(
                    _at(Problem, source_file, table, field, (line, raw_href), f"![...]({raw_href}): an embed draws the whole asset; link the value instead: "
                        f"[x]({raw_href}), or embed it whole: ![...]({whole})",
                    )
                )
                return
            if qref.part is not None and qref.kind not in ("dataframe", "claim", "table", "chart"):
                problems.append(
                    _at(Problem, source_file, table, field, (line, raw_href), f"broken cross-link '{raw_href}' — a #part names a series of a "
                        f"dataframe, a point of a chart or a value of a claim/table, and a {qref.kind} has none of these.",
                    )
                )
                return
            # Verify target exists when target pipeline is in this build
            if target_pipe in declared_assets_by_pipe:
                kind_names = declared_assets_by_pipe[target_pipe].get(qref.kind, set())
                if qref.name not in kind_names:
                    problems.append(
                        _at(Problem, source_file, table, field, (line, raw_href), f"broken {'live embed' if is_embed else 'cross-link'} '{raw_href}' — "
                            f"{qref.kind} '{qref.name}' is not declared in pipeline '{target_pipe}'. {_say.nearest(qref.name, kind_names, f'Its {KIND_TABLES[qref.kind]}')}",
                        )
                    )
                    return
                if is_embed and source_publish and (qref.kind, qref.name) in unpublished_by_pipe.get(target_pipe, set()):
                    # Only real fixes: an asset's page can be marked publish = false; the README and a site page cannot
                    section_of_source, _, _ = table.partition(".")
                    or_unpublish = (
                        f"mark [{table}] publish = false, "
                        if section_of_source in KIND_TABLES.values() and "." in table else ""
                    )
                    problems.append(
                        _at(Problem, source_file, table, field, (line, raw_href), f"cannot live-embed unpublished asset '{qref.kind}/{qref.name}' "
                            f"(publish = false) from a publishable surface. Set publish = true on "
                            f"[{KIND_TABLES[qref.kind]}.{qref.name}], {or_unpublish}"
                            f"or replace the embed with a plain link.",
                        )
                    )
                    return
                if qref.kind == "dataframe" and qref.part is not None:
                    declared_cols = declared_series_by_pipe[target_pipe].get(qref.name, set())
                    pm_target = get_pipeline_manifest(manifest, target_pipe)
                    df_entry = (pm_target.get("dataframes") or {}).get(qref.name) or {}
                    known_cols = set(declared_cols)
                    df_path = df_entry.get("path")
                    if isinstance(df_path, str) and df_path.strip():
                        full_df = Path(os.path.normpath(os.path.join(pipeline_dirs[target_pipe], df_path)))
                        if full_df.exists():
                            try:
                                from chartbook import formats

                                reading = formats.declared(df_entry)
                                lf = formats.scan(
                                    str(full_df),
                                    format=reading.get("format"),
                                    read_options=reading.get("read_options"),
                                )
                                known_cols |= set(lf.collect_schema().names())
                            except Exception:  # noqa: BLE001 - a table that is not built: nothing is said of the link
                                pass
                    if qref.part not in known_cols and (declared_cols or known_cols):
                        problems.append(
                            _at(Problem, source_file, table, field, (line, raw_href), f"broken cross-link '{raw_href}' — "
                                f"series '{qref.part}' not found on dataframe '{qref.name}'.",
                            )
                        )
            elif not ref.is_local:
                dep_entry = (deps_by_pipe.get(pipeline_id) or {}).get(target_pipe)
                dep_key = target_pipe
                if dep_entry is None:
                    for dk, dv in (deps_by_pipe.get(pipeline_id) or {}).items():
                        if dk.endswith(f"/{target_pipe}") or dk == target_pipe or (isinstance(dv, dict) and dv.get("id") == target_pipe):
                            dep_entry, dep_key = dv, dk
                            break
                if isinstance(dep_entry, dict):
                    dep_dir = _linked_dir(pipeline_dirs[pipeline_id], dep_key) or _dependency_dir(pipeline_dirs[pipeline_id], dep_key, dep_entry)
                    pinned_names = None if dep_dir is not None and (dep_dir / "chartbook.toml").is_file() else _pinned_asset_names(pipeline_dirs[pipeline_id], dep_key)
                    if pinned_names is not None:
                        wanted = f"{qref.kind}/{qref.name}" if qref.kind != "dataframe" else qref.name
                        gone = None if wanted in pinned_names else _not_told_of_the_pin(
                            pipeline_dirs[pipeline_id], dep_key, qref, raw_href, pinned_names, get_pipeline_manifest(manifest, pipeline_id),
                        )
                        if gone is not None:
                            problems.append(
                                _at(Problem, source_file, table, field, (line, raw_href), f"broken {'live embed' if is_embed else 'cross-link'} '{raw_href}' — {gone}")
                            )
                    elif dep_dir is not None and (dep_dir / "chartbook.toml").is_file():
                        try:
                            theirs = _names_a_dependency_declares(dep_dir, qref.kind)
                            if qref.name not in theirs:
                                problems.append(
                                    _at(Problem, source_file, table, field, (line, raw_href), f"broken {'live embed' if is_embed else 'cross-link'} '{raw_href}' — "
                                        f"{qref.kind} '{qref.name}' is not declared in dependency '{target_pipe}'. {_say.nearest(qref.name, theirs, f'Its {KIND_TABLES[qref.kind]}')}",
                                    )
                                )
                            elif qref.kind == "dataframe" and qref.part is not None:
                                columns = _columns_of_a_dependency_dataframe(dep_dir, qref.name)
                                if columns and qref.part not in columns:
                                    problems.append(
                                        _at(Problem, source_file, table, field, (line, raw_href), f"broken cross-link '{raw_href}' — "
                                            f"series '{qref.part}' not found on dataframe '{qref.name}' of dependency '{target_pipe}'.",
                                        )
                                    )
                        except Exception:  # noqa: BLE001 - what cannot be read of a dependency says nothing of the link
                            pass

        for link in crosslinks.extract_links(text, owner_claim=owner_claim, require_kind=True):
            if link.error or link.ref is None:
                problems.append(_at(Problem, source_file, table, field, link, str(link.error)))
                continue
            _validate_target(link.ref, link.raw_href, link.line, is_embed=False)
            if (limits := [key for key in shown.LIMITS if key in link.query]) and not crosslinks.names_a_value(link):
                problems.append(_at(Problem, source_file, table, field, link, f"[...]({link.raw_href}): {limits[0]} is a limit of a chart that is drawn in the text, ![...]({link.raw_href}). A link opens the whole chart: leave it out."))

        typed = shown.typed((get_pipeline_manifest(manifest, pipeline_id).get("claims") or {}).get(owner_claim)) if owner_claim else {}
        for emb in crosslinks.extract_embeds(text, require_kind=True):
            if emb.error or emb.ref is None:
                problems.append(_at(Problem, source_file, table, field, emb, str(emb.error)))
                continue
            # What `shown_by` added to the text is said where it is typed
            added = typed.get(emb.raw_href)
            at = field if added is None else "shown_by"
            before = len(problems)
            _validate_target(emb.ref, emb.raw_href, emb.line, is_embed=True)
            if added is not None:
                problems[before:] = [replace(one, field="shown_by", line=_line_of_text(source_file, table, "shown_by", 1, "shown_by")) for one in problems[before:]]
            limits = [key for key in shown.LIMITS if key in emb.query]
            if limits and len(problems) == before:
                wrong = f"{limits[0]} is a limit of a chart, and this is a {emb.ref.kind}." if emb.ref.kind != "chart" else shown.problem(emb.ref_text, emb.query, pipeline_dirs[pipeline_id], get_pipeline_manifest(manifest, pipeline_id))
                if wrong:
                    problems.append(_at(Problem, source_file, table, at, emb if added is None else (1, "shown_by"), f"![...]({emb.raw_href}): {wrong}" if added is None else f"{added}: {wrong}"))

    for pipeline_id, pipeline_dir in pipeline_dirs.items():
        for page in crosslinks.prose_of(get_pipeline_manifest(manifest, pipeline_id), pipeline_dir):
            _not_text(page)
            _check_text(page.file, page.table, page.field, page.text, pipeline_id, owner_claim=page.owner_claim, source_publish=page.publish)

    return problems


#: How many broken links a build of the site names, before how many more there are
LINKS_NAMED = 3


def broken_links(manifest: dict, base_dir: Path) -> list[str]:
    """Where the ``cb:`` links of a pipeline's own pages are that lead nowhere, a place each.

    For a build of its site, which draws the page all the same. ``chartbook
    run --check`` stops on them, and says of each what is wrong.
    """
    from chartbook.refs import declared_in
    from chartbook.resolve import reads_only

    base_dir = Path(base_dir).resolve()
    with reads_only(), declared_in(base_dir):
        found = check_crosslinks(manifest, base_dir)
    return [place for problem in found if (place := place_of(problem, base_dir)) is not None]


def place_of(problem: Problem, base_dir: Path) -> Optional[str]:
    """Where a problem of a page's text is, as each command names a place: ``README.md:3``, ``chartbook.toml:6``; None where its line is not known."""
    shown = shown_file(problem.file, base_dir)
    if problem.line is not None:
        return f"{shown}:{problem.line}"
    if problem.text_line is None:
        return None
    # Text in the manifest whose line there is not found is by its table: the line is of that text. A notebook's, of its cell
    where = f"[{problem.table}] {problem.field}" if problem.file.suffix == ".toml" else f"{shown} {problem.field}"
    return f"{where} line {problem.text_line}"


def _is_git_repo(directory: Path) -> bool:
    import subprocess
    from chartbook.identity import _git_environment

    try:
        res = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=directory,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**_git_environment(), "GIT_OPTIONAL_LOCKS": "0"},
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip().lower() == "true"
    except OSError:
        return False


def _git_claim_file_status(repo_dir: Path, file_path: Path) -> str:
    """Return ``'tracked'``, ``'ignored'``, or ``'untracked'`` for *file_path* inside *repo_dir*.

    For one file. :func:`check_claims` asks of many through one
    :class:`chartbook.identity.GitFileStatus` a pipeline, two git processes in all.
    """
    from chartbook.identity import GitFileStatus

    return GitFileStatus(repo_dir).status(file_path)


#: The field that names a claim's file, by the file's ending
_FILES_OF_A_CLAIM = {".toml": "data_path", ".md": "body_path", ".csv": ""}  # a CSV is a table's


def check_claims(
    manifest: dict,
    base_dir: Path,
    *,
    allow_untracked: bool = False,
    tex_warnings: bool = True,
    tex: bool = True,
    reading: Optional["Reading"] = None,
    built: bool = False,
) -> list[Problem]:
    """Validate claims: git-tracked invariant, TOML/CSV payloads & bounds, inline/cross-linked prose values, and ``tex_files``.

    :param reading: Filled with each text and each citation that is read (:class:`Reading`).

    :param tex_warnings: Whether what is worth saying of a ``\\cbcheck``
        that holds (stars past p = 0.10) is warned; ``chartbook audit``,
        which reports those itself, says no, so each is said once.
    :param tex: Whether the LaTeX files are read; a site has none of their text.
    :param built: Whether a run's build has just ended: a file that the paper reads in and that is not there
        was not written by it, and the run is no line to type for it.
    """
    from chartbook.shown import LIMITS
    from chartbook import claims as claims_mod
    from chartbook import crosslinks, units as units_mod
    from chartbook.errors import AssetNotDeclaredError, AssetNotPinnedError
    from chartbook.refs import AssetRef
    from chartbook.identity import GitFileStatus
    from chartbook.resolve import ClaimLocation, resolve
    from chartbook.reviews import with_pinned_ids

    problems: list[Problem] = []
    pipeline_dirs = get_pipeline_dirs(manifest)
    known_pipeline_ids = set(pipeline_dirs.keys())

    # Cache loaded ClaimData per (pipeline_id, claim_name) so prose checks are fast
    loaded_claims: dict[tuple[str, str], claims_mod.ClaimData] = {}
    deps_by_pipe: dict[str, dict] = {}
    #: What git tracks in each pipeline's folder, asked once for every check of it
    git_of: dict[str, GitFileStatus] = {}

    for pipeline_id, pipeline_dir in pipeline_dirs.items():
        pm = get_pipeline_manifest(manifest, pipeline_id)
        deps_by_pipe[pipeline_id] = with_pinned_ids(pm.get("dependencies") or {}, pipeline_dir)  # for naming alone
        claims_table = pm.get("claims") or {}
        toml_file = pipeline_dir / "chartbook.toml"
        in_git = not allow_untracked and _is_git_repo(pipeline_dir)
        git_status = git_of[pipeline_id] = GitFileStatus(pipeline_dir)

        # 1. Warn on empty [project] includes globs, and check git-tracked invariant on included manifest files
        source_map = pm.get("_source_map") or {}
        for empty_pat in pm.get("_empty_include_patterns") or ():
            warnings.warn(
                f"{shown_file(toml_file, base_dir)}: [project] includes pattern {empty_pat!r} matched 0 files.",
                Remark,
                stacklevel=2,
            )
        if in_git:
            for inc_file in pm.get("_include_files") or ():
                status = git_status.status(Path(inc_file))
                if status != "tracked":
                    detail = (
                        "is gitignored; included manifest files must be tracked in git."
                        if status == "ignored"
                        else "is not tracked by git (`git add` it, or pass --allow-untracked while drafting)."
                    )
                    problems.append(Problem(Path(inc_file), "project", "includes", detail))

        # 1b. Git-tracked invariant for Tier 2/3 structured [tables.*] data files
        if in_git:
            for tname, tentry in sorted((pm.get("tables") or {}).items()):
                if not isinstance(tentry, dict):
                    continue
                t_src_toml = Path(source_map.get(("tables", tname)) or toml_file)
                t_fields: list[tuple[str, str]] = []
                if isinstance(tentry.get("data_path"), str) and tentry["data_path"].strip():
                    t_fields.append(("data_path", tentry["data_path"]))
                elif isinstance(tentry.get("path"), str) and tentry["path"].strip().lower().endswith((".csv", ".toml")):
                    t_fields.append(("path", tentry["path"]))
                # A write-up is pinned with the table from git: a dependant's pin refuses one not in the commit
                if isinstance(tentry.get("docs_path"), str) and tentry["docs_path"].strip():
                    t_fields.append(("docs_path", tentry["docs_path"]))
                for field_name, declared in t_fields:
                    fp = Path(os.path.normpath(pipeline_dir / declared))
                    if not fp.is_file():
                        continue
                    status = git_status.status(fp)
                    if status != "tracked":
                        detail = (
                            (f"{declared} is gitignored; a table's write-up must be committed in git, since a pipeline "
                             f"that pins this one reads it from the commit." if field_name == "docs_path"
                             else f"{declared} is gitignored; structured table data must be committed raw as plain text in git.")
                            if status == "ignored"
                            else f"{declared} is not tracked by git (`git add` it, or pass --allow-untracked while drafting)."
                        )
                        problems.append(Problem(t_src_toml, f"tables.{tname}", field_name, detail))

        # 1c. A structured table's data must read: the strict leaf predicate, key columns, bounds
        for tname, tentry in sorted((pm.get("tables") or {}).items()):
            if not isinstance(tentry, dict) or not claims_mod.hashing.table_is_structured(tentry):
                continue
            from chartbook import tables as tables_mod

            t_src_toml = Path(source_map.get(("tables", tname)) or toml_file)
            try:
                tables_mod.load(f"table/{tname}", project_dir=pipeline_dir)
            except FileNotFoundError:
                continue  # not built yet, or check_paths says so
            except OSError as error:  # one that may not be read is a problem, as a claim's is, and no traceback
                problems.append(Problem(t_src_toml, f"tables.{tname}", "data", f"{error.filename} cannot be read ({error.strerror or error})"))
            except (ValueError, KeyError, TypeError) as error:
                problems.append(Problem(t_src_toml, f"tables.{tname}", "data", str(error).strip("'\"")))

        # 2. Validate each declared claim's files, payload, bounds, and cache loaded ClaimData
        for name, entry in sorted(claims_table.items()):
            if not isinstance(entry, dict):
                continue
            src_toml = Path(source_map.get(("claims", name)) or toml_file)
            table_label = f"claims.{name}"

            # Every other kind has its file under `path`; of a claim it was a field of someone's own, and its file was read by nothing
            meant = _FILES_OF_A_CLAIM.get(Path(entry["path"]).suffix.lower()) if isinstance(entry.get("path"), str) else None
            if meant is not None and meant not in entry:
                way = f"Write `{meant}`, not `path`." if meant else f"A CSV is a table: declare it under [tables.{name}]."
                problems.append(Problem(src_toml, table_label, "path", f"a claim has no `path`, so {entry['path']} is not read. {way}"))

            # Check declared paths exist and are git-tracked
            for path_field in ("body_path", "data_path", "table_path"):
                declared = entry.get(path_field)
                if not isinstance(declared, str) or not declared.strip():
                    continue
                fp = Path(os.path.normpath(pipeline_dir / declared))
                try:
                    there = looking.is_file(fp)
                except OSError as error:  # in a folder that may not be opened: it may well exist
                    problems.append(Problem(src_toml, table_label, path_field, f"{declared} cannot be looked at ({error.strerror or error})"))
                    continue
                if not there:
                    said = deleted_said(declared, fp, git_status) or f"file does not exist: {declared}"
                    problems.append(Problem(src_toml, table_label, path_field, said))
                    continue
                if in_git:
                    status = git_status.status(fp)
                    if status != "tracked":
                        detail = (
                            f"{declared} is gitignored; claims must be committed raw as plain text in git."
                            if status == "ignored"
                            else f"{declared} is not tracked by git (`git add` it, or pass --allow-untracked while drafting)."
                        )
                        problems.append(Problem(src_toml, table_label, path_field, detail))
            # Its write-up, read from the commit by a dependant's pin: tracked too (a missing one is check_paths')
            docs_declared = entry.get("docs_path")
            if in_git and isinstance(docs_declared, str) and docs_declared.strip():
                fp = Path(os.path.normpath(pipeline_dir / docs_declared))
                status = git_status.status(fp) if fp.is_file() else "tracked"
                if status != "tracked":
                    detail = (
                        f"{docs_declared} is gitignored; a claim's write-up must be committed in git, since a "
                        f"pipeline that pins this one reads it from the commit."
                        if status == "ignored"
                        else f"{docs_declared} is not tracked by git (`git add` it, or pass --allow-untracked while drafting)."
                    )
                    problems.append(Problem(src_toml, table_label, "docs_path", detail))

            # Load & validate payload + bounds
            data_format = claims_mod.hashing.claim_data_format(entry)
            payload_path: Optional[Path] = None
            if data_format == "toml" and isinstance(entry.get("data_path"), str):
                payload_path = Path(os.path.normpath(pipeline_dir / entry["data_path"]))
            elif data_format == "csv" and isinstance(entry.get("table_path"), str):
                payload_path = Path(os.path.normpath(pipeline_dir / entry["table_path"]))

            loc = ClaimLocation(
                data_format=data_format,
                path=payload_path,
                entry=entry,
                base_dir=pipeline_dir,
            )
            try:
                cdata = claims_mod.load_from_location(f"claim/{name}", loc)
            except FileNotFoundError:
                continue  # already reported missing file above
            except Exception as err:  # noqa: BLE001
                field_name = "data_path" if data_format == "toml" else "table_path" if data_format == "csv" else "data"
                problems.append(Problem(src_toml, table_label, field_name, str(err)))
                continue

            # Validate bounds on every item / table column
            if cdata.table is not None:
                for berr in cdata.table.check_bounds():
                    problems.append(Problem(src_toml, table_label, "bounds", berr))
            else:
                for k, item in cdata.items.items():
                    if isinstance(item, claims_mod.ClaimValue):
                        berr = item.check_bounds()
                        if berr:
                            problems.append(Problem(src_toml, table_label, k, berr))
                    else:
                        for berr in item.check_bounds():
                            problems.append(Problem(src_toml, table_label, k, berr))

            loaded_claims[(pipeline_id, name)] = cdata

    # 3. Verify every inline #part and cb:claim/...#part prose citation across all prose surfaces
    # A table's values, by (pipeline, name): a numbered link to a cell is checked as a claim's is
    loaded_tables: dict[tuple[str, str], Any] = {}
    #: And a chart's points
    loaded_charts: dict[tuple[str, str], Any] = {}
    _DISPLAY_ONLY = object()  # a table that is a display file alone

    def _load_target_claim(target_pipe: str, claim_name: str, from_dir: Path, ref_raw: AssetRef) -> Optional[Any]:
        kind = ref_raw.kind
        cache: dict = {"table": loaded_tables, "chart": loaded_charts}.get(kind, loaded_claims)
        if (target_pipe, claim_name) in cache:
            return cache[(target_pipe, claim_name)]
        whole = AssetRef(
            registry=ref_raw.registry,
            scope=ref_raw.scope,
            pipeline=ref_raw.pipeline,
            kind=kind,
            name=claim_name,
        )
        loc = resolve(whole, kind=kind, start_dirs=[from_dir])
        if kind == "table":
            from chartbook import tables as tables_mod
            from chartbook.resolve import TableBundleLocation

            if isinstance(loc, TableBundleLocation):
                if loc.data_format == "display":
                    cache[(target_pipe, claim_name)] = _DISPLAY_ONLY
                    return _DISPLAY_ONLY  # no rows or cells: said where the link is
                tdata = tables_mod.load_from_location(str(whole), loc)
                cache[(target_pipe, claim_name)] = tdata
                return tdata
            return None
        if kind == "chart":
            cache[(target_pipe, claim_name)] = claims_mod._points_of(str(whole), loc, from_dir)
            return cache[(target_pipe, claim_name)]
        if isinstance(loc, ClaimLocation):
            cdata = claims_mod.load_from_location(str(whole), loc)
            cache[(target_pipe, claim_name)] = cdata
            return cdata
        return None

    def _cannot_read(page: crosslinks.Prose) -> None:
        """A page that is there and cannot be read: its links and numbers are held to nothing, so it fails.

        One that is not UTF-8 text is a problem of check_crosslinks, which
        reads the same pages and says at which byte: it is not said twice.
        """
        if reading is not None:
            reading.unread.append(page.file)
        if not isinstance(page.error, UnicodeDecodeError):
            why = getattr(page.error, "strerror", None) or str(page.error)
            problems.append(Problem(page.file, page.table, page.field, f"cannot be read, so its links and numbers are not checked: {why}."))

    def _no_point_said(link, ref: AssetRef, pipeline_dir: Path) -> Optional[str]:
        """What to say of a number linked to a whole chart that is written as text; None for one that a script drew, whose points have no address, or that is not here."""
        from chartbook import charts

        try:
            lines = charts.load(link.ref_text, project_dir=pipeline_dir)
            line = next(iter(lines))
            place = list(lines[line].values)[-1]
        except Exception:  # noqa: BLE001 - not drawn, not there, or a script's: nothing is known of its points
            return None
        address = link.raw_href.partition("#")[0]
        return f"a number linked to a whole chart is checked against nothing: name its point, such as [{link.label}]({address}#{line}/{place})."

    def _no_key_said(link, ref: AssetRef, qref: AssetRef, pipeline_dir: Path) -> Optional[str]:
        """What to say of a number linked to a whole claim (*qref*), with no key: the claim's keys, and the link to write.

        None for a claim that is not there: the link is broken, and check_crosslinks says that.
        """
        if ref.kind == "chart":
            return _no_point_said(link, ref, pipeline_dir)
        shown = crosslinks.text_of(link)
        keys: list[str] = []
        right_for: list[str] = []
        try:
            data = _load_target_claim(str(qref.pipeline_id), qref.name, pipeline_dir, ref)
            keys = [str(key) for key in data.keys()] if data is not None and data is not _DISPLAY_ONLY else []
        except AssetNotDeclaredError:
            return None
        except Exception as err:  # noqa: BLE001 - the keys are a help in the message; a claim that cannot be read is said where it is declared, or by its link
            if isinstance(err, AssetNotPinnedError) and err.reason == "not_in_lockfile":
                return None
            data = None
        for key in keys:
            try:  # the one key whose value the number is: the link to write names it. Of two, which is meant is not known
                value = data.get_part(key)
                if units_mod.check_prose_match(value.value, shown, stored_unit=value.unit, query=None, latex=False).ok:
                    right_for.append(key)
            except Exception:  # noqa: BLE001 - a key that holds a group of values, or a value that is no number
                continue
        # One digit, [1], is right for any value near it, and may be the number of a note: no key is named for it
        meant = right_for[0] if len(right_for) == 1 and len(re.findall(r"\d", shown)) > 1 else "KEY"
        address = link.raw_href.partition("#")[0]
        label = link.label if link.style != "html" else shown
        said = "a number linked to a whole claim is checked against nothing: name the value it is, with #KEY after the claim's name."
        if keys:
            said += f" Its keys: {', '.join(keys[:10])}{', ...' if len(keys) > 10 else ''}."
        return f"{said} Write [{label}]({address}#{meant})."

    #: The pipelines that a link names and [dependencies] does not: check_crosslinks says so, and a citation of the paper does not again
    undeclared: set = set()

    def _check_prose_claim_values(page: crosslinks.Prose, pipeline_id: str, pipeline_dir: Path) -> None:
        source_file, table, field, text, owner_claim = page.file, page.table, page.field, page.text, page.owner_claim
        noted = reading if not page.built else None  # the numbers of a text that no person typed are none of `claims unlinked`'s
        if noted is not None:
            noted.pages.append((source_file, table, field, text, owner_claim))
        marked = crosslinks.conflict_mark(text)
        if marked is not None:  # both sides are shown as one text, and the numbers of both may well be right
            problems.append(_at(Problem, source_file, table, field, (marked, "<<<<<<< "), _CONFLICT_MARKS))
        for link in crosslinks.extract_links(text, owner_claim=owner_claim):
            if link.error or link.ref is None:
                continue
            # A dependency is named by its key in [dependencies] or by its pipeline ID: read as the key, which the lockfile has
            ref = crosslinks.by_its_key(link.ref, deps_by_pipe.get(pipeline_id))
            written = crosslinks.as_written(link)
            if not crosslinks.names_a_value(link):
                if crosslinks.is_a_number_of_no_key(link) and not link.query:
                    # A number linked to a whole claim looks checked, and is held to nothing
                    whole, _ = crosslinks.qualify_ref(ref, pipeline_id, deps_by_pipe.get(pipeline_id), known_pipeline_ids)
                    said = _no_key_said(link, ref, whole, pipeline_dir) if whole is not None else None
                    if said is not None:
                        problems.append(_at(WrongNumber, source_file, table, field, link, f"{written}: {said}", ref=str(whole), cited=link.label, fault="link"))
                asked = [key for key in link.query if key not in LIMITS]  # a limit is said where links are checked
                if asked:
                    given = ", ".join(f"?{key}" for key in asked)
                    problems.append(
                        _at(Problem, source_file, table, field, link, f"{written}: {given} "
                            + ("check" if len(asked) > 1 else "checks")
                            + " a claim's, a table's or a chart's value against its label, so it belongs on a link to one value "
                            "(cb:claim/<name>#<key>, cb:table/<name>#<row>/<column> or cb:chart/<name>#<line>/<date>); on this link it would check nothing.",
                        )
                    )
                continue
            qref, qerr = crosslinks.qualify_ref(
                ref, pipeline_id, deps_by_pipe.get(pipeline_id), known_pipeline_ids
            )
            if qerr or qref is None or qref.pipeline_id is None:
                if ref.pipeline_id is not None:
                    undeclared.add(ref.pipeline_id)
                # check_crosslinks says it, and it is not listed twice (without_repeats): noted for a review of the text
                if crosslinks.label_is_checked(link):
                    problems.append(_at(GoneNumber, source_file, table, field, link, str(qerr), ref=str(ref), cited=link.label, fault="load"))
                continue
            try:
                claims_mod.validate_part(qref.part)
            except ValueError as err:
                problems.append(_at(Problem, source_file, table, field, link, str(err), ref=str(qref), cited=link.label, fault="ref"))
                continue
            try:
                target_data = _load_target_claim(qref.pipeline_id, qref.name, pipeline_dir, ref)
            except Exception as err:  # noqa: BLE001
                if claims_mod._not_pinned_in_a_check(err):
                    # Not pinned yet: the dependency's own warning says so, and a check pins nothing
                    if noted is not None:
                        noted.not_compared.append(_at(Problem, source_file, table, field, link, claims_mod._unchecked_said(err, qref)[0], ref=str(qref)))
                    continue
                problems.append(
                    _at(GoneNumber if claims_mod.is_gone(err) and crosslinks.label_is_checked(link) else Problem, source_file, table, field, link, f"cannot load {link.raw_href!r}: {err}",
                        ref=str(qref), cited=link.label, fault="load")
                )
                continue
            if target_data is None:
                continue
            whole_href = link.raw_href.split("#", 1)[0]
            if target_data is _DISPLAY_ONLY:
                shown_ref = whole_href[3:] if whole_href.startswith("cb:") else whole_href
                problems.append(
                    _at(Problem, source_file, table, field, link, f"{written}: {shown_ref} is a display file alone; "
                        f"it has no rows or cells to address: link {whole_href}",
                    )
                )
                continue
            rows = getattr(target_data, "table", None) if ref.kind == "table" else None
            if rows is not None and len(qref.part.split("/")) == len(rows.key_cols or [rows.key_col]):
                # A part naming a row is a place on the table's page; a row holds many values, so none is checked
                if qref.part not in rows:
                    problems.append(
                        _at(Problem, source_file, table, field, link, f"{written}: the table has no row {qref.part!r}; "
                            f"its rows: {', '.join(list(rows.keys())[:10])}.",
                        )
                    )
                # a label that is a value alone ([0.42], [2019-01-31]) means to be checked; "Model 2" or "2SLS" names the row
                elif units_mod.parse_prose_value(crosslinks.text_of(link)).kind in ("numeric", "date") or link.query:
                    column = next((c for c in rows.columns if c not in (rows.key_cols or [rows.key_col])), "<column>")
                    problems.append(
                        _at(Problem, source_file, table, field, link, f"{written}: #{qref.part} names a row, which holds "
                            f"many values, so a number in its label is checked against none. To check a value, name "
                            f"a cell: {whole_href}#{qref.part}/{column}.",
                        )
                    )
                continue
            try:
                cv = claims_mod.valued(target_data.get_part(qref.part), qref.part)
            except (KeyError, ValueError) as err:
                # A KeyError's str is its repr, in quotes: its message is its first argument
                said = str(err.args[0]) if isinstance(err, KeyError) and err.args else str(err)
                problems.append(
                    _at(GoneNumber if crosslinks.label_is_checked(link) else Problem, source_file, table, field, link, f"{written}: {said}", ref=str(qref), cited=link.label, fault="key")
                )
                continue
            if crosslinks.is_its_own_label(link):
                continue  # <cb:claim/fit#k10>: the label is the address, and the 10 in it no value
            if noted is not None:
                noted.cited.append((source_file, table, field, link, str(qref), cv.value, cv.unit))
            shown = crosslinks.text_of(link)
            kept_in = None if cv.unit is not None else target_data.unit_kept_in(qref.part) if qref.pipeline_id == pipeline_id else ("pipeline", qref.pipeline_id)
            match = units_mod.check_prose_match(cv.value, shown, stored_unit=cv.unit, query=link.query or None, latex=False, kept_in=kept_in)
            other = units_mod.other_unit_after(cv.value, shown, text, link.end, stored_unit=cv.unit, query=link.query, kept_in=kept_in)
            if other is not None:
                href = f"{link.raw_href.partition('?')[0]}?as={other.as_unit}" if other.as_unit is not None else link.raw_href
                as_asked = f"[{other.number}]({href})" if other.number is not None else None
                # No number to write in its place alone: it would still be read in the unit after it
                match = units_mod.MatchResult(ok=False, message=other.message(as_asked), fault=other.fault)
            if not match.ok:
                # What to write in its place, in the label's own marks: **4.37%** for a written **4.26%**
                expected = match.expected_written
                if expected is not None and shown != link.label:
                    expected = _in_its_marks(link, shown, expected)
                problems.append(
                    _at(
                        WrongNumber, source_file, table, field, link, f"{written}: {match.message}",
                        ref=str(qref), cited=link.label, expected=expected, stored_value=cv.value,
                        stored_unit=str(cv.unit) if cv.unit is not None else None, fault=match.fault,
                    )
                )

        for near in crosslinks.near_links(text, owner_claim=owner_claim):
            said = _meant_as_a_link(near, source_file, text, pipeline_id, pipeline_dir, owner_claim)
            if said is not None:
                is_a_number = units_mod.parse_prose_value(crosslinks.text_of(near)).kind in ("numeric", "date")
                problems.append(
                    _at(WrongNumber if is_a_number else Problem, source_file, table, field, near, f"{crosslinks.as_written(near)}: {said}",
                        cited=near.label, fault="link")
                )

        for line, key in crosslinks.keys_in_braces(text) if owner_claim is not None else ():
            if _keys_of(pipeline_id, owner_claim, pipeline_dir, key):
                problems.append(_at(
                    Problem, source_file, table, field, (line, f"{{{key}}}"),
                    f"{{{key}}} is shown as it is typed, and no value is put there. Write the number, linked to its key: [0.0](#{key}).",
                ))

    anchors_of_notebooks: dict[Path, set[str]] = {}

    def _keys_of(pipeline_id: str, name: str, pipeline_dir: Path, key: str) -> Optional[bool]:
        """Whether the claim *name* of this pipeline has a value at *key*; None where the claim cannot be read."""
        try:
            data = _load_target_claim(pipeline_id, name, pipeline_dir, AssetRef(kind="claim", name=name))
            if data is None or data is _DISPLAY_ONLY:
                return None
            data.get_part(key)
        except (KeyError, ValueError):
            return False
        except Exception:  # noqa: BLE001 - a claim that cannot be read is said where it is declared
            return None
        return True

    def _meant_as_a_link(near, source_file: Path, text: str, pipeline_id: str, pipeline_dir: Path, owner_claim: Optional[str]) -> Optional[str]:
        """What to say of a link that is no ``cb:`` link and reads as one, or None where it is a link of another kind.

        A number in such a link looks checked and is not. A file that is
        there, a heading of the page and an address of the web are links of
        their own, and nothing is said of them.
        """
        from urllib.parse import unquote

        href = near.raw_href
        address, _, query = href.partition("?")
        written = f"[{near.label if near.style != 'html' else crosslinks.text_of(near)}]"
        label = units_mod.parse_prose_value(crosslinks.text_of(near))
        if near.shape in ("ref", "word"):
            path = unquote(address.partition("#")[0])
            # os.path.exists answers False for a name no folder could hold; Path.exists raises for one before Python 3.12
            if any(os.path.exists(folder / path) for folder in (source_file.parent, pipeline_dir)):
                return None  # a file of the project, linked as a file
        if near.shape == "ref":
            if "#" not in address and label.kind not in ("numeric", "date") and re.search(r"\.[A-Za-z][A-Za-z0-9]{1,7}\Z", address):
                return None  # words linked to `chart/curve.html`: a file, there or not, or a page of the built site
            return (
                f"this reads as a reference, and without cb: it is no link to one: nothing is checked. "
                f"Write {written}(cb:{re.sub(r'^cb:', '', href, flags=re.I)})."  # CB: is no cb:
            )
        if near.shape == "word":
            assert owner_claim is not None
            has = _keys_of(pipeline_id, owner_claim, pipeline_dir, address)
            if has:
                return f"{address} is a key of this claim, and a link to its value starts with #. Write {written}(#{href})."
            if has is None or label.kind not in ("numeric", "date"):
                return None
            try:
                keys = ", ".join(_load_target_claim(pipeline_id, owner_claim, pipeline_dir, AssetRef(kind="claim", name=owner_claim)).keys())
            except Exception:  # noqa: BLE001 - the keys are a help in the message; why they cannot be read is said where the claim is checked
                keys = ""
            return (
                f"a value linked to {address!r}, which is no key of this claim, no file and no address: nothing is checked. "
                f"A value of this claim is linked as {written}(#KEY)" + (f"; its keys: {keys}." if keys else ".")
            )
        # #name outside a claim's body: an anchor of the page. One that the page has is a link within it
        if label.kind not in ("numeric", "date"):
            return None
        if source_file.suffix.lower() == ".ipynb":
            if source_file not in anchors_of_notebooks:
                anchors_of_notebooks[source_file] = set().union(*(crosslinks.anchors_of(cell) for _, cell in crosslinks.extract_notebook_markdown(source_file)), set())
            anchors = anchors_of_notebooks[source_file]
        else:
            anchors = crosslinks.anchors_of(text)
        if crosslinks.is_anchor(address, anchors):
            return None
        key = address[1:]
        claims_here = get_pipeline_manifest(manifest, pipeline_id).get("claims") or {}
        holders = [name for name in claims_here if _keys_of(pipeline_id, name, pipeline_dir, key)]
        # A whole number alone, [2](#methods), is as often a note or a section: said only where a claim has that key
        if not holders and label.kind == "numeric" and label.unit is None and not label.decimals:
            return None
        named = f"cb:claim/{holders[0]}{href}" if len(holders) == 1 else f"cb:claim/NAME{href}"
        among = f" ({', '.join('claim/' + one for one in holders)} have that key)" if len(holders) > 1 else ""
        return (
            f"{address} names a key only in a claim's own body. Here it is an anchor of the page, which has no such heading: nothing is checked. "
            f"Name the claim: {written}({named}){among}."
        )

    for pipeline_id, pipeline_dir in pipeline_dirs.items():
        pm = get_pipeline_manifest(manifest, pipeline_id)
        toml_file = pipeline_dir / "chartbook.toml"

        for page in crosslinks.prose_of(pm, pipeline_dir):
            if page.error is not None:
                _cannot_read(page)
            else:
                _check_prose_claim_values(page, pipeline_id, pipeline_dir)
        if reading is not None:
            for entry in (pm.get("notebooks") or {}).values():
                named = entry.get("path") if isinstance(entry, dict) else None
                file = (pipeline_dir / named).resolve() if isinstance(named, str) and named.strip() else None
                if file is not None and os.path.lexists(file) and not file.is_file():
                    reading.unread.append(file)  # a folder in its place, or a link that leads nowhere: check_paths says so

        # 4. \cbcheck verification in [project] tex_files and in .tex tables, in reading order
        if not tex:
            continue
        tex_read: Optional[list] = []
        #: What each citation of the files read is checked by, from the checks that read them
        tex_cited: set = set()
        try:
            tex_files = claims_mod.tex_scan_paths(pm, pipeline_dir, source=str(toml_file))
        except ValueError as err:
            problems.append(Problem(toml_file, "project", "tex_files", str(err)))
            tex_files, tex_read = [], None  # what tex_files names is not known: no file is said to be outside it
        if tex_files:
            # \cbval, \cbtable and \cbchart: a name or a part that names nothing, which only pdflatex would say
            old_values: list = []
            for said in claims_mod.check_tex_macros(tex_files, pipeline_dir, pm, stale=old_values, cited=tex_cited):
                problems.append(Problem(said.file, "tex", "", f"{said.written}: {said.message}", line=said.line))
            for said in old_values:
                # The paper prints the old number: a failure, as `claims check-tex` and `audit` have it. Where a
                # run's build has just ended it is said, and is no failed build: the file may be written by hand
                if built and tex_warnings:
                    warnings.warn(f"{shown_file(said.file, base_dir)}: line {said.line}: {said.written}: {said.message}", Remark, stacklevel=2)
                else:
                    problems.append(Problem(said.file, "tex", "", f"{said.written}: {said.message}", line=said.line))
            tex_notes: list = []
            with undeclared_said(undeclared):
                tex_results = claims_mod.check_tex_files(tex_files, pipeline_dir, follow_inputs=True, notes=tex_notes, read=tex_read)
            if reading is not None:
                reading.tex_files.extend(tex_read or ())
                reading.tex_results.extend((pipeline_id, one) for one in tex_results)
            for file in dict.fromkeys(tex_read or ()):
                marked = crosslinks.conflict_mark("\n".join(_lines_of(file)), markdown=False)
                if marked is not None:
                    problems.append(Problem(file, "tex", "", _CONFLICT_MARKS, line=marked))
            tex_cited.update(claims_mod.cbcheck_key(res.hit) for res in tex_results if res.hit.written or res.hit.raw_ref)
            if any(note.unwritten for note in tex_notes) or any(res.hit.no_such_input for res in tex_results):
                # A file that the paper reads in is not there: not written yet, as the sections a build puts together are
                # in a fresh clone, or by a name misspelled. What is read is not known whole, so no file is said to be
                # outside it: what is said of that \input stands
                tex_read = None
            # An \input not read (an export not written yet, a file outside the project) is no failure: said, and the
            # files that a build has not written yet in one warning, with the one line that builds
            builds = bool((pm.get("scripts") or {}).get("build"))
            for said, each in claims_mod.notes_said(tex_notes, pipeline_dir, builds=builds, built=built) if tex_warnings else ():
                warnings.warn(UnreadInputs(said, each), stacklevel=2)
            for res in tex_results:
                # What is worth saying of a citation that holds (stars past p = 0.10) is a warning
                # One not checked for want of a pin: its dependency's warning says so once
                for said in res.warnings if tex_warnings and not res.unchecked else ():
                    warnings.warn(
                        f"{shown_file(res.hit.file, base_dir)}: line {res.hit.line}: "
                        f"\\cbcheck{{{res.hit.written}}}{{{res.hit.raw_ref}}}: {said}",
                        Remark,
                        stacklevel=2,
                    )
                if not res.ok:
                    problems.append(tex_problem(res))
        # 5. A paper that git tracks, with citations, that is none of those files: nothing checks its numbers, and
        # every command would say OK. Asked of the one listing of git's that the checks above read. A citation that
        # a file read has too (a section that the build copied into the file the paper reads in) is checked there
        tracked = git_of[pipeline_id].tracked_names() if tex_read is not None else None
        if tracked:
            written = [text for text in (pm.get("project") or {}).get("tex_files") or [] if isinstance(text, str)]
            for unread in claims_mod.unchecked_tex(tracked, pipeline_dir, tex_read, tex_cited):
                problems.append(Problem(unread.file, "tex", "", unread.said(Path(pipeline_dir).resolve(), written), line=unread.line, fault="unlisted"))

    return problems


def wrong_numbers(manifest: dict, base_dir: Union[str, Path], *, tex: bool = False, unlisted: Optional[list] = None, uncompared: Optional[list] = None) -> list[WrongNumber]:
    """The numbers cited in a pipeline's pages that are not the stored ones, as ``chartbook run --check`` finds them; no other problem, and nothing said.

    :param tex: Whether the paper is read too (``[project] tex_files``, and
        each ``\\cbcheck`` in them): a site has none of its text, and a
        snapshot is of the paper as well.
    :param unlisted: Given a list, with *tex*, it is added the problem of each ``.tex`` file that
        git tracks whose citations nothing checks, since ``tex_files`` does not reach it.
    :param uncompared: Given a list, it is added a problem for each number that was compared with nothing, which says why: what it cites
        is not pinned yet, was not built, cannot be read, or has no such key.
    """
    from chartbook.refs import declared_in
    from chartbook.resolve import reads_only

    base_dir = Path(base_dir).resolve()
    with reads_only(), declared_in(base_dir), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        reading = Reading()
        found = check_claims(manifest, base_dir, allow_untracked=True, tex_warnings=False, tex=tex, reading=reading)
    if unlisted is not None:
        unlisted.extend(p for p in found if p.fault == "unlisted")
    if uncompared is not None:
        uncompared += reading.not_compared
        uncompared += [Problem(one.hit.file, "tex", "", one.message) for _, one in reading.tex_results if one.unchecked]
        uncompared += [p for p in found if p.fault in ("load", "key") and not isinstance(p, WrongNumber)]
    return [p for p in found if isinstance(p, WrongNumber)]


#: The most numbers of one text that its record lists
_MOST_NUMBERS = 50


def _as_said(typed: Any, stored: Any) -> dict[str, str]:
    """A number as it is typed and as it is stored, each in plain words, without the marks of its text."""
    return {"typed": str(typed).strip("*_`~ "), "stored": str(stored).strip("*_`~ ")}


def typed_otherwise(manifest: dict, base_dir: Union[str, Path], found_already: Optional[list[Problem]] = None) -> dict[str, list[dict[str, str]]]:
    """The claims and notes whose text has a number that is not the stored one, or whose stored value is gone (``stored`` is then empty), by their ID, each with those numbers (:data:`chartbook.reviewed.NOT_AS_STORED`).

    :param found_already: What :func:`check_claims` has just found of *manifest*, where the caller asked it: nothing is checked again.
    """
    from chartbook import units

    found: dict[str, list] = {}
    if found_already is None:
        gone: list[Problem] = []
        found_already = [*wrong_numbers(manifest, base_dir, uncompared=gone), *gone]
    for one in found_already:
        section, _, name = one.table.partition(".")
        gone_now = isinstance(one, GoneNumber)
        if not (gone_now or isinstance(one, WrongNumber) and one.stored_value is not None) or not (section == "notes" or section == "claims" and one.field in ("body", "body_path")):
            continue
        stored = "" if gone_now else one.expected if one.expected is not None else f"{units.as_stored(one.stored_value)} {one.stored_unit or ''}"
        numbers = found.setdefault(f"{manifest['project']['id']}:{section[:-1]}/{name}", [])
        if len(numbers) < _MOST_NUMBERS and (said := _as_said(one.cited, stored)) not in numbers:
            numbers.append(said)
    return found


def not_compared(base_dir: Union[str, Path], asset: str) -> list[str]:
    """Why each number of a claim's or a note's text that was compared with nothing was not, as :func:`wrong_numbers` finds them: ``claim/peak``, or a dependency's as it is pinned."""
    from chartbook.manifest import load_manifest

    base = Path(base_dir).resolve()
    why: list[str] = []
    if ":" in asset:
        typed_otherwise_where_pinned(base, asset, why)
    else:
        found: list[Problem] = []
        wrong_numbers(load_manifest(base), base, uncompared=found)
        kind, _, name = asset.partition("/")
        fields = ("body", "body_path") if kind == "claim" else None
        why = [one.message.removeprefix("not checked: ") for one in found if one.table == f"{kind}s.{name}" and (fields is None or one.field in fields)]
    return [(one.splitlines() or [""])[0].replace(f"{base}{os.sep}", "") for one in why]


def typed_otherwise_where_pinned(base_dir: Union[str, Path], asset_id: str, uncompared: Optional[list[str]] = None) -> list[dict[str, str]]:
    """:func:`typed_otherwise`, of one claim of a dependency as ``chartbook.lock`` pins it; empty of a note, and where the pin is not at hand.

    :param uncompared: Given a list, it is added why each number that was compared with nothing was not.
    """
    from chartbook import claims, crosslinks, units

    pipeline, _, local = asset_id.partition(":")
    if not local.startswith("claim/"):
        return []
    numbers = []
    try:
        claim = claims.load(asset_id, project_dir=base_dir)
    except Exception as error:  # noqa: BLE001 - not fetched here, or not to be read: its dependency's own warning says so
        if uncompared is not None:
            uncompared.append(str(error))
        return []
    for link in crosslinks.extract_links(claim.body, owner_claim=local.removeprefix("claim/")):
        if link.error or link.ref is None or link.ref.pipeline_id is not None or not crosslinks.label_is_checked(link):
            continue
        of = None
        try:
            of = claim if f"{link.ref.kind}/{link.ref.name}" == local else claims.load(f"{pipeline}:{link.ref.kind}/{link.ref.name}", project_dir=base_dir)
            value = claims.valued(of.get_part(link.ref.part), link.ref.part)
            match = units.check_prose_match(value.value, crosslinks.text_of(link), stored_unit=value.unit, query=link.query or None, latex=False)
        except Exception as error:  # noqa: BLE001 - what it cites is not pinned, or is no value: nothing is known of the number
            if uncompared is not None:
                uncompared.append(f"{crosslinks.as_written(link)}: {error.args[0] if isinstance(error, KeyError) and error.args else error}")
            if of is not None and claims.is_gone(error) and len(numbers) < _MOST_NUMBERS:  # what it cites is here, and has no such value
                numbers.append(_as_said(crosslinks.text_of(link), ""))
            continue
        if not match.ok and len(numbers) < _MOST_NUMBERS:
            numbers.append(_as_said(crosslinks.text_of(link), match.expected_written or f"{units.as_stored(value.value)} {value.unit or ''}"))
    return numbers


def check_built_since_pins(manifest: dict, base_dir: Union[str, Path]) -> list[Problem]:
    """Whether the numbers of the claims and tables were made with what ``chartbook.lock`` pins now.

    Pins that moved and no build since: the numbers in git match the text,
    and are those of the data before.
    """
    from chartbook import audit, lock
    from chartbook.run import in_its_folder

    base = Path(base_dir).resolve()
    if manifest["project"]["type"] != "pipeline":
        return []
    older = audit.made_before_the_pins(manifest, base)
    if not older:
        return []
    return [Problem(
        base / lock.LOCK_FILE, "lock.inputs", "",
        f"{audit.made_before_said(older)} To build with the pins as they are now:\n  chartbook run{in_its_folder(base)}",
    )]


def check_older_than_data(manifest: dict, base_dir: Union[str, Path]) -> list[Problem]:
    """Whether the last build here changed data and left an output that ``depends_on`` says is made from it (:mod:`chartbook.older`)."""
    from chartbook import older
    from chartbook.refs import KIND_TABLES
    from chartbook.run import in_its_folder

    base = Path(base_dir).resolve()
    if manifest["project"]["type"] != "pipeline":
        return []
    found = older.found(base, manifest=manifest)
    if not found:
        return []
    kind, _, name = found[0].output.partition("/")
    return [Problem(base / "chartbook.toml", f"{KIND_TABLES[kind]}.{name}", "", older.said_whole(found, in_its_folder(base)))]


def check_text_charts(manifest: dict, base_dir: Union[str, Path], not_compared: Optional[list[Problem]] = None) -> list[Problem]:
    """Whether each chart written as text (:mod:`chartbook.textcharts`) was drawn from its data and its entry as they are now, and whether their style can be read.

    :param not_compared: Given a list, it is added a problem for each drawn chart whose data or shaded intervals cannot be read here, with why. Without, each is warned of (:class:`NotLookedAt`).
    """
    from chartbook import chartstyle, reviews, textcharts
    from chartbook.resolve import reads_only
    from chartbook.run import in_its_folder

    problems = []
    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        declared = get_pipeline_manifest(manifest, pipeline_id)
        try:
            chartstyle.of_project(declared, pipeline_dir)
        except chartstyle.ChartStyleError as error:
            problems.append(Problem(_manifest_file(manifest, pipeline_id, Path(base_dir)), "project.chart_style", "", str(error).partition("chart_style: ")[2]))
        older = reviews.admits_one_that_cannot_read(pipeline_dir, declared) if not_compared is None else None
        if older:
            warnings.warn(f"{shown_file(_manifest_file(manifest, pipeline_id, Path(base_dir)), relative_to=Path.cwd())}: {older}", Remark, stacklevel=2)
        with reads_only():
            changed, unknown, to_know = textcharts.against_their_data(pipeline_dir, declared)
        if not_compared is None:  # a check says it, and an audit has only what is wrong
            for name, said in to_know.items():
                warnings.warn(f"[charts.{name}]: {' '.join(said)}", Remark, stacklevel=2)
        for name, why in unknown.items():
            said = Problem(_manifest_file(manifest, pipeline_id, Path(base_dir)), f"charts.{name}", "", f"the drawn chart was not compared with its data: {why}")
            if not_compared is None:
                warnings.warn(NotLookedAt(f"[charts.{name}]: {said.message}"), stacklevel=2)
            else:
                not_compared.append(said)
        for name, why in changed.items():
            problems.append(Problem(
                _manifest_file(manifest, pipeline_id, Path(base_dir)), f"charts.{name}", "",
                f"{why}\nTo draw it again:\n  chartbook charts draw {name}{in_its_folder(pipeline_dir)}" if textcharts.draws_again(why) else why,
            ))
    return problems


def check_code(manifest: dict, base_dir: Union[str, Path]) -> list[Problem]:
    """Each ``code`` that names no file: a review would be told nothing of a change."""
    from chartbook import code

    source_map = manifest.get("_source_map") or {}
    return [
        Problem(Path(source_map.get(table) or Path(base_dir) / "chartbook.toml"), table, "code", said)
        for table, said in code.naming_nothing(manifest, base_dir)
    ]


def check_reviews_and_verifiers(manifest: dict, base_dir: Union[str, Path], of_claims: Optional[list[Problem]] = None) -> list[Problem]:
    """Validate ``[[review]]`` files, static ``verified_by`` paths (no execution), and review/unit policies.

    :param of_claims: What :func:`check_claims` has just found, where the caller asked it: its numbers are not checked again.
    """
    from chartbook import audit as audit_mod
    from chartbook import reviews as reviews_mod
    from chartbook.diagnostics import get_active_policy

    problems: list[Problem] = []
    base = Path(base_dir).resolve()
    toml_file = base / "chartbook.toml"

    # 0. Reviews left where ChartBook read them before 0.7.0 count for nothing: said, with how to move them
    left_behind = reviews_mod.unread_old_reviews(manifest, base)
    if left_behind:
        warnings.warn(left_behind, Remark, stacklevel=2)

    # 1. Static verified_by file existence check across all 8 asset kinds (never executes code)
    from chartbook.refs import KIND_TABLES

    source_map = manifest.get("_source_map") or {}
    for section in KIND_TABLES.values():
        for aname, entry in sorted((manifest.get(section) or {}).items()):
            if not isinstance(entry, dict):
                continue
            src_toml = Path(source_map.get((section, aname)) or toml_file)
            for v_idx, vspec in enumerate(entry.get("verified_by") or ()):
                if not isinstance(vspec, dict):
                    continue
                err = audit_mod.check_verifier_static(vspec, base)
                if err is not None:
                    problems.append(Problem(src_toml, f"{section}.{aname}", f"verified_by[{v_idx}]", err))

    # 2. Review TOML parsing & validation
    try:
        entries = reviews_mod.load_reviews(manifest, base)
    except ValueError as err:
        named = re.match(r".+?\.toml(?=: )", str(err))  # the review file, where it is of one
        problems.append(Problem(Path(named[0]) if named else toml_file, "reviews", "", str(err)))
        entries = []
    # A review of an asset that there is not, of this pipeline or a dependency (a typo, a renamed asset), counts
    # for nothing, so it is said rather than passed over
    pipeline_id = str((manifest.get("project") or {}).get("id") or "")
    policy = get_active_policy(manifest)
    asks = bool(policy.get("reviews") or policy.get("units"))
    # Built once for both: it reads every file that the project declares
    records = (
        audit_mod.index_without_that_warning(manifest, links=False, of_claims=of_claims).get("records", []) if asks or (entries and pipeline_id) else []
    )
    if entries and pipeline_id:
        declared = {r.get("id") for r in records if isinstance(r, dict)}
        for file, said in reviews_mod.of_no_asset([e.to_record() for e in entries], pipeline_id, declared, manifest.get("dependencies") or {}, base):
            problems.append(Problem(base / file, "review", "", said))

    # 3. Declarative [[policy.reviews]] and [policy.units] rules: what a policy writes is required
    if asks:
        found = audit_mod.policy_violations(manifest, base, records, policy)
        problems += [Problem(toml_file, label, "", f"{said}.") for label, said in audit_mod.rules_not_met(found, pipeline_id)]
        problems += [Problem(toml_file, v.rule, v.asset, v.message) for v in found if v.review_rule is None and v.severity == "error"]
        for v in found:
            if v.severity == "warning":
                warnings.warn(NotLookedAt(f"{audit_mod._here(v.asset, pipeline_id)}: {v.message}"), stacklevel=2)

    return problems


def run_checks(
    manifest: dict,
    base_dir: Union[str, Path],
    within_days: int = DEFAULT_WITHIN_DAYS,
    today: Optional[date] = None,
    policy_label: str = "the active policy",
    skip_outputs: bool = False,
    not_built: Optional[list] = None,
    allow_untracked: bool = False,
) -> list[Problem]:
    """Run every check over a loaded manifest.

    :param manifest: A manifest from :func:`chartbook.manifest.load_manifest`
        (pipeline or catalog).
    :param base_dir: The directory holding that manifest's chartbook.toml.
    :param within_days: The license-expiration window, in days.
    :param today: The date to measure license expiration from.
    :param policy_label: How to name the policy in required-field messages.
    :param skip_outputs: If True, built files (data, charts, notebooks) need
        not exist; see :func:`check_paths`.
    :param not_built: A list that each output that is not built is added
        to, and not reported: what ``chartbook run --check`` lists and
        does not count, since a checkout that has not been built is no
        mistake. A file that is built is looked at as ever.
    :param allow_untracked: If True, skip git-tracked enforcement on claim files
        (helpful during local drafting before ``git add``).
    :returns: Every problem found, sorted by file then table; empty for a
        healthy project.
    """
    if manifest["project"]["type"] == "catalog":
        raise ValueError("Catalog member checks are gone. Use snapshot metadata on the Diagnostics page.")
    base_dir = Path(base_dir).resolve()
    from chartbook.refs import declared_in
    from chartbook.resolve import reads_only
    from chartbook.textcharts import each_figure_once

    # A check writes no lockfile and nothing in the store; a name with no kind is said with the kinds it is declared as
    with reads_only(), declared_in(base_dir), each_figure_once():
        return _run_checks(manifest, base_dir, within_days, today, policy_label, skip_outputs, not_built, allow_untracked)


def _run_checks(manifest, base_dir, within_days, today, policy_label, skip_outputs, not_built, allow_untracked) -> list[Problem]:
    """The body of :func:`run_checks`."""
    warn_of_picture_files(manifest, base_dir)
    warn_of_tags_alike(manifest, base_dir)
    warn_of_files_declared_twice(manifest, base_dir)
    warn_of_chart_scripts(manifest, base_dir)
    warn_of_charts_with_no_source(manifest, base_dir)
    warn_of_points_cut_off(manifest, base_dir)
    warn_of_unread_endings(manifest, base_dir)
    problems = [
        *check_links(manifest, base_dir),
        *check_required_fields(manifest, base_dir, policy_label=policy_label),
        *check_paths(manifest, base_dir, skip_outputs=skip_outputs, not_built=not_built),
        *check_glob_names(manifest, base_dir),
        *check_index_columns(manifest, base_dir, skip_outputs=skip_outputs and not_built is None),
        *check_tables_are_read(manifest, base_dir, skip_outputs=skip_outputs and not_built is None),
        *check_series_bounds(manifest, base_dir, skip_outputs=skip_outputs and not_built is None),
        *check_crosslinks(manifest, base_dir),
        *(of_claims := check_claims(manifest, base_dir, allow_untracked=allow_untracked)),
        *check_built_since_pins(manifest, base_dir),
        *check_older_than_data(manifest, base_dir),
        *check_text_charts(manifest, base_dir),
        *check_code(manifest, base_dir),
        *check_reviews_and_verifiers(manifest, base_dir, of_claims),
        *check_siblings(manifest, base_dir),
        *check_dependencies(manifest, base_dir),
        *check_dependency_cycles(manifest, base_dir),
        *check_output_locks(manifest, base_dir, allow_untracked=allow_untracked),
        *check_ids(manifest, base_dir),
        *check_build_tool(manifest, base_dir),
        *check_site_text(manifest, base_dir),
        *check_site_look(manifest, base_dir),
        *check_model_metrics(manifest, base_dir),
        *check_depends_on_lineage(manifest, base_dir),
        *check_model_labels(manifest, base_dir),
        *check_model_staleness(manifest, base_dir),
        *check_sources(manifest, base_dir, skip_outputs=skip_outputs, not_built=not_built),
        *check_licenses(manifest, base_dir, within_days=within_days, today=today),
    ]
    return as_listed(problems)


def check_output_locks(
    manifest: dict,
    base_dir: Union[str, Path],
    *,
    allow_untracked: bool = False,
) -> list[Problem]:
    """Validate ``chartbook.lock`` ``outputs``, git-tracked status, policy, and built files."""
    if manifest["project"]["type"] != "pipeline":
        return []
    import subprocess

    from chartbook import lock
    from chartbook.identity import _git_environment

    base_dir = Path(base_dir)
    lock_path = base_dir / lock.LOCK_FILE
    toml_file = base_dir / "chartbook.toml"
    try:
        locked = lock.read_lock(lock_path)
    except lock.LockError as error:
        return [Problem(lock_path, "lock", "", str(error))]
    problems: list[Problem] = []
    if locked is not None and locked.outputs and not allow_untracked:
        from chartbook import snapshot as snapshots_mod

        if _repository_top(str(base_dir.resolve())) is not None and snapshots_mod.ignored_by_git(lock_path) is False:
            try:
                res = subprocess.run(
                    ["git", "ls-files", "--error-unmatch", "--", lock.LOCK_FILE],
                    cwd=base_dir,
                    capture_output=True,
                    timeout=5,
                    env={**_git_environment(), "GIT_OPTIONAL_LOCKS": "0"},
                )
                untracked = res.returncode == 1
            except (OSError, subprocess.TimeoutExpired):
                untracked = False
            if untracked:
                problems.append(
                    Problem(
                        lock_path, "lock.outputs", "",
                        "not in git: commit it, or pass --allow-untracked while drafting.",
                    )
                )
    try:
        # The policy of this check was put in the manifest: `--policy`, the pipeline's own or the catalog's
        req_outputs = lock._effective_require_outputs(manifest, None)
        report = lock.verify_outputs(base_dir, manifest=manifest, require_outputs=req_outputs)
    except (lock.LockError, ValueError, OSError, RuntimeError) as error:
        problems.append(Problem(lock_path, "lock.outputs", "", str(error)))
        return problems
    for kind, name in report.orphans:
        problems.append(
            Problem(
                lock_path, f"{kind}s.{name}", "lock_output",
                f"locked in chartbook.lock outputs but no longer declared or eligible. {lock.orphan_remedy(kind, name, base_dir)}",
            )
        )
    from chartbook.run import date_cols_missing

    # A name to correct, whatever the lockfile has: `lock outputs --update` takes the frame for one with no dates
    missing = date_cols_missing(base_dir)
    for line in missing:
        where, _, wrong = line.removeprefix("[").partition("] ")
        problems.append(Problem(toml_file, where, "date_col", wrong))
    for kind, name, lock_dc, man_dc in report.date_col_drift:
        if kind == "dataframe" and any(line.startswith(f"[dataframes.{name}] ") for line in missing):
            continue  # not a change to lock
        if name in report.misspelled:  # nor is this, in the words of the manifest's own warning
            problems.append(Problem(toml_file, f"{kind}s.{name}", "date_col", f"{report.misspelled[name]!r} is not read by ChartBook. Did you mean 'date_col'?"))
            continue
        problems.append(
            Problem(
                toml_file, f"{kind}s.{name}", "date_col",
                f"{lock.date_col_said(man_dc, lock_dc)}. "
                f"Run `chartbook lock outputs --update {name}` to update chartbook.lock.",
            )
        )
    if req_outputs and report.unlocked:
        for kind, name in report.unlocked:
            problems.append(
                Problem(
                    toml_file, f"{kind}s.{name}", "lock_output",
                    "not locked in chartbook.lock outputs, and [policy.locks] require_outputs = true. "
                    "Build it and run `chartbook lock outputs`.",
                )
            )
    for check in report.checks:
        if check.status == "UNBUILT":
            continue  # listed with every declared file that is not built yet
        if check.status in ("MISMATCH", "UNVERIFIABLE"):
            problems.append(
                Problem(
                    lock_path, f"{check.kind}s.{check.name}", "outputs",
                    lock.format_output_check(check),
                )
            )
    return problems


def check_links(manifest, base_dir):
    from chartbook.identity import _git_environment
    from chartbook.links import NAME, read
    import os
    import subprocess
    if manifest["project"]["type"] != "pipeline":
        return []
    path = Path(base_dir) / NAME
    if not os.path.lexists(path):
        return []
    try:
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "--", NAME],
            cwd=base_dir,
            capture_output=True,
            env={**_git_environment(), "GIT_OPTIONAL_LOCKS": "0"},
        ).returncode == 0
    except OSError:
        tracked = False
    if tracked:
        return [Problem(path, "links", "", "A tracked chartbook.links.toml is not portable. Remove it from git and add it to .gitignore.")]
    if path.is_symlink() and not path.exists():
        return [Problem(path, "links", "", "chartbook.links.toml is a broken symlink.")]
    try:
        linked = read(base_dir, active=False)
    except (OSError, ValueError) as error:
        return [Problem(path, "links", "", str(error))]
    for pipeline, folder in linked.items():
        warnings.warn(f"Linked dependency {pipeline}: {folder}; its pin is not in use.", Remark, stacklevel=2)
    return []
