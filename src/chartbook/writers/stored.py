"""Text from a store, set into a catalog's page: a write-up as inert Markdown, and an asset's history.

A catalog's page of an asset is made from what the pipeline's newest
snapshot holds (:mod:`chartbook.hubs`): its record, and its write-up, a
Markdown file its owner wrote. The catalog's site is built as the
catalog's own, where a directive could read a file of this machine, and a
store may be one that others write to. So a write-up is never handed to
the site tool as it is. :func:`inert_markdown` reads it as CommonMark, with
no HTML, and writes it again from what it read: the structure (headings,
paragraphs, lists, tables, code) is this module's, and every piece of the
owner's text is set in as text (:func:`inert`), which no Markdown reader
takes as syntax. What it does not carry over: raw HTML (shown as its
text), MyST's directives and roles (shown as the text or the code they
are), math (shown as its source, but on the React site: :func:`_math_said`),
the name its owner gave a footnote (each is written again under its number),
pictures (their alternative text), and a link that is not a plain web
address (its text). A link to a heading of the write-up itself, ``#costs``,
is kept, and leads there and nowhere else (:func:`_join_headings`).

The result is ordinary Markdown, the same for both site tools, and real
text of the page: it is searched, and its headings are in the page's
contents, as when the catalog rendered a pipeline's folder.

What the two site tools read differently is kept out of it. A fence is
written only at the left margin: Python-Markdown (MkDocs) takes no fence
inside a list or a quotation, and would read the code there as text, so
code in either is written line by line as inline code (:func:`_code_lines`),
which no reader takes for anything else. A list's later blocks are indented
by the width of its marker and never less than four spaces, which both
read as the item's own. Nesting stops at :data:`DEPTH`, below which blocks
are written one under the other.
"""

from __future__ import annotations

import html
import re
import string
from contextvars import ContextVar
from urllib.parse import quote, unquote

#: The most blocks of a write-up a page carries; the rest is said to be in the snapshot's own site
BLOCKS_SHOWN = 2_000
#: How deep lists and quotations are nested; deeper ones are written flat
DEPTH = 6
#: What a line of a list item or a quotation begins with when it is itself a list, a quotation, a table, code or a heading
_STRUCTURE = re.compile(r"(- |\d+\. |> |>$|\||`{3}|#{2,6} |\*{3}$)")
_INFO = re.compile(r"[A-Za-z0-9_+-]{1,20}\Z")
_INDENT = "    "
#: A ``cb:`` href as ChartBook writes one: what a page built from a store may hold of someone else's link or embed
CANONICAL_CB = re.compile(r"cb:[A-Za-z0-9_./:@+-]+(?:#[A-Za-z0-9_./-]+)?(?:\?[A-Za-z0-9_=&./:+-]+)?\Z")


#: Whether :func:`inert` keeps HTML's own characters, in the write-up being written (:func:`inert_markdown`)
_AS_WRITTEN: ContextVar = ContextVar("as_written", default=False)


def inert(text: object) -> str:
    """Text someone else wrote, as Markdown that shows it and is never read as syntax; line breaks become spaces.

    As the writer's ``_as_text`` without its limit of one short line: a
    character that does not print is a space, HTML's own characters and
    whatever normalizes to one are look-alikes, and every other ASCII
    punctuation character is its numeric character reference. In a
    write-up kept as written, HTML's own characters are references too.
    """
    from chartbook.writers.sphinx import _without_html

    if not isinstance(text, str):
        return ""
    kept = _AS_WRITTEN.get()
    shown = "".join((c if kept else _without_html(c)) if c.isprintable() else " " for c in text)
    shown = " ".join(shown.split())
    return "".join(f"&#{ord(c)};" if c in string.punctuation else c for c in shown)


def fenced(text: object, info: str = "text") -> list:
    """Text as a fenced block of code, in lines: the fence outruns any run of backticks in it, and nothing in it is a control character."""
    shown = "".join(c if c == "\n" or c.isprintable() else " " for c in str(text).replace("\r\n", "\n").replace("\t", "    "))
    longest = max((len(run) for run in re.findall(r"`+", shown)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}{info if _INFO.match(info or '') else 'text'}", *shown.rstrip("\n").split("\n"), fence]


#: A block of YAML at the very top of a Markdown file, which says things of the page and is no part of its text
_FRONT_MATTER = re.compile(r"\ufeff?---[ \t]*\r?\n(.{0,65536}?\n)(?:---|\.\.\.)[ \t]*(?:\r?\n|$)", re.DOTALL)


def without_front_matter(text: str) -> str:
    """A Markdown file's text without its front matter (``---``, ``title: ...``, ``---``), as Sphinx, MkDocs and GitHub read it.

    Only a block that YAML reads as names and values: text between two rules stays. It is parsed, and no value of it is
    made: another person's README could hold one that no reader of YAML can make (``!!timestamp x``), or that takes for
    ever (a merge of merges), and would stop the catalog of everybody who reads the store.
    """
    found = _FRONT_MATTER.match(text)
    if found is None:
        return text
    import yaml

    try:
        said = yaml.compose(found[1], Loader=yaml.SafeLoader)
    except (yaml.YAMLError, ValueError, RecursionError):
        return text
    return text[found.end():].lstrip("\r\n") if isinstance(said, yaml.MappingNode) else text


def inert_markdown(text: object, *, resolve_cb=None, resolve_cb_embed=None, as_written: bool = False) -> str:
    """A write-up from a store as Markdown a catalog's page can hold: its structure kept, its text inert.

    When *resolve_cb* is provided (a callable mapping a trusted ``cb:`` href to
    a safe internal site URL or ``None``), validated internal ``cb:`` links are
    preserved while all unknown or unsafe links degrade to plain text. A target
    that is itself a ``cb:`` href (the React shell resolves those) is written as
    a Markdown link, and only when it is canonical (:data:`CANONICAL_CB`).

    When *resolve_cb_embed* is provided (a ``cb:`` href to its canonical form,
    or ``None``), a picture ``![caption](cb:...)`` of a target the site has is
    kept as one, its caption inert; any other picture is its words.

    With *as_written*, ``& < > " '`` and the backtick are kept, as character
    references: for the React shell, whose reader gives them back as text
    that it never sets as HTML, and formulas are kept as formulas. A Sphinx
    or MkDocs theme may decode a title or its search index into HTML, and is
    given look-alikes, and a formula's source.
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    text = without_front_matter(text)
    # Not in the `try` below: with a package missing, every write-up of a catalog was its own source, and nothing said why
    from markdown_it import MarkdownIt
    from mdit_py_plugins.footnote import footnote_plugin

    token = _AS_WRITTEN.set(as_written)
    try:
        # Deeper than the reader's own default limit, below which it drops what is nested: what is too deep is written flat here
        reader = MarkdownIt("commonmark", {"html": False, "maxNesting": 200}).enable(["table", "strikethrough"]).use(footnote_plugin)
        if as_written:
            reader.inline.ruler.before("escape", "math", _read_math)
            reader.block.ruler.before("fence", "math_block", _read_math_block, {"alt": ["paragraph", "blockquote", "list"]})
            reader.block.ruler.before("fence", "amsmath", _read_amsmath, {"alt": ["paragraph", "blockquote", "list"]})
        tokens = reader.parse(text)
        places = _join_headings(tokens)

        def resolve(href: str):
            # a claim's own `#key` first, as on its project's site
            return (resolve_cb(href) if resolve_cb is not None else None) or places.get(href)

        lines, _ = _blocks(tokens, 0, len(tokens), [BLOCKS_SHOWN], 0, resolve_cb=resolve, embed=resolve_cb_embed)
    except Exception:  # noqa: BLE001 - someone else's text: shown as text rather than not at all
        return "\n".join(fenced(text)) + "\n"
    finally:
        _AS_WRITTEN.reset(token)
    return "\n".join(lines).strip("\n") + "\n"


#: What the ID of a place in a write-up begins with, on a page of Sphinx or MkDocs: no ID of the page's own does
_PLACE = "in-text-"


def _join_headings(tokens) -> dict:
    """The links of a write-up to its own headings: for each ``#name`` as written that names one, where it goes on the page.

    By the anchor GitHub gives a heading, as the React shell finds one
    (``headingNamed`` in ``web/src/text.ts``): that shell is given
    ``#name``. Each site tool makes other IDs, so there the heading is given
    one of this module's own, written before it (:data:`_PLACE`). Either way
    only a heading at the margin, which is written as one, and a name made
    here of its words, percent-encoded.
    """
    met: dict = {}
    headings: dict = {}
    for token, words in zip(tokens, tokens[1:]):
        if token.type == "heading_open" and token.level == 0:
            said = "".join(" " if c.type == "softbreak" else c.content for c in words.children or [] if c.type != "image")
            slug = re.sub(r"[^\w\- ]", "", said.strip().lower()).replace(" ", "-")
            before = met.get(slug, 0)
            met[slug] = before + 1
            headings.setdefault(f"{slug}-{before}" if before else slug, token)
    places: dict = {}
    for token in tokens:
        for child in token.children or []:
            href = child.attrGet("href") if child.type == "link_open" else None
            name = unquote(href[1:]).lower() if isinstance(href, str) and href.startswith("#") else ""
            if name and name in headings:
                place = quote(name, safe="")
                places[href] = f"#{place}" if _AS_WRITTEN.get() else f"#{_PLACE}{place}"
                headings[name].meta["place"] = f"{_PLACE}{name}"
    return places


#: The longest formula kept as one; a longer one is its source
_LONGEST_MATH = 2_000
#: The most lines one is looked for in
_MOST_LINES_OF_MATH = 200
#: The end of a formula of several lines, with the label a page numbers it by
_END_OF_MATH = re.compile(r"(?<!\\)\$\$(?:\s*\([^()\s]+\))?$")
#: Between two dollars, the target of a link: "$5 [margins](cb:chart/margins) or $6" is no formula, and "$E[r_i](1+g)$" is one
_LINK_IN_MATH = re.compile(
    r"(?<!\\)\]\(<?(?:[a-z][a-z0-9+.-]+:|\.{0,2}/|#|[^()\s]*\.(?:md|html?|ipynb)\b)|(?:^|\s)!?\[[^\[\]]+\]\([^()\s]+\)", re.IGNORECASE
)
#: An amsmath environment, which is a formula with no dollars around it
_AMSMATH = re.compile(r"\\begin\{((?:align|alignat|equation|gather|multline|eqnarray|flalign)\*?)\}")
#: Commands of a formula that a catalog's page does not draw from someone else's text: links, definitions, and sizes with no bound
_NOT_IN_MATH = re.compile(
    r"\\(?:href|url|html[A-Za-z]*|includegraphics|def|gdef|edef|xdef|let|futurelet|global|long|newcommand|renewcommand|providecommand"
    r"|char|rule|kern|mkern|hskip|mskip|hspace|raisebox|above|genfrac)(?![A-Za-z])"
    r"|\[\s*[-+]?\s*[\d.]*\d{3}[\d.]*\s*(?:em|ex|mu|pt|pc|px|mm|cm|in|bp|dd|cc|nd|nc|sp)(?![A-Za-z])"  # the height of a row: \\[400em]
)


def _read_math(state, silent: bool) -> bool:
    """markdown-it's rule for ``$...$`` and ``$$...$$`` in a line, by the shell's own rules for a dollar that is money (``web/src/myst.ts``)."""
    src, at = state.src, state.pos
    if src[at] != "$":
        return False
    mark = "$$" if src.startswith("$$", at) else "$"
    start = at + len(mark)
    if mark == "$" and ((at > 0 and src[at - 1] in string.digits) or src[start : start + 1].strip() == ""):
        return False
    end = start
    while True:
        end = src.find(mark, end, state.posMax)
        if end < 0:
            return False
        if (end - len(src[:end].rstrip("\\"))) % 2 == 0:
            break
        end += 1
    content, after = src[start:end], src[end + len(mark) : end + len(mark) + 1]
    if not content.strip() or (mark == "$" and (content[-1].isspace() or after in ("$", *string.digits) or _LINK_IN_MATH.search(content))):
        return False
    if not silent:
        token = state.push("math", "", 0)
        token.content = content
        token.meta = {"display": mark == "$$"}
    state.pos = end + len(mark)
    return True


def _read_math_block(state, start: int, end: int, silent: bool) -> bool:
    """markdown-it's rule for a formula from a line that begins with ``$$`` to the next that ends with it: alone, before the formula's label, ``$$ (eq-one)``, or after its last line.

    It ends in its own paragraph: one with no end there would take the next
    formula's first line for it, and every later one the wrong way round.
    """
    def line(number: int) -> str:
        return state.src[state.bMarks[number] + state.tShift[number] : state.eMarks[number]].strip()

    if state.is_code_block(start) or not line(start).startswith("$$") or re.search(r"(?<!\\)\$", line(start)[2:]):
        return False  # one that ends on its own first line is a formula in a line
    end = min(end, start + _MOST_LINES_OF_MATH)
    last = next((n for n in range(start + 1, end) if _END_OF_MATH.search(line(n)) or not line(n) or state.sCount[n] < state.blkIndent), None)
    ends = last is not None and state.sCount[last] >= state.blkIndent and _END_OF_MATH.search(line(last))
    if not ends:
        return False
    if silent:
        return True
    token = state.push("math_block", "", 0)
    token.content = "\n".join([line(start)[2:], *(line(n) for n in range(start + 1, last)), line(last)[: ends.start()]]).strip("\n")
    token.map = [start, last + 1]
    state.line = last + 1
    return True


def _read_amsmath(state, start: int, end: int, silent: bool) -> bool:
    """markdown-it's rule for ``\\begin{align} ... \\end{align}`` with no dollars, which a project's own site draws too.

    Read as a paragraph, its brackets and stars were a link and emphasis,
    and went from the page with no word.
    """
    def line(number: int) -> str:
        return state.src[state.bMarks[number] + state.tShift[number] : state.eMarks[number]].strip()

    begins = None if state.is_code_block(start) else _AMSMATH.match(line(start))
    if begins is None:
        return False
    ends, end = f"\\end{{{begins[1]}}}", min(end, start + _MOST_LINES_OF_MATH)
    last = next((n for n in range(start, end) if line(n).endswith(ends) or not line(n) or state.sCount[n] < state.blkIndent), None)
    if last is None or not line(last).endswith(ends):
        return False
    if silent:
        return True
    token = state.push("math_block", "", 0)
    token.content = "\n".join(line(n) for n in range(start, last + 1))
    token.map = [start, last + 1]
    state.line = last + 1
    return True


def _math_said(content: str, display: bool, in_table: bool = False) -> str:
    """A formula for the React shell, which draws it with KaTeX; its source, inert, where it is not one to draw.

    The shell reads the dollars again, by a reader that is not this one. So
    nothing is left in it that would be HTML, code or a link if the two did
    not agree on where it ends: a space follows each ``<``, and stands
    between a bracket and what would make a link of it, where TeX passes over
    it (``\\sqrt[3] {x}``). The commands that link, define or take any size
    are not drawn (:data:`_NOT_IN_MATH`), and the shell draws a stranger's
    formula in a box that it does not leave.
    """
    mark = "$$" if display else "$"
    shown = " ".join("".join(c if c.isprintable() else " " for c in content).split())
    if (
        not shown or len(shown) > _LONGEST_MATH or "`" in shown or re.search(r"(?<!\\)(?:\\\\)*\$", shown) or _NOT_IN_MATH.search(shown)
        or re.search(r"(?<!\\)%", shown) or (len(shown) - len(shown.rstrip("\\"))) % 2
    ):
        return inert(f"{mark}{content}{mark}")
    if in_table:
        shown = shown.replace("\\|", "\\Vert ").replace("|", "\\vert ")
    shown = re.sub(r"<(?! )", "< ", shown).replace("![", "! [")
    shown = re.sub(r"\](?=[\[({:])", "] ", shown).strip()
    return f"{mark}{shown}{mark}"


#: What a task's own text begins with: ``- [ ] to do`` and ``- [x] done``
_TASK = re.compile(r"\[([ xX])\](?=\s)")


def _task(tokens, item: int, close: int) -> str:
    """The mark of the list item opened at *item* when it is a task, taken off its text; empty when it is not one.

    ``[ ]`` for the React shell, whose reader makes a box of it. The site
    tools have no such list without a plugin: a character that shows one.
    """
    if item + 2 >= close or tokens[item + 1].type != "paragraph_open" or tokens[item + 2].type != "inline":
        return ""
    first = next(iter(tokens[item + 2].children or []), None)
    found = _TASK.match(first.content) if first is not None and first.type == "text" else None
    if found is None:
        return ""
    first.content = first.content[found.end() :].lstrip()
    done = found[1] != " "
    return ("[x] " if done else "[ ] ") if _AS_WRITTEN.get() else ("☑ " if done else "☐ ")


def _footnotes(tokens, start: int, end: int, left: list, *, resolve_cb=None, embed=None) -> list:
    """The footnotes a write-up ends with, each under the number its marks have in the text.

    The React shell reads ``[^1]: ...`` and links the two; the site tools
    get a numbered list, below a line: MkDocs reads no footnote as it is set up.
    """
    lines: list = [] if _AS_WRITTEN.get() else ["***", ""]
    i, number = start, 0
    while i < end:
        if tokens[i].type != "footnote_open":
            i += 1
            continue
        close = next((n for n in range(i + 1, end) if tokens[n].type == "footnote_close"), end)
        number += 1
        inner = _without_blank_ends(_blocks(tokens, i + 1, close, left, 1, resolve_cb=resolve_cb, embed=embed)[0]) or ["&nbsp;"]
        if _STRUCTURE.match(inner[0]):
            inner = ["&nbsp;", "", *inner]
        marker = f"[^{number}]: " if _AS_WRITTEN.get() else f"{number}. "
        lines += [marker + inner[0], *((_INDENT + line) if line else "" for line in inner[1:]), ""]
        i = close + 1
    return lines[:-1] if number else []


def _blocks(tokens, start: int, end: int, left: list, depth: int, *, resolve_cb=None, embed=None) -> tuple:
    """The lines of the blocks from *start* to *end*, a blank line between blocks; and where it stopped.

    *left* counts the blocks still to be written, for the whole write-up;
    once none is left the rest is said, once, to be in the snapshot's own
    site. *depth* is how many lists and quotations these blocks are in.
    """
    lines: list = []
    i = start
    while i < end:
        token = tokens[i]
        kind = token.type
        if left[0] <= 0:
            if left[0] == 0:
                left[0] = -1  # said once, wherever the count ran out
                lines += ["", "<em>The rest of this write-up is in the snapshot’s own site.</em>"]
            return lines, end
        block: list = []
        if kind == "heading_open":
            level = max(2, min(6, int(token.tag[1:]) if token.tag[1:].isdigit() else 2))
            said = _inline(tokens[i + 1], resolve_cb=resolve_cb, embed=embed) if i + 1 < end else ""
            if said:
                # A heading is a heading only at the margin: in a list or a quotation it is said in bold
                block = [f"{'#' * level} {said}"] if depth == 0 else [f"<strong>{said}</strong>"]
                if "place" in token.meta and not _AS_WRITTEN.get():
                    block = [f'<div id="{html.escape(token.meta["place"], quote=True)}"></div>', "", *block]
            i = _close(tokens, i, end)
        elif kind == "paragraph_open":
            said = _inline(tokens[i + 1], resolve_cb=resolve_cb, embed=embed) if i + 1 < end else ""
            if said:
                block = [said]
            i = _close(tokens, i, end)
        elif kind in ("bullet_list_open", "ordered_list_open") and depth < DEPTH:
            close = _close(tokens, i, end)
            first = token.attrGet("start") if kind == "ordered_list_open" else None
            number = int(first) - 1 if isinstance(first, (int, str)) and str(first).isdigit() and int(first) < 10**9 else 0
            j = i + 1
            while j < close:
                if tokens[j].type != "list_item_open":
                    j += 1
                    continue
                item_close = _close(tokens, j, close)
                task = _task(tokens, j, item_close)
                inner, _ = _blocks(tokens, j + 1, item_close, left, depth + 1, resolve_cb=resolve_cb, embed=embed)
                inner = _without_blank_ends(inner)
                number += 1
                marker = "- " if kind == "bullet_list_open" else f"{number}. "
                if not inner or _STRUCTURE.match(inner[0]):
                    # An item that begins with a list, a quotation, a table or code: a line of its own first,
                    # so that what follows is read as inside this item and not as the marker's own text
                    inner = ["&nbsp;", "", *inner] if inner else ["&nbsp;"]
                indent = " " * max(len(_INDENT), len(marker))
                block.append(marker + task + inner[0])
                block += [(indent + line) if line else "" for line in inner[1:]]
                j = item_close + 1
            i = close
        elif kind == "blockquote_open" and depth < DEPTH:
            close = _close(tokens, i, end)
            inner, _ = _blocks(tokens, i + 1, close, left, depth + 1, resolve_cb=resolve_cb, embed=embed)
            block = [("> " + line) if line else ">" for line in _without_blank_ends(inner)]
            i = close
        elif kind in ("fence", "code_block"):
            info = (token.info or "").strip().split(" ")[0] if kind == "fence" else ""
            block = fenced(token.content, info if _INFO.match(info) else "text") if depth == 0 else _code_lines(token.content)
        elif kind == "math_block":
            said = _math_said(token.content, True)
            block = ["$$", said[2:-2], "$$"] if depth == 0 and said.startswith("$$") else [said]
        elif kind == "hr":
            block = ["***"]
        elif kind == "table_open":
            close = _close(tokens, i, end)
            block = _table(tokens, i + 1, close, resolve_cb=resolve_cb, embed=embed)
            i = close
        elif kind == "footnote_block_open":
            close = next((n for n in range(i + 1, end) if tokens[n].type == "footnote_block_close"), end)
            block = _footnotes(tokens, i + 1, close, left, resolve_cb=resolve_cb, embed=embed)
            i = close
        elif kind == "inline":
            said = _inline(token, resolve_cb=resolve_cb, embed=embed)
            if said:
                block = [said]
        elif token.nesting == 1:
            # A block this does not know, or a list or quotation past the depth kept: what is inside it, as blocks
            close = _close(tokens, i, end)
            block, _ = _blocks(tokens, i + 1, close, left, depth, resolve_cb=resolve_cb, embed=embed)
            block = _without_blank_ends(block)
            i = close
            if block:
                lines += ["", *block]
            i += 1
            continue
        if block:
            left[0] -= 1
            lines += ["", *block]
        i += 1
    return lines, i


def _code_lines(text: object) -> list:
    """Code inside a list or a quotation, as one paragraph of lines of inline code, each followed by a line break.

    Not a fence: Python-Markdown reads a fence only at the left margin, and
    would take the code for the text it holds. Each line is its text, inert,
    with its spaces kept, between ``<code>`` tags.
    """
    shown = []
    for line in str(text).replace("\r\n", "\n").replace("\t", "    ").rstrip("\n").split("\n")[:BLOCKS_SHOWN]:
        indent = len(line) - len(line.lstrip(" "))
        said = "&nbsp;" * indent + inert(line).replace(" ", "&nbsp;")
        shown.append(f"<code>{said or '&nbsp;'}</code><br>")
    return shown


def _close(tokens, opened: int, end: int) -> int:
    """Where the block opened at *opened* closes: the next token at its level that closes one."""
    level = tokens[opened].level
    for i in range(opened + 1, end):
        if tokens[i].level == level and tokens[i].nesting == -1:
            return i
    return end - 1 if end > opened else opened


def _without_blank_ends(lines: list) -> list:
    start, stop = 0, len(lines)
    while start < stop and not lines[start]:
        start += 1
    while stop > start and not lines[stop - 1]:
        stop -= 1
    return lines[start:stop]


#: How a pipe table's rule says a column's alignment
_ALIGNED = {"left": ":---", "center": ":---:", "right": "---:"}


def _table(tokens, start: int, end: int, *, resolve_cb=None, embed=None) -> list:
    """A table as a pipe table: each cell its inline text, a header row first."""
    rows: list = []
    marks: list = []
    row = None
    for i in range(start, end):
        kind = tokens[i].type
        if kind == "th_open":
            # The column's alignment, which the reader gives as a style (text-align:right): one of the marks here, or none
            marks.append(_ALIGNED.get(str(tokens[i].attrs.get("style", "")).rpartition(":")[2], "---"))
        if kind == "tr_open":
            row = []
        elif kind == "tr_close" and row is not None:
            rows.append(row)
            row = None
        elif kind == "inline" and row is not None:
            row.append(_inline(tokens[i], in_table=True, resolve_cb=resolve_cb, embed=embed))
    if not rows:
        return []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "".join(f"{mark}|" for mark in (marks + ["---"] * width)[:width])]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return lines


def _inline(token, in_table: bool = False, *, resolve_cb=None, embed=None) -> str:
    """The text of an inline token: its words inert, its emphasis and code kept, a link only to a plain web address, a resolved ``cb:`` target or a heading of the same text."""
    from chartbook.identity import web_link
    from chartbook.writers.sphinx import _literal

    said: list = []
    links: list = []  # whether each open link was written as one
    for child in token.children or []:
        kind = child.type
        if kind == "text":
            said.append(_keeping_edges(child.content))
        elif kind == "math":
            said.append(_math_said(child.content, bool(child.meta.get("display")), in_table))
        elif kind in ("softbreak", "hardbreak"):
            said.append(" " if kind == "softbreak" or in_table else "<br>")
        elif kind == "code_inline":
            code = _literal(child.content.replace("\n", " "), escape_pipes=False)
            # A pipe would end a table's cell in either site tool: a look-alike there
            said.append(code.replace("|", "¦") if in_table else code)
        elif kind in ("em_open", "em_close", "strong_open", "strong_close"):
            tag = "em" if kind.startswith("em") else "strong"
            said.append(f"<{tag}>" if kind.endswith("open") else f"</{tag}>")
        elif kind in ("s_open", "s_close"):
            said.append("<del>" if kind == "s_open" else "</del>")
        elif kind == "footnote_ref":
            number = int((child.meta or {}).get("id", 0)) + 1
            said.append(f"[^{number}]" if _AS_WRITTEN.get() else f"<sup>{number}</sup>")
        elif kind == "link_open":
            raw_href = child.attrGet("href")
            target = None
            if isinstance(raw_href, str) and raw_href.startswith(("cb:", "#")) and resolve_cb is not None:
                target = resolve_cb(raw_href)
            if target is None:
                target = web_link(raw_href)
            if isinstance(target, str) and target.startswith("#") and _AS_WRITTEN.get():
                links.append(f"]({target})")
                said.append("[")
            elif isinstance(target, str) and target.startswith("cb:"):
                # a cb: href the shell resolves: a Markdown link, of a canonical href only
                if CANONICAL_CB.match(target):
                    links.append(f"]({target})")
                    said.append("[")
                else:
                    links.append("")
            elif target:
                links.append("</a>")
                said.append(f'<a href="{html.escape(target, quote=True).replace("$", "&#36;")}">')
            else:
                links.append("")
        elif kind == "link_close":
            if links:
                said.append(links.pop())
        elif kind == "image":
            alt = inert(child.content)  # first: the caption is someone else's words, and never Markdown
            src = child.attrGet("src")
            canonical = embed(src) if embed is not None and isinstance(src, str) and src.startswith("cb:") else None
            if isinstance(canonical, str) and CANONICAL_CB.match(canonical):
                said.append(f"![{alt}]({canonical})")
            elif alt:
                said.append(f"<em>(picture: {alt})</em>")
        elif child.content:
            said.append(_keeping_edges(child.content))
    return "".join(said).strip()


def _keeping_edges(text: str) -> str:
    """:func:`inert`, with one space kept at an end that had space: words on either side of emphasis or a link stay apart."""
    shown = inert(text)
    if not shown:
        return " " if text else ""
    return (" " if text[:1].isspace() else "") + shown + (" " if text[-1:].isspace() else "")
