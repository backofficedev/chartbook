"""Universal ``cb:<ref>`` cross-linking, MyST-aware extraction, rewriting, and backlinks.

One singular module owns ``cb:`` Markdown link parsing, MyST-accurate extraction
(ignoring code spans, code fences, comments, and ``$...$`` / ``$$...$$`` /
``{math}`` blocks while descending into non-code MyST directive fences),
existence and inline value checking, lossless Sphinx rewriting, React
``cb_links`` lookup generation, and ``links_out`` / ``cited_by`` backlink
inversion (``docs_src/design/cross-links.md``).
"""

from __future__ import annotations

import functools
import html
import re
from bisect import bisect_right
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, NamedTuple, Optional, Union
from urllib.parse import unquote

from markdown_it import MarkdownIt

from chartbook import _say, jsonfile, units
from chartbook.identity import close_to, match_pipeline_ref
from chartbook.refs import AssetRef, parse_asset_ref

#: Mandatory URI scheme prefix for cross-asset Markdown links.
CB_SCHEME = "cb:"

#: Allowed query parameters on a ``cb:`` or local claim ``#key`` link: three of a number, and the limits of a chart drawn in place (:data:`chartbook.shown.LIMITS`).
ALLOWED_QUERY_KEYS = frozenset({"as", "tol", "scale", "x_range", "y_range", "y2_range"})

#: MyST fenced directives whose body is code or math (never scanned for links).
_SKIP_DIRECTIVES = frozenset({
    "code",
    "code-block",
    "code-cell",
    "sourcecode",
    "literalinclude",
    "math",
    "raw",
})
#: What a fence of backquotes or tildes names in braces where it is a cell of code, as Quarto and R Markdown write one: ```{python}
_CODE_CELLS = frozenset({"python", "r", "julia", "ojs", "bash", "sh", "sql", "stata", "mermaid", "dot"})

_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_FENCE_OPEN_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,}|:{3,})([^\n]*)\Z")
_INLINE_CODE_RE = re.compile(r"(`+)(?!`)([^\n]*?)\1(?!`)")
#: A comment or a code span, whichever starts first, as CommonMark reads them: `<!--` in code opens no comment
_COMMENT_OR_CODE_RE = re.compile(_COMMENT_RE.pattern + "|" + _INLINE_CODE_RE.pattern, re.S)
_DISPLAY_MATH_RE = re.compile(r"(?<!\\)\$\$.*?(?<!\\)\$\$", re.S)
# Pandoc's rule: a closing ``$`` is never followed by a digit, so ``$5 ... [$9.9B](#a)`` is two
# dollar amounts, not math (blanking it would hide the link from the check). Nor does math begin with a linked
# number: ``$[31.20](cb:a#x)/$[30.10](cb:a#y)``, and two such cells of a table, are amounts too
_INLINE_MATH_RE = re.compile(
    r"(?<!\\)(?<!\$)\$(?!\$)(?!\s)(?!\[[^\]\n]*\]\(\s*<?(?:cb:|\\?\#)|<a\s)([^\n$]*?(?<!\s)(?<!\\))\$(?!\$)(?!\d)"
)

# Span-level Markdown link patterns over the blanked mirror
#: A link's label: brackets in it are balanced, one level deep ([the [10y] data](cb:x)), as CommonMark allows
_LABEL = r"(?:\\.|\[(?:\\.|[^\[\]\\])*\]|[^\[\]\\])*"
#: What may stand between the parts of a link's brackets: spaces and one line break, after which a quotation goes on with its >
_LINK_GAP = r"(?:[ \t]*\n[ \t>]*|[ \t]*)"
_INLINE_LINK_RE = re.compile(
    r"(?<!!)\[(?P<label>" + _LABEL + r")\]\("
    + _LINK_GAP + r"(?:<(?P<angle>[^>\n]+)>|(?P<bare>[^\s()\n]+(?:\([^\s()\n]*\)[^\s()\n]*)*))"
    r"(?:(?=\s)" + _LINK_GAP + r"(?:\"[^\"]*\"|'[^']*'|\([^()\n]*\)))?" + _LINK_GAP + r"\)"
)
#: One whose address has a space in it, which Markdown reads as text: no page links it, and no check would hold its number
_SPACED_LINK_RE = re.compile(r"(?<!!)\[(?P<label>" + _LABEL + r")\]\([ \t]*(?P<href>cb:[^\s()<>\"']+(?:[ \t]+[^\s()<>\"']+)+)[ \t]*\)")
_AUTOLINK_RE = re.compile(r"<(?P<href>cb:[^<>\s\n]+)>")
_REF_DEF_RE = re.compile(
    r"^[ \t]{0,3}\[(?P<id>[^\]\n]+)\]:" + _LINK_GAP + r"(?:<(?P<angle>[^>\n]+)>|(?P<bare>[^\s\n]+))",
    re.M,
)
_REF_USE_RE = re.compile(
    r"(?<!!)\[(?P<label>" + _LABEL + r")\]\[(?P<id>[^\]\n]*)\]"
)
#: An HTML anchor, <a href="...">text</a>: the tag that opens it, whose attributes may hold a quoted >, and the one that closes it
_HTML_ANCHOR_RE = re.compile(r"(?<!\\)<a(?=[\s>])(?P<attrs>(?:[^<>\"']|\"[^\"]*\"|'[^']*')*)>", re.I)
_HTML_ANCHOR_END_RE = re.compile(r"</a\s*>", re.I)
_HREF_ATTR_RE = re.compile(r"""(?:^|\s)href\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s"'=<>`]+))""", re.I)
#: The tags that change how a number looks and not what it says: <b>4.26%</b> is read as 4.26%
_HTML_MARKS_RE = re.compile(r"</?(?:b|strong|i|em|u|code|span|mark|small|tt|font)(?:\s[^<>]*)?>", re.I)
#: A shortcut reference, [id] alone, whose definition [id]: ... is elsewhere
_REF_SHORTCUT_RE = re.compile(r"(?<![!\]\\])\[(?P<label>(?:\\.|[^\[\]\\\n])+)\](?![\[(:])")


class CrosslinkError(ValueError):
    """Raised when a ``cb:`` link syntax or query parameter is invalid."""


@dataclass(frozen=True)
class ProseLink:
    """One extracted ``cb:`` or local claim ``#key`` link from Markdown prose."""

    label: str
    raw_href: str
    ref_text: str
    ref: Optional[AssetRef]
    query: dict[str, str]
    line: int
    start: int
    end: int
    href_start: int
    href_end: int
    is_local_shorthand: bool = False
    style: str = "inline"  # "inline" | "reference" | "autolink" | "html"
    error: Optional[str] = None
    #: An HTML anchor as the text has it, ``<a href="#ten_year">4.26%</a>`` ("" for every other link)
    written: str = ""
    #: Where the label is in the Markdown it was read from (-1 for ``<cb:...>``, whose label is its address)
    label_start: int = -1
    label_end: int = -1
    #: For ``[label]`` and ``[label][]``, whose label is also the name of their definition ``[label]: ...``:
    #: where that name is in the definition (-1 for every other link)
    id_start: int = -1
    id_end: int = -1


@dataclass(frozen=True)
class ProseEmbed:
    """One ``![Caption](cb:...)`` live embed found in Markdown prose."""

    caption: str
    raw_href: str
    ref_text: str
    ref: Optional[AssetRef]
    query: dict[str, str]
    line: int
    is_block: bool = True
    error: Optional[str] = None
    #: Where ``![caption](...)`` is in the Markdown it was read from (-1 when not found), and the
    #: Markdown before it on its line (a list's marker, a quote's ``>``), which a block put there continues:
    #: of a block only, since only a block is put on lines of its own ("" for a picture in a sentence)
    start: int = -1
    end: int = -1
    prefix: str = ""
    #: ``inline`` for ``![caption](cb:...)``; ``reference`` for ``![caption][id]`` with ``[id]: cb:...``, which is never drawn
    style: str = "inline"


def _filled(text: str, fill: str) -> str:
    """*text* with every character but its line breaks replaced by *fill*."""
    return re.sub(r"[^\r\n]", fill, text)


def _blank_preserving_newlines(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


_FENCE_CLOSE_RE = re.compile(r"^[ \t]*(`+|~+|:+)[ \t]*\Z")


class _FirstAtLeast:
    """The first of a list of numbers, from a place on, that is at least a given one.

    A tree of maxima over the list answers each question in a number of steps that
    grows with the logarithm of its length, never with how far the answer is.
    """

    def __init__(self, values: list[int]):
        size = 1
        while size < max(len(values), 1):
            size *= 2
        self.size = size
        self.tree = [0] * (2 * size)
        self.tree[size:size + len(values)] = values
        for node in range(size - 1, 0, -1):
            self.tree[node] = max(self.tree[2 * node], self.tree[2 * node + 1])

    def find(self, start: int, least: int) -> int:
        """The first place >= *start* holding a number >= *least*, or -1."""
        tree, size = self.tree, self.size
        if start >= size:
            return -1
        node = start + size
        if tree[node] >= least:
            return start
        # climb while the subtrees to the right of the path cannot hold the answer
        while True:
            if node & 1 == 0 and tree[node + 1] >= least:
                node += 1
                break
            node //= 2
            if node <= 1:
                return -1
        # come down to the leftmost leaf that holds it
        while node < size:
            node *= 2
            if tree[node] < least:
                node += 1
        return node - size


#: The opening line of a directive that has a title or a caption with a link in it: ```{table} Peak: [4.26%](cb:claim/fit#peak)
_DIRECTIVE_TITLE_RE = re.compile(r"^[ \t]*(?:`{3,}|:{3,})[ \t]*\{(?!\.)[^}\s]+\}[ \t]*(?=.*(?:\]\(|\]\[|<))(?=\S)")


def _blank_fences(text: str, fill: str = " ") -> str:
    """Blank code/math fenced blocks while preserving the bodies of non-code MyST directives and of Quarto's divs.

    A directive's body is read as the text around it is, nested fences in
    it included. That is done with a list of the stretches still to read,
    never by recursion, which ~1000 nested ``:::{note}`` lines took past
    Python's limit. The closing fence of each opening one is the first line
    after it, of the same character and at least as long, that can close a
    fence: looked up in a tree of maxima over those lines, so that no
    reading, however many fences are left open or never closed, costs more
    than a logarithm per line.
    """
    from bisect import bisect_left

    lines = text.splitlines(keepends=True)
    n = len(lines)
    blank = [False] * n
    titles: dict[int, int] = {}  # where the title of a directive starts, on the line that opens it
    # The lines that can close a fence, by its character: (index, how many)
    closers: dict[str, tuple[list[int], list[int]]] = {}
    for k, raw_line in enumerate(lines):
        c = _FENCE_CLOSE_RE.match(raw_line.rstrip("\r\n"))
        if c:
            at, counts = closers.setdefault(c.group(1)[0], ([], []))
            at.append(k)
            counts.append(len(c.group(1)))
    trees = {char: _FirstAtLeast(counts) for char, (_at, counts) in closers.items()}

    def closing(fence_char: str, fence_len: int, after: int, stop: int) -> int:
        if fence_char not in closers:
            return stop
        at = closers[fence_char][0]
        pos = trees[fence_char].find(bisect_left(at, after), fence_len)
        if pos < 0 or pos >= len(at) or at[pos] >= stop:
            return stop
        return at[pos]

    todo = [(0, n)]
    while todo:
        i, stop = todo.pop()
        while i < stop:
            m = _FENCE_OPEN_RE.match(lines[i].rstrip("\r\n"))
            if not m:
                i += 1
                continue
            info = m.group(3).strip()
            j = closing(m.group(2)[0], len(m.group(2)), i + 1, stop)
            has_close = j < stop
            end_idx = j + 1 if has_close else stop
            # A fence of colons is never code, whatever is in its braces: ::: {.callout-note title="Rates"}, ::: warning.
            # One of backquotes is code unless it names a directive, and {.python} is a class
            colons = m.group(2)[0] == ":"
            dir_match = re.match(r"^\{([^}\s]+)" if colons else r"^\{(?!\.)([^}\s]+)\}", info)
            name = dir_match.group(1).lower() if dir_match else ""
            if (colons or dir_match) and name not in _SKIP_DIRECTIVES and (colons or name not in _CODE_CELLS):
                # Keep opening/closing fence lines blanked (so markdown-it parses inner prose),
                # and read the body as any text, its own code fences blanked
                blank[i] = True
                title = _DIRECTIVE_TITLE_RE.match(lines[i])
                if title:
                    blank[i], titles[i] = False, title.end()  # a page shows it, with its links
                if has_close:
                    blank[j] = True
                todo.append((i + 1, j))
            else:
                for k in range(i, end_idx):
                    blank[k] = True
            i = end_idx
    for k, start in titles.items():
        lines[k] = fill * start + lines[k][start:]
    return "".join(_blank_preserving_newlines(line) if blank[k] else line for k, line in enumerate(lines))


def _on_its_own_lines(found: "re.Match") -> bool:
    """Whether display math is alone on its lines, with no line of text just above that it would go on."""
    text = found.string
    line = text.rfind("\n", 0, found.start()) + 1
    if line and text[text.rfind("\n", 0, line - 1) + 1:line].strip():
        return False
    before = text[line:found.start()]
    end = text.find("\n", found.end())
    return not before.strip() and not text[found.end():len(text) if end == -1 else end].strip()


def _begins_a_line_of_text(comment: "re.Match") -> bool:
    """Whether a comment on one line is the first thing on it, with text after it: MkDocs shows that text as any other."""
    text = comment.string
    end = text.find("\n", comment.end())
    return (
        "\n" not in comment.group(0)
        and not text[text.rfind("\n", 0, comment.start()) + 1:comment.start()].strip()
        and bool(text[comment.end():len(text) if end == -1 else end].strip())
    )


def blank_non_prose(markdown: str, *, fill: str = " ") -> str:
    """Return a same-length string with comments, code, and math blanked out.

    Newlines are preserved so character offsets and 1-based line numbers match
    the original *markdown* verbatim.

    :param fill: What code spans and math become. A Markdown parser is given
        :data:`_AS_TEXT`: a line that begins with a code span would, as spaces, begin
        with four or more of them, which is a code block, and its links none.
        Fences are always spaces, and so is a comment, but one that a line of text begins with.
    """
    s = _blank_fences(markdown, fill)
    s = _COMMENT_OR_CODE_RE.sub(
        lambda m: _filled(m.group(0), " " if m.group(0).startswith("<!--") and not _begins_a_line_of_text(m) else fill), s
    )
    # Display math on lines of its own, and in no paragraph, is a block, as a fence is; else it is part of the text
    s = _DISPLAY_MATH_RE.sub(lambda m: _filled(m.group(0), " " if _on_its_own_lines(m) else fill), s)
    s = _INLINE_MATH_RE.sub(lambda m: _filled(m.group(0), fill), s)
    return s


#: What a code span or math is to the Markdown parser: a character of no meaning, and no space, so that the
#: text it is in stays text (one of Unicode's private characters, which no prose has)
_AS_TEXT = "\ue000"


def _parse_query(query_str: str, raw_href: str) -> dict[str, str]:
    """Parse ``k=v&k2=v2`` link query modifiers, rejecting unknown or malformed keys."""
    if not query_str:
        return {}
    result: dict[str, str] = {}
    for pair in query_str.split("&"):
        if not pair:
            continue
        if "=" not in pair:
            raise CrosslinkError(
                f"Malformed query segment {pair!r} in link {raw_href!r}; expected 'key=value'."
            )
        k, v = pair.split("=", 1)
        k = unquote(k.strip())
        v = unquote(v.strip())
        if k not in ALLOWED_QUERY_KEYS:
            raise CrosslinkError(
                f"Unknown query parameter {k!r} in link {raw_href!r}. "
                f"Allowed parameters: {', '.join(sorted(ALLOWED_QUERY_KEYS))}."
            )
        if not v:
            raise CrosslinkError(f"Empty value for query parameter {k!r} in link {raw_href!r}.")
        if k in result:
            raise CrosslinkError(f"Duplicate query parameter {k!r} in link {raw_href!r}.")
        result[k] = v
    return result


def parse_cb_href(
    href: str, *, owner_claim: Optional[str] = None, require_kind: bool = True
) -> Optional[tuple[AssetRef, dict[str, str], str, bool]]:
    """Parse a ``cb:<ref>[?<query>]`` (or claim-local ``#<part>[?<query>]``) href.

    Returns ``(AssetRef, query_dict, ref_text, is_local_shorthand)`` or ``None``
    if *href* is not a ChartBook cross-link.

    :raises CrosslinkError: If *href* starts with ``cb:`` (or ``#`` inside a
        claim body) and its reference or query syntax is invalid.
    """
    raw = html.unescape(href).strip()
    is_local_shorthand = False

    if raw.startswith(CB_SCHEME):
        body = raw[len(CB_SCHEME):]
    elif owner_claim is not None and raw.startswith("#"):
        is_local_shorthand = True
        body = f"claim/{owner_claim}{raw}"
    else:
        return None

    ref_text, has_q, query_str = body.partition("?")
    ref_text = ref_text.strip()
    if not ref_text:
        raise CrosslinkError(f"Empty reference in link {href!r}.")
    query = _parse_query(query_str, href) if has_q else {}
    try:
        ref = parse_asset_ref(ref_text, require_kind=require_kind and not is_local_shorthand)
    except ValueError as err:
        raise CrosslinkError(f"Invalid reference in link {href!r}: {err}") from err
    return ref, query, ref_text, is_local_shorthand


def text_shown(label: str) -> str:
    """A link's label as its reader sees it: ``**5.02%**``, ``*5.02%*`` and a code span are ``5.02%``.

    One with a picture or HTML in it is given as it is written, since what
    a reader sees of it (``<del>5.01</del>``) is not its text.
    """
    if not re.search(r"[*_`\\&]", label):
        return label
    tokens = [inline for block in MarkdownIt("commonmark").parseInline(label) for inline in block.children or ()]
    if any(tok.type not in ("text", "code_inline", "softbreak", "hardbreak", "em_open", "em_close", "strong_open", "strong_close") for tok in tokens):
        return label
    return "".join(" " if tok.type.endswith("break") else tok.content for tok in tokens)


def text_of(link: Union["ProseLink", "NearLink"]) -> str:
    """The text of *link* as its reader sees it: :func:`text_shown` of a Markdown link's label, and of an HTML anchor its text without the marks.

    ``<a href="#k"><b>4.26%</b></a>`` and ``<a href="#k">4.26&#37;</a>`` show
    ``4.26%``. One with any other HTML in it is given as it is written, as
    a Markdown link's is.
    """
    if link.style != "html":
        return text_shown(link.label)
    # Markdown is read within an anchor too: <a href="#k">**4.26%**</a>
    return " ".join(html.unescape(text_shown(_HTML_MARKS_RE.sub("", link.label))).split())


def as_written(link: Union["ProseLink", "NearLink"]) -> str:
    """*link* as the text has it, for a message, on one line: ``[4.26%](#ten_year)``, or the HTML anchor."""
    return re.sub(r"\s*\n\s*", " ", link.written or f"[{link.label}]({link.raw_href})")


#: A backslash before a sign of punctuation, which Markdown takes for the sign alone
_ESCAPED_RE = re.compile(r"\\([!-/:-@\[-`{-~])")


def _as_markdown_reads(href: str) -> str:
    r"""The address of a link as Markdown reads it: ``#ten\_year`` and ``\#ten_year`` are ``#ten_year``.

    A backslash before a sign of punctuation is no part of an address, and
    a page links where the address then leads. So it is read without them
    here too: a link that a reader sees is one that the check holds.
    """
    return _ESCAPED_RE.sub(r"\1", href) if "\\" in href else href


def _is_cb_or_local(href: str, owner_claim: Optional[str]) -> bool:
    raw = html.unescape(href).strip()
    if raw.startswith(CB_SCHEME):
        return True
    if owner_claim is not None and raw.startswith("#") and len(raw) > 1:
        return True
    return False


@functools.lru_cache(maxsize=4)
def _line_ends(text: str) -> tuple[int, ...]:
    """The place after each line end of *text*, of the last few texts asked about."""
    return tuple(m.end() for m in re.finditer("\n", text))


def line_number(text: str, offset: int) -> int:
    """The line of *text*, from 1, that *offset* is on. The line ends are found once for all that is asked of one text: counted for each link, a page of twice as many took four times as long."""
    return bisect_right(_line_ends(text), offset) + 1


#: Addresses of the web and of mail, which no pipeline is named as: ``mailto:claim/x`` is no reference
_URL_SCHEMES = frozenset({"http", "https", "mailto", "ftp", "ftps", "sftp", "ssh", "git", "tel", "sms", "data", "javascript", "doi", "urn", "news", "irc"})
#: A key of a claim written with no ``#``: ``year_ago``, ``ols/beta``, with or without ``?tol=``
_BARE_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*(?:/[A-Za-z0-9_\-]+)*(?:\?[^\s]*)?")


@dataclass(frozen=True)
class NearLink:
    """A Markdown link that is no ``cb:`` link, and whose address reads as one that was meant.

    ``shape`` says how: ``"ref"`` is a reference with its kind and no
    ``cb:`` (``claim/growth#latest``, ``rates:claim/curve#ten_year``);
    ``"anchor"`` is ``#key`` outside a claim's body, where it is an anchor of
    the page and no key; ``"word"`` is a bare word in a claim's body, where a
    key takes ``#`` (``year_ago``). Whether it is a file that is there, a
    heading of the page or a key of the claim is for the check to say.
    """

    label: str
    raw_href: str
    line: int
    shape: str
    style: str = "inline"  # "inline" | "html"
    #: An HTML anchor as the text has it ("" for a Markdown link)
    written: str = ""


def _shape_of_near_link(href: str, owner_claim: Optional[str]) -> Optional[str]:
    raw = html.unescape(href).strip()
    if not raw or raw.startswith(CB_SCHEME) or "://" in raw:
        return None
    if raw.startswith("#"):
        return "anchor" if owner_claim is None and len(raw) > 1 else None
    ref_text = raw.partition("?")[0]
    if ref_text.partition(":")[0].lower() not in _URL_SCHEMES and "/" in ref_text:
        try:
            ref = parse_asset_ref(ref_text, require_kind=True)
        except ValueError:
            ref = None
        # With its kind written: a bare `growth` is a dataframe to a reference, and a word to a reader
        if ref is not None and re.match(rf"(?:[^:#]*:)?{re.escape(ref.kind)}/", ref_text):
            return "ref"
    if owner_claim is not None and _BARE_KEY_RE.fullmatch(raw):
        return "word"
    return None


def near_links(markdown: str, *, owner_claim: Optional[str] = None) -> list[NearLink]:
    """The links of *markdown*, inline ones and HTML anchors, that are no ``cb:`` links and read as if one was meant (:class:`NearLink`).

    Read as :func:`extract_links` reads: nothing in a comment, in code or in
    math, and only what a Markdown parser takes for a link.
    """
    if not markdown or ("](" not in markdown and "<a" not in markdown.lower()):
        return []
    blanked = blank_non_prose(markdown)
    links = [
        (found.start, NearLink(label=markdown[found.label_start : found.label_end], raw_href=found.raw_href,
                               line=line_number(markdown, found.start), shape=shape, style="html", written=markdown[found.start : found.end]))
        for found in _anchors_in_html(markdown, blanked)
        if (shape := _shape_of_near_link(found.raw_href, owner_claim)) is not None
    ]
    inline = []
    for m in _INLINE_LINK_RE.finditer(blanked):
        raw_href = _as_markdown_reads((m.group("angle") or m.group("bare") or "").strip())
        shape = _shape_of_near_link(raw_href, owner_claim)
        if shape is not None:
            inline.append((m, raw_href, shape))
    ast_hrefs = _ast_verified_hrefs(blank_non_prose(markdown, fill=_AS_TEXT)) if inline else set()
    for m, raw_href, shape in inline:
        if html.unescape(raw_href).strip() not in ast_hrefs and raw_href not in ast_hrefs:
            continue
        label = re.sub(r"\\([\[\]\\])", r"\1", markdown[m.start("label") : m.end("label")])
        links.append((m.start(), NearLink(label=label, raw_href=raw_href, line=line_number(markdown, m.start()), shape=shape)))
    return [link for _at, link in sorted(links, key=lambda one: one[0])]


#: ``{ten_year}`` or ``{ten_year:.2f}``, as Python's own format has it, and not an attribute ([x]{.red}) or a braced word of LaTeX (x^{low}, \\bf{low})
_KEY_IN_BRACES_RE = re.compile(r"(?<![\\\]{$^\w])\{(?P<key>[A-Za-z_][A-Za-z0-9._-]*)(?:![rsa])?(?::[^{}\s`]*)?\}(?!\})")
#: A formula of LaTeX with no dollars around it, which a page draws
_ENVIRONMENT_RE = re.compile(r"\\begin\{(?P<name>[A-Za-z]+\*?)\}.*?\\end\{(?P=name)\}", re.S)


def keys_in_braces(markdown: str) -> list[tuple[int, str]]:
    """The words in braces of *markdown*, each with its line: in a claim's body, one that is a key of it was meant to become the value.

    Not one that is part of something else: a MyST role (``{term}``), code by its indent, a formula, the address of a
    page or a query (https://example.com/{date}.csv).
    """
    if not markdown or "{" not in markdown:
        return []
    blanked = _ENVIRONMENT_RE.sub(lambda m: _filled(m.group(0), " "), blank_non_prose(markdown))
    found = list(_KEY_IN_BRACES_RE.finditer(blanked))
    if not found:
        return []
    code = {line for block in MarkdownIt("commonmark").parse(markdown) if block.type == "code_block" and block.map for line in range(block.map[0] + 1, block.map[1] + 1)}
    keys = []
    for m in found:
        line = line_number(markdown, m.start())
        # A code span is blanked by now: whether one is right before or after the braces is asked of the text itself
        beside_code = "`" in (markdown[m.start() - 1 : m.start()], markdown[m.end() : m.end() + 1])
        word = blanked[blanked.rfind("\n", 0, m.start()) + 1 : m.start() + 1].split()[-1]
        if line not in code and not beside_code and "://" not in word:
            keys.append((line, m["key"]))
    return keys


_HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(?P<text>.*?)[ \t#]*$", re.M)
_SETEXT_RE = re.compile(r"^(?P<text>[^\n]+)\n[ \t]{0,3}(?:=+|-+)[ \t]*$", re.M)
_ANCHOR_RE = re.compile(r"""\b(?:id|name)\s*=\s*["']?(?P<a>[^"'\s>]+)|^\((?P<b>[^()\n]+)\)=[ \t]*$|\{#(?P<c>[^}\s]+)""", re.M)


def _as_anchor(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def anchors_of(markdown: str) -> set[str]:
    """What ``#name`` can lead to on a page: its headings, the targets and ids written in it. Each without case or punctuation."""
    heads = [m.group("text") for m in _HEADING_RE.finditer(markdown)] + [m.group("text") for m in _SETEXT_RE.finditer(markdown)]
    named = [m.group("a") or m.group("b") or m.group("c") for m in _ANCHOR_RE.finditer(markdown)]
    return {_as_anchor(re.sub(r"\{#[^}]*\}", "", one)) for one in heads} | {_as_anchor(one) for one in named}


def is_anchor(fragment: str, anchors: set[str]) -> bool:
    """Whether ``#fragment`` is one of *anchors* (:func:`anchors_of`): ``#growth``, and ``#growth-1`` of a second heading of that name."""
    name = unquote(fragment.lstrip("#").partition("?")[0])
    return _as_anchor(name) in anchors or _as_anchor(re.sub(r"-\d+\Z", "", name)) in anchors


@functools.lru_cache(maxsize=2048)
def _ast_verified_hrefs(blanked: str) -> frozenset[str]:
    """Use ``markdown-it-py`` (CommonMark + tables) to confirm genuine Markdown link hrefs.

    One command reads the same text several times (the check after a build,
    the hash of a claim, the audit), and parsing it is most of the time
    each takes: the answer for a text is kept.
    """
    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(blanked)
    found: set[str] = set()

    def walk(toks: list) -> None:
        for tok in toks:
            if tok.type == "link_open":
                href = tok.attrGet("href")
                if href:
                    found.add(html.unescape(href).strip())
                    # markdown-it percent-encodes what is not ASCII, and a space: compared as written too
                    found.add(unquote(html.unescape(href)).strip())
            if tok.children:
                walk(tok.children)

    walk(tokens)
    return frozenset(found)


def _ast_html(as_text: str) -> list[tuple[int, int, Optional[set[str]]]]:
    """Where a Markdown parser finds HTML in a text: the lines of each block that has some (from, up to), and the tags in its sentences.

    The tags are None for a block that is all HTML. No code is among them,
    indented or fenced, and no tag that a backslash makes text. No two
    blocks share a line but the cells of a table's row, which are one here.
    """
    found: dict[tuple[int, int], Optional[set[str]]] = {}
    for tok in MarkdownIt("commonmark").enable("table").parse(as_text):
        if tok.map is None:
            continue
        lines = (tok.map[0], tok.map[1])
        if tok.type == "html_block":
            found[lines] = None
        for child in tok.children or ():
            if child.type == "html_inline":
                tags = found.setdefault(lines, set())
                if tags is not None:
                    tags.add(child.content)
    return sorted(((first, after, tags) for (first, after), tags in found.items()), key=lambda one: one[:2])


@dataclass(frozen=True)
class _HtmlAnchor:
    """One HTML anchor of a text: its address, and where it, its address and what it shows are written."""

    raw_href: str
    start: int
    end: int
    href_start: int
    href_end: int
    label_start: int
    label_end: int


def _anchors_in_html(markdown: str, blanked: str) -> Iterator[_HtmlAnchor]:
    """Each HTML anchor of *markdown* that a reader can follow: none in code, in a comment or behind a backslash, where it is text.

    An anchor ends at its ``</a>``, or where the next one opens, as a
    browser reads it: an old ``<a name="top">`` that nothing closes does
    not hide the link after it.
    """
    opened = list(_HTML_ANCHOR_RE.finditer(blanked)) if "<a" in blanked.lower() else []
    if not any(_HREF_ATTR_RE.search(m.group("attrs")) for m in opened):
        return
    as_text = blank_non_prose(markdown, fill=_AS_TEXT)
    blocks = _ast_html(as_text)
    first_lines = [first for first, _after, _tags in blocks]
    line_starts = [0, *(m.end() for m in re.finditer("\n", as_text))]
    closed = [m.span() for m in _HTML_ANCHOR_END_RE.finditer(blanked)]
    close_starts = [start for start, _end in closed]
    for m, following in zip(opened, [*opened[1:], None]):
        attr = _HREF_ATTR_RE.search(m.group("attrs"))
        if attr is None:
            continue
        line = bisect_right(line_starts, m.start()) - 1
        k = bisect_right(first_lines, line) - 1
        if k < 0 or line >= blocks[k][1]:
            continue
        tags = blocks[k][2]
        if tags is not None and as_text[m.start() : m.end()] not in tags:
            continue
        at = bisect_right(close_starts, m.end() - 1)
        label_end, end = closed[at] if at < len(closed) else (len(blanked), len(blanked))
        if following is not None and following.start() < label_end:
            label_end = end = following.start()
        elif at == len(closed):
            continue  # nothing closes it: no text is known to be its own
        group, begin = str(attr.lastgroup), m.start("attrs")
        yield _HtmlAnchor(
            raw_href=html.unescape(attr.group(group)).strip(), start=m.start(), end=end,
            href_start=begin + attr.start(group), href_end=begin + attr.end(group), label_start=m.end(), label_end=label_end,
        )


def _html_links(markdown: str, blanked: str, owner_claim: Optional[str], require_kind: bool) -> list[ProseLink]:
    """The HTML anchors whose address is a ``cb:`` link (or ``#key`` in a claim's own text), each as the Markdown link of that address and text."""
    links = []
    for found in _anchors_in_html(markdown, blanked):
        raw_href = found.raw_href
        if not _is_cb_or_local(raw_href, owner_claim):
            continue
        common: dict[str, Any] = dict(
            label=markdown[found.label_start : found.label_end], raw_href=raw_href, line=line_number(markdown, found.start),
            start=found.start, end=found.end, href_start=found.href_start, href_end=found.href_end,
            style="html", written=markdown[found.start : found.end], label_start=found.label_start, label_end=found.label_end,
        )
        try:
            parsed = parse_cb_href(raw_href, owner_claim=owner_claim, require_kind=require_kind)
            assert parsed is not None
            ref, query, ref_text, is_local = parsed
            links.append(ProseLink(ref_text=ref_text, ref=ref, query=query, is_local_shorthand=is_local, **common))
        except CrosslinkError as err:
            links.append(ProseLink(ref_text="", ref=None, query={}, is_local_shorthand=raw_href.startswith("#"), error=str(err), **common))
    return links


def conflict_mark(text: str, *, markdown: bool = True) -> Optional[int]:
    """The line of the first mark that git left in a text where it could not join two changes; None where it has none.

    All three marks have to be there, each at the start of a line and in
    git's order. In Markdown those of a code block are a text about git.
    """
    if "<<<<<<< " not in text or ">>>>>>> " not in text:
        return None
    first, joined = None, False
    for number, line in enumerate((blank_non_prose(text) if markdown else text).split("\n"), start=1):
        if line.startswith("<<<<<<< "):
            first, joined = number, False
        elif first is not None and line.rstrip() == "=======":
            joined = True
        elif joined and line.startswith(">>>>>>> "):
            return first
    return None


def extract_links(
    markdown: str, *, owner_claim: Optional[str] = None, require_kind: bool = True
) -> list[ProseLink]:
    """Extract all ``cb:`` links (and local ``#key`` links inside a claim body) from *markdown*.

    Skips HTML comments, code spans, code fences, ``$...$`` / ``$$...$$`` math,
    and ``{math}`` blocks, while descending into non-code MyST directive fences
    such as ``{note}``, ``{admonition}``, and ``{tip}``.

    An HTML anchor, ``<a href="cb:claim/x#k">4.26%</a>``, is read as the
    Markdown link of the same address and text (its ``style`` is ``"html"``).
    """
    if not markdown:
        return []
    blanked = blank_non_prose(markdown)
    # Fast path: skip markdown-it parse when neither cb: nor local # appears
    if CB_SCHEME not in blanked and (owner_claim is None or "#" not in blanked):
        return []

    ast_hrefs = _ast_verified_hrefs(blank_non_prose(markdown, fill=_AS_TEXT))
    # A Markdown link in an HTML anchor's text is read as a link of its own
    links: list[ProseLink] = _html_links(markdown, blanked, owner_claim, require_kind)

    # 1. Inline links: [label](href)
    for m in _INLINE_LINK_RE.finditer(blanked):
        raw_href = _as_markdown_reads((m.group("angle") or m.group("bare") or "").strip())
        if not _is_cb_or_local(raw_href, owner_claim):
            continue
        unescaped_href = html.unescape(raw_href).strip()
        if unescaped_href not in ast_hrefs and raw_href not in ast_hrefs:
            continue
        href_group = "angle" if m.group("angle") is not None else "bare"
        label = markdown[m.start("label") : m.end("label")]
        # Unescape backslash-escaped brackets/chars inside label
        label = re.sub(r"\\([\[\]\\])", r"\1", label)
        line = line_number(markdown, m.start())
        try:
            parsed = parse_cb_href(raw_href, owner_claim=owner_claim, require_kind=require_kind)
            assert parsed is not None
            ref, query, ref_text, is_local = parsed
            links.append(
                ProseLink(
                    label=label,
                    raw_href=raw_href,
                    ref_text=ref_text,
                    ref=ref,
                    query=query,
                    line=line,
                    start=m.start(),
                    end=m.end(),
                    href_start=m.start(href_group),
                    href_end=m.end(href_group),
                    is_local_shorthand=is_local,
                    style="inline",
                    label_start=m.start("label"),
                    label_end=m.end("label"),
                )
            )
        except CrosslinkError as err:
            links.append(
                ProseLink(
                    label=label,
                    raw_href=raw_href,
                    ref_text="",
                    ref=None,
                    query={},
                    line=line,
                    start=m.start(),
                    end=m.end(),
                    href_start=m.start(href_group),
                    href_end=m.end(href_group),
                    is_local_shorthand=raw_href.startswith("#"),
                    style="inline",
                    error=str(err),
                    label_start=m.start("label"),
                    label_end=m.end("label"),
                )
            )

    # Only where Markdown would read a link, were its spaces none: not in code that is indented, after a
    # backslash, or in HTML
    spaced = list(_SPACED_LINK_RE.finditer(blanked))
    would_be = _ast_verified_hrefs(_SPACED_LINK_RE.sub(
        lambda m: m[0][: m.start("href") - m.start()] + re.sub(r"[ \t]", "%20", m["href"]) + m[0][m.end("href") - m.start() :],
        blank_non_prose(markdown, fill=_AS_TEXT),
    )) if spaced else frozenset()
    for m in spaced:
        if html.unescape(m["href"]).replace("\t", " ") not in would_be:
            continue
        written = re.sub(r"\s+", " ", m["href"])
        address, _, name = written.partition("#")
        # Of a name alone, which ends where the limits begin: a caption is not to lose its spaces
        named, asked, limits = name.partition("?")
        said = (
            f" An address has - where a name has a space: {address}#{re.sub(' ', '-', named)}{asked}{limits}"
            if " " in named and not re.search(r"\s", address + limits) and not re.search("[\u201c\u201d\u2018\u2019]", named) else ""
        )
        links.append(ProseLink(
            label=m["label"], raw_href=written, ref_text="", ref=None, query={}, line=line_number(markdown, m.start()), start=m.start(), end=m.end(),
            href_start=m.start("href"), href_end=m.end("href"), is_local_shorthand=False, style="inline",
            error=f"{written!r} has a space in it, so it is no link, and nothing checks its number.{said}",
            label_start=m.start("label"), label_end=m.end("label"),
        ))

    # 2. Autolinks: <cb:...>, never the <cb:...> destination of an inline link found above, nor a
    # reference definition's, [id]: <cb:...>, which step 3 reads
    inline_spans = [(link.start, link.end) for link in links if link.style != "html"]
    inline_spans += [
        (m.start("angle") - 1, m.end("angle") + 1) for m in _REF_DEF_RE.finditer(blanked) if m.group("angle") is not None
    ]
    for m in _AUTOLINK_RE.finditer(blanked):
        if any(start <= m.start() < end for start, end in inline_spans):
            continue
        raw_href = m.group("href").strip()
        unescaped_href = html.unescape(raw_href).strip()
        if unescaped_href not in ast_hrefs and raw_href not in ast_hrefs:
            continue
        line = line_number(markdown, m.start())
        try:
            parsed = parse_cb_href(raw_href, owner_claim=owner_claim, require_kind=require_kind)
            assert parsed is not None
            ref, query, ref_text, is_local = parsed
            links.append(
                ProseLink(
                    label=raw_href,
                    raw_href=raw_href,
                    ref_text=ref_text,
                    ref=ref,
                    query=query,
                    line=line,
                    start=m.start(),
                    end=m.end(),
                    href_start=m.start("href"),
                    href_end=m.end("href"),
                    is_local_shorthand=is_local,
                    style="autolink",
                )
            )
        except CrosslinkError as err:
            links.append(
                ProseLink(
                    label=raw_href,
                    raw_href=raw_href,
                    ref_text="",
                    ref=None,
                    query={},
                    line=line,
                    start=m.start(),
                    end=m.end(),
                    href_start=m.start("href"),
                    href_end=m.end("href"),
                    is_local_shorthand=False,
                    style="autolink",
                    error=str(err),
                )
            )

    # 3. Reference-style definitions & uses: [label][id] + [id]: cb:...
    ref_defs: dict[str, tuple[str, int, int, tuple[int, int]]] = {}
    for m in _REF_DEF_RE.finditer(blanked):
        raw_href = _as_markdown_reads((m.group("angle") or m.group("bare") or "").strip())
        if not _is_cb_or_local(raw_href, owner_claim):
            continue
        href_group = "angle" if m.group("angle") is not None else "bare"
        key = m.group("id").strip().lower()
        ref_defs.setdefault(key, (raw_href, m.start(href_group), m.end(href_group), m.span("id")))

    if ref_defs:
        for m in [*_REF_USE_RE.finditer(blanked), *_REF_SHORTCUT_RE.finditer(blanked)]:
            label = markdown[m.start("label") : m.end("label")]
            given = m.group("id").strip() if "id" in m.re.groupindex else ""
            ref_id = (given or label.strip()).lower()
            if ref_id not in ref_defs:
                continue
            raw_href, hs, he, named_at = ref_defs[ref_id]
            line = line_number(markdown, m.start())
            # [label] and [label][] name their definition by their label: what is written there is the label again
            spans = {"label_start": m.start("label"), "label_end": m.end("label")}
            if not given:
                spans.update(id_start=named_at[0], id_end=named_at[1])
            try:
                parsed = parse_cb_href(raw_href, owner_claim=owner_claim, require_kind=require_kind)
                assert parsed is not None
                ref, query, ref_text, is_local = parsed
                links.append(
                    ProseLink(
                        label=label,
                        raw_href=raw_href,
                        ref_text=ref_text,
                        ref=ref,
                        query=query,
                        line=line,
                        start=m.start(),
                        end=m.end(),
                        href_start=hs,
                        href_end=he,
                        is_local_shorthand=is_local,
                        style="reference",
                        **spans,
                    )
                )
            except CrosslinkError as err:
                links.append(
                    ProseLink(
                        label=label,
                        raw_href=raw_href,
                        ref_text="",
                        ref=None,
                        query={},
                        line=line,
                        start=m.start(),
                        end=m.end(),
                        href_start=hs,
                        href_end=he,
                        is_local_shorthand=raw_href.startswith("#"),
                        style="reference",
                        error=str(err),
                        **spans,
                    )
                )

    links.sort(key=lambda item: (item.start, item.end))
    return links


def names_a_value(link: ProseLink) -> bool:
    """Whether *link* is to one value of a claim, a table or a chart: ``#key``, ``cb:claim/x#key``, ``cb:table/t#row/column``, ``cb:chart/c#line/date``."""
    return link.error is None and link.ref is not None and link.ref.kind in ("claim", "table", "chart") and link.ref.part is not None


def is_its_own_label(link: ProseLink) -> bool:
    """Whether *link* shows its address, as ``<cb:claim/fit#k10>`` does: the 10 in it is no value."""
    return link.label.strip() == link.raw_href


def is_a_number_of_no_key(link: ProseLink) -> bool:
    """Whether *link* shows a number and is to a whole claim or chart, ``[4.26%](cb:claim/curve)``: it looks checked, and is held to nothing."""
    if link.error is not None or link.ref is None or link.ref.kind not in ("claim", "chart") or link.ref.part is not None or is_its_own_label(link):
        return False
    return units.parse_prose_value(text_of(link)).kind == "numeric"


def label_is_checked(link: ProseLink) -> bool:
    """Whether ``chartbook run --check`` holds what *link* shows to the stored value it names.

    A link to one value whose text has a digit in it: a number, a date, a
    name such as ``AR(1)``. That text is the value, as it was when it was
    typed; the check refuses it when the stored value is another. Words
    alone (``[the slope](#slope)``) are held to nothing.
    """
    return names_a_value(link) and not is_its_own_label(link) and units.held_to_the_value(units.parse_prose_value(text_of(link)))


def without_checked_text(markdown: str, *, owner_claim: Optional[str] = None) -> str:
    """*markdown* with the text of each checked link left out: ``[4.26%](#ten_year)`` is ``[](#ten_year)``.

    What a review of a definition covers (:func:`chartbook.hashing.definition_reviewed`):
    the words and where each number comes from, never the number as it
    was typed, which ``chartbook run --check`` holds to the stored value
    (:func:`label_is_checked`) and which is typed again when the data is
    refreshed. Every other link keeps its text, and so does everything
    that is no link.
    """
    cuts: set[tuple[int, int]] = set()
    for link in extract_links(markdown, owner_claim=owner_claim) if markdown else ():
        if label_is_checked(link) and link.label_start >= 0:
            cuts.add((link.label_start, link.label_end))
            if link.id_start >= 0:
                cuts.add((link.id_start, link.id_end))
    kept, at = [], 0
    for start, end in sorted(cuts):  # one inside another (a link in a label) is cut once
        kept.append(markdown[at:max(at, start)])
        at = max(at, end)
    return "".join(kept) + markdown[at:]


#: A picture, ``![caption](address)`` or ``![caption][id]``
_PICTURE_RE = re.compile(r"!\[(?P<caption>" + _LABEL + r")\](?:\([^()\n]*(?:\([^()\n]*\)[^()\n]*)*\)|\[[^\]\n]*\])")
#: An address written out, a tag of HTML, and a line that sets an option of a directive (``:width: 80%``)
_ADDRESS_RE = re.compile(r"(?:https?|ftp)://[^\s<>\]]+|\bwww\.[^\s<>\]]+|<[A-Za-z/!][^<>\n]*>")
_OPTION_LINE_RE = re.compile(r"^[ \t]*:[A-Za-z][\w-]*:[^\n]*$", re.M)


def prose_alone(markdown: str) -> str:
    """*markdown*, as long as it was and with its lines where they were, with all but its words blanked.

    Code, comments and mathematics go, as for every reading of a page
    (:func:`blank_non_prose`), and with them every link, its text and its
    address, the address of a picture, the definition of a reference, an
    address written out, a tag of HTML and a directive's options. What is
    left is what a person typed as a title, a sentence, a caption or a cell
    of a table: a number in it is in no link.
    """
    text = blank_non_prose(markdown)
    # An HTML link goes whole, as a Markdown one does; the text keeps its length
    for anchor in _anchors_in_html(markdown, text):
        text = text[: anchor.start] + _filled(text[anchor.start : anchor.end], " ") + text[anchor.end :]
    names = {found.group("id").strip().lower() for found in _REF_DEF_RE.finditer(text) if not found.group("id").startswith("^")}
    text = _REF_DEF_RE.sub(lambda found: found.group(0) if found.group("id").startswith("^") else _filled(found.group(0), " "), text)
    text = _PICTURE_RE.sub(lambda found: "  " + found["caption"] + _filled(found.group(0)[2 + len(found["caption"]):], " "), text)
    for pattern in (_INLINE_LINK_RE, _REF_USE_RE, _ADDRESS_RE, _OPTION_LINE_RE):
        text = pattern.sub(lambda found: _filled(found.group(0), " "), text)
    if names:  # [label] alone, whose definition is elsewhere on the page
        text = _REF_SHORTCUT_RE.sub(lambda found: _filled(found.group(0), " ") if found.group("label").strip().lower() in names else found.group(0), text)
    return text


def _tracked_image(state, silent: bool) -> bool:
    """markdown-it's own image rule, noting on each image token where in its inline text it was written."""
    from markdown_it.rules_inline.image import image

    begin = state.pos
    if not image(state, silent):
        return False
    if not silent and state.tokens and state.tokens[-1].type == "image":
        state.tokens[-1].meta["cb_span"] = (begin, state.pos)
    return True


def _embed_parser() -> MarkdownIt:
    md = MarkdownIt("commonmark").enable("table")
    md.inline.ruler.at("image", _tracked_image)
    return md


def _escaped(text: str, at: int) -> bool:
    """Whether the character at *at* follows an odd number of backslashes (``\\![a](...)`` is no picture)."""
    run = 0
    while at - run - 1 >= 0 and text[at - run - 1] == "\\":
        run += 1
    return run % 2 == 1


def _find_in_source(text: str, written: str, lo: int, hi: int) -> tuple[int, int]:
    """Where *written* (a picture as its inline text has it) is in ``text[lo:hi]``, not escaped: its lines may be split by a quote's ``>``.

    The fallback for an inline text whose lines are not the source's own
    (a heading's, a table cell's): a paragraph's are mapped exactly (:func:`_line_map`).
    """
    if "\n" in written:
        pattern = re.compile(r"\n[ \t>]*".join(re.escape(part.strip(" \t")) for part in written.split("\n")))
        for m in pattern.finditer(text, lo, hi):
            if not _escaped(text, m.start()):
                return m.start(), m.end()
        return -1, -1
    at = text.find(written, lo, hi)
    while at >= 0:
        if not _escaped(text, at):
            return at, at + len(written)
        at = text.find(written, at + 1, hi)
    return -1, -1


def _normalized(text: str) -> tuple[str, Optional[list[int]]]:
    """*text* with each line break (``\\r\\n``, ``\\r``) a ``\\n``, as markdown-it reads it, and where each of its characters is in *text*.

    The map is None when *text* has no ``\\r``: the positions are the same.
    """
    if "\r" not in text:
        return text, None
    out: list[str] = []
    where: list[int] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\r":
            out.append("\n")
            where.append(i)
            i += 2 if i + 1 < n and text[i + 1] == "\n" else 1
            continue
        out.append(ch)
        where.append(i)
        i += 1
    where.append(n)
    return "".join(out), where


def _line_map(content: str, first_line: int, norm: str, line_starts: list[int]) -> Optional[list[tuple[int, int]]]:
    """For each line of a paragraph's inline *content*: where it begins in *content* and in *norm*.

    markdown-it gives a paragraph its source lines from *first_line* on,
    each cut of its container's prefix (a list's indent, a quote's ``>``)
    and the whole stripped: each line is the end of its source line (the
    last, before its trailing spaces). None when the lines do not line up
    (a heading's or a table cell's text): then a picture is searched for.
    """
    lines = content.split("\n")
    if first_line + len(lines) > len(line_starts):
        return None
    out: list[tuple[int, int]] = []
    at = 0
    for i, part in enumerate(lines):
        begin = line_starts[first_line + i]
        eol = line_starts[first_line + i + 1] - 1 if first_line + i + 1 < len(line_starts) else len(norm)
        source = norm[begin:eol]
        for end in (eol, begin + len(source.rstrip())):
            x = end - len(part)
            if x >= begin and norm[x:end] == part:
                break
        else:
            return None
        out.append((at, x))
        at += len(part) + 1
    return out


def extract_embeds(
    markdown: str, *, require_kind: bool = True
) -> list[ProseEmbed]:
    """Extract ``![Caption](cb:...)`` embeds using ``markdown-it-py`` image tokens.

    The one reading of an embed that ``chartbook run --check``, the React shell
    (:func:`build_react_cb_embeds`) and the Sphinx/MkDocs pages
    (:func:`rewrite_embeds`) share. Skips HTML comments, code spans, code
    fences, indented code and math blocks while descending into non-code MyST
    directives (including ``:::`` colon fences). A picture is a block
    (``is_block=True``) when it is the only thing in its paragraph, wherever
    the paragraph is (after a heading, in a list item or a quote); one in
    text, a heading, a table or a link is not. A reference-style picture
    (``![Caption][id]`` with ``[id]: cb:...``) is never a block: it is a link.
    Each embed says where it was written (``start``/``end``), so a writer
    can put something else in its place.
    """
    if not markdown:
        return []
    blanked = blank_non_prose(markdown, fill=_AS_TEXT)
    if CB_SCHEME not in blanked:
        return []
    # markdown-it reads each line break as a \n: positions are found in that text, then given in *markdown*'s
    norm, where_in = _normalized(blanked)
    tokens = _embed_parser().parse(norm)
    line_starts = [0]
    for m in re.finditer("\n", norm):
        line_starts.append(m.end())
    embeds: list[ProseEmbed] = []
    # where the last picture searched for on a line ended: the cells of a table row are inline texts of one line
    searched_to: dict[int, int] = {}

    def _offset(line: int) -> int:
        return line_starts[line] if line < len(line_starts) else len(norm)

    def _source(at: int) -> int:
        return at if where_in is None or at < 0 else where_in[at]

    def _collect_from_inline(tok, *, standalone_para: bool) -> None:
        children = tok.children or []
        meaningful = [
            c for c in children
            if not (c.type in ("softbreak", "hardbreak") or (c.type == "text" and not c.content.strip()))
        ]
        line = (tok.map[0] + 1) if tok.map else 1
        lo = _offset(tok.map[0]) if tok.map else 0
        hi = _offset(tok.map[1]) if tok.map else len(norm)
        lines = _line_map(tok.content, tok.map[0], norm, line_starts) if tok.map else None
        line_at = [c for c, _ in lines] if lines else []

        def _mapped(at: int) -> int:
            """Where *at* (in the inline text) is in *norm*, by its line."""
            k = bisect_right(line_at, at) - 1
            return lines[k][1] + at - lines[k][0]

        cursor = searched_to.get(lo, lo)
        tok_line = line
        for child in children:
            if child.type != "image":
                continue
            line = tok_line
            src = child.attrs.get("src", "") if child.attrs else ""
            if not html.unescape(src).strip().startswith(CB_SCHEME):
                continue
            caption = (child.content or "").replace(_AS_TEXT, " ")
            span = child.meta.get("cb_span")
            written = tok.content[span[0]:span[1]] if span else ""
            style = "inline" if written.endswith(")") else "reference"
            start, end = -1, -1
            if written and lines:
                start, end = _mapped(span[0]), _mapped(span[1] - 1) + 1
                if "\n" not in written and norm[start:end] != written:
                    start, end = -1, -1
            if start < 0 and written:
                start, end = _find_in_source(norm, written, cursor, hi)
                if start >= 0:
                    searched_to[lo] = end
            prefix = ""
            is_block = standalone_para and len(meaningful) == 1 and meaningful[0] is child and style == "inline"
            if start >= 0:
                cursor = end
                k = bisect_right(line_starts, start) - 1
                line = k + 1
                if is_block:
                    # Only a block's: a picture alone in its paragraph, one to a line. Worked out for each
                    # picture, the text before it was read again for each: quadratic on a line of many
                    prefix = "".join(c if c in ">\t" else " " for c in norm[line_starts[k]:start])
            start, end = _source(start), _source(end)
            where = {"start": start, "end": end, "prefix": prefix, "style": style}
            try:
                parsed = parse_cb_href(src, require_kind=require_kind)
                assert parsed is not None
                ref, query, ref_text, _ = parsed
                embeds.append(
                    ProseEmbed(
                        caption=caption,
                        raw_href=src,
                        ref_text=ref_text,
                        ref=ref,
                        query=query,
                        line=line,
                        is_block=is_block,
                        **where,
                    )
                )
            except CrosslinkError as err:
                embeds.append(
                    ProseEmbed(
                        caption=caption,
                        raw_href=src,
                        ref_text="",
                        ref=None,
                        query={},
                        line=line,
                        is_block=is_block,
                        error=str(err),
                        **where,
                    )
                )

    i = 0
    n = len(tokens)
    in_table = 0
    in_heading = 0
    while i < n:
        tok = tokens[i]
        if tok.type == "table_open":
            in_table += 1
        elif tok.type == "table_close":
            in_table = max(0, in_table - 1)
        elif tok.type == "heading_open":
            in_heading += 1
        elif tok.type == "heading_close":
            in_heading = max(0, in_heading - 1)
        elif tok.type == "inline":
            prev_is_para = i > 0 and tokens[i - 1].type == "paragraph_open"
            standalone = prev_is_para and in_table == 0 and in_heading == 0
            _collect_from_inline(tok, standalone_para=standalone)
        i += 1
    return embeds


def by_its_key(ref: AssetRef, dependencies: Optional[dict[str, Any]]) -> AssetRef:
    """*ref* with a dependency's pipeline ID put back as the key ``[dependencies]`` gives it; any other reference as it is.

    ``chartbook add ann/rates --as rates`` writes ``"rates" = { id =
    "ann/rates" }``. A link names that dependency by either,
    ``cb:rates:claim/x#k`` or ``cb:ann/rates:claim/x#k``: the lockfile and
    the store know it by its key, so a reference by its ID is read as one
    by its key (the rule of :func:`chartbook.reviews.as_the_lock_names_it`).
    """
    if ref.is_local or not dependencies or ref.pipeline_id in dependencies:
        return ref
    from chartbook.reviews import as_the_lock_names_it

    key = as_the_lock_names_it(str(ref.pipeline_id), dependencies)
    return ref if key == ref.pipeline_id else ref.in_pipeline(key)


def qualify_ref(
    ref: AssetRef,
    pipeline_id: str,
    dependencies: Optional[dict[str, Any]] = None,
    known_pipeline_ids: Optional[set[str]] = None,
) -> tuple[Optional[AssetRef], Optional[str]]:
    """Qualify *ref* (local or cross-pipeline) into a fully qualified :class:`AssetRef`.

    Returns ``(qualified_ref, error_message)``.
    """
    if ref.registry is not None:
        return None, f"Registry prefix {ref.registry!r} in {str(ref)!r} is reserved syntax and not yet supported."
    if ref.rev is not None:
        return None, f"Revision '@{ref.rev}' in {str(ref)!r} is reserved syntax and not yet supported in cb: links."
    if ref.is_local:
        return ref.in_pipeline(pipeline_id), None

    ref = by_its_key(ref, dependencies)
    dep_keys = list((dependencies or {}).keys())
    target_pipe = ref.pipeline_id
    assert target_pipe is not None

    # First check declared [dependencies]
    if dep_keys:
        try:
            matched = match_pipeline_ref(dep_keys, target_pipe, where="[dependencies]")
        except (KeyError, ValueError) as err:
            return None, str(err)
        if matched is not None:
            # If the catalog knows this pipeline, by its key or by its ID, prefer the name it has there
            from chartbook.reviews import ids_of_a_dependency

            for name in (matched, *ids_of_a_dependency((dependencies or {}).get(matched))) if known_pipeline_ids else ():
                try:
                    cat_match = match_pipeline_ref(known_pipeline_ids or (), name)
                    if cat_match is not None:
                        return ref.in_pipeline(cat_match), None
                except (KeyError, ValueError):
                    pass
            return ref.in_pipeline(matched), None

    # Otherwise check catalog-known pipelines (for catalog-wide cross-links)
    if known_pipeline_ids:
        try:
            cat_match = match_pipeline_ref(known_pipeline_ids, target_pipe)
        except (KeyError, ValueError) as err:
            return None, str(err)
        if cat_match is not None:
            return ref.in_pipeline(cat_match), None

    said = f"Pipeline {target_pipe!r} referenced by 'cb:{ref}' is not declared in [dependencies] of {pipeline_id!r}."
    near = close_to(dep_keys, target_pipe)
    if near:
        return None, f"{said} Did you mean {near!r}?"
    from chartbook.missing import _quoted

    if dep_keys:
        said += f" Declared there: {_say.a_few(dep_keys, 10)}."
    return None, f"{said}\nTo declare {target_pipe}:\n  chartbook add {_quoted(target_pipe)}"


def rewrite_sphinx_links(
    markdown: str,
    resolve_url: Callable[[ProseLink], Optional[tuple]],
    *,
    owner_claim: Optional[str] = None,
    require_kind: bool = True,
) -> str:
    """Losslessly rewrite ``cb:`` links in *markdown* for Sphinx/MkDocs output.

    *resolve_url* takes a :class:`ProseLink` and returns:
    - ``(target, False)`` for a relative Markdown path (e.g. ``../charts/foo.md``),
    - ``(html_href, True)`` for a raw HTML anchor ``<a href="...">label</a>``
      (used when linking to HTML-only ``#part`` anchors so MyST-Parser emits zero
      ``myst.xref_missing`` warnings), or ``(html_href, True, title)`` for one
      with a title (the value a ``#part`` names),
    - ``(None, False)`` to degrade the link cleanly to plain text (e.g. when
      the target is ``publish = false`` in a published site), or
    - ``None`` to leave unchanged.
    """
    links = extract_links(markdown, owner_claim=owner_claim, require_kind=require_kind)
    if not links:
        return markdown

    # Deduplicate spans (for reference definitions referenced multiple times)
    edits: dict[tuple[int, int], str] = {}
    for link in links:
        if link.error or link.ref is None:
            continue
        resolved = resolve_url(link)
        if resolved is None:
            continue
        target, as_raw_html = resolved[0], resolved[1]
        title = resolved[2] if len(resolved) > 2 and isinstance(resolved[2], str) and resolved[2] else None
        if link.style == "html":
            if target is None:
                # Its text alone; what is within it is left as it is, a Markdown link of its own among it
                edits[(link.start, link.label_start)] = edits[(link.label_end, link.end)] = ""
            else:
                # In HTML an address leads to a built page, where a Markdown link names the page's source
                page = target if as_raw_html else re.sub(r"\.(?:md|ipynb)(?=#|\Z)", ".html", target)
                edits[(link.href_start, link.href_end)] = html.escape(page, quote=True)
        elif target is None:
            # Degrade to plain text (no dead link)
            plain_label = link.ref_text if link.style == "autolink" else link.label
            edits[(link.start, link.end)] = plain_label
        elif link.style == "reference" and not as_raw_html:
            # Replace the reference definition's URL span (relative .md link)
            edits[(link.href_start, link.href_end)] = target
        elif as_raw_html:
            # A reference too, [4.26%][peak], where it is used: Sphinx takes the address of its definition for a page's, and finds none
            label_html = html.escape(link.label)
            href_html = html.escape(target, quote=True)
            title_html = f' title="{html.escape(" ".join(title.split()), quote=True)}"' if title else ""
            edits[(link.start, link.end)] = f'<a href="{href_html}"{title_html}>{label_html}</a>'
        elif link.style == "autolink":
            edits[(link.start, link.end)] = f"[{link.ref_text}]({target})"
        else:
            edits[(link.href_start, link.href_end)] = target

    if not edits:
        return markdown

    result = markdown
    for (s, e), replacement in sorted(edits.items(), key=lambda item: item[0][0], reverse=True):
        result = result[:s] + replacement + result[e:]
    return result


def build_react_cb_links(
    markdown: str,
    resolve_route: Callable[[ProseLink], Optional[dict[str, Any]]],
    *,
    owner_claim: Optional[str] = None,
    require_kind: bool = True,
) -> dict[str, dict[str, Any]]:
    """Build a safe ``cb_links`` lookup map (raw_href -> route payload) for ``site.js``.

    Only links that resolve to valid records in the trusted index are emitted.
    """
    links = extract_links(markdown, owner_claim=owner_claim, require_kind=require_kind)
    if not links:
        return {}
    table: dict[str, dict[str, Any]] = {}
    for link in links:
        if link.error or link.ref is None:
            continue
        payload = resolve_route(link)
        if payload is not None:
            table[link.raw_href] = payload
    return table


#: The most block embeds one page draws; the rest are links
MAX_EMBEDS_PER_PAGE = 50


def link_from_href(href: str, *, owner_claim: Optional[str] = None, require_kind: bool = True) -> Optional[ProseLink]:
    """A ``cb:`` (or a claim's own ``#key``) href as a :class:`ProseLink` a writer resolves; None when it is no such link or is malformed."""
    try:
        parsed = parse_cb_href(href, owner_claim=owner_claim, require_kind=require_kind)
    except CrosslinkError:
        return None
    if parsed is None:
        return None
    ref, query, ref_text, is_local = parsed
    return ProseLink(
        label="", raw_href=href, ref_text=ref_text, ref=ref, query=query, line=1, start=0, end=0,
        href_start=0, href_end=0, is_local_shorthand=is_local,
    )


def canonical_cb(href: str, pipeline_id: str, dependencies=None, known_pipeline_ids=None, *, owner_claim: Optional[str] = None,
                 require_kind: bool = True) -> Optional[str]:
    """*href* as ChartBook writes it, fully qualified (``cb:acme/p:claim/x#part``); None when it is not a link that parses."""
    link = link_from_href(href, owner_claim=owner_claim, require_kind=require_kind)
    if link is None or link.ref is None:
        return None
    qref, err = qualify_ref(link.ref, pipeline_id, dependencies, known_pipeline_ids)
    if err or qref is None:
        return None
    query = "&".join(f"{k}={v}" for k, v in sorted(link.query.items()))
    return f"{CB_SCHEME}{qref}" + (f"?{query}" if query else "")


def rests_on(body: str, claim: str) -> list[AssetRef]:
    """What a claim's text shows, and each asset that it cites a number of, in order, each once: what the claim comes from, beside its ``depends_on``.

    The one place that works it out, for the index (and so for the lineage,
    the pages and the audit) and for what is pinned. A link to an asset as a
    whole tells where to read more, and is not among them.

    :param claim: The claim's own name, whose own numbers are none of these.
    """
    found = [one.ref for one in extract_embeds(body) if not one.error and one.ref is not None]
    found += [one.ref for one in extract_links(body, owner_claim=claim) if not one.error and one.ref is not None and one.ref.part is not None]
    whole = (replace(ref, part=None) for ref in found if not (ref.is_local and ref.kind == "claim" and ref.name == claim))
    return list(dict.fromkeys(whole))


def inputs_it_rests_on(record: Mapping[str, Any], owner: str, body: Any = None) -> list[str]:
    """The ``inputs`` of a claim's record from a store, with what its text shows and cites the numbers of (:func:`rests_on`), by their IDs.

    The index of a snapshot from before 0.9.3 has its ``depends_on`` alone.
    The audit, a catalog's pages and a comparison of two indexes read the
    rest of it here, so that each says the same of one claim.

    :param owner: The pipeline whose claim it is, by the name that the IDs are to have.
    :param body: Its text, where the record does not hold it.
    """
    inputs = [one for one in record.get("inputs") or () if isinstance(one, str)] if isinstance(record.get("inputs"), list) else []
    body = record.get("body") if body is None else body
    if record.get("kind") != "Claim" or not isinstance(body, str):
        return inputs
    name = str(record.get("id") or "").rpartition("/")[2]
    return list(dict.fromkeys([*inputs, *(str(ref.in_pipeline(owner) if ref.is_local else ref) for ref in rests_on(body, name))]))


class EmbedBudget:
    """How many embeds a page has drawn so far: one page's texts (a claim's body and write-up, a notebook's cells) share one."""

    def __init__(self) -> None:
        self.drawn = 0

    def take(self, is_block: bool) -> bool:
        """Whether a picture is drawn in place: a block, among the first :data:`MAX_EMBEDS_PER_PAGE` of the page."""
        block = is_block and self.drawn < MAX_EMBEDS_PER_PAGE
        self.drawn += is_block
        return block


_LINE_BREAK_RE = re.compile(r"\r\n?|\n")


def _line_after(markdown: str, end: int) -> Optional[str]:
    """The line after the one *end* is on, or None at the end of the text (a line ends at ``\n``, ``\r\n`` or ``\r``)."""
    nl = _LINE_BREAK_RE.search(markdown, end)
    if nl is None:
        return None
    following = _LINE_BREAK_RE.search(markdown, nl.end())
    return markdown[nl.end() : following.start() if following else len(markdown)]


def _lead(line: str) -> tuple[int, int, str]:
    """A line's quote depth (its ``>``), the width of the indent after its last ``>`` (a tab as 4), and the rest."""
    run = re.match(r"[ \t>]*", line).group(0)
    depth = run.count(">")
    indent = run[run.rfind(">") + 1 :] if depth else run
    return depth, sum(4 if c == "\t" else 1 for c in indent), line[len(run) :]


def _continues_block(after: str, prefix: str) -> bool:
    """Whether *after*, the next line, would be read as part of an HTML block put after *prefix* (a list's indent, a quote's ``>``).

    An HTML block runs to a blank line in its container: a line that is not
    blank and stays in the same quote and list item is swallowed by it (a
    heading, ``:::``, more text). One that leaves the container (the next
    ``- item`` of a list, a line out of the quote) ends it, so a tight list
    stays tight. When in doubt it says yes: a blank line too many only
    loosens a list.
    """
    depth, indent, _ = _lead(prefix)
    after_depth, after_indent, rest = _lead(after)
    if not rest.strip():
        return False
    if after_depth != depth:
        return after_depth > depth
    # a quote's space after ">" is its own, not the item's: one fewer column is still inside
    return after_indent >= (indent - 1 if depth else indent)


def rewrite_embeds(
    markdown: str,
    render: Callable[[ProseEmbed, bool], Optional[str]],
    *,
    require_kind: bool = True,
    budget: Optional[EmbedBudget] = None,
    drawable: Optional[Callable[[ProseEmbed], bool]] = None,
) -> str:
    """Replace each ``![caption](cb:...)`` in *markdown* with what *render* gives for it.

    The embeds are those :func:`extract_embeds` reads, where it read them.
    *render* takes the embed and whether it is drawn in place: a picture
    alone in its paragraph, among the first :data:`MAX_EMBEDS_PER_PAGE` of
    the page (*budget*, shared by the texts of one page). It returns the
    text to put there (a block of HTML with no blank line, or inline HTML or
    Markdown), or None to leave it as written. A block put in a list item or
    a quote continues its marker on each line, and is followed by a blank
    line, so what comes after is not read as part of it. Code, math and
    comments are never touched.

    *drawable* says whether the embed's record has something to draw (a
    chart, a table, a claim the site has); one that has not (a note, a
    pinned dependency's asset, an unknown name) is a link and uses none of
    the cap, as the React shell counts (``web/src/embedBudget.ts``).
    Without it every block embed counts.
    """
    if not markdown or CB_SCHEME not in markdown:
        return markdown
    budget = budget if budget is not None else EmbedBudget()
    edits: list[tuple[int, int, str]] = []
    for embed in extract_embeds(markdown, require_kind=require_kind):
        if embed.error or embed.ref is None:
            continue
        block = budget.take(embed.is_block and (drawable is None or drawable(embed)))
        if embed.start < 0:
            continue
        shown = embed if embed.is_block == block else replace(embed, is_block=block)
        replacement = render(shown, block)
        if replacement is None:
            continue
        if block and replacement.lstrip().startswith("<"):
            replacement = replacement.replace("\n", "\n" + embed.prefix)
            after = _line_after(markdown, embed.end)
            if after is not None and _continues_block(after, embed.prefix):
                replacement += "\n" + embed.prefix.rstrip()
        edits.append((embed.start, embed.end, replacement))
    for start, end, replacement in reversed(edits):
        markdown = markdown[:start] + replacement + markdown[end:]
    return markdown


def build_react_cb_embeds(
    markdown: str,
    resolve_route: Callable[[ProseLink], Optional[dict[str, Any]]],
    *,
    require_kind: bool = True,
) -> dict[str, dict[str, Any]]:
    """A ``cb_embeds`` map for ``site.js``: each ``![caption](cb:...)`` href the site has a record of, to its route and record.

    Each payload is the link's route (:func:`build_react_cb_links`) with
    ``drawable``: whether the record has something to draw (a note has
    not: its picture is always a link). Where each picture stands and how
    many a page draws is the shell's to say, from the tree it renders
    (``web/src/embedBudget.ts``): a picture alone in its paragraph, among
    the first :data:`MAX_EMBEDS_PER_PAGE` of the page, is drawn in place;
    any other is a link. An href written only reference-style
    (``![caption][id]`` with ``[id]: cb:...``) has no payload: it is a link.
    """
    table: dict[str, dict[str, Any]] = {}
    unresolved: set[str] = set()
    for emb in extract_embeds(markdown, require_kind=require_kind):
        # a reference-style picture is a link (as on the Sphinx pages): MyST's tree does not tell it from
        # ``![caption](cb:...)``, so its href is left out and the shell links it
        if emb.error or emb.ref is None or emb.style != "inline" or emb.raw_href in table or emb.raw_href in unresolved:
            continue
        link = ProseLink(
            label=emb.caption, raw_href=emb.raw_href, ref_text=emb.ref_text, ref=emb.ref, query=emb.query, line=emb.line,
            start=0, end=0, href_start=0, href_end=0,
        )
        payload = resolve_route(link)
        if payload is None:
            unresolved.add(emb.raw_href)
            continue
        table[emb.raw_href] = {**payload, "drawable": payload.get("drawable", True) is not False}
    return table


def extract_notebook_markdown(notebook_path: Path, unread: Optional[list] = None, printed: Optional[list] = None) -> list[tuple[int, str]]:
    """Return ``(1-based cell index, source text)`` for every Markdown cell of an ``.ipynb``.

    :param unread: A list to append the notebook to where it cannot be read.
    :param printed: A list to append ``(1-based cell index, text)`` to for each Markdown output that has a ``cb:`` link: a page
        shows it as it does a cell's text.
    """
    from chartbook.utils import current_notebook

    try:
        data = current_notebook(jsonfile.loads(notebook_path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        if unread is not None:
            unread.append(notebook_path)
        return []
    cells = data.get("cells") if isinstance(data, dict) else None
    if not isinstance(cells, list):
        if unread is not None:
            unread.append(notebook_path)  # JSON, and no notebook: null, or a list
        return []
    out: list[tuple[int, str]] = []
    for idx, cell in enumerate(cells, start=1):
        if isinstance(cell, dict) and cell.get("cell_type") == "markdown":
            src = cell.get("source")
            if isinstance(src, list):
                text = "".join(str(s) for s in src)
            elif isinstance(src, str):
                text = src
            else:
                continue
            if text:
                out.append((idx, text))
        outputs = cell.get("outputs") if printed is not None and isinstance(cell, dict) else None
        for output in outputs if isinstance(outputs, list) else ():
            shown = output.get("data") if isinstance(output, dict) else None
            text = shown.get("text/markdown") if isinstance(shown, dict) else None
            text = "".join(str(one) for one in text) if isinstance(text, list) else text
            if printed is not None and isinstance(text, str) and CB_SCHEME in text:
                printed.append((idx, text))
    return out


class Prose(NamedTuple):
    """One Markdown text of a pipeline that a page shows, by where it is written (:func:`prose_of`)."""

    file: Path
    #: The table and the field that declare it, as a :class:`chartbook.check.Problem` names them: ``claims.peak``, ``body``
    table: str
    field: str
    text: str
    #: Why it could not be read, where it could not: :attr:`text` is then empty
    error: Optional[Exception] = None
    #: The claim whose own text it is, where ``#key`` names a value of it
    owner_claim: Optional[str] = None
    #: Whether what declares it is published
    publish: bool = True
    #: Whether a build wrote it, and no person typed it: a table's display file, what a notebook's cell printed
    built: bool = False


class NoNotebook(ValueError):
    """A file that ends in ``.ipynb`` and holds no whole notebook."""


def _cells_of(file: Path, table: str, publish: bool = True) -> Iterator[Prose]:
    unread: list = []
    printed: list = []
    for index, text in extract_notebook_markdown(file, unread, printed):
        yield Prose(file, table, f"cell[{index}]", text, publish=publish)
    if unread:
        yield Prose(file, table, "path", "", NoNotebook("it is no whole notebook (JSON)"), publish=publish)
    for index, text in printed:
        yield Prose(file, table, f"cell[{index}] output", text, publish=publish, built=True)


def prose_of(manifest: dict, folder: Path) -> Iterator[Prose]:
    """Every Markdown text of a pipeline that a page of its site shows: what is checked, and what ``chartbook publish`` looks through.

    The one list of them. ``chartbook run --check`` had two, for the links
    and for the numbers in them, and ``publish`` a third: a number in a
    table that is a Markdown file was in the first alone, one in a notebook
    of the site folder in none, and a page showed each as linked to its
    value with nothing holding it to that value.

    :param manifest: The pipeline's own manifest.
    :param folder: The pipeline's folder.
    """
    from chartbook.refs import KIND_TABLES
    from chartbook.sitefiles import site_pages

    def read(file: Path, table: str, field: str, owner: Optional[str] = None, publish: bool = True, built: bool = False) -> Iterator[Prose]:
        if not file.is_file():
            return  # said where it is declared
        try:
            yield Prose(file, table, field, file.read_text(encoding="utf-8"), None, owner, publish, built)
        except (OSError, UnicodeDecodeError) as error:
            yield Prose(file, table, field, "", error, owner, publish, built)

    def named(entry: dict, key: str) -> Optional[Path]:
        value = entry.get(key)
        return (folder / value).resolve() if isinstance(value, str) and value.strip() else None

    folder = Path(folder)
    project = manifest.get("project") or {}
    readme = named(project, "readme")
    if readme is not None:
        yield from read(readme, "project", "readme")

    entries = [
        (section, name, entry) for section in KIND_TABLES.values() for name, entry in (manifest.get(section) or {}).items() if isinstance(entry, dict)
    ]
    site_folder = project.get("_resolved_site_dir")
    if site_folder:
        # A notebook of the site folder that an entry declares too is read for the entry
        declared = {named(entry, "path") for section, _, entry in entries if section in ("notes", "notebooks")}
        for page in site_pages(Path(site_folder), notebooks=True):
            file = Path(site_folder) / page
            if file.suffix.lower() != ".ipynb":
                yield from read(file, "site", page)
            elif file.resolve() not in declared:
                yield from _cells_of(file, "site")

    sources = manifest.get("_source_map") or {}
    for section, name, entry in entries:
        table, publish = f"{section}.{name}", entry.get("publish") is not False
        owner = name if section == "claims" else None
        toml = Path(sources.get((section, name)) or folder / "chartbook.toml")
        for text, path in (("description", ""), ("body", "body_path"), ("docs", "docs_path")):
            if text == "body" and section != "claims":
                continue
            if isinstance(entry.get(text), str) and entry[text]:
                # A description is shown as it is typed: `[y](#top)` in one names no key of its claim, and a cb: link is still held to its value
                yield Prose(toml, table, text, entry[text], None, None if text == "description" else owner, publish)
            elif path and (file := named(entry, path)) is not None:
                yield from read(file, table, path, owner, publish)
        if section in ("notes", "notebooks") and (file := named(entry, "path")) is not None and file.is_file():
            if section == "notebooks" or file.suffix.lower() == ".ipynb":
                yield from _cells_of(file, table, publish)
            else:
                yield from read(file, table, "path", None, publish)
        for key in ("path", "preview_path") if section == "tables" else ():
            # A table drawn from a .md file is Markdown the site draws: its cb: links are prose's
            file = named(entry, key)
            if file is not None and file.suffix.lower() in (".md", ".markdown"):
                yield from read(file, table, key, None, publish, built=True)


def collect_record_prose(record: dict, base_dir: Optional[Path] = None) -> list[tuple[str, str, Optional[str]]]:
    """Return ``(surface_label, markdown_text, owner_claim_name)`` entries owned by *record*.

    Covers asset ``docs`` / ``docs_path``, ``Note`` files, ``Notebook`` Markdown
    cells, ``Pipeline`` README + ``site_pages`` (not the notebooks beside
    them, which the React site has no page for), tables that are Markdown
    files, and ``Claim`` ``body``.
    """
    kind = record.get("kind")
    entries: list[tuple[str, str, Optional[str]]] = []
    owner = (record.get("ref") or {}).get("name") if kind == "Claim" else None  # whose value `#key` names

    if kind == "Claim":
        body = record.get("body")
        if isinstance(body, str) and body:
            entries.append(("body", body, owner))

    # Inline or file-backed write-up (`docs`)
    docs = record.get("docs")
    if isinstance(docs, dict):
        if isinstance(docs.get("text"), str) and docs["text"]:
            entries.append(("docs", docs["text"], owner))
        elif isinstance(docs.get("path"), str):
            p = Path(docs["path"])
            if not p.is_absolute() and base_dir is not None:
                p = base_dir / p
            if p.is_file():
                try:
                    entries.append((docs["path"], p.read_text(encoding="utf-8"), owner))
                except (OSError, UnicodeDecodeError):
                    pass

    def cells(notebook: Path, label: str) -> None:
        printed: list = []
        for cell_idx, cell_text in (*extract_notebook_markdown(notebook, printed=printed), *printed):
            entries.append((f"{label}#cell-{cell_idx}", cell_text, None))

    # Note file (markdown or notebook, when not already read via docs), and a table that is a Markdown file
    table = kind == "Table" and str((record.get("location") or {}).get("path") or "").lower().endswith((".md", ".markdown"))
    if kind == "Note" or table:
        loc = record.get("location") or {}
        rp = loc.get("resolved_path") or loc.get("path")
        if isinstance(rp, str):
            p = Path(rp)
            if not p.is_absolute() and base_dir is not None:
                p = base_dir / p
            if p.is_file() and not any(lbl == loc.get("path") for lbl, _, _ in entries):
                if p.suffix.lower() == ".ipynb" or record.get("format") == "notebook":
                    cells(p, loc.get("path") or p.name)
                else:
                    try:
                        entries.append((loc.get("path") or str(p), p.read_text(encoding="utf-8"), None))
                    except (OSError, UnicodeDecodeError):
                        pass

    # Notebook Markdown cells
    if kind == "Notebook":
        loc = record.get("location") or {}
        rp = loc.get("resolved_path") or loc.get("path")
        if isinstance(rp, str):
            p = Path(rp)
            if not p.is_absolute() and base_dir is not None:
                p = base_dir / p
            if p.is_file():
                cells(p, loc.get("path") or p.name)

    # Pipeline site pages (`docs_src/site/*.md`)
    if kind == "Pipeline":
        site_dir = record.get("site_dir") or {}
        site_root = site_dir.get("resolved_path")
        if isinstance(site_root, str):
            root = Path(site_root)
            for rel_page in record.get("site_pages") or []:
                p = root / rel_page
                if p.is_file():
                    try:
                        entries.append((f"site/{rel_page}", p.read_text(encoding="utf-8"), None))
                    except (OSError, UnicodeDecodeError):
                        pass

    return entries


def _tex_table_links(r, rid, base_dir, pipe_id, deps, pipeline_ids, unpub, outgoing, cited_by) -> bool:
    """Add a ``.tex`` table's ``\\cbcheck`` citations to *outgoing* and *cited_by*; whether its file was read."""
    from chartbook import claims as claims_mod

    location = r.get("location") if isinstance(r.get("location"), dict) else {}
    rel = location.get("path")
    if not isinstance(rel, str) or not rel.lower().endswith(".tex"):
        return False
    path = Path(base_dir) / rel
    if not path.is_file():
        return False
    try:
        hits = claims_mod.scan_tex_cbchecks([path], root_dir=base_dir, follow_inputs=False)
    except (OSError, ValueError):
        return False
    for hit in hits:
        if hit.problem is not None or not hit.raw_ref:
            continue
        try:
            ref = parse_asset_ref(hit.raw_ref, require_kind=True)
        except ValueError:
            continue
        if ref.kind not in ("claim", "table", "chart"):
            continue
        qref, err = qualify_ref(ref, pipe_id, deps, pipeline_ids)
        if err or qref is None:
            continue
        target_id = str(qref)
        parent_ref = str(AssetRef(registry=qref.registry, scope=qref.scope, pipeline=qref.pipeline, kind=qref.kind, name=qref.name))
        if parent_ref == rid or target_id in unpub or parent_ref in unpub:
            continue
        outgoing.add(target_id)
        cited_by.setdefault(target_id, set()).add(rid)
        if qref.part is not None:
            cited_by.setdefault(parent_ref, set()).add(rid)
    return True


def populate_backlinks(
    records: list[dict],
    *,
    require_kind: Optional[bool] = None,
    unpublished_ids: Optional[set[str]] = None,
) -> None:
    """Compute ``links_out`` and inverted ``cited_by`` across *records* in-place.

    Also supports store-only catalog records whose ``links_out`` were already
    recorded inside their snapshot's ``index.json``.
    """
    if require_kind is None:
        from chartbook.config import stored_version_build

        require_kind = not stored_version_build()
    unpub = unpublished_ids or set()
    by_id: dict[str, dict] = {r["id"]: r for r in records if isinstance(r.get("id"), str)}
    pipeline_ids = {r["id"] for r in records if r.get("kind") == "Pipeline" and isinstance(r.get("id"), str)}
    deps_by_pipeline: dict[str, dict[str, Any]] = {}
    base_by_pipeline: dict[str, Optional[Path]] = {}
    for r in records:
        if r.get("kind") == "Pipeline" and isinstance(r.get("id"), str):
            deps_by_pipeline[r["id"]] = {
                d["id"]: d for d in (r.get("dependencies") or []) if isinstance(d, dict) and d.get("id")
            }
            loc = r.get("location") or {}
            val = loc.get("value")
            base_by_pipeline[r["id"]] = Path(val) if isinstance(val, str) and loc.get("kind") == "path" else None

    cited_by: dict[str, set[str]] = {}

    for r in records:
        rid = r.get("id")
        kind = r.get("kind")
        if not isinstance(rid, str) or kind in ("Catalog", "Build", "Review"):
            continue
        pipe_id = rid if kind == "Pipeline" else r.get("pipeline")
        if not isinstance(pipe_id, str):
            continue
        base_dir = base_by_pipeline.get(pipe_id)
        deps = deps_by_pipeline.get(pipe_id)

        outgoing: set[str] = set()
        # Preserve pre-computed links_out on store-only records (zero-data-read catalogs)
        preexisting: set[str] = set()
        for existing in r.get("links_out") or []:
            if isinstance(existing, str):
                base_existing = existing.split("#", 1)[0]
                if base_existing in unpub or existing in unpub:
                    continue
                outgoing.add(existing)
                preexisting.add(existing)

        scanned_any = False
        for surface, text, owner_claim in collect_record_prose(r, base_dir=base_dir):
            scanned_any = True
            source_id = f"{pipe_id}:{surface}" if (kind == "Pipeline" and surface.startswith("site/")) else rid
            for link in extract_links(text, owner_claim=owner_claim, require_kind=require_kind):
                if link.error or link.ref is None:
                    continue
                qref, err = qualify_ref(link.ref, pipe_id, deps, pipeline_ids)
                if err or qref is None:
                    continue
                target_id = str(qref)
                parent_id = target_id.split("#", 1)[0]
                if target_id in unpub or parent_id in unpub:
                    continue
                outgoing.add(target_id)
                # Record backlink on the exact target AND on its parent asset if targeting a #part
                cited_by.setdefault(target_id, set()).add(source_id)
                if qref.part is not None:
                    parent_ref = AssetRef(
                        registry=qref.registry,
                        scope=qref.scope,
                        pipeline=qref.pipeline,
                        kind=qref.kind,
                        name=qref.name,
                    )
                    cited_by.setdefault(str(parent_ref), set()).add(source_id)
            for emb in extract_embeds(text, require_kind=require_kind):
                if emb.error or emb.ref is None:
                    continue
                qref, err = qualify_ref(emb.ref, pipe_id, deps, pipeline_ids)
                if err or qref is None:
                    continue
                target_id = str(qref)
                parent_id = target_id.split("#", 1)[0]
                if target_id in unpub or parent_id in unpub:
                    continue
                outgoing.add(target_id)
                cited_by.setdefault(target_id, set()).add(source_id)
                if qref.part is not None:
                    parent_ref = AssetRef(
                        registry=qref.registry,
                        scope=qref.scope,
                        pipeline=qref.pipeline,
                        kind=qref.kind,
                        name=qref.name,
                    )
                    cited_by.setdefault(str(parent_ref), set()).add(source_id)

        # A .tex table's \cbcheck citations: its own file only (an \input is the paper's to cite),
        # and none of itself, as a table that checks its own cells cites nothing by it
        if kind == "Table" and base_dir is not None:
            scanned_any = _tex_table_links(r, rid, base_dir, pipe_id, deps, pipeline_ids, unpub, outgoing, cited_by) or scanned_any

        if outgoing:
            r["links_out"] = sorted(outgoing)
            # For store-only records (not scanned from disk), invert pre-recorded links_out
            if not scanned_any:
                for target_id in preexisting:
                    cited_by.setdefault(target_id, set()).add(rid)
                    # And on the asset that holds a cited #part, as for the pages read above
                    cited_by.setdefault(target_id.split("#", 1)[0], set()).add(rid)
        elif "links_out" in r:
            r.pop("links_out", None)

    for target_id, sources in cited_by.items():
        rec = by_id.get(target_id)
        if rec is not None:
            merged = set(rec.get("cited_by") or []) | sources
            # Avoid self-citation clutter for a claim citing its own #key
            merged.discard(target_id)
            if merged:
                rec["cited_by"] = sorted(merged)
