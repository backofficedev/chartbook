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
(of the whole paper, for LaTeX) that have its unit:

- one that writes the same number, to the same places. Where the paper
  writes two values so, growth of 2.1% and a forecast of 2.1%, which of them
  the number is a copy of cannot be told: each is named, one that the number
  differs from now first, then the nearest in the text;
- else, outside a table, one that writes it with a minus where the number
  has no sign, or the other way round: ``fell by 12.2%`` is a copy of
  ``-12.2%``, with the minus said in words;
- else one whose stored value it is within :data:`CLOSE` of. A number with
  no unit says less about what it is, and must have as many decimals as
  the citation too. A cell of a table is never near: a column sets like
  beside like, a yield of each year, and every one of them would be.

What is beside none is given only where every number is asked for.
"""

from __future__ import annotations

import bisect
import os
import re
import warnings
from dataclasses import dataclass
from dataclasses import field as _listed
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, NamedTuple, Optional, Sequence

from chartbook import units

#: How near a typed number is to a stored value to be set beside it: a twentieth of the value
CLOSE = Fraction(5, 100)

#: A number as it is typed: 4.26, 1,250, 95
_NUMBER = re.compile(r"(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)(?:\.\d+)?")
#: A space in a line, or the end of one within a paragraph
_SPACE = r"[ \t]*\n[ \t]*(?=\S)|[ \u00a0\u202f]"
#: A unit after a number: a percent sign, or one or two words (``basis points``). In LaTeX a tie or a thin space may stand before it
_UNIT = {
    latex: re.compile(rf"(?:{gap})?{percent}|(?P<gap>(?:{gap})?)(?P<first>[A-Za-z]+)(?P<second>(?:{_SPACE})[A-Za-z]+)?")
    for latex, gap, percent in ((False, _SPACE, "%"), (True, _SPACE + r"|~|\\[,;: ]", r"\\%"))
}
#: A length: 0.85\textwidth
_LENGTH = re.compile(r"\\[a-z]*(?:width|height|skip|indent|sep)\b")
#: What a number follows where it names a part of the document, and is no quantity: Table 2.1, Sections 3.1 and 3.2
_NAMES_A_PART = re.compile(
    r"(?i)(?:\b(?:table|tab\.|figure|fig\.|section|sec\.|chapter|appendix|equation|eq\.|panel|version|python)s?|§)"
    r"[ ~\u00a0]*\(?(?:[\d.]+(?:, | and |-+|\u2013))*\Z"
)
#: Where a heading's text begins: its number, ``## 3.1 Results``, is no quantity
_HEADING_OPENS = re.compile(r"(?:(?:\A|\n)[ \t]{0,3}#{1,6}[ \t]+|\\(?:sub)*(?:section|chapter|paragraph)\*?\s*\{[ \t]*)\Z")
#: What a number typed in a sentence, a heading or a cell follows: a space, a bracket, a mark of emphasis, a dash
_OPENS_A_NUMBER = " \t\n([{>|*_~&\"'\u201c\u2018\u2014\u2013="
#: A table: in Markdown a line that begins with a bar, in LaTeX from \begin{tabular} to its \end
_TABLE = {
    False: re.compile(r"^[ \t]*\|[^\n]*$", re.M),
    True: re.compile(r"\\begin\s*\{(tabular\*?|tabularx|tabulary|longtable)\}.*?(?:\\end\s*\{\1\}|\Z)", re.S),
}


class Typed(NamedTuple):
    """A number of a text: where it starts and ends, with its sign and unit, and how the reader of values reads it."""

    start: int
    end: int
    value: Decimal
    decimals: int
    unit: Optional[units.UnitSpec]
    #: Whether it is typed with a plus: ``+12.2%`` is no fall
    plus: bool = False


@dataclass(frozen=True)
class Cited:
    """A citation of one value, as the check read it."""

    file: Path
    #: The line of the file, where it is known
    line: Optional[int]
    #: What the text writes for it: ``94.8 basis points``
    written: str
    #: What it names, in full
    ref: str
    stored_value: Any
    stored_unit: Optional[str]
    query: Optional[dict]
    number: units.ParsedLabel


@dataclass(frozen=True)
class Unlinked:
    """A number that is typed and is in no link."""

    file: Path
    #: The table and the field of the manifest it is declared by, as a :class:`chartbook.check.Problem` has them
    table: str
    field: str
    #: The line of the file, where it is known
    line: Optional[int]
    #: The line of the text: the file's own, but for a text in a manifest or a notebook
    text_line: int
    #: Where on the line of the file it starts, counted from 1, where it is known
    position: Optional[int]
    #: The number as the file has it, with its sign and unit
    typed: str
    #: The citation it sits beside
    beside: Optional[Cited] = None
    #: Whether it is right for the value stored for that citation, as a link would be
    matches: bool = False
    #: The citations of other values that are written as the number is, each with whether the number is right for it
    also: tuple = ()
    #: Whether those are written with the other sign: ``fell by 12.2%`` beside ``-12.2%``
    other_sign: bool = False


@dataclass
class Report:
    """What :func:`find` found: each unlinked number in the order of the files, the files read, and how many citations they hold."""

    numbers: list = _listed(default_factory=list)
    files: list = _listed(default_factory=list)
    cited: int = 0
    #: The files whose numbers could not be read
    unread: list = _listed(default_factory=list)
    #: How many citations have no value to set a number beside: before the first build, or of a key that is not there
    no_value: int = 0
    #: Why, once for each file that could not be loaded, in the words of the check
    why_no_value: list = _listed(default_factory=list)
    #: The ID of the project, where it is one: its own claims are named without it
    own: str = ""


def _number_at(text: str, at: re.Match, latex: bool) -> Optional[Typed]:
    """The number *at* stands for, with its sign, currency and unit; None where it is no quantity typed in prose."""
    start, end = at.span()
    if re.match(r"\.\d", text[end:end + 2]) or (latex and _LENGTH.match(text, end)):
        return None  # 31.12.2025, 1.2.3
    if text[max(0, start - 2):start] == "\\$":
        start -= 2
    elif text[start - 1:start] in ("$", "\u20ac", "\u00a3"):
        start -= 1
    if text[start - 1:start] in ("-", "\u2212", "+"):
        if not re.match(r"[\w%)\-]", text[max(0, start - 2):start - 1]):
            start -= 1  # a sign; in a range, 3.78-4.74 or 3.78--4.74, and in a name, COVID-19, it is none
    elif start and text[start - 1] not in _OPENS_A_NUMBER:
        return None  # k10, v2.5, #4
    parsed = None
    unit = _UNIT[latex].match(text, end)
    if unit is not None:
        # The longest text after it that the reader of values takes for a unit
        for stop in {unit.end(): None, (unit.end("first") if unit["first"] else unit.end()): None}:
            if text[start].isdigit() and unit["first"] and stop == unit.start("first") + 1:
                break  # 2s10s: one letter is a unit only after a currency, $1.9T
            read = units.parse_prose_value(" ".join(text[start:stop].split()), latex=latex)
            if read.kind == "numeric" and read.unit is not None:
                parsed, end = read, stop
                break
        else:
            if unit["first"] and not unit["gap"]:
                return None  # 1.5em, 3x: letters on the number that are no unit
    if parsed is None:
        if not re.search(r"[.,]", at.group()):
            return None  # a year, a count, a number of a list: 2025, 12, 3
        if _NAMES_A_PART.search(text[max(0, start - 40):start]) or _HEADING_OPENS.search(text[max(0, start - 40):start]):
            return None
        parsed = units.parse_prose_value(text[start:end], latex=latex)
    return Typed(start, end, parsed.value, parsed.decimals or 0, parsed.unit, text[start] == "+") if parsed.kind == "numeric" else None


def numbers_in(prose: str, *, latex: bool = False) -> list:
    """Each quantity typed in *prose*, which has only words left in it (:class:`Typed`)."""
    return [one for at in _NUMBER.finditer(prose) if (one := _number_at(prose, at, latex)) is not None]


def _stored_in(cited: Cited, unit: Optional[units.UnitSpec]) -> Fraction:
    """The value stored for *cited*, in *unit*; what the citation writes where the two do not compare as they are (``?scale``, a text)."""
    try:
        if not (cited.query or {}).get("scale"):
            if unit is None or cited.stored_unit is None:
                return Fraction(str(cited.stored_value))
            return units.convert(cited.stored_value, cited.stored_unit, unit, allow_strip_period=True)
    except (units.UnitError, ValueError, ArithmeticError, TypeError):
        pass
    return Fraction(cited.number.value)


#: How a number sits beside a citation, the surest first: written the same, written with the other sign, near its value
_SAME, _OTHER_SIGN, _CLOSE = range(3)


def _rank(number: Typed, in_table: bool, cited: Cited) -> Optional[tuple]:
    """How *number* sits beside *cited*, the nearest first; None where it does not."""
    unit = cited.number.unit
    if unit is None and number.unit is not None and cited.stored_unit is not None:
        unit = units.parse_unit(cited.stored_unit)  # a cell that writes 95 for 95.19 bps
    if (unit and unit.canonical) != (number.unit and number.unit.canonical):
        return None
    same_places = number.decimals == (cited.number.decimals or 0)
    same = same_places and number.value == cited.number.value
    stored = _stored_in(cited, number.unit)
    gap = abs(Fraction(number.value) - stored)
    if same:
        return _SAME, gap, False
    if in_table:
        return None
    if same_places and number.value == -cited.number.value and not (number.plus or cited.written.lstrip().startswith("+")):
        return _OTHER_SIGN, abs(Fraction(number.value) + stored), False
    if gap > CLOSE * abs(stored) or (number.unit is None and not same_places):
        return None
    return _CLOSE, gap, not same_places


def _right_for(cited: Cited, typed: str, latex: bool) -> bool:
    """Whether *typed* is right for the value stored for *cited*, as a link to it would be."""
    return units.check_prose_match(
        cited.stored_value, " ".join(typed.split()), stored_unit=cited.stored_unit, query=cited.query or None, latex=latex
    ).ok


def _with_the_other_sign(typed: str) -> str:
    """*typed* with a minus where it has none, and without the one it has."""
    return typed[1:] if typed[0] in "-\u2212" else f"-{typed}"


class _Near:
    """The citations that a number may sit beside, by their value: a manifest of 800 claims held each number to each citation in turn."""

    def __init__(self, pool: list):
        self.pool = pool
        self.written: dict = {}
        for at, cited in enumerate(pool):
            self.written.setdefault(cited.number.value, []).append(at)
        self.stored: dict = {}  # by the unit of a number: each value in it, in order, and whose it is

    def to(self, number: Typed) -> list:
        """The places in the pool that :func:`_rank` may take: what is written the same but for its sign, and what is stored within :data:`CLOSE`."""
        unit = repr(number.unit)
        if unit not in self.stored:
            self.stored[unit] = sorted((_stored_in(cited, number.unit), at) for at, cited in enumerate(self.pool))
        inner, outer = sorted(Fraction(number.value) / (1 + sign * Fraction(CLOSE)) for sign in (1, -1))
        values = self.stored[unit]
        close = values[bisect.bisect_left(values, (inner,)):bisect.bisect_left(values, (outer, len(self.pool)))]
        return sorted({*self.written.get(number.value, ()), *self.written.get(-number.value, ()), *(at for _, at in close)})


def _placed(file: Path, table: str, field: str, text: str, number: Typed) -> tuple:
    """The line of *file* that *number* of *text* is on, the line of the text, and the place on the file's line; None for what is not found."""
    from chartbook import check, crosslinks

    opens = text.rfind("\n", 0, number.start) + 1
    text_line = crosslinks.line_number(text, number.start)
    if file.suffix.lower() not in (".toml", ".ipynb"):
        return text_line, text_line, number.start - opens + 1
    # The line is looked for by all that is written on it, and by the number where the file writes the rest in another way (an escaped quote)
    for snippet, before in ((text[opens:].split("\n", 1)[0], number.start - opens), (text[number.start:number.end], 0)):
        line = check._line_of_text(file, table, field, text_line, snippet)
        if line is not None:
            written = check._lines_of(file)[line - 1]
            return line, text_line, written.index(snippet) + before + 1 if written.count(snippet) == 1 else None
    return None, text_line, None


def _titles(manifest: dict, folders: dict) -> list:
    """Each asset's ``name``, which a page has as its title: the manifest it is in, its table, and the words."""
    from chartbook.manifest import get_pipeline_manifest
    from chartbook.refs import KIND_TABLES

    found = []
    for pipeline, folder in folders.items():
        own = get_pipeline_manifest(manifest, pipeline)
        sources = own.get("_source_map") or {}
        for section in KIND_TABLES.values():
            for key, entry in (own.get(section) or {}).items():
                if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"] != key:
                    found.append((Path(sources.get((section, key)) or Path(folder) / "chartbook.toml"), f"{section}.{key}", entry["name"]))
    return found


def _cited(file: Path, line: Optional[int], written: str, ref: str, value: Any, unit: Any, query: Optional[dict], latex: bool) -> list:
    """The citation, where it writes a number; none where it writes a date or words, or its value could not be read."""
    number = units.parse_prose_value(units.strip_tex_decorations(written)[0] if latex else written, latex=latex)
    if value is None or number.kind != "numeric":
        return []
    return [Cited(file, line, written, ref, value, None if unit is None else str(unit), query, number)]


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
    folders = get_pipeline_dirs(manifest)
    asked = [Path(one).resolve() for one in only]
    reading = check.Reading()
    with reads_only(), declared_in(base_dir), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        problems = check.check_claims(manifest, base_dir, allow_untracked=True, tex_warnings=False, reading=reading)
        pages = {base_dir / "chartbook.toml", *(file for file, *_ in reading.pages), *reading.unread}  # a manifest may have no text
        # A LaTeX file that is named is read as `claims check-tex` reads one, whether or not the manifest names it
        papers = [one for one in asked if one not in pages]
        for one in papers:
            if one.suffix.lower() != ".tex":
                kind = claims.not_latex_source(one)
                if kind is not None:
                    raise ValueError(
                        f"{check.shown_file(one, Path.cwd())} is {kind}, and what is read is Markdown, notebooks and LaTeX source (.tex): "
                        f"no number in it was looked at."
                    )
                raise ValueError(
                    f"{check.shown_file(one, Path.cwd())} is no file whose numbers are checked: not a chartbook.toml, not a note or another page "
                    f"that the project declares, and no LaTeX file. Declare it as a note, [notes.NAME] with its path, and its numbers are read."
                )
        read_in: list = []
        named = claims.check_tex_files(papers, base_dir, read=read_in)
    wanted = {*asked, *read_in}

    # Each text with the citations it is set beside: those of its file, for the paper those of all of it, and for a title those of its page too
    beside: dict = {}
    read_for: dict = {}  # a page that two entries declare is read for the first
    for file, table, *_ in reading.pages:
        read_for.setdefault(file, table)
    for file, table, field, link, ref, value, unit in reading.cited:
        if file.suffix.lower() != ".toml" and table != read_for[file]:
            continue
        at = check._at(check.Problem, file, table, field, link, "")
        beside.setdefault(file, []).extend(_cited(file, at.line, crosslinks.text_of(link), ref, value, unit, link.query, False))
    paper: list = []
    for pipeline, one in [*reading.tex_results, *((next(iter(folders), ""), one) for one in named if one.hit.file not in reading.tex_files)]:
        ref = one.resolved_ref or ""
        ref = ref if ":" in ref else f"{pipeline}:{ref}"
        paper += _cited(one.hit.file, one.hit.line, one.hit.written, ref, one.stored_value, one.stored_unit, one.hit.query, True)
    texts = [(file, table, field, text, crosslinks.prose_alone(text), (beside.setdefault(file, []),))
             for file, table, field, text, _ in reading.pages if file.suffix.lower() == ".toml" or table == read_for[file]]
    page_of: dict = {}
    for page, table, *_ in reading.pages:
        if page.suffix.lower() != ".toml":
            page_of.setdefault(table, {})[page] = beside.setdefault(page, [])
    for file, table, name in _titles(manifest, folders):
        pools = (beside.setdefault(file, []), *(pool for page, pool in page_of.get(table, {}).items() if page != file))
        texts.append((file, table, "name", name, crosslinks.prose_alone(name), pools))
    texts.sort(key=lambda one: one[0].suffix.lower() != ".toml")  # the manifests first
    # The build writes a table's display file, and `chartbook export tex` its own: no person types their numbers
    built = {
        (Path(folder) / entry["path"]).resolve() for name, folder in folders.items()
        for entry in (get_pipeline_manifest(manifest, name).get("tables") or {}).values() if entry.get("path")
    }
    unread = list(reading.unread)
    for file in dict.fromkeys([*reading.tex_files, *read_in]):
        text, is_no_latex = claims.read_tex(file)
        if is_no_latex:
            unread.append(file)
        elif file not in built and not text.startswith("% Written by `chartbook export tex`"):
            texts.append((file, "tex", "path", text, claims.tex_prose(text), (paper,)))

    report = Report(unread=[one for one in dict.fromkeys(unread) if not wanted or one in wanted], own=next(iter(folders)) if len(folders) == 1 else "")
    counted: dict = {}
    near: dict = {}
    order: dict = {}  # of the files, as they are read
    for file, table, field, text, prose, pools in texts:
        if wanted and file not in wanted:
            continue
        if field != "name":  # a title is set beside citations that are counted with the text they are in
            counted.update((id(pool), len(pool)) for pool in pools)
        for pool in pools:
            if id(pool) not in near:
                near[id(pool)] = _Near(pool)
        order.setdefault(file, len(order))
        latex = table == "tex"
        tables = [found.span() for found in _TABLE[latex].finditer(prose)]
        for number in numbers_in(prose, latex=latex):
            in_table = any(first <= number.start < last for first, last in tables)
            close = [pool[at] for pool in pools for at in near[id(pool)].to(number)]
            ranked = [(*rank, cited.file != file, at) for at, cited in enumerate(close) if (rank := _rank(number, in_table, cited))]
            if not ranked and not every:
                continue
            typed = text[number.start:number.end]
            line, text_line, position = _placed(file, table, field, text, number)
            if field == "name" and line is None:
                continue  # a note that gives no name has the one of its first heading, which is read there
            on = line or text_line
            # Those written as it is say of which value it may be a copy; what is stored for them now, after a refresh, does not
            surest = min(ranked)[0] if ranked else _CLOSE
            alike = sorted((other, abs((close[at].line or on) - on), at) for how, _, _, other, at in ranked if how == surest != _CLOSE)
            named: dict = {}
            for *_, at in alike or ranked and [min(ranked)]:
                named.setdefault(close[at].ref, close[at])
            # "Fell by 12.2%" is right for -12.2, and is no longer right for 12.2
            as_cited = _with_the_other_sign(typed) if surest == _OTHER_SIGN else typed
            beside_it = sorted(((one, _right_for(one, as_cited, latex)) for one in named.values()), key=lambda one: one[1])
            cited, matches = beside_it[0] if beside_it else (None, False)
            report.numbers.append(Unlinked(file, table, field, line, text_line, position, typed, cited, matches, tuple(beside_it[1:]), surest == _OTHER_SIGN))
    report.files.extend(order)
    report.numbers.sort(key=lambda one: (order[one.file], one.line or 0, one.position or 0))
    report.cited = sum(counted.values())
    without = [
        one for one in problems
        if one.cited is not None and one.stored_value is None and one.fault in ("load", "key") and (not wanted or one.file.resolve() in wanted)
    ]
    # And those of a dependency that is not pinned yet, which the check passes over
    not_pinned = [(one.file, one.message) for one in reading.not_compared]
    not_pinned += [(one.hit.file, one.warnings[0]) for _, one in reading.tex_results if one.unchecked and one.warnings]
    not_pinned = [said.removeprefix("not checked: ") for file, said in not_pinned if not wanted or file.resolve() in wanted]
    report.no_value = len(without) + len(not_pinned)

    def why(message: str) -> str:
        message = re.sub(r"^.*?cannot (?:load|resolve) '[^']*': ", "", message, flags=re.S)
        within = re.escape(f"{base_dir}{os.sep}") + r"([^:\n]*?\.\w+)"
        return re.sub(within, lambda file: file[1].replace(os.sep, "/"), message)  # as check.shown_file names one

    report.why_no_value = list(dict.fromkeys([*(why(one.message) for one in without if one.fault == "load"), *not_pinned]))
    return report
