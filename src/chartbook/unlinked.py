"""The numbers of a project's text that are typed and not linked: a report, and never a check.

A number is held to its stored value only where it is linked:
``[4.26%](#ten_year)`` in a claim's text, ``[4.26%](cb:claim/x#ten_year)``
in a note, ``\\cbcheck{4.26\\%}{claim/x\\#ten_year}`` in a paper. The same
number typed again with no link, in a title or a caption, is held to
nothing, and after a refresh of the data it stays as it was while the
linked one beside it is corrected.

:func:`find` reads what ``chartbook run --check`` reads
(:class:`chartbook.check.Reading`) and gives each number that is typed
with a unit, with decimals or with grouped thousands, and is in no link,
no code and no mathematics. Each is set beside the citations of its file
(of the whole paper, for LaTeX):

- **the same**: it is written as a citation is, the same number to the
  same places with the same unit;
- **close**: it has the unit of a citation and is within
  :data:`CLOSE` of the value stored for it, or of the value the citation
  writes. A number with no unit says less about what it is, and must have
  as many decimals as the citation too. A cell of a table is never close:
  a column sets like beside like, a yield of each year, and every one of
  them would be near the one that is cited.

What is beside none is given only where every number is asked for.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, Optional, Sequence

from chartbook import units

#: How near a typed number is to a cited value to be set beside it: a twentieth of the value
CLOSE = Fraction(5, 100)

#: A number as it is typed: 4.26, 1,250, 95
_NUMBER = re.compile(r"(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)(?:\.\d+)?")
#: What may stand between a number and its unit: a space; in LaTeX a tie or a thin space too
_GAP = {False: r"[ \u00a0\u202f]?", True: r"(?:[ ~]|\\[,;: ])?"}
#: A unit after a number: a percent sign, or one or two words (``basis points``)
_UNIT = {
    latex: re.compile(_GAP[latex] + (r"\\%" if latex else "%") + "|" + r"(?P<gap>" + _GAP[latex] + r")(?P<first>[A-Za-z]+)(?P<second> [A-Za-z]+)?")
    for latex in (False, True)
}
#: The words a number follows where it names a part of the document, and is no quantity: Table 2, Section 3.1
_NAMES_A_PART = re.compile(
    r"(?i)(?:\b(?:table|tab\.|figure|fig\.?|section|sec\.?|chapter|appendix|equation|eq\.?|panel|column|col\.?|model|step|page|pp?\.|footnote|note|exhibit|"
    r"chart|part|no\.?|version|lemma|theorem|proposition|corollary|assumption|hypothesis|row|item|specification|listing|algorithm|python|release)|§)"
    r"[ ~\u00a0]*\(?\Z"
)
#: Where a heading's text begins: its number, ``## 3.1 Results``, is no quantity
_HEADING_OPENS = re.compile(r"(?:(?:\A|\n)[ \t]{0,3}#{1,6}[ \t]+|\\(?:sub)*(?:section|chapter|paragraph)\*?\s*\{[ \t]*)\Z")
#: What a number typed in a sentence, a heading or a cell follows: a space, a bracket, a mark of emphasis, a dash
_OPENS_A_NUMBER = " \t\n([{>|*_~&\"'\u201c\u2018\u2014\u2013="


@dataclass(frozen=True)
class Cited:
    """A citation of one value, as the check read it."""

    file: Path
    #: The line of the file where it is known; else None
    line: Optional[int]
    #: What the text writes for it: ``94.8 basis points``
    written: str
    #: What it names, in full
    ref: str
    stored_value: Any
    stored_unit: Optional[str]
    value: Decimal
    decimals: int
    unit: Optional[units.UnitSpec]
    #: Whether the stored value can be set beside a typed one as it is (no ``?scale``)
    plain: bool = True


@dataclass(frozen=True)
class Unlinked:
    """A number that is typed and is in no link."""

    file: Path
    #: The table and the field of the manifest it is declared by, as a :class:`chartbook.check.Problem` has them
    table: str
    field: str
    #: The line of the file, counted from 1, where it is known; else ``text_line`` is the line within the text
    line: Optional[int]
    text_line: Optional[int]
    #: Where on the line it starts, counted from 1
    position: Optional[int]
    #: The number as the file has it, with its sign and unit
    typed: str
    value: Decimal
    decimals: int
    unit: Optional[units.UnitSpec]
    #: Whether it is a cell of a table, where only one written as a citation is sits beside it
    in_table: bool = False
    #: The citation it sits beside, and whether it is written the same
    beside: Optional[Cited] = None
    same: bool = False

    def where(self, relative_to: Optional[Path] = None) -> str:
        """``file:line`` as every command says it; ``file: [table] field: line N`` where only the line of the text is known."""
        from chartbook.check import display_path

        shown = display_path(self.file, relative_to)
        shown = str(shown) if shown.is_absolute() else shown.as_posix()
        if self.line is not None:
            return f"{shown}:{self.line}"
        return f"{shown}: [{self.table}] {self.field}: line {self.text_line}"


@dataclass
class Report:
    """What :func:`find` found: each unlinked number in the order of the files, the files read, and how many citations they hold."""

    numbers: list
    files: list
    cited: int


def _number_in(text: str, at: "re.Match", latex: bool) -> Optional[tuple]:
    """The number *at* stands for with its sign, currency and unit, or None where it is no quantity typed in prose.

    :returns: Where it starts and ends, and how the reader of values reads it.
    """
    start, end = at.span()
    before, after = text[start - 1:start], text[end:end + 2]
    if after[:1] in ".,:/" and after[1:].isdigit():
        return None  # 1.2.3, 0,500, 10:30, 1/2
    if after[:1] == "/" and after[1:].isalnum():
        return None  # 10.1000/j.x
    if after[:1] == "-" and after[1:].isalpha():
        return None  # 2.5-year
    # A currency, and a sign before it or the number
    currency = bool(before) and before in "$\u20ac\u00a3"
    if currency:
        start -= 2 if latex and before == "$" and text[start - 2:start - 1] == "\\" else 1
        before = text[start - 1:start]
    if before and before in "-\u2212+":
        ahead = text[start - 2:start - 1]
        if before != "+" and (ahead.isalnum() or ahead in ")]}"):
            if not ahead.isdigit():
                return None  # COVID-19, t-1
        else:
            start -= 1  # a range, 3.78-4.74, has no sign; this has
            before = ahead
    if before and before not in _OPENS_A_NUMBER:
        return None  # k10, v2.5, 1.2.3, #4
    numeral = at.group(0)
    # Its unit: the longest text after it that the reader of values takes for one
    parsed, stop = None, end
    unit = _UNIT[latex].match(text, end)
    if unit is not None:
        ends = [unit.end()] if unit.group("first") is None else [unit.end(), unit.end("first")] if unit.group("second") else [unit.end("first")]
        for one in ends:
            word = text[end:one].strip(" ~\u00a0\u202f\\,;:")
            if len(word) < 2 and word != "%" and not currency:
                continue  # s, d and h are seconds, days and hours to the reader, and letters in a sentence; $1.9T is 1.9 trillion
            found = units.parse_prose_value(text[start:one], latex=latex)
            if found.kind == "numeric" and found.unit is not None:
                parsed, stop = found, one
                break
        if parsed is None and unit.group("first") is not None and not unit.group("gap"):
            return None  # 1.5em, 3x, 2e5: letters on the number that are no unit
    if parsed is None:
        parsed = units.parse_prose_value(text[start:end], latex=latex)
        if parsed.kind != "numeric":
            return None
    if parsed.unit is None and "." not in numeral and "," not in numeral:
        return None  # a year, a count, a number of a list: 2025, 12, 3
    if parsed.unit is None and (_NAMES_A_PART.search(text[max(0, start - 24):start]) or _HEADING_OPENS.search(text[max(0, start - 40):start])):
        return None
    return start, stop, parsed


def numbers_in(prose: str, *, latex: bool = False) -> list:
    """Each quantity typed in *prose*, which has only words left in it: where it starts and ends, and its value, decimals and unit as read."""
    found = []
    for at in _NUMBER.finditer(prose):
        one = _number_in(prose, at, latex)
        if one is not None:
            found.append(one)
    return found


def _stored_in(cited: Cited, unit: Optional[units.UnitSpec]) -> Optional[Fraction]:
    """The stored value of *cited* in *unit*, the unit of a typed number; None where it is no number or does not convert."""
    stored = cited.stored_value
    if not cited.plain or isinstance(stored, bool) or not isinstance(stored, (int, float, Decimal)):
        return None
    try:
        if unit is None or cited.stored_unit is None:
            return units._to_fraction(stored)
        return units.convert(stored, cited.stored_unit, unit, allow_strip_period=True)
    except (units.UnitError, ValueError, ArithmeticError):
        return None


def _one_unit(number: Unlinked, cited: Cited) -> bool:
    """Whether a typed number and a citation are written in one unit; a citation written with none has its stored one."""
    if number.unit is None:
        return cited.unit is None
    if cited.unit is not None:
        return number.unit.canonical == cited.unit.canonical
    try:
        return cited.stored_unit is not None and units.parse_unit(str(cited.stored_unit)).canonical == number.unit.canonical
    except units.UnitError:
        return False


def nearness(number: Unlinked, cited: Cited) -> Optional[Fraction]:
    """How far *number* is from *cited*, as a share of the cited value: 0 where it is written the same, None where it is not beside it."""
    if not _one_unit(number, cited):
        return None
    if number.value == cited.value and number.decimals == cited.decimals:
        return Fraction(0)
    if number.in_table or (number.unit is None and number.decimals != cited.decimals):
        return None
    typed = Fraction(number.value)
    gaps = []
    for target in (Fraction(cited.value), _stored_in(cited, number.unit)):
        if target:  # a share of nothing is no measure
            gaps.append(abs(typed - target) / abs(target))
    gap = min(gaps, default=None)
    # Never 0 for one that is only close: 0 says it is written the same
    return max(gap, Fraction(1, 10**12)) if gap is not None and gap <= CLOSE else None


def _beside(number: Unlinked, pool: Sequence[Cited]) -> Optional[tuple]:
    """The citation of *pool* that *number* sits beside: one written the same before one that is close, the nearest, one of its own file first."""
    best = None
    for order, cited in enumerate(pool):
        gap = nearness(number, cited)
        if gap is None:
            continue
        rank = (gap, cited.file != number.file, order)
        if best is None or rank < best[0]:
            best = (rank, cited)
    return (best[1], best[0][0] == 0) if best is not None else None


def _placed(file: Path, table: str, field: str, text: str, start: int, end: int) -> tuple:
    """The line of *file* and the place on it of ``text[start:end]``, where *text* is a text of the file: the line in the text where the file's is not found."""
    from chartbook import check

    line_start = text.rfind("\n", 0, start) + 1
    text_line = text.count("\n", 0, start) + 1
    if table == "site" or field in check._WHOLE_FILE_FIELDS:
        return text_line, None, start - line_start + 1
    typed = text[start:end]
    line_end = text.find("\n", end)
    whole = text[line_start:len(text) if line_end == -1 else line_end]
    # A text in a manifest or in a notebook's cell: the line is looked for by what is written round the number
    for snippet in (whole, text[max(line_start, start - 24):end + 24].split("\n")[0], typed):
        line = check._line_of_text(file, table, field, text_line, snippet) if snippet.strip() else None
        if line is not None:
            break
    else:
        return None, text_line, None
    lines = check._lines_of(file)
    on_file = lines[line - 1] if 0 < line <= len(lines) else ""
    # The same characters stand in the same order in the text and in the file: the nth in one is the nth in the other
    nth, at = whole[:start - line_start].count(typed), -1
    for _ in range(nth + 1):
        at = on_file.find(typed, at + 1)
        if at < 0:
            return line, None, None
    return line, None, at + 1


def _cited_in_pages(reading) -> dict:
    """The citations of each Markdown file that write a number, by file, as the check loaded them."""
    from chartbook import check, crosslinks

    pool: dict = {}
    for file, table, field, link, ref, value, unit in reading.cited:
        written = crosslinks.text_shown(link.label)
        parsed = units.parse_prose_value(written)
        if parsed.kind != "numeric" or parsed.value is None:
            continue
        placed = check._at(check.Problem, file, table, field, link, "")
        pool.setdefault(file, []).append(Cited(
            file, placed.line, written, ref, value, str(unit) if unit is not None else None, parsed.value, parsed.decimals or 0, parsed.unit,
            plain="scale" not in (link.query or {}),
        ))
    return pool


def _cited_in_tex(results) -> list:
    """The citations of a paper that write a number, in reading order."""
    pool = []
    for one in results:
        hit = one.hit
        if hit.problem is not None:
            continue
        written = units.strip_tex_decorations(hit.written)[0]
        parsed = units.parse_prose_value(written, latex=True)
        if parsed.kind != "numeric" or parsed.value is None:
            continue
        pool.append(Cited(
            hit.file, hit.line, hit.written, one.resolved_ref or hit.raw_ref, one.stored_value,
            str(one.stored_unit) if one.stored_unit is not None else None, parsed.value, parsed.decimals or 0, parsed.unit,
            plain="scale" not in (hit.query or {}),
        ))
    return pool


#: A row of a table in Markdown: a line that begins with a bar
_ROW = re.compile(r"^[ \t]*\|[^\n]*$", re.M)


def _in_text(file: Path, table: str, field: str, text: str, prose: str, latex: bool) -> list:
    from chartbook import claims

    # The tables are looked for in the text as it is typed: the prose has their \begin and \end blanked
    tables = claims.tex_tables(text) if latex else [found.span() for found in _ROW.finditer(prose)]
    return [
        Unlinked(file, table, field, *_placed(file, table, field, text, start, end), typed=text[start:end], value=parsed.value,
                 decimals=parsed.decimals or 0, unit=parsed.unit, in_table=any(first <= start < last for first, last in tables))
        for start, end, parsed in numbers_in(prose, latex=latex)
    ]


def _tex_text(path: Path) -> Optional[str]:
    """A LaTeX file as the check reads it; None for one that cannot be read, or that ``chartbook export tex`` wrote."""
    from chartbook import claims

    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if claims.not_latex_source(path, raw[:8192]) is not None:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return None if text.startswith("% Written by `chartbook export tex`") else text


def _built_files(manifest: dict, base_dir: Path) -> set:
    """The display files of the project's tables: the build writes them, and no person types their numbers."""
    built = set()
    for entry in (manifest.get("tables") or {}).values():
        display = entry.get("path") if isinstance(entry, dict) else None
        if isinstance(display, str) and display.strip():
            built.add((base_dir / display).resolve())
    return built


def find(manifest: dict, base_dir: Path, *, only: Sequence[Path] = (), every: bool = False) -> Report:
    """The numbers of a project's text that are typed and not linked.

    :param only: The files to list the numbers of: files the project reads,
        or LaTeX files, which are read with what they read in. All of them
        where none is given.
    :param every: Whether a number that sits beside no citation is given too.
    :raises ValueError: For a file of *only* that the project does not read and that is no LaTeX file.
    """
    from chartbook import check, claims, crosslinks
    from chartbook.manifest import get_pipeline_dirs, get_pipeline_manifest
    from chartbook.refs import declared_in
    from chartbook.resolve import reads_only

    base_dir = Path(base_dir).resolve()
    reading = check.Reading()
    with reads_only(), declared_in(base_dir), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        check.check_claims(manifest, base_dir, allow_untracked=True, tex_warnings=False, reading=reading)
        asked = [Path(one).resolve() for one in only]
        pages = {file for file, *_ in reading.pages}
        # A LaTeX file that is named is read as `claims check-tex` reads one, whether or not the manifest names it
        own_tex = [one for one in asked if one not in pages and one not in reading.tex_files]
        for one in own_tex:
            if one.suffix.lower() != ".tex":
                raise ValueError(
                    f"{check.display_path(one, Path.cwd())} is no file whose numbers are checked: not a chartbook.toml, not a note or another page "
                    f"that the project declares, and no LaTeX file. Declare it as a note, [notes.NAME] with its path, and its numbers are read."
                )
        more_read: list = []
        more_results = claims.check_tex_files(own_tex, base_dir, read=more_read) if own_tex else []
    if asked:
        # What a named LaTeX file reads in is listed with it
        chosen: list = []
        claims.scan_tex_cbchecks([one for one in asked if one.suffix.lower() == ".tex"], root_dir=base_dir, read=chosen)
        wanted = set(asked) | set(chosen)
    else:
        wanted = None

    found: list = []
    files: list = []
    cited_in = _cited_in_pages(reading)
    # The manifests first, then each other page, in the order the check reads them
    seen: set = set()
    for manifests in (True, False):
        for file, table, field, text, _owner in reading.pages:
            if (file.suffix.lower() == ".toml") != manifests or (wanted is not None and file not in wanted):
                continue
            if (file, table, field) in seen:
                continue  # a file that two entries declare is read once
            seen.add((file, table, field))
            if file not in files:
                files.append(file)
            pool = cited_in.get(file, [])
            for number in _in_text(file, table, field, text, crosslinks.prose_alone(text), False):
                found.append((number, pool))
    # Then the paper: each file in reading order, set beside the citations of all of it
    tex_files = list(dict.fromkeys([*reading.tex_files, *more_read]))
    paper = _cited_in_tex([*reading.tex_results, *more_results])
    built: set = set()
    for pipeline_id, pipeline_dir in get_pipeline_dirs(manifest).items():
        built |= _built_files(get_pipeline_manifest(manifest, pipeline_id), Path(pipeline_dir))
    for file in tex_files:
        if (wanted is not None and file not in wanted) or file in built:
            continue
        text = _tex_text(file)
        if text is None:
            continue
        files.append(file)
        for number in _in_text(file, "tex", "path", text, claims.tex_prose(text), True):
            found.append((number, paper))

    import dataclasses

    numbers = []
    for number, pool in found:
        beside = _beside(number, pool)
        if beside is not None:
            numbers.append(dataclasses.replace(number, beside=beside[0], same=beside[1]))
        elif every:
            numbers.append(number)
    order = {file: at for at, file in enumerate(files)}
    numbers.sort(key=lambda one: (order[one.file], one.line is None, one.line or one.text_line or 0, one.position or 0))
    cited = sum(len(cited_in.get(file, ())) for file in files if file not in tex_files) + (len(paper) if any(file in tex_files for file in files) else 0)
    return Report(numbers, files, cited)


def stored_said(cited: Cited) -> str:
    """The stored value of a citation with its unit, as a person reads it: ``94.8 bps``; ``not loaded`` where the check could not read it."""
    if cited.stored_value is None:
        return "not loaded"
    return f"{cited.stored_value} {cited.stored_unit}" if cited.stored_unit else str(cited.stored_value)
