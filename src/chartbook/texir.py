"""A ``.tex`` table read into a small, closed shape a page draws without TeX.

Regression tables come out of ``esttab``, ``fixest::etable``, ``modelsummary``,
``stargazer``, ``pyfixest``, ``kableExtra`` and ``pandas.to_latex`` as
``.tex`` files, and a site shows them with no TeX installed: this module reads
the first ``tabular``, ``tabular*``, ``tabularx`` or ``longtable`` of such a
file into rows of cells, each cell a short list of runs of text, math and
superscript, and bold or italic text (``{"t": "text" | "math" | "sup" | "b" | "i", "v": "..."}``).

The shape is closed and bounded (:func:`well_formed` says whether a value has
it): a file a store holds was written by anyone, so a page draws only this.
Nothing is followed: ``\\input`` and ``\\include`` are dropped, never read.
Each loop moves forward through the text once, so the time is linear in it.

The IR::

    {
      "caption": [runs],                  # optional
      "columns": ["l", "c", "r", ...],    # the column alignments
      "rows": [
        {"section": "head" | "body" | "foot",
         "rule": "top" | "mid" | "bottom" | "line" | "partial",   # optional, a rule above the row
         "partial": [[2, 3, "lr"], ...],   # optional, the columns each \\cmidrule or \\cline above the row is under, from 1, and the ends it is trimmed at
         "cells": [{"runs": [runs], "colspan": 2, "rowspan": 2, "align": "c",
                    "check": "claim/x#part", "tip": "..."}]},
      ],
      "bottom_rule": true,                # optional, a rule under the last row
      "notes": [[runs], ...],             # optional, from a tablenotes environment
    }
"""

from __future__ import annotations

import re
from typing import Optional

#: The largest ``.tex`` table read, in bytes
MAX_BYTES = 512 * 1024
MAX_ROWS = 500
MAX_COLS = 50
#: The widest ``\\multicolumn`` and tallest ``\\multirow``; the largest ``*{N}{...}`` in a column spec
MAX_SPAN = 50
MAX_REPEAT = 50
#: How deep braces and commands nest before the file is refused
MAX_DEPTH = 32
MAX_RUNS = 64
MAX_RUN_TEXT = 2000
MAX_NOTES = 50
#: The most partial rules (``\\cmidrule``, ``\\cline``) drawn above one row
MAX_PARTIAL = 50
MAX_REF = 512
MAX_TIP = 1000

SECTIONS = ("head", "body", "foot")
RULES = ("top", "mid", "bottom", "line", "partial")
ALIGNS = ("l", "c", "r")
RUN_TYPES = ("text", "math", "sup", "b", "i")
#: Runs of words: plain, bold (``\textbf``) or italic (``\textit``, ``\emph``); drawn only as <strong> and <em>
_WORD_RUNS = ("text", "b", "i")
#: Commands a math renderer (MathJax's autoloaded extensions, KaTeX with trust) turns into a link, a style,
#: an attribute or a definition: math holding one is never given to a renderer, and is shown as its text
UNSAFE_MATH_RE = re.compile(
    r"\\(?:href|url|style|class|cssId|data|unicode|require|html[A-Za-z]*|includegraphics|mmlToken|mathtip|"
    r"texttip|toggle|bbox|def|gdef|edef|xdef|let|newcommand|renewcommand|providecommand|newenvironment|"
    r"renewenvironment|DeclareMathOperator)(?![A-Za-z])"
)

#: Characters no IR text holds (a text run may hold ``\n``, its line break, and nothing else of these): a page
#: inlines the IR's HTML in Markdown, where a line ending in a value would end the HTML block and let the
#: rest be read as Markdown and directives
CONTROL_RE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f\x85\u2028\u2029]")
_LINE_END_RE = re.compile(r"[\n\r\x0b\x0c\x85\u2028\u2029]")

_ENVS = ("tabular", "tabular*", "tabularx", "longtable")
_BEGIN_RE = re.compile(r"\\begin\s*\{(tabular\*?|tabularx|longtable)\}")
_ENV_RE = re.compile(r"\\(begin|end)\s*\{(tabular\*?|tabularx|longtable|array)\}")
_NAME_RE = re.compile(r"[A-Za-z@]+")


class TexTableError(ValueError):
    """A ``.tex`` file holds no table this module reads, or one past its bounds."""


# --- reading -----------------------------------------------------------------


def _strip_comments(text: str) -> str:
    """The text with each unescaped ``%`` and the rest of its line taken out, newline included, as TeX reads it."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        if ch == "%":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            # TeX also skips the next line's leading spaces
            while i < n and text[i] in " \t":
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _skip_ws(text: str, i: int) -> int:
    n = len(text)
    while i < n and text[i].isspace():
        i += 1
    return i


def _group(text: str, i: int) -> tuple[Optional[str], int]:
    """The inside of a balanced ``{...}`` at *i* (after spaces) and the index past it; ``(None, i)`` when there is none."""
    j = _skip_ws(text, i)
    n = len(text)
    if j >= n or text[j] != "{":
        return None, i
    depth = 0
    k = j
    while k < n:
        ch = text[k]
        if ch == "\\":
            k += 2
            continue
        if ch == "{":
            depth += 1
            if depth > MAX_DEPTH:
                raise TexTableError(f"braces nest deeper than {MAX_DEPTH}")
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[j + 1:k], k + 1
        k += 1
    raise TexTableError("a brace is not closed")


#: The longest optional argument read, in characters
MAX_OPTIONAL = 256


def _group_or_character(text: str, i: int) -> tuple[Optional[str], int]:
    """An argument as TeX takes one: a ``{...}``, or with no brace the next character (``\\frac12``)."""
    arg, j = _group(text, i)
    if arg is not None:
        return arg, j
    j = _skip_ws(text, i)
    if j < len(text) and text[j].isalnum():
        return text[j], j + 1
    return None, i


def _optional(text: str, i: int, open_: str = "[", close: str = "]") -> tuple[Optional[str], int]:
    """The inside of an optional ``[...]`` (or ``(...)``) at *i*, braces inside skipped; ``(None, i)`` when there is none."""
    j = _skip_ws(text, i)
    n = len(text)
    if j >= n or text[j] != open_:
        return None, i
    depth = 0
    k = j + 1
    # an optional argument is short (``[2pt]``, ``[t]``, ``[round-precision=2]``): one never closed is not
    # looked for to the end of the file, row after row, which would make the time quadratic
    end = min(n, k + MAX_OPTIONAL)
    while k < end:
        ch = text[k]
        if ch == "\\":
            k += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == close and depth <= 0:
            return text[j + 1:k], k + 1
        k += 1
    return None, i


def _command(text: str, i: int) -> tuple[str, int]:
    """The name of the control sequence whose backslash is at *i*, and the index past it (and past a ``*``)."""
    m = _NAME_RE.match(text, i + 1)
    if m is None:
        return text[i + 1:i + 2], i + 2
    end = m.end()
    return m.group(0), end


def _environment(text: str) -> tuple[str, int, int]:
    """The first table environment: its name, where its arguments start, and where its ``\\end`` starts."""
    m = _BEGIN_RE.search(text)
    if m is None:
        raise TexTableError("no tabular, tabularx, tabular* or longtable environment")
    name = m.group(1)
    depth = 0
    for e in _ENV_RE.finditer(text, m.start()):
        if e.group(1) == "begin":
            depth += 1
            if depth > MAX_DEPTH:
                raise TexTableError(f"tables nest deeper than {MAX_DEPTH}")
        else:
            depth -= 1
            if depth == 0:
                if e.group(2) != name:
                    raise TexTableError(f"\\begin{{{name}}} is closed by \\end{{{e.group(2)}}}")
                return name, m.end(), e.start()
    raise TexTableError(f"\\begin{{{name}}} has no \\end{{{name}}}")


def _columns(spec: str, depth: int = 0) -> list[str]:
    """The alignments a column spec gives: ``l``, ``c`` or ``r`` for each column."""
    if depth > MAX_DEPTH:
        raise TexTableError(f"a column spec nests deeper than {MAX_DEPTH}")
    cols: list[str] = []
    i, n = 0, len(spec)
    while i < n:
        ch = spec[i]
        if ch.isspace() or ch == "|":
            i += 1
        elif ch in "@!><":
            _, i = _group(spec, i + 1)
        elif ch == "*":
            count, j = _group(spec, i + 1)
            inner, j = _group(spec, j)
            try:
                times = int((count or "").strip())
            except ValueError:
                raise TexTableError(f"*{{{count}}} in a column spec is not a count") from None
            if not 0 <= times <= MAX_REPEAT:
                raise TexTableError(f"*{{{times}}} in a column spec repeats more than {MAX_REPEAT} times")
            once = _columns(inner or "", depth + 1)
            if len(once) * times > MAX_COLS:
                raise TexTableError(f"more than {MAX_COLS} columns")
            cols.extend(once * times)
            i = j
        elif ch in "lcr":
            cols.append(ch)
            i += 1
        elif ch in "pmbw":  # p{width}, m{...}, b{...}, w{align}{width}
            if ch == "w":
                _, i = _group(spec, i + 1)
                cols.append("l")
                _, i = _group(spec, i)
            else:
                cols.append("l")
                _, i = _group(spec, i + 1)
        elif ch == "S":  # siunitx: aligned on the decimal mark
            cols.append("c")
            _, i = _optional(spec, i + 1)
        elif ch == "D":  # dcolumn: D{.}{.}{3}
            cols.append("c")
            j = i + 1
            for _ in range(3):
                _, j = _group(spec, j)
            i = j
        elif ch == "X":
            cols.append("l")
            i += 1
        elif ch == "\\":
            _, i = _command(spec, i)
        elif ch.isalpha():
            # A letter \newcolumntype made: its arguments ({2cm}) are no columns
            cols.append("l")
            i += 1
            while True:
                arg, j = _group(spec, i)
                if arg is None:
                    break
                i = j
        else:
            i += 1
        if len(cols) > MAX_COLS:
            raise TexTableError(f"more than {MAX_COLS} columns")
    return cols


# --- cells -------------------------------------------------------------------

#: Commands whose argument is the text: the command is markup
_UNWRAP = frozenset({
    "textbf", "textit", "textsl", "textsc", "textup", "textmd", "textrm", "textsf", "texttt", "textnormal",
    "emph", "underline", "text", "mbox", "hbox", "makebox", "fbox", "num", "makecell", "shortstack",
    "thead", "mathrm", "mathbf", "mathit", "parbox", "raisebox", "si", "SI", "tablenum", "unit", "qty",
    "ensuremath",
})
#: Commands whose text is their last argument, by how many come before it: \rotatebox{90}{2020}
_LAST_ARGUMENT = {
    "rotatebox": 1, "colorbox": 1, "fcolorbox": 2, "hyperlink": 1, "hypertarget": 1, "href": 1, "hyperref": 0,
    "scalebox": 1, "resizebox": 2, "adjustbox": 1, "textcolor": 1, "foreignlanguage": 1,
}
#: Commands of two arguments with a character between them; a range of units has the unit after
_BETWEEN = {
    "nicefrac": "/", "sfrac": "/", "frac": "/", "tfrac": "/", "dfrac": "/",
    "numrange": "–", "SIrange": "–", "qtyrange": "–",
}
#: Commands whose arguments are dropped: (optional arguments, arguments)
_DROP = {
    "hspace": (0, 1), "vspace": (0, 1), "rule": (1, 2), "label": (0, 1), "phantom": (0, 1), "hphantom": (0, 1),
    "vphantom": (0, 1), "color": (1, 1), "rowcolor": (1, 1), "cellcolor": (1, 1), "input": (0, 1),
    "include": (0, 1), "cite": (1, 1), "citep": (1, 1), "citet": (1, 1), "ref": (0, 1), "eqref": (0, 1),
    "footnote": (1, 1), "footnotetext": (1, 1), "setlength": (0, 2), "addtolength": (0, 2),
    "renewcommand": (0, 2), "arraybackslash": (0, 0), "centering": (0, 0), "raggedright": (0, 0),
    "raggedleft": (0, 0), "footnotemark": (1, 0), "linebreak": (1, 0), "nopagebreak": (1, 0),
    "setstretch": (0, 1), "sisetup": (0, 1), "fontsize": (0, 2), "selectfont": (0, 0), "bgroup": (0, 0), "egroup": (0, 0), "begingroup": (0, 0),
    "endgroup": (0, 0), "tablefootnote": (1, 1), "footnotetextsuperscript": (0, 1),
    "strut": (0, 0), "bigstrut": (1, 0), "relax": (0, 0), "noindent": (0, 0), "vfill": (0, 0), "hfill": (0, 0),
}
#: Commands whose argument is bold or italic: kept as a run of that style (one style: bold inside italic stays italic)
_STYLES = {"textbf": "b", "textit": "i", "emph": "i"}
#: Commands that are a superscript in a table: significance stars and table notes' marks
_SUP = frozenset({"sym", "tnote", "textsuperscript"})
_SYMBOLS = {
    "ldots": "…", "dots": "…", "cdots": "⋯", "dagger": "†", "ddagger": "‡", "ast": "*", "star": "*",
    "textasteriskcentered": "*", "times": "×", "pm": "±", "textendash": "–", "textemdash": "—",
    "textdagger": "†", "textdaggerdbl": "‡", "S": "§", "P": "¶", "textbar": "|", "textbackslash": "\\",
    "textless": "<", "textgreater": ">", "quad": " ", "qquad": " ", "enspace": " ", "thinspace": " ",
    "newline": "\n", "cr": "\n", "par": "\n", "textpm": "±", "texttimes": "×", "textperthousand": "‰",
    "textminus": "−", "minus": "−", "textpercent": "%", "textdollar": "$", "textunderscore": "_",
}
_ESCAPES = {"%": "%", "$": "$", "&": "&", "#": "#", "_": "_", "{": "{", "}": "}", ",": " ", ";": " ",
            ":": " ", " ": " ", "!": "", "-": "", "/": ""}
#: Sizes and fonts a cell switches to: nothing to draw
_SWITCHES = frozenset({
    "tiny", "scriptsize", "footnotesize", "small", "normalsize", "large", "Large", "LARGE", "huge", "Huge",
    "itshape", "bfseries", "mdseries", "upshape", "slshape", "scshape", "rmfamily", "sffamily", "ttfamily",
    "normalfont", "em", "bf", "it", "rm", "sf", "tt", "sc", "displaystyle", "textstyle", "boldmath",
})


class _Cell:
    __slots__ = ("runs", "check", "depth")

    def __init__(self, depth: int):
        self.runs: list[dict] = []
        self.check: Optional[str] = None
        self.depth = depth

    def add(self, t: str, v: str) -> None:
        if not v:
            return
        if self.runs and self.runs[-1]["t"] == t and t != "math":
            last = self.runs[-1]
            if len(last["v"]) <= MAX_RUN_TEXT * 2:  # past what is kept, nothing more is joined on
                last["v"] += v
        elif len(self.runs) <= MAX_RUNS + 1:
            self.runs.append({"t": t, "v": v})


def unescape_ref(ref: str) -> str:
    """A ``\\cbcheck`` reference as written in a ``.tex`` file, with ``\\#`` and ``\\_`` read as ``#`` and ``_``."""
    return ref.replace("\\#", "#").replace("\\_", "_").strip()


def _inline(text: str, cell: _Cell, depth: int, kind: str = "text") -> None:
    """Add the runs of *text* to *cell*: text, ``$math$`` and superscripts, markup dropped."""
    if depth > MAX_DEPTH:
        raise TexTableError(f"commands nest deeper than {MAX_DEPTH}")
    i, n = 0, len(text)
    # Where a search found nothing, nothing is found from there on: never searched again, so the time stays linear
    missing: dict[str, int] = {}

    def find(needle: str, start: int) -> int:
        if start >= missing.get(needle, n + 1):
            return -1
        at = text.find(needle, start)
        if at == -1:
            missing[needle] = start
        return at

    while i < n:
        ch = text[i]
        if ch == "$":
            end = find("$", i + 1)
            while end != -1 and text[end - 1] == "\\":
                end = find("$", end + 1)
            if end == -1:
                cell.add(kind, "$")
                i += 1
                continue
            if end == i + 1:  # $$...$$
                close = find("$$", i + 2)
                if close == -1:
                    i += 2
                    continue
                _math(text[i + 2:close], cell, kind)
                i = close + 2
                continue
            _math(text[i + 1:end], cell, kind)
            i = end + 1
            continue
        if ch == "\\":
            nxt = text[i + 1:i + 2]
            if nxt in ("(", "["):
                close = find("\\" + (")" if nxt == "(" else "]"), i + 2)
                if close == -1:
                    i += 2
                    continue
                _math(text[i + 2:close], cell, kind)
                i = close + 2
                continue
            if nxt == "\\":  # a line break inside \makecell or a nested tabular
                cell.add(kind, "\n")
                i += 2
                _, i = _optional(text, i)
                continue
            if nxt in _ESCAPES:
                cell.add(kind, _ESCAPES[nxt])
                i += 2
                continue
            name, i = _command(text, i)
            if i < n and text[i] == "*":
                i += 1
            i = _do_command(name, text, i, cell, depth, kind)
            continue
        if ch == "^":
            arg, j = _group(text, i + 1)
            if arg is None:
                arg, j = text[i + 1:i + 2], i + 2
            sub = _Cell(depth + 1)
            _inline(arg, sub, depth + 1, "sup")
            for run in sub.runs:
                cell.add("sup" if run["t"] in _WORD_RUNS else run["t"], run["v"])
            i = j
            continue
        if ch == "_":
            cell.add(kind, "_")
            i += 1
            continue
        if ch in "{}":
            i += 1
            continue
        if ch == "~":
            cell.add(kind, " ")
            i += 1
            continue
        if ch == "&":  # inside a nested tabular: a space between its columns
            cell.add(kind, " ")
            i += 1
            continue
        if text.startswith("---", i):
            cell.add(kind, "—")
            i += 3
            continue
        if text.startswith("--", i):
            cell.add(kind, "–")
            i += 2
            continue
        if text.startswith("``", i) or text.startswith("''", i):
            cell.add(kind, "\u201c" if ch == "`" else "\u201d")
            i += 2
            continue
        # Plain characters, read in one piece up to the next one that means something
        j = i + 1
        while j < n and text[j] not in "$\\^_{}~&-`'":
            j += 1
        cell.add(kind, text[i:j])
        i = j


def _math(tex: str, cell: _Cell, kind: str) -> None:
    """A run of math, kept as TeX for KaTeX; a superscript of stars alone, ``$^{***}$``, is a superscript."""
    body = re.sub(r"\s+", " ", CONTROL_RE.sub(" ", tex)).strip()  # TeX reads a line end in math as a space
    star = re.fullmatch(r"\^\s*\{?\s*([*+†‡]+|\\dagger|\\ddagger)\s*\}?", body)
    if star:
        cell.add("sup", _SYMBOLS.get(star.group(1).lstrip("\\"), star.group(1)))
        return
    # Too long to keep whole is shown as its source too: a cut could end in a lone \ or make \hrefx a \href
    if body and (len(body) > MAX_RUN_TEXT or UNSAFE_MATH_RE.search(body)):
        cell.add(kind, f"${body}$")  # its source, as text: no renderer reads it
    elif body:
        cell.add("math", body)


def _do_command(name: str, text: str, i: int, cell: _Cell, depth: int, kind: str) -> int:
    """Add what the command *name* draws, its arguments read from *i*; return the index past them."""
    if name == "cbcheck":
        written, j = _group(text, i)
        ref, j = _group(text, j)
        if written is None:
            return i
        if ref is not None and cell.check is None:
            cell.check = no_line_ends(unescape_ref(ref))[:MAX_REF]
        _inline(written, cell, depth + 1, kind)
        return j
    if name in _SUP:
        arg, j = _group(text, i)
        if arg is None:
            return i
        sub = _Cell(depth + 1)
        _inline(arg, sub, depth + 1, "sup")
        for run in sub.runs:
            cell.add("sup" if run["t"] in _WORD_RUNS else run["t"], run["v"])
        return j
    if name in ("multicolumn", "multirow"):  # nested inside markup: only its text
        j = i
        if name == "multirow":
            _, j = _optional(text, j)
            _, j = _group(text, j)
            _, j = _optional(text, j)
            _, j = _group(text, j)
            _, j = _optional(text, j)
        else:
            _, j = _group(text, j)
            _, j = _group(text, j)
        arg, j = _group(text, j)
        _inline(arg or "", cell, depth + 1, kind)
        return j
    if name in _BETWEEN:
        _, j = _optional(text, i)
        first, j = _group_or_character(text, j)
        second, j = _group_or_character(text, j)
        if _BETWEEN[name] == "/" and cell.runs and cell.runs[-1]["v"][-1:].isdigit():
            cell.add(kind, " ")  # 1\\nicefrac{1}{2} is one and a half, not 11/2
        _inline(first or "", cell, depth + 1, kind)
        cell.add(kind, _BETWEEN[name])
        _inline(second or "", cell, depth + 1, kind)
        if name in ("SIrange", "qtyrange"):
            unit, k = _group(text, j)
            if unit is not None:
                cell.add(kind, " " + _si_unit(unit))
                j = k
        return j
    if name in _LAST_ARGUMENT:
        arg, j = None, i
        for _ in range(_LAST_ARGUMENT[name] + 1):
            _, j = _optional(text, j)
            arg, j = _group(text, j)
        # \adjustbox and \href may have options between; the text is the last argument there
        _inline(arg or "", cell, depth + 1, kind)
        return j
    if name in ("begin", "end"):
        env, j = _group(text, i)
        if name == "begin" and env is not None and env.strip() in (*_ENVS, "array"):
            env = env.strip()
            if env in ("tabular*", "tabularx"):
                _, j = _group(text, j)
            _, j = _optional(text, j)
            _, j = _group(text, j)
        return j
    if name in _UNWRAP:
        j = i
        while True:  # \num[round-precision=3]{0.421}, \parbox[t]{2cm}{...}, \makebox[1cm][l]{...}
            opt, k = _optional(text, j)
            if opt is None:
                break
            j = k
        if name in ("parbox", "raisebox"):
            _, j = _group(text, j)
            while True:
                opt, k = _optional(text, j)
                if opt is None:
                    break
                j = k
        arg, j = _group(text, j)
        if arg is None:
            return j
        _inline(arg, cell, depth + 1, _STYLES[name] if kind == "text" and name in _STYLES else kind)
        if name in ("SI", "si", "qty"):  # \SI{3.2}{\percent}: the unit after
            unit, k = _group(text, j)
            if unit is not None:
                cell.add(kind, " " + _si_unit(unit) if name != "si" else _si_unit(unit))
                j = k
        return j
    if name in _DROP:
        n_opt, n_args = _DROP[name]
        j = i
        for _ in range(n_opt):
            _, j = _optional(text, j)
        for _ in range(n_args):
            _, j = _group(text, j)
        return j
    if name in _SYMBOLS:
        cell.add(kind, _SYMBOLS[name])
        return i
    if name in ("percent",):
        cell.add(kind, "%")
        return i
    if name in _SWITCHES:
        return i
    # Anything else: the command is markup, and whatever follows it is read as text. Of two arguments, which is
    # the text is not known, and both run together would be a number nobody wrote: \cbval{claim/fit}{r2}
    options_end = _optional(text, i)[1]
    first, j = _group(text, options_end)
    if first is not None and first.strip() and (_group(text, j)[0] or "").strip():
        raise TexTableError(f"\\{name} takes several arguments, and ChartBook does not know which is its text")
    return i if first is None else options_end  # its options are no text either


#: siunitx's names, as they are drawn: the prefixes join what follows them
_SI_PREFIXES = {
    "nano": "n", "micro": "µ", "milli": "m", "centi": "c", "deci": "d", "hecto": "h", "kilo": "k", "mega": "M",
    "giga": "G", "tera": "T", "per": "/",
}
_SI_UNITS = {
    "percent": "%", "metre": "m", "meter": "m", "second": "s", "gram": "g", "kilogram": "kg", "kelvin": "K",
    "ampere": "A", "mole": "mol", "hertz": "Hz", "newton": "N", "pascal": "Pa", "joule": "J", "watt": "W", "volt": "V",
    "litre": "L", "liter": "L", "tonne": "t", "hectare": "ha", "minute": "min", "hour": "h", "day": "d", "degree": "°",
    "celsius": "°C", "degreeCelsius": "°C", "text": "", "textrm": "", "mathrm": "", "mbox": "", "squared": "²", "cubed": "³", "tothe": "^", "of": "",
}


def _si_unit(unit: str) -> str:
    """A unit of siunitx's as text: ``\\kilo\\metre\\per\\hour`` is ``km/h``; one it does not know is its own name, never nothing."""
    out = ""
    joins = True
    for found in re.finditer(r"\\([A-Za-z]+)\s*|\\(.)|([^\\]+)", unit.strip()):
        name, escaped, plain = found.groups()
        if name is None:
            out += escaped or re.sub(r"[{}]", "", plain)
            joins = False
            continue
        known = _SI_PREFIXES.get(name, _SI_UNITS.get(name))
        if not joins and name not in ("per", "squared", "cubed", "tothe", "of") and out[-1:].isalnum():
            out += " "
        out += name if known is None else known
        joins = name in _SI_PREFIXES
    return out.strip()


def _finish_runs(cell: _Cell) -> list[dict]:
    """The runs of a cell: spaces collapsed, trimmed, at most :data:`MAX_RUNS`, each at most :data:`MAX_RUN_TEXT` long."""
    runs: list[dict] = []
    for run in cell.runs:
        v = run["v"]
        if run["t"] in _WORD_RUNS:
            v = re.sub(r"[ \t\r\f\v]*\n[ \t\r\f\v]*", "\n", v)
            v = re.sub(r"[ \t\r\f\v]+", " ", v)
            v = CONTROL_RE.sub(" ", v)
            if run["t"] != "text":
                v = no_line_ends(v)  # a line break is a text run's alone
        else:
            v = no_line_ends(v)
        if not v:
            continue
        runs.append({"t": run["t"], "v": v[:MAX_RUN_TEXT]})
    while runs and runs[0]["t"] == "text":
        runs[0]["v"] = runs[0]["v"].lstrip()
        if runs[0]["v"]:
            break
        runs.pop(0)
    while runs and runs[-1]["t"] == "text":
        runs[-1]["v"] = runs[-1]["v"].rstrip()
        if runs[-1]["v"]:
            break
        runs.pop()
    return runs[:MAX_RUNS]


def _runs(text: str) -> list[dict]:
    cell = _Cell(0)
    _inline(text, cell, 0)
    return _finish_runs(cell)


def _align(spec: Optional[str]) -> Optional[str]:
    cols = _columns(spec or "")
    return cols[0] if cols else None


def _span(raw: Optional[str], what: str) -> int:
    try:
        value = int((raw or "").strip())
    except ValueError:
        raise TexTableError(f"{what}{{{raw}}} is not a count") from None
    if not 1 <= value <= MAX_SPAN:
        raise TexTableError(f"{what}{{{value}}} spans more than {MAX_SPAN}")
    return value


def _parse_cell(raw: str) -> dict:
    """One cell: its runs, and the span, alignment and checked reference it gives."""
    out: dict = {}
    text = raw.strip()
    m = re.match(r"\\multicolumn(?![A-Za-z])", text)
    if m:
        count, j = _group(text, m.end())
        spec, j = _group(text, j)
        inner, j = _group(text, j)
        if inner is not None:
            out["colspan"] = _span(count, "\\multicolumn")
            align = _align(spec)
            if align:
                out["align"] = align
            text = inner.strip() + text[j:]
    m = re.match(r"\\multirow(?![A-Za-z])", text)
    if m:
        _, j = _optional(text, m.end())
        count, j = _group(text, j)
        _, j = _optional(text, j)
        _, j = _group(text, j)  # the width
        _, j = _optional(text, j)
        inner, j = _group(text, j)
        if inner is not None and count is not None:
            # \multirow{-2}{*}{...} (from the bottom row) spans as many rows
            try:
                rows = abs(int(count.strip()))
            except ValueError:
                raise TexTableError(f"\\multirow{{{count}}} is not a count") from None
            out["rowspan"] = _span(str(rows), "\\multirow")
            if count.strip().startswith("-") and rows > 1:
                out["_up"] = True  # spans the rows above it: moved to the top one by _cover_rowspans
            text = inner.strip() + text[j:]
    cell = _Cell(0)
    _inline(text, cell, 0)
    out["runs"] = _finish_runs(cell)
    if cell.check:
        out["check"] = cell.check
    if out.get("colspan") == 1:
        del out["colspan"]
    if out.get("rowspan") == 1:
        del out["rowspan"]
    return out


def _positions(cells: list[dict]) -> list[int]:
    """The column each cell starts in, as LaTeX counts them: every row writes each cell, a covered one empty."""
    at, col = [], 0
    for cell in cells:
        at.append(col)
        col += cell.get("colspan", 1)
    return at


def _empty(cell: dict) -> bool:
    return not cell["runs"] and "check" not in cell and "rowspan" not in cell


def _cover_rowspans(rows: list[dict], columns: list[str]) -> None:
    """Take out the cells a ``\\multirow`` covers, so that a page's rowspan does not push the rows under it right.

    LaTeX writes an empty cell in each row under a ``\\multirow``; HTML
    writes none. A ``\\multirow{-2}`` (kableExtra's ``collapse_rows``) is
    written in the bottom row of its group and moves to the top one. A span
    stops above a row whose covered cell holds text, so nothing is lost. A
    cell after a taken-out one is given its column's alignment, as a page
    counts columns by the cells it is given.
    """
    starts = [_positions(row["cells"]) for row in rows]

    def at(r: int, col: int) -> Optional[int]:
        return next((k for k, c in enumerate(starts[r]) if c == col), None)

    # A span written from the bottom row: to the top row of its group, where an empty cell waits for it
    for r, row in enumerate(rows):
        for k, cell in enumerate(row["cells"]):
            if not cell.pop("_up", False):
                continue
            top = r - cell["rowspan"] + 1
            spot = at(top, starts[r][k]) if top >= 0 else None
            target = rows[top]["cells"][spot] if spot is not None else None
            if target is None or not _empty(target) or target.get("colspan", 1) != cell.get("colspan", 1):
                del cell["rowspan"]  # nowhere to move it: shown where it is written
                continue
            if "align" in target and "align" not in cell:
                cell["align"] = target["align"]
            rows[top]["cells"][spot] = cell
            row["cells"][k] = {"runs": []} | ({"colspan": cell["colspan"]} if "colspan" in cell else {})
    covered: set[tuple[int, int]] = set()
    for r, row in enumerate(rows):
        for k, cell in enumerate(row["cells"]):
            span = cell.get("rowspan", 1)
            if span <= 1 or (r, k) in covered:
                continue
            first, last = starts[r][k], starts[r][k] + cell.get("colspan", 1)
            reach = 1
            for below in range(r + 1, min(r + span, len(rows))):
                under = [
                    m for m, c in enumerate(rows[below]["cells"])
                    if starts[below][m] < last and starts[below][m] + c.get("colspan", 1) > first
                ]
                if any(
                    not _empty(rows[below]["cells"][m]) or starts[below][m] < first
                    or starts[below][m] + rows[below]["cells"][m].get("colspan", 1) > last
                    for m in under
                ):
                    break
                covered.update((below, m) for m in under)
                reach += 1
            if reach > 1:
                cell["rowspan"] = reach
            else:
                del cell["rowspan"]
    for r, row in enumerate(rows):
        kept, col = [], 0
        for k, cell in enumerate(row["cells"]):
            if (r, k) in covered:
                continue
            true = starts[r][k]
            if true != col and "align" not in cell:
                cell["align"] = columns[true] if true < len(columns) else "l"
            kept.append(cell)
            col += cell.get("colspan", 1)
        row["cells"] = kept


# --- rows --------------------------------------------------------------------

#: The rules a row can have above it: the command, its optional arguments, its arguments, and the rule it draws
_RULE_COMMANDS = {
    "toprule": (1, 0, "top"), "midrule": (1, 0, "mid"), "bottomrule": (1, 0, "bottom"), "hline": (0, 0, "line"),
    "cline": (0, 1, "partial"), "cmidrule": (1, 1, "partial"), "specialrule": (0, 3, "line"),
    "hhline": (0, 1, "line"), "addlinespace": (1, 0, None), "morecmidrules": (0, 0, None),
    "noalign": (0, 1, None), "toprule*": (1, 0, "top"), "firsthline": (0, 0, "line"), "lasthline": (0, 0, "line"),
    "Xhline": (0, 1, "line"), "Xcline": (0, 2, "partial"), "pagebreak": (1, 0, None), "newpage": (0, 0, None),
}
_RULE_RANK = {"partial": 0, "line": 1, "mid": 2, "top": 3, "bottom": 3}
_SEGMENTS = ("endfirsthead", "endhead", "endfoot", "endlastfoot")


def _partial(name: str, trim: Optional[str], span: Optional[str]) -> Optional[list]:
    """What a ``\\cmidrule(lr){2-3}`` or ``\\cline{2-3}`` is drawn under: its first and last column, and the ends it is trimmed at; None when it names none."""
    found = re.fullmatch(r"\s*(\d{1,3})\s*(?:-\s*(\d{1,3})\s*)?", span or "")
    if found is None:
        return None
    first, last = int(found.group(1)), int(found.group(2) or found.group(1))
    if not 1 <= first <= last <= MAX_COLS:
        return None
    # (l), (r), (lr), and each with a width of its own: (l{2pt}r)
    trims = re.sub(r"\{[^{}]*\}", "", trim or "") if name == "cmidrule" else ""
    return [first, last, "".join(side for side in "lr" if side in trims)]


def _split_rows(body: str) -> tuple[list[tuple[list[str], Optional[str], str, list]], Optional[str], Optional[str], set[str], Optional[str]]:
    """The body's rows as ``(cells, rule above, segment, partial rules above)``; the rule under the last row; a longtable's caption; the segments it marks; the rule under its head.

    A segment is where a longtable's row is: ``main``, or the part closed by
    ``\\endfirsthead``, ``\\endhead``, ``\\endfoot`` or ``\\endlastfoot``,
    known when that marker is read, so rows are given a placeholder first.
    """
    rows: list[tuple[list[str], Optional[str], str, list]] = []
    partial: list[list] = []
    cells: list[str] = []
    buf: list[str] = []
    rule: Optional[str] = None
    caption: Optional[str] = None
    pending: list[int] = []  # rows not yet given a segment
    segments: set[str] = set()
    carry: Optional[str] = None  # the rule under a longtable's first head, drawn above its first row
    last_rule: Optional[str] = None  # the rule closing a longtable's last foot
    depth = 0
    env_depth = 0
    i, n = 0, len(body)

    def at_row_start() -> bool:
        return not cells and not "".join(buf).strip()

    def end_row() -> None:
        nonlocal cells, buf, rule, partial
        cells.append("".join(buf))
        buf = []
        if len(cells) > MAX_COLS:
            raise TexTableError(f"a row has more than {MAX_COLS} cells")
        rows.append((cells, rule, "?", partial))
        pending.append(len(rows) - 1)
        if len(rows) > MAX_ROWS * 3:  # rows a longtable repeats are dropped later; this bounds the work
            raise TexTableError(f"more than {MAX_ROWS} rows")
        cells = []
        rule = None
        partial = []

    def set_rule(new: Optional[str]) -> None:
        nonlocal rule
        if new is not None and (rule is None or _RULE_RANK[new] >= _RULE_RANK[rule]):
            rule = new

    while i < n:
        ch = body[i]
        if ch == "\\":
            nxt = body[i + 1:i + 2]
            if nxt == "\\" and depth == 0 and env_depth == 0:
                end_row()
                i += 2
                if i < n and body[i] == "*":
                    i += 1
                _, i = _optional(body, i)
                continue
            if not nxt.isalpha() and nxt != "@":
                buf.append(body[i:i + 2])
                i += 2
                continue
            name, j = _command(body, i)
            if depth == 0 and env_depth == 0:
                if name == "tabularnewline":
                    end_row()
                    i = j
                    continue
                if name in _RULE_COMMANDS and at_row_start():
                    n_opt, n_args, drawn = _RULE_COMMANDS[name]
                    if j < n and body[j] == "*":
                        j += 1
                    for _ in range(n_opt):
                        _, j = _optional(body, j)
                    trim = argument = None
                    if name == "cmidrule":
                        trim, j = _optional(body, j, "(", ")")
                    for at in range(n_args):
                        given, j = _group(body, j)
                        argument = given if at == 0 else argument
                    if drawn == "partial" and len(partial) < MAX_PARTIAL:
                        span = _partial(name, trim, argument)
                        partial += [span] if span is not None else []
                    set_rule(drawn)
                    i = j
                    continue
                if name in _SEGMENTS:
                    segment = name[3:]  # firsthead, head, foot, lastfoot
                    segments.add(segment)
                    for idx in pending:
                        c, r, _s, under = rows[idx]
                        rows[idx] = (c, r, segment, under)
                    pending.clear()
                    # A rule written last in a segment is under it: under the head, above the first row;
                    # under the last foot, the table's bottom rule; the repeated head's and foot's are not drawn
                    if segment == "firsthead" or (segment == "head" and "firsthead" not in segments):
                        carry = rule
                    elif segment == "lastfoot" or (segment == "foot" and rule is not None and last_rule is None):
                        last_rule = rule
                    rule = None
                    partial = []
                    buf = []
                    cells = []
                    i = j
                    continue
                if name == "caption" and at_row_start():  # a longtable's caption, a row of its own
                    _, k = _optional(body, j)
                    text, k = _group(body, k)
                    if text is not None:
                        if caption is None:
                            caption = text
                        k = _skip_ws(body, k)
                        if body.startswith("\\\\", k):
                            k += 2
                            if k < n and body[k] == "*":
                                k += 1
                            _, k = _optional(body, k)
                        i = k
                        continue
            if name == "begin":
                env_depth += 1
                if env_depth > MAX_DEPTH:
                    raise TexTableError(f"environments nest deeper than {MAX_DEPTH}")
            elif name == "end":
                env_depth = max(0, env_depth - 1)
            buf.append(body[i:j])
            i = j
            continue
        if ch == "{":
            depth += 1
            if depth > MAX_DEPTH:
                raise TexTableError(f"braces nest deeper than {MAX_DEPTH}")
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == "&" and depth == 0 and env_depth == 0:
            cells.append("".join(buf))
            buf = []
            if len(cells) > MAX_COLS:
                raise TexTableError(f"a row has more than {MAX_COLS} cells")
            i += 1
            continue
        buf.append(ch)
        i += 1
    if not at_row_start():
        end_row()
    for idx in pending:
        c, r, _s, under = rows[idx]
        rows[idx] = (c, r, "main", under)
    return rows, rule if rule is not None else last_rule, caption, segments, carry


def _caption(text: str) -> Optional[str]:
    """The first ``\\caption{...}`` (or ``\\captionof{table}{...}``) of the file."""
    for m in re.finditer(r"\\caption(of)?(?![A-Za-z@])", text):
        j = m.end()
        if j < len(text) and text[j] == "*":
            j += 1
        if m.group(1):
            _, j = _group(text, j)
        _, j = _optional(text, j)
        inner, _ = _group(text, j)
        if inner is not None:
            return inner
    return None


def _notes(text: str) -> list[list[dict]]:
    """The items of the first ``tablenotes`` environment, each as runs, its mark a superscript."""
    m = re.search(r"\\begin\s*\{tablenotes\}", text)
    if m is None:
        return []
    end = re.compile(r"\\end\s*\{tablenotes\}").search(text, m.end())
    inner = text[m.end():end.start() if end else len(text)]
    _, j = _optional(inner, 0)
    inner = inner[j:]
    notes: list[list[dict]] = []
    parts = re.split(r"\\item(?![A-Za-z@])", inner)
    for part in parts[1:]:
        mark, j = _optional(part, 0)
        cell = _Cell(0)
        if mark is not None and mark.strip():
            sub = _Cell(1)
            _inline(mark, sub, 1, "sup")
            for run in sub.runs:
                cell.add("sup" if run["t"] in _WORD_RUNS else run["t"], run["v"])
            cell.add("text", " ")
        _inline(part[j:], cell, 0)
        runs = _finish_runs(cell)
        if runs:
            notes.append(runs)
        if len(notes) >= MAX_NOTES:
            break
    if len(parts) == 1:  # notes with no \item: the text as one note
        runs = _runs(inner)
        if runs:
            notes.append(runs)
    return notes


def parse(source: str | bytes) -> dict:
    """The IR of the first table of a ``.tex`` file's text; :class:`TexTableError` when there is none, or it is past the bounds."""
    if isinstance(source, bytes):
        if len(source) > MAX_BYTES:
            raise TexTableError(f"the file is larger than {MAX_BYTES // 1024} KB")
        try:
            source = source.decode("utf-8-sig")
        except UnicodeDecodeError:
            source = source.decode("latin-1")
    elif len(source.encode("utf-8")) > MAX_BYTES:
        raise TexTableError(f"the file is larger than {MAX_BYTES // 1024} KB")
    text = _strip_comments(source.replace("\r\n", "\n").replace("\r", "\n"))
    name, args_at, end_at = _environment(text)
    j = args_at
    if name in ("tabular*", "tabularx"):
        _, j = _group(text, j)  # the width
    _, j = _optional(text, j)  # the position
    spec, j = _group(text, j)
    if spec is None:
        raise TexTableError(f"\\begin{{{name}}} has no column spec")
    columns = _columns(spec)
    raw_rows, bottom, lt_caption, segments, head_rule = _split_rows(text[j:end_at])

    has_firsthead = "firsthead" in segments
    has_lastfoot = "lastfoot" in segments
    rows: list[dict] = []
    foot: list[dict] = []
    for cells, rule, segment, partial in raw_rows:
        if segment == "main" and head_rule is not None:
            rule = head_rule if rule is None or _RULE_RANK[head_rule] >= _RULE_RANK[rule] else rule
            head_rule = None
        # A longtable's head and foot are written twice, for the first page and the rest: one of each is kept
        if segment == "head" and has_firsthead:
            continue
        if segment == "foot" and has_lastfoot:
            continue
        parsed = [_parse_cell(c) for c in cells]
        if len(parsed) == 1 and not parsed[0]["runs"] and "colspan" not in parsed[0]:
            # A row of nothing (\\[-1.8ex] spacing, or a rule alone): its rule goes on the next row
            if rule is not None:
                rows.append({"section": "body", "rule": rule, "cells": [], "_blank": True, "partial": partial})
            continue
        row: dict = {"section": "head" if segment in ("firsthead", "head") else ("foot" if segment in ("foot", "lastfoot") else "body")}
        if rule is not None:
            row["rule"] = rule
        if partial:
            row["partial"] = partial
        row["cells"] = parsed
        (foot if row["section"] == "foot" else rows).append(row)
    # A blank row's rule moves to the row under it
    merged: list[dict] = []
    carry: Optional[str] = None
    under: list = []
    for row in rows:
        if row.get("_blank"):
            under = [*under, *row["partial"]][:MAX_PARTIAL]
            carry = row["rule"] if carry is None or _RULE_RANK[row["rule"]] >= _RULE_RANK[carry] else carry
            continue
        if carry is not None and ("rule" not in row or _RULE_RANK[carry] > _RULE_RANK[row["rule"]]):
            row["rule"] = carry
        if under:
            row["partial"] = [*under, *row.get("partial", [])][:MAX_PARTIAL]
        carry, under = None, []
        merged.append(row)
    if carry is not None:
        bottom = carry if bottom is None or _RULE_RANK[carry] >= _RULE_RANK[bottom] else bottom
    rows = merged + foot
    if len(rows) > MAX_ROWS:
        raise TexTableError(f"more than {MAX_ROWS} rows")
    for row in rows:
        width = sum(cell.get("colspan", 1) for cell in row["cells"])
        if width > MAX_COLS:
            raise TexTableError(f"a row spans more than {MAX_COLS} columns")
    _mark_head(rows)
    # A page clips a span at its <thead>, <tbody> or <tfoot>: one section's span covers none of the next one's cells
    start = 0
    for end in range(1, len(rows) + 1):
        if end == len(rows) or rows[end]["section"] != rows[start]["section"]:
            _cover_rowspans(rows[start:end], columns)
            start = end

    ir: dict = {"columns": columns, "rows": rows}
    caption = _caption(text) or lt_caption
    if caption is not None:
        runs = _runs(caption)
        if runs:
            ir["caption"] = runs
    if bottom is not None:
        ir["bottom_rule"] = True
    notes = _notes(text)
    if notes:
        ir["notes"] = notes
    return ir


def _mark_head(rows: list[dict]) -> None:
    """Mark the head rows of a table with no longtable head: those above its first ``\\midrule``, or its second ``\\hline``."""
    if any(row["section"] == "head" for row in rows):
        return
    cut = next((k for k, row in enumerate(rows) if k > 0 and row.get("rule") == "mid"), None)
    if cut is None and rows and rows[0].get("rule") in ("line", "top"):
        cut = next((k for k, row in enumerate(rows) if k > 0 and row.get("rule") in ("line", "mid")), None)
    if cut is None:
        return
    for row in rows[:cut]:
        row["section"] = "head"


def no_line_ends(text: str) -> str:
    """*text* with each control character and line end a space: a value that may stand inside one line of HTML."""
    return CONTROL_RE.sub(" ", _LINE_END_RE.sub(" ", text))


def read(path) -> dict:
    """The IR of a ``.tex`` file's first table (:func:`parse`), read with at most :data:`MAX_BYTES`."""
    from pathlib import Path

    p = Path(path)
    with p.open("rb") as fh:
        raw = fh.read(MAX_BYTES + 1)
    return parse(raw)


# --- checking a stored IR ----------------------------------------------------


def _runs_ok(value: object) -> bool:
    return (
        isinstance(value, list) and len(value) <= MAX_RUNS
        and all(
            isinstance(run, dict) and set(run) == {"t", "v"} and run["t"] in RUN_TYPES
            and isinstance(run["v"], str) and len(run["v"]) <= MAX_RUN_TEXT
            and not CONTROL_RE.search(run["v"])
            and not ("\n" in run["v"] and run["t"] != "text")
            and not (run["t"] == "math" and UNSAFE_MATH_RE.search(run["v"]))
            for run in value
        )
    )


def _span_ok(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_SPAN


def _cell_ok(cell: object) -> bool:
    if not isinstance(cell, dict) or not set(cell) <= {"runs", "colspan", "rowspan", "align", "check", "tip"}:
        return False
    return (
        _runs_ok(cell.get("runs"))
        and ("colspan" not in cell or _span_ok(cell["colspan"]))
        and ("rowspan" not in cell or _span_ok(cell["rowspan"]))
        and ("align" not in cell or cell["align"] in ALIGNS)
        and ("check" not in cell or (isinstance(cell["check"], str) and len(cell["check"]) <= MAX_REF
                                     and not _LINE_END_RE.search(cell["check"]) and not CONTROL_RE.search(cell["check"])))
        and ("tip" not in cell or (isinstance(cell["tip"], str) and len(cell["tip"]) <= MAX_TIP
                                   and not _LINE_END_RE.search(cell["tip"]) and not CONTROL_RE.search(cell["tip"])))
    )


def _partial_ok(value: object) -> bool:
    return (
        isinstance(value, list) and len(value) <= MAX_PARTIAL
        and all(
            isinstance(span, list) and len(span) == 3 and _span_ok(span[0]) and _span_ok(span[1]) and span[0] <= span[1] <= MAX_COLS
            and span[2] in ("", "l", "r", "lr")
            for span in value
        )
    )


def _row_ok(row: object) -> bool:
    if not isinstance(row, dict) or not set(row) <= {"section", "rule", "partial", "cells"}:
        return False
    cells = row.get("cells")
    return (
        ("partial" not in row or _partial_ok(row["partial"])) and
        row.get("section") in SECTIONS
        and ("rule" not in row or row["rule"] in RULES)
        and isinstance(cells, list) and len(cells) <= MAX_COLS and all(_cell_ok(c) for c in cells)
    )


def well_formed(value: object) -> bool:
    """Whether *value* is an IR as :func:`parse` makes one, within its bounds: a store's index is anyone's, and a page draws only this."""
    if not isinstance(value, dict) or not set(value) <= {"caption", "columns", "rows", "bottom_rule", "notes"}:
        return False
    columns, rows = value.get("columns"), value.get("rows")
    if not (isinstance(columns, list) and len(columns) <= MAX_COLS and all(c in ALIGNS for c in columns)):
        return False
    if not (isinstance(rows, list) and len(rows) <= MAX_ROWS and all(_row_ok(r) for r in rows)):
        return False
    if "caption" in value and not _runs_ok(value["caption"]):
        return False
    if "bottom_rule" in value and not isinstance(value["bottom_rule"], bool):
        return False
    notes = value.get("notes")
    if notes is not None and not (isinstance(notes, list) and len(notes) <= MAX_NOTES and all(_runs_ok(n) for n in notes)):
        return False
    return True


def plain_text(runs: list[dict]) -> str:
    """The runs as plain text, math as its TeX: for a search index or a page with no math."""
    return "".join(run["v"] if run["t"] != "math" else f"${run['v']}$" for run in runs)


# --- as HTML, for Sphinx and MkDocs ------------------------------------------


def _runs_html(runs: list[dict]) -> str:
    import html

    out = []
    for run in runs:
        if run["t"] == "math":
            # MathJax reads it where it is loaded (Sphinx); elsewhere it shows as its TeX
            text = html.escape(no_line_ends(run["v"]), quote=True)
            out.append(f'<span class="math notranslate nohighlight">\\({text}\\)</span>')
        elif run["t"] == "sup":
            out.append(f"<sup>{html.escape(no_line_ends(run['v']), quote=True)}</sup>")
        elif run["t"] in ("b", "i"):
            tag = "strong" if run["t"] == "b" else "em"
            out.append(f"<{tag}>{html.escape(no_line_ends(run['v']), quote=True)}</{tag}>")
        else:
            lines = run["v"].replace("\r\n", "\n").split("\n")
            out.append("<br>".join(html.escape(no_line_ends(line), quote=True) for line in lines))
    return "".join(out)


def math_html(tex: str, *, display: bool = False) -> str:
    """One formula of a page's own text (a ``.md`` table's ``$...$``) as a run of the IR draws it: a span MathJax reads.

    The same rule as a run of math (:func:`_runs_ok`): math holding a command
    a renderer turns into a link, a style or a definition
    (:data:`UNSAFE_MATH_RE`), or too long, is never given to MathJax and is
    shown as its text, escaped.
    """
    import html

    body = re.sub(r"\s+", " ", CONTROL_RE.sub(" ", str(tex))).strip()
    delimiter = "$$" if display else "$"
    if not body or len(body) > MAX_RUN_TEXT or UNSAFE_MATH_RE.search(body):
        return html.escape(f"{delimiter}{no_line_ends(str(tex))}{delimiter}", quote=True)
    text = html.escape(no_line_ends(body), quote=True)
    if display:
        return f'<div class="math notranslate nohighlight">\\[{text}\\]</div>'
    return f'<span class="math notranslate nohighlight">\\({text}\\)</span>'


def to_html(ir: dict) -> str:
    """An IR (only one :func:`well_formed` passes) as one block of HTML: a table, every text escaped, with no blank line in it.

    Math is a ``\\(...\\)`` span MathJax draws; a ``\\cbcheck`` cell's tip is its
    ``title``. Nothing but the IR's own text is written, so a store's IR is
    as safe to show as one built here.
    """
    import html

    if not well_formed(ir):
        return ""
    aligns = ir["columns"]
    parts = ['<div class="cb-tex-table mathjax_ignore tex2jax_ignore" style="overflow-x:auto"><table class="cb-tex docutils">']
    if ir.get("caption"):
        parts.append(f"<caption>{_runs_html(ir['caption'])}</caption>")
    head = [row for row in ir["rows"] if row["section"] == "head"]
    body = [row for row in ir["rows"] if row["section"] != "head"]
    for tag, rows in (("thead", head), ("tbody", body)):
        if not rows:
            continue
        parts.append(f"<{tag}>")
        covered: dict = {}  # a column and how many rows below a cell of several rows it still takes
        for row in rows:
            rule = row.get("rule")
            style = ' style="border-top:1px solid currentColor"' if rule in ("top", "mid", "bottom", "line") else ""
            parts.append(f"<tr{style}>")
            col = 0  # among the cells, for the alignment; ``at`` is where the page puts the cell
            at = 0
            under = row.get("partial") or []
            left_over = {c: n - 1 for c, n in covered.items() if n > 1}
            for cell in row["cells"]:
                while covered.get(at):
                    at += 1
                width = cell.get("colspan", 1)
                cell_tag = "th" if tag == "thead" else "td"
                attrs = []
                if cell.get("colspan", 1) > 1:
                    attrs.append(f'colspan="{cell["colspan"]}"')
                if cell.get("rowspan", 1) > 1:
                    attrs.append(f'rowspan="{cell["rowspan"]}"')
                align = cell.get("align") or (aligns[col] if col < len(aligns) else "l")
                border = ";border-top:1px solid currentColor" if any(first <= at + width and last > at for first, last, _t in under) else ""
                attrs.append(f'style="text-align:{ {"l": "left", "c": "center", "r": "right"}[align] }{border}"')
                if cell.get("tip"):
                    attrs.append(f'title="{html.escape(no_line_ends(cell["tip"]), quote=True)}"')
                parts.append(f"<{cell_tag} {' '.join(attrs)}>{_runs_html(cell['runs'])}</{cell_tag}>")
                col += width
                left_over.update({c: cell["rowspan"] - 1 for c in range(at, at + width) if cell.get("rowspan", 1) > 1})
                at += width
            covered = left_over
            parts.append("</tr>")
        parts.append(f"</{tag}>")
    parts.append("</table>")
    if ir.get("notes"):
        parts.append('<div class="cb-tex-notes">' + "".join(f"<p>{_runs_html(n)}</p>" for n in ir["notes"]) + "</div>")
    parts.append("</div>")
    out = "".join(parts)
    if _LINE_END_RE.search(out) or "\r" in out:
        return ""  # never reached: a line end here would end the page's HTML block
    return out
