"""Universal ``cb:<ref>`` cross-linking, MyST-aware extraction, rewriting, and backlinks.

One singular module owns ``cb:`` Markdown link parsing, MyST-accurate extraction
(ignoring code spans, code fences, comments, and ``$...$`` / ``$$...$$`` /
``{math}`` blocks while descending into non-code MyST directive fences),
existence and inline value checking, lossless Sphinx rewriting, React
``cb_links`` lookup generation, and ``links_out`` / ``cited_by`` backlink
inversion (``docs_src/design/cross-links.md``).
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import unquote

from markdown_it import MarkdownIt

from chartbook.identity import match_pipeline_ref
from chartbook.refs import AssetRef, parse_asset_ref

#: Mandatory URI scheme prefix for cross-asset Markdown links.
CB_SCHEME = "cb:"

#: Allowed query parameters on a ``cb:`` or local claim ``#key`` link.
ALLOWED_QUERY_KEYS = frozenset({"as", "tol", "scale"})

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

_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_FENCE_OPEN_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,}|:{3,})([^\n]*)$")
_INLINE_CODE_RE = re.compile(r"(`+)(?!`)([^\n]*?)\1(?!`)")
#: A comment or a code span, whichever starts first, as CommonMark reads them: `<!--` in code opens no comment
_COMMENT_OR_CODE_RE = re.compile(_COMMENT_RE.pattern + "|" + _INLINE_CODE_RE.pattern, re.S)
_DISPLAY_MATH_RE = re.compile(r"(?<!\\)\$\$.*?(?<!\\)\$\$", re.S)
# Pandoc's rule: a closing ``$`` is never followed by a digit, so ``$5 ... [$9.9B](#a)`` is two
# dollar amounts, not math (blanking it would hide the link from the check)
_INLINE_MATH_RE = re.compile(r"(?<!\\)(?<!\$)\$(?!\$)(?!\s)([^\n$]*?(?<!\s)(?<!\\))\$(?!\$)(?!\d)")

# Span-level Markdown link patterns over the blanked mirror
#: A link's label: brackets in it are balanced, one level deep ([the [10y] data](cb:x)), as CommonMark allows
_LABEL = r"(?:\\.|\[(?:\\.|[^\[\]\\])*\]|[^\[\]\\])*"
_INLINE_LINK_RE = re.compile(
    r"(?<!!)\[(?P<label>" + _LABEL + r")\]\("
    r"[ \t]*(?:<(?P<angle>[^>\n]+)>|(?P<bare>[^\s()\n]+(?:\([^\s()\n]*\)[^\s()\n]*)*))"
    r"(?:[ \t]+(?:\"[^\"]*\"|'[^']*'))?[ \t]*\)"
)
_AUTOLINK_RE = re.compile(r"<(?P<href>cb:[^<>\s\n]+)>")
_REF_DEF_RE = re.compile(
    r"^[ \t]{0,3}\[(?P<id>[^\]\n]+)\]:[ \t]*(?:<(?P<angle>[^>\n]+)>|(?P<bare>[^\s\n]+))",
    re.M,
)
_REF_USE_RE = re.compile(
    r"(?<!!)\[(?P<label>" + _LABEL + r")\]\[(?P<id>[^\]\n]*)\]"
)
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
    style: str = "inline"  # "inline" | "reference" | "autolink"
    error: Optional[str] = None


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


def _blank_preserving_newlines(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def _blank_fences(text: str) -> str:
    """Blank code/math fenced blocks while preserving non-code MyST directive bodies."""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        raw_line = lines[i]
        stripped_nl = raw_line.rstrip("\r\n")
        m = _FENCE_OPEN_RE.match(stripped_nl)
        if not m:
            out.append(raw_line)
            i += 1
            continue
        fence_char = m.group(2)[0]
        fence_len = len(m.group(2))
        info = m.group(3).strip()
        close_re = re.compile(rf"^[ \t]*{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")

        # Find matching closing fence
        j = i + 1
        while j < n and not close_re.match(lines[j].rstrip("\r\n")):
            j += 1
        has_close = j < n
        end_idx = j + 1 if has_close else n

        dir_match = re.match(r"^\{([^}\s]+)\}", info)
        is_myst_prose_directive = bool(dir_match) and dir_match.group(1).lower() not in _SKIP_DIRECTIVES

        if is_myst_prose_directive:
            # Keep opening/closing fence lines blanked (so markdown-it parses inner prose),
            # recursively blanking any nested code fences inside the directive body.
            out.append(_blank_preserving_newlines(lines[i]))
            inner = "".join(lines[i + 1 : j])
            out.append(_blank_fences(inner))
            if has_close:
                out.append(_blank_preserving_newlines(lines[j]))
        else:
            block = "".join(lines[i:end_idx])
            out.append(_blank_preserving_newlines(block))
        i = end_idx
    return "".join(out)


def blank_non_prose(markdown: str) -> str:
    """Return a same-length string with comments, code, and math blanked out.

    Newlines are preserved so character offsets and 1-based line numbers match
    the original *markdown* verbatim.
    """
    s = _blank_fences(markdown)
    s = _COMMENT_OR_CODE_RE.sub(lambda m: _blank_preserving_newlines(m.group(0)), s)
    s = _DISPLAY_MATH_RE.sub(lambda m: _blank_preserving_newlines(m.group(0)), s)
    s = _INLINE_MATH_RE.sub(lambda m: _blank_preserving_newlines(m.group(0)), s)
    return s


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


def _is_cb_or_local(href: str, owner_claim: Optional[str]) -> bool:
    raw = html.unescape(href).strip()
    if raw.startswith(CB_SCHEME):
        return True
    if owner_claim is not None and raw.startswith("#") and len(raw) > 1:
        return True
    return False


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _ast_verified_hrefs(blanked: str) -> set[str]:
    """Use ``markdown-it-py`` (CommonMark + tables) to confirm genuine Markdown link hrefs."""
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
    return found


def extract_links(
    markdown: str, *, owner_claim: Optional[str] = None, require_kind: bool = True
) -> list[ProseLink]:
    """Extract all ``cb:`` links (and local ``#key`` links inside a claim body) from *markdown*.

    Skips HTML comments, code spans, code fences, ``$...$`` / ``$$...$$`` math,
    and ``{math}`` blocks, while descending into non-code MyST directive fences
    such as ``{note}``, ``{admonition}``, and ``{tip}``.
    """
    if not markdown:
        return []
    blanked = blank_non_prose(markdown)
    # Fast path: skip markdown-it parse when neither cb: nor local # appears
    if CB_SCHEME not in blanked and (owner_claim is None or "#" not in blanked):
        return []

    ast_hrefs = _ast_verified_hrefs(blanked)
    links: list[ProseLink] = []

    # 1. Inline links: [label](href)
    for m in _INLINE_LINK_RE.finditer(blanked):
        raw_href = (m.group("angle") or m.group("bare") or "").strip()
        if not _is_cb_or_local(raw_href, owner_claim):
            continue
        unescaped_href = html.unescape(raw_href).strip()
        if unescaped_href not in ast_hrefs and raw_href not in ast_hrefs:
            continue
        href_group = "angle" if m.group("angle") is not None else "bare"
        label = markdown[m.start("label") : m.end("label")]
        # Unescape backslash-escaped brackets/chars inside label
        label = re.sub(r"\\([\[\]\\])", r"\1", label)
        line = _line_number(markdown, m.start())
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
                )
            )

    # 2. Autolinks: <cb:...>, never the <cb:...> destination of an inline link found above
    inline_spans = [(link.start, link.end) for link in links]
    for m in _AUTOLINK_RE.finditer(blanked):
        if any(start <= m.start() < end for start, end in inline_spans):
            continue
        raw_href = m.group("href").strip()
        unescaped_href = html.unescape(raw_href).strip()
        if unescaped_href not in ast_hrefs and raw_href not in ast_hrefs:
            continue
        line = _line_number(markdown, m.start())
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
    ref_defs: dict[str, tuple[str, int, int, int]] = {}
    for m in _REF_DEF_RE.finditer(blanked):
        raw_href = (m.group("angle") or m.group("bare") or "").strip()
        if not _is_cb_or_local(raw_href, owner_claim):
            continue
        href_group = "angle" if m.group("angle") is not None else "bare"
        key = m.group("id").strip().lower()
        ref_defs.setdefault(key, (raw_href, m.start(href_group), m.end(href_group), _line_number(markdown, m.start())))

    if ref_defs:
        for m in [*_REF_USE_RE.finditer(blanked), *_REF_SHORTCUT_RE.finditer(blanked)]:
            label = markdown[m.start("label") : m.end("label")]
            given = m.group("id").strip() if "id" in m.re.groupindex else ""
            ref_id = (given or label.strip()).lower()
            if ref_id not in ref_defs:
                continue
            raw_href, hs, he, _ = ref_defs[ref_id]
            line = _line_number(markdown, m.start())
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
                    )
                )

    links.sort(key=lambda item: (item.start, item.end))
    return links


def extract_embeds(
    markdown: str, *, require_kind: bool = True
) -> list[ProseEmbed]:
    """Extract ``![Caption](cb:...)`` embeds using ``markdown-it-py`` image tokens.

    Skips HTML comments, code spans, code fences, and math blocks while
    descending into non-code MyST directives (including ``:::`` colon fences).
    Standalone single-image paragraphs have ``is_block=True``; inline images
    inside text, headings, tables, or links have ``is_block=False``.
    """
    if not markdown:
        return []
    blanked = blank_non_prose(markdown)
    if CB_SCHEME not in blanked:
        return []
    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(blanked)
    embeds: list[ProseEmbed] = []

    def _collect_from_inline(tok, *, standalone_para: bool) -> None:
        children = tok.children or []
        meaningful = [
            c for c in children
            if not (c.type in ("softbreak", "hardbreak") or (c.type == "text" and not c.content.strip()))
        ]
        line = (tok.map[0] + 1) if tok.map else 1
        for child in children:
            if child.type != "image":
                continue
            src = (child.attrGet("src") or "").strip()
            if not html.unescape(src).strip().startswith(CB_SCHEME):
                continue
            caption = child.content or ""
            is_block = standalone_para and len(meaningful) == 1 and meaningful[0] is child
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
            # If the catalog knows this pipeline under a scoped ID, prefer it
            if known_pipeline_ids:
                try:
                    cat_match = match_pipeline_ref(known_pipeline_ids, matched)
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

    return None, (
        f"Pipeline {target_pipe!r} referenced by 'cb:{ref}' is not declared in [dependencies] "
        f"of {pipeline_id!r}."
    )


def rewrite_sphinx_links(
    markdown: str,
    resolve_url: Callable[[ProseLink], Optional[tuple[Optional[str], bool]]],
    *,
    owner_claim: Optional[str] = None,
    require_kind: bool = True,
) -> str:
    """Losslessly rewrite ``cb:`` links in *markdown* for Sphinx/MkDocs output.

    *resolve_url* takes a :class:`ProseLink` and returns:
    - ``(target, False)`` for a relative Markdown path (e.g. ``../charts/foo.md``),
    - ``(html_href, True)`` for a raw HTML anchor ``<a href="...">label</a>``
      (used when linking to HTML-only ``#part`` anchors so MyST-Parser emits zero
      ``myst.xref_missing`` warnings),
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
        target, as_raw_html = resolved
        if target is None:
            # Degrade to plain text (no dead link)
            plain_label = link.ref_text if link.style == "autolink" else link.label
            edits[(link.start, link.end)] = plain_label
        elif link.style == "reference":
            # Replace the reference definition's URL span (relative .md link)
            edits[(link.href_start, link.href_end)] = target
        elif as_raw_html:
            label_html = html.escape(link.label)
            href_html = html.escape(target, quote=True)
            edits[(link.start, link.end)] = f'<a href="{href_html}">{label_html}</a>'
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


_EMBED_RE = re.compile(r"!\[([^\]\n]*)\]\((cb:[^)\s]+)\)")


def rewrite_embeds(
    markdown: str,
    render: Callable[[ProseEmbed, bool], Optional[str]],
    *,
    require_kind: bool = True,
) -> str:
    """Replace each ``![caption](cb:...)`` in *markdown* with what *render* gives for it.

    *render* takes the embed and whether it is drawn in place: a picture
    alone on its line, among the first :data:`MAX_EMBEDS_PER_PAGE` of the
    page. It returns the text to put there (a block of HTML with no blank
    line, or a Markdown link), or None to leave it as written. Code, math
    and comments are never touched (:func:`blank_non_prose`).
    """
    if not markdown or CB_SCHEME not in markdown:
        return markdown
    blanked = blank_non_prose(markdown)
    edits: list[tuple[int, int, str]] = []
    drawn = 0
    for m in _EMBED_RE.finditer(blanked):
        line_start = blanked.rfind("\n", 0, m.start()) + 1
        line_end = blanked.find("\n", m.end())
        line_end = len(blanked) if line_end == -1 else line_end
        alone = not blanked[line_start:m.start()].strip() and not blanked[m.end():line_end].strip()
        before = blanked[:line_start].rstrip(" \t")
        after = blanked[line_end:]
        alone = alone and (not before or before.endswith("\n\n") or before.endswith("\n") and not before[:-1].split("\n")[-1].strip())
        alone = alone and (not after.strip() or after.startswith("\n\n") or after.lstrip(" \t").startswith("\n\n") or after == "\n")
        caption, href = markdown[m.start(1):m.end(1)], markdown[m.start(2):m.end(2)]
        try:
            parsed = parse_cb_href(href, require_kind=require_kind)
        except CrosslinkError:
            continue
        if parsed is None:
            continue
        ref, query, ref_text, _ = parsed
        block = alone and drawn < MAX_EMBEDS_PER_PAGE
        drawn += block
        embed = ProseEmbed(caption=caption, raw_href=href, ref_text=ref_text, ref=ref, query=query,
                           line=markdown.count("\n", 0, m.start()) + 1, is_block=block)
        replacement = render(embed, block)
        if replacement is not None:
            edits.append((m.start(), m.end(), replacement))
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
    ``block``: whether the picture stands alone in its paragraph, the first
    :data:`MAX_EMBEDS_PER_PAGE` of which a page draws in place. Any other
    (in a sentence, a heading, a table, or past that many) is a link.
    """
    embeds = extract_embeds(markdown, require_kind=require_kind)
    table: dict[str, dict[str, Any]] = {}
    drawn = 0
    for emb in embeds:
        if emb.error or emb.ref is None or emb.raw_href in table:
            continue
        link = ProseLink(
            label=emb.caption, raw_href=emb.raw_href, ref_text=emb.ref_text, ref=emb.ref, query=emb.query, line=emb.line,
            start=0, end=0, href_start=0, href_end=0,
        )
        payload = resolve_route(link)
        if payload is None:
            continue
        block = emb.is_block and drawn < MAX_EMBEDS_PER_PAGE
        drawn += block
        table[emb.raw_href] = {**payload, "block": block}
    return table


def extract_notebook_markdown(notebook_path: Path) -> list[tuple[int, str]]:
    """Return ``(1-based cell index, source text)`` for every Markdown cell of an ``.ipynb``."""
    try:
        data = json.loads(notebook_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    cells = data.get("cells") if isinstance(data, dict) else None
    if not isinstance(cells, list):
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
    return out


def collect_record_prose(record: dict, base_dir: Optional[Path] = None) -> list[tuple[str, str, Optional[str]]]:
    """Return ``(surface_label, markdown_text, owner_claim_name)`` entries owned by *record*.

    Covers asset ``docs`` / ``docs_path``, ``Note`` files, ``Notebook`` Markdown
    cells, ``Pipeline`` README + ``site_pages``, and ``Claim`` ``body``.
    """
    kind = record.get("kind")
    entries: list[tuple[str, str, Optional[str]]] = []

    if kind == "Claim":
        body = record.get("body")
        if isinstance(body, str) and body:
            owner_name = (record.get("ref") or {}).get("name")
            entries.append(("body", body, owner_name))

    # Inline or file-backed write-up (`docs`)
    docs = record.get("docs")
    if isinstance(docs, dict):
        if isinstance(docs.get("text"), str) and docs["text"]:
            entries.append(("docs", docs["text"], None))
        elif isinstance(docs.get("path"), str):
            p = Path(docs["path"])
            if not p.is_absolute() and base_dir is not None:
                p = base_dir / p
            if p.is_file():
                try:
                    entries.append((docs["path"], p.read_text(encoding="utf-8"), None))
                except OSError:
                    pass

    # Note file (when not already read via docs)
    if kind == "Note":
        loc = record.get("location") or {}
        rp = loc.get("resolved_path") or loc.get("path")
        if isinstance(rp, str):
            p = Path(rp)
            if not p.is_absolute() and base_dir is not None:
                p = base_dir / p
            if p.is_file() and not any(lbl == loc.get("path") for lbl, _, _ in entries):
                try:
                    entries.append((loc.get("path") or str(p), p.read_text(encoding="utf-8"), None))
                except OSError:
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
                for cell_idx, cell_text in extract_notebook_markdown(p):
                    entries.append((f"{loc.get('path') or p.name}#cell-{cell_idx}", cell_text, None))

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
                    except OSError:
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
        if ref.kind not in ("claim", "table"):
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
