"""A pipeline's own site pages in the React site: their navigation, and the syntax the shell does not draw.

Sphinx reads ``index_toc.md``, at the root of a pipeline's site folder, into
the front page: its toctrees list the pages of the site's navigation, in the
author's order, each under its caption, and anything else in it is text on
the front page. The React writer reads it the same way (:func:`navigation`),
for the shell's page list (``web/src/pages/PipelinePage.tsx``); a page it
does not list is still built and opened by a link. Without one, every page is
listed, by folder.

A toctree's entries are read as Sphinx reads a document's name, relative to
the page it is written on (``web/src/sitePages.ts`` reads the entries of a
toctree inside a page the same way, in the browser).
"""

from __future__ import annotations

import posixpath
import re
from typing import Iterable, Optional

#: The file whose toctrees are the navigation and whose other text is the front page's.
INDEX_TOC = "index_toc.md"

#: A MyST directive's opening fence: its indent, its fence and its name.
_DIRECTIVE = re.compile(r"^([ \t]*)(`{3,}|~{3,}|:{3,})[ \t]*\{([^}\s]+)\}([^\n]*)$", re.M)
#: A role, at its name: {name}`…`.
_ROLE = re.compile(r"\{([A-Za-z][\w:.+-]*)\}(?=`)")
#: A fenced block, from its opening fence to its closing one: code, unless its info is a directive's ({name}).
#: Its closing fence may be indented otherwise than its opening one (CommonMark allows up to three spaces; in a list, more).
_FENCE = re.compile(r"^([ \t]*)(`{3,}|~{3,})([^\n]*)\n.*?(?:^[ \t]*\2[`~]*[ \t]*$|\Z)", re.S | re.M)
#: Code inline, or a role's text after its name: `{toctree}` written as code in a sentence is code.
_INLINE = re.compile(r"(\{[A-Za-z][\w:.+-]*\})?(`+)(?!`)([^\n]*?[^`\n])\2(?!`)")
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_WEB = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://|^mailto:")
_DOC_SUFFIX = re.compile(r"\.(md|ipynb|rst|txt)$", re.I)


def _blank(match: re.Match) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


#: The directives whose body is code: what is written in one is shown, not read.
_CODE_DIRECTIVES = frozenset({"code", "code-block", "code-cell", "sourcecode", "literalinclude"})


def _is_directive_fence(info: str) -> bool:
    """Whether a fence's info names a directive whose body is MyST (not code, as ``{code-block}``'s is)."""
    named = re.match(r"\s*\{([^}\s]+)\}", info)
    return bool(named) and named.group(1) not in _CODE_DIRECTIVES


def _inside_blanked(match: re.Match) -> str:
    """A directive's fenced block with the code inside it blanked: its opening and closing fences kept."""
    whole = match.group(0)
    head, newline, rest = whole.partition("\n")
    last = rest.rfind("\n")
    closing = rest[last + 1 :] if last >= 0 else rest
    if re.fullmatch(rf"[ \t]*{re.escape(match.group(2))}[`~]*[ \t]*", closing):
        body, tail = (rest[:last], rest[last:]) if last >= 0 else ("", rest)
    else:
        body, tail = rest, ""
    return head + newline + _code_blanked(body) + tail


def _code_blanked(text: str) -> str:
    """The text with its comments and code as spaces, so that what is found is where it is."""
    text = _COMMENT.sub(_blank, text)
    # a directive's fence is kept whole (its closing fence is not taken for another's opening); code's is blanked
    text = _FENCE.sub(lambda m: _inside_blanked(m) if _is_directive_fence(m.group(3)) else _blank(m), text)

    def inline(m: re.Match) -> str:
        if m.group(1):  # a role: its name and backticks stay, its text goes
            return m.group(1) + m.group(2) + " " * len(m.group(3)) + m.group(2)
        return _blank(m)

    return _INLINE.sub(inline, text)


def _closing(text: str, start: int, indent: str, fence: str) -> int:
    """Where the directive opened by *fence* before *start* ends: just after its closing fence, or the text's end."""
    closing = re.compile(rf"^[ \t]*{re.escape(fence[0])}{{{len(fence)},}}[ \t]*$", re.M)
    found = closing.search(text, start)
    return found.end() if found else len(text)


def toctrees(text: str) -> list:
    """The toctrees of a page, in order: their entries and options, and where each lies in the text.

    Each is ``{"entries": [(title or None, target)], "caption", "hidden", "glob",
    "maxdepth", "span": (start, end)}``; options are read as ``:name: value``
    lines, or from a ``---`` block at the top of the body.
    """
    blanked = _code_blanked(text)
    found = []
    for match in _DIRECTIVE.finditer(blanked):
        if match.group(3) != "toctree":
            continue
        indent, fence = match.group(1), match.group(2)
        body_start = match.end() + 1
        end = _closing(blanked, body_start, indent, fence)
        body = text[body_start:end]
        body = body[: body.rfind(fence[0] * len(fence))] if fence[0] * len(fence) in body else body
        lines = body.splitlines()
        options: dict = {}
        if lines and lines[0].strip() == "---":
            closing = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
            if closing is not None:
                for line in lines[1:closing]:
                    key, _, value = line.partition(":")
                    options[key.strip()] = value.strip()
                lines = lines[closing + 1 :]
        entries = []
        for line in lines:
            entry = line.strip()
            if not entry:
                continue
            option = re.match(r"^:([\w-]+):\s*(.*)\Z", entry)
            if option:
                options[option.group(1)] = option.group(2).strip()
                continue
            titled = re.match(r"^(.*\S)\s*<([^<>]+)>\Z", entry)
            entries.append((titled.group(1), titled.group(2).strip()) if titled else (None, entry))
        try:
            maxdepth = int(options.get("maxdepth", ""))
        except ValueError:
            maxdepth = None
        found.append(
            {
                "entries": entries,
                "caption": options.get("caption") or None,
                "hidden": "hidden" in options and options["hidden"].lower() not in ("false", "0"),
                "glob": "glob" in options and options["glob"].lower() not in ("false", "0"),
                "maxdepth": maxdepth,
                "span": (match.start(), end),
            }
        )
    return found


def without_toctrees(text: str) -> str:
    """The text with its toctrees taken out: what ``index_toc.md`` puts on the front page beside them."""
    out, at = [], 0
    for toc in toctrees(text):
        start, end = toc["span"]
        out.append(text[at:start])
        at = end
    out.append(text[at:])
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def glob_regex(pattern: str) -> "re.Pattern":
    """A toctree glob as Sphinx reads it: ``*`` and ``?`` within one folder, ``**`` across folders,
    ``[...]`` a class of characters but ``/``, and a ``[`` with no ``]`` the character itself."""
    i, n, out = 0, len(pattern), []
    while i < n:
        c = pattern[i]
        i += 1
        if c == "*":
            if i < n and pattern[i] == "*":
                i += 1
                out.append(".*")
            else:
                out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = i
            if j < n and pattern[j] == "!":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                out.append("\\[")
            else:
                stuff = pattern[i:j].replace("\\", "\\\\")
                i = j + 1
                if stuff.startswith("!"):
                    stuff = "^/" + stuff[1:]
                elif stuff.startswith("^"):
                    stuff = "\\" + stuff
                out.append(f"[{stuff}]")
        else:
            out.append(re.escape(c))
    try:
        return re.compile("".join(out) + r"\Z")
    except re.error:  # a class that is none, [9-1]: it names no page but its own text
        return re.compile(re.escape(pattern) + r"\Z")


def is_web(target: str) -> bool:
    return bool(_WEB.match(target.strip()))


def resolve(target: str, page: str, pages: Iterable[str], glob: bool = False) -> list:
    """The site pages a toctree entry on *page* names, as Sphinx reads a document's name.

    Relative to the page's folder, or to the site folder with a leading
    ``/``; with or without ``.md``. A *glob* entry names every page it
    matches, sorted, but *page* itself. None for ``self``, a web address,
    one that climbs out of the site folder, or a page the site lacks.
    """
    pages = list(pages)
    target = target.strip()
    if not target or target == "self" or is_web(target):
        return []
    folder = posixpath.dirname(page)
    joined = target[1:] if target.startswith("/") else posixpath.join(folder, target)
    name = posixpath.normpath(joined)
    if name.startswith("..") or name.startswith("/"):
        return []
    bare = _DOC_SUFFIX.sub("", name)
    if glob and any(c in bare for c in "*?["):
        pattern = glob_regex(bare)
        return sorted(p for p in pages if p != page and pattern.match(_DOC_SUFFIX.sub("", p)))
    for p in pages:
        if p == name:
            return [p]
    for p in pages:
        if _DOC_SUFFIX.sub("", p) == bare:
            return [p]
    return []


def toctree_entries(toc: dict, page: str, names: Iterable[str]) -> list:
    """Each entry of a toctree on *page* with the pages it names: ``(title, target, [page, …])``, as Sphinx lists them.

    An untitled entry with ``*``, ``?`` or ``[`` in a ``:glob:`` toctree names
    every page it matches that no entry before it named (Sphinx takes each
    page it lists out of the pool a later pattern matches); a titled one is
    never a pattern.
    """
    names = list(names)
    pool = set(names) - {page}
    out = []
    for title, target in toc["entries"]:
        if toc["glob"] and title is None and not is_web(target) and any(c in target for c in "*?["):
            found = resolve(target, page, sorted(pool), glob=True)
        else:
            found = resolve(target, page, names)
        pool.difference_update(found)
        out.append((title, target, found))
    return out


def toc_children(pages: dict, notebooks: Optional[dict] = None) -> dict:
    """The pages each page's own toctrees name, in order, each once: a toctree's second level.

    A name in *notebooks* (one of the pipeline's notebooks, by a name a toctree
    may give it: :func:`notebook_names`) is listed too.
    """
    names = list(pages) + [n for n in (notebooks or {}) if n not in pages]
    children = {}
    for page, text in pages.items():
        named: list = []
        for toc in toctrees(text):
            for _, _, pages_found in toctree_entries(toc, page, names):
                for found in pages_found:
                    if found != page and found not in named:
                        named.append(found)
        if named:
            children[page] = named
    return children


def _humane(folder: str) -> str:
    # The first letter alone: "GDP_notes" is "GDP notes", where str.capitalize gives "Gdp notes"
    words = (part.replace("_", " ").replace("-", " ").strip() for part in folder.split("/"))
    return " / ".join(part[:1].upper() + part[1:] for part in words)


def notebook_names(pipeline_slug: str, notebooks: Iterable[tuple], site_folder: Optional[str]) -> dict:
    """The names a toctree may give each of the pipeline's notebooks, to ``{"id": its record's ID, "title"}``.

    *notebooks* holds ``(record ID, the notebook's file, its name)``. Sphinx builds a
    pipeline's notebooks at ``cb/notebooks/<pipeline>/<file's stem>``; a
    notebook kept in the site folder is named by its path there as well.
    """
    names: dict = {}
    for record_id, path, title in notebooks:
        if not path:
            continue
        shown = {"id": record_id, "title": title or posixpath.splitext(posixpath.basename(path.replace(chr(92), "/")))[0]}
        names[f"cb/notebooks/{pipeline_slug}/{posixpath.splitext(posixpath.basename(path.replace(chr(92), '/')))[0]}.ipynb"] = shown
        if site_folder:
            relative = posixpath.relpath(path.replace(chr(92), "/"), site_folder.replace(chr(92), "/"))
            if not relative.startswith(".."):
                names.setdefault(relative, shown)
    return names


def unshown_notebooks(index_toc: Optional[str], pages: dict, notebooks: dict, site_files: Iterable[str]) -> list:
    """The notebooks of the site folder ``index_toc.md`` lists that are none of the pipeline's: the site cannot draw them."""
    if index_toc is None:
        return []
    loose = [f for f in site_files if f.lower().endswith(".ipynb") and f not in notebooks]
    found: list = []
    for toc in toctrees(index_toc):
        for title, target, pages_found in toctree_entries(toc, INDEX_TOC, list(pages) + list(notebooks)):
            if is_web(target) or pages_found:
                continue
            for name in resolve(target, INDEX_TOC, loose, toc["glob"] and title is None):
                if name not in found:
                    found.append(name)
    return found


def unfound_entries(index_toc: Optional[str], pages: dict, notebooks: dict, site_files: Iterable[str]) -> list:
    """What ``index_toc.md`` lists by name that is no page and no notebook: a misspelled one was left out without a word."""
    names = [*pages, *notebooks, *(f for f in site_files if f.lower().endswith(".ipynb"))]
    found: list = []
    for toc in toctrees(index_toc) if index_toc else []:
        for title, target, pages_found in toctree_entries(toc, INDEX_TOC, names):
            pattern = toc["glob"] and title is None and any(c in target for c in "*?[")
            if not (pages_found or pattern or is_web(target) or target.strip() in ("", "self") or target in found):
                found.append(target)
    return found


def navigation(pages: dict, index_toc: Optional[str], unlisted: Iterable[str] = (), notebooks: Optional[dict] = None) -> list:
    """The pipeline's page list: groups of ``{"caption", "items"}``, each item ``{"page"|"notebook"|"url", "title"?, "children"?}``.

    An entry naming one of the pipeline's notebooks (a name in *notebooks*,
    from :func:`notebook_names`) is ``{"notebook": its record's ID, "title"}``.

    With *index_toc* (its text), one group per toctree in it, in order, with
    its caption; its entries' own toctrees' pages nest under them. Without,
    every page but those in *unlisted* (another record's write-up, shown on
    that record's page), the site folder's own first, then each folder's,
    its ``index.md`` first.
    """
    notebooks = notebooks or {}
    children = toc_children(pages, notebooks)
    names = list(pages) + [n for n in notebooks if n not in pages]

    def item(page: str, title: Optional[str], seen: frozenset, depth: int) -> dict:
        if page not in pages:
            return {"notebook": notebooks[page]["id"], "title": title or notebooks[page]["title"]}
        it = {"page": page}
        if title:
            it["title"] = title
        if depth < 4:
            kids = [item(c, None, seen | {c}, depth + 1) for c in children.get(page, []) if c not in seen]
            if kids:
                it["children"] = kids
        return it

    if index_toc is not None:
        groups = []
        for toc in toctrees(index_toc):
            items = []
            for title, target, found in toctree_entries(toc, INDEX_TOC, names):
                if is_web(target):
                    items.append({"url": target.strip(), "title": title or target.strip()})
                    continue
                for page in found:
                    items.append(item(page, title if len(found) == 1 else None, frozenset({page}), 1))
            if items:
                groups.append({"caption": toc["caption"], "items": items})
        return groups

    skip = set(unlisted)
    by_folder: dict = {}
    for page in pages:
        if page not in skip:
            by_folder.setdefault(posixpath.dirname(page), []).append(page)

    def order(page: str):
        return (posixpath.basename(page).lower() != "index.md", page.lower())

    groups = []
    for folder in sorted(by_folder, key=lambda f: (f != "", f.lower())):
        groups.append(
            {
                "caption": _humane(folder) if folder else None,
                "items": [{"page": p} for p in sorted(by_folder[folder], key=order)],
            }
        )
    return groups


# --- what the React site does not draw ------------------------------------------------

#: The directives the shell draws (web/src/components/Myst.tsx, with the parser's own): any other is
#: shown as its name, or not at all.
DRAWN_DIRECTIVES = frozenset(
    {
        "admonition", "attention", "caution", "danger", "error", "important", "hint", "note", "seealso", "tip", "warning",
        "code", "code-block", "sourcecode", "code-cell", "dropdown", "blockquote", "epigraph", "pull-quote",
        "figure", "image", "table", "list-table", "csv-table", "aside", "margin", "sidebar", "topic", "glossary",
        "math", "div", "toctree", "index",
    }
)
#: The roles the shell draws; any other is shown as written.
DRAWN_ROLES = frozenset(
    {
        "abbr", "abbreviation", "sub", "subscript", "sup", "superscript", "u", "underline", "kbd", "keyboard",
        "del", "delete", "strike", "math", "ref", "numref", "eq", "doc", "download", "term", "sc", "smallcaps",
        "span", "index",
    }
)


def _what(kind: str, name: str) -> str:
    if name.startswith("cite") or name == "bibliography":
        detail = "no bibliography: shown as its key"
    elif name.startswith("glue"):
        detail = "a value glued in a notebook, which a site page cannot read"
    elif name in ("include", "literalinclude"):
        detail = "another file's text is not included"
    elif kind == "directive":
        detail = "not drawn"
    else:
        detail = "shown as written"
    return f"the {{{name}}} {kind} ({detail})"


def not_drawn(text: str) -> list:
    """The Sphinx syntax of a page the React site does not draw, as ``(line, what)``, in the order of the text.

    A directive or role the shell has no drawing for (``eval-rst``,
    ``include``, ``raw``, sphinx-design's ``grid`` and ``card``, a
    ``{cite}`` with no bibliography, …); none from code or a comment.
    """
    blanked = _code_blanked(text)
    found = []
    for match in _DIRECTIVE.finditer(blanked):
        name = match.group(3)
        if name not in DRAWN_DIRECTIVES:
            found.append((match.start(3), _what("directive", name)))
    for match in _ROLE.finditer(blanked):
        name = match.group(1)
        if name not in DRAWN_ROLES:
            found.append((match.start(1), _what("role", name)))
    return sorted((text.count("\n", 0, at) + 1, what) for at, what in found)


def describe(found: list) -> str:
    """``(line, what)`` pairs as one phrase: each kind once, with its lines."""
    lines: dict = {}
    for line, what in found:
        lines.setdefault(what, []).append(line)
    parts = []
    for what, at in lines.items():
        at = list(dict.fromkeys(at))
        where = f"line {at[0]}" if len(at) == 1 else "lines " + ", ".join(map(str, at))
        parts.append(f"{what} on {where}")
    return "; ".join(parts)
