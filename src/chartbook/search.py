"""Search by name and by text across ChartBook catalog and pipeline records."""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any, Iterable, Mapping, NamedTuple
from urllib.parse import unquote

from chartbook import chartwords

#: Words so common that a search neither asks a record for them nor shows the words around them, unless they are all
#: that was typed. What was typed is still found whole with them in it ("curve at the end"). The site's search has the
#: same list (STOP_WORDS in web/src/search.ts): web/test/search_cases.json holds both to it.
STOP_WORDS = ("a", "an", "and", "at", "in", "of", "the", "to")

#: How well a record matches, best first. A record "says" a search where it has what was typed, as typed; it "has each
#: word" where each word of it starts a word there, in any order. The site's search has the same table (RANKS in
#: web/src/search.ts), and web/test/search_cases.json asks both for one order.
RANKS = {
    "name_starts": 0,  # its name begins with what was typed
    "name_says": 1,
    "name_words": 1.1,  # its name has each word
    "claim_says": 1.2,  # a claim's body, or the key of one of its values: what a claim says is what it is
    "claim_words": 1.3,  # a claim's name, body and keys have each word
    "column": 1.5,  # a dataset or a table has a column of that very name, or a table a row of that very key
    "tag": 2,
    "description": 3,
    "id": 4,
    "column_part": 4.5,  # a column's name or a row's key says it
    "source": 4.6,  # its source or provider is called so, or a link to one ends in that code (DGS10)
    "maintainer": 4.7,  # a pipeline that this person maintains, or contributes to
    "maintained": 4.8,  # and what that pipeline makes
    "text": 5,  # its write-up, its pipeline's pages, a notebook's markdown, or a chart's note, lines and bands say it
    "words": 6,  # each word is somewhere in the record
    "letters": 7,  # the letters typed, in order and close together, in its name or the last part of its ID
}

_KIND_ALIASES = {
    "data": "dataframe",
    "dataframes": "dataframe",
    "dataframe": "dataframe",
    "charts": "chart",
    "chart": "chart",
    "claims": "claim",
    "claim": "claim",
    "tables": "table",
    "table": "table",
    "notes": "note",
    "note": "note",
    "files": "file",
    "file": "file",
    "models": "model",
    "model": "model",
    "notebooks": "notebook",
    "notebook": "notebook",
    "pipelines": "pipeline",
    "pipeline": "pipeline",
    "note_collection": "note_collection",
    "note_collections": "note_collection",
    "note-collection": "note_collection",
    "note-collections": "note_collection",
    "collection": "note_collection",
    "collections": "note_collection",
}

_ACCENTS_RE = re.compile("[\u0300-\u036f]")
_PLAIN_LETTERS = str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ß": "ss"})  # not a letter and an accent to Unicode, though a reader types them so
_OF_ANOTHER_LENGTH_RE = re.compile("[ßİ\u0300-\u036f]")  # what folding makes longer or shorter
_NOT_IN_A_WORD = r"(?<![^\W_])"
_A_WORD = re.compile(_NOT_IN_A_WORD + r"[^\W_]")  # its first letter
_AN_ADDRESS_RE = re.compile(r"\]\([^)\n]{0,300}\)")  # a link's address, which a page does not show; so short that a `(` never closed costs little
_PLAIN_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_PLAIN_MARKUP_RE = re.compile(r"<[^>]*>|\{[^}]*\}|(?<!&)#|^[ \t]*>", re.MULTILINE)
_WS_RE = re.compile(r"\s+")


def normalize_kind(kind: str) -> str:
    """Normalize a user-supplied asset type or alias to its canonical lowercase kind."""
    cleaned = kind.strip().lower()
    return _KIND_ALIASES.get(cleaned, cleaned)


def tags_in_other_capitals(records: Iterable[Mapping[str, Any]], tags: Iterable[str]) -> dict[str, list[str]]:
    """Of *tags*, each that some records have in other capitals (``gdp``, where they say ``GDP``), and how those are written."""
    there = {str(t).strip() for rec in records for t in (rec.get("tags") or [])}
    asked = {str(t).strip() for t in tags if str(t).strip()}
    alike = {tag: sorted(t for t in there - {tag} if t.casefold() == tag.casefold() and not (tag in there and t in asked)) for tag in sorted(asked)}
    return {tag: found for tag, found in alike.items() if found}


def folded(text: str) -> str:
    """Text as the search compares it: lowercase, Latin accents taken off, so that "zurich" finds "Zürich" (``folded`` in web/src/search.ts)."""
    low = text.lower()
    if low.isascii():
        return low
    return unicodedata.normalize("NFC", _ACCENTS_RE.sub("", unicodedata.normalize("NFD", low))).translate(_PLAIN_LETTERS)


class _Sought(NamedTuple):
    """What is looked for in a text: where *at* finds it, which is where it starts a word; and for what was typed whole, *anywhere* it is."""

    first: str
    at: re.Pattern
    anywhere: str | None = None

    def is_in(self, text: str) -> bool:
        """Whether a folded *text* has it."""
        return self.first in text and (self.at.search(text) is not None or (self.anywhere is not None and self.anywhere in text))


class _Query(NamedTuple):
    """A search as it is asked of every record: what was typed, folded, and each of its words."""

    q: str
    whole: _Sought
    words: list[_Sought]


def query_words(q: str) -> list[str]:
    """The words of a search that a record is asked for, in any order: what spaces part, without the common words (STOP_WORDS) unless there is nothing else."""
    typed = q.split()
    said = [word for word in typed if word not in STOP_WORDS]
    return said or typed


def _word_sought(word: str) -> _Sought:
    """A word where it starts a word of a text. One typed with ``-`` or ``_`` is found written with either, or a space: "ten-year" finds ``ten_year`` and "ten year"."""
    said = [part for part in re.split("[_-]+", word) if part] or [word]
    return _Sought(said[0], re.compile(_NOT_IN_A_WORD + r"[\s_-]+".join(re.escape(part) for part in said)))


def _query_of(typed: str) -> _Query:
    q = folded((typed or "").strip())
    return _Query(q, _Sought(q, re.compile(_NOT_IN_A_WORD + re.escape(q)), q), [_word_sought(word) for word in query_words(q)])


def _abbreviates(typed: str, text: str) -> bool:
    """Whether *typed* is *text*, or a piece of it, with letters left out: its letters in order, and close together.

    Close together is each of them the start of a word (``cyc``, Current Yield Curve), or all within a stretch three
    times as long as what was typed, twice from five letters on. Anywhere in a long name, nearly every word is to be
    found: ``recession`` was, in "Unemployment Rate by Duration of Unemployment, Educational Attainment ...".
    ``abbreviates`` in web/src/search.ts is the same rule.
    """
    if not typed:
        return False
    starts = "".join(text[m.start()] for m in _A_WORD.finditer(text))
    if typed in starts:
        return True
    longest = len(typed) * (3 if len(typed) < 5 else 2)
    for begin, ch in enumerate(text):
        if ch != typed[0]:
            continue
        j = 0
        for letter in text[begin:begin + longest]:
            if letter == typed[j]:
                j += 1
                if j == len(typed):
                    return True
    return False


def _text_of(record: Mapping[str, Any]) -> str:
    pages = record.get("pages")
    page_vals = list(pages.values()) if isinstance(pages, Mapping) else []
    of_a_chart = [" · ".join(chartwords.words_of(record))] if _is(record, "chart") else []
    parts = [record.get("body"), *of_a_chart, record.get("docs_text"), record.get("search_text"), *page_vals]
    return "\n\n".join(p for p in parts if isinstance(p, str) and p)


def _plain_text(raw: str) -> str:
    text = _PLAIN_LINK_RE.sub(r"\1", raw)
    text = _PLAIN_MARKUP_RE.sub("", text)
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def _place(text: str, sought: _Sought) -> tuple[int, int] | None:
    """Where *text* first says what is sought, and how much of *text* that is: where it starts a word before where it is inside one."""
    low = folded(text)
    if not sought.first or sought.first not in low:
        return None
    started = sought.at.search(low)
    if started is not None:
        at, length = started.start(), started.end() - started.start()
    elif sought.anywhere is not None:
        at, length = low.find(sought.anywhere), len(sought.anywhere)
    else:
        return None
    if len(low) != len(text) or _OF_ANOTHER_LENGTH_RE.search(text):  # folding changes a length there: count in the text itself, letter by letter
        units = [len(folded(ch)) for ch in text]
        begun = seen = 0
        while begun < len(text) and seen + units[begun] <= at:
            seen += units[begun]
            begun += 1
        last = begun
        covered = 0
        while last < len(text) and not (covered >= length and units[last]):  # an accent written after the last letter is with it
            covered += units[last]
            last += 1
        at, length = begun, last - begun
    return at, length


def _snippet(record: Mapping[str, Any], sought: _Sought) -> str | None:
    """The words around the first place a record's text says what is sought, as a page shows them."""
    if not sought.first:
        return None
    raw = _text_of(record)
    if not raw:
        return None
    # Only what is around the word is cleaned: over a whole write-up of 1 MB with a `<` never closed, that took 30 s
    lowered = folded(raw)
    scale = len(raw) / len(lowered) if lowered else 1  # folding can change a length a little: the pieces are wide enough
    places = [found.start() for _, found in zip(range(5), sought.at.finditer(lowered))] if sought.first in lowered else []
    at = -1
    while sought.anywhere is not None and len(places) < 5:  # one within a link's address or a tag is not in the text a page shows: the next may be
        at = lowered.find(sought.anywhere, at + 1)
        if at < 0:
            break
        if at not in places:
            places.append(at)
    around = []
    for at in places:
        at = int(at * scale)
        first, last = max(0, at - 400), at + len(sought.first) + 600
        around.append((raw[first:last], first > 0, last < len(raw)))
    if not around:  # written in the source as character references
        around.append((raw[:20_000], False, len(raw) > 20_000))
    for clean in (_plain_text, lambda piece: _WS_RE.sub(" ", html.unescape(piece)).strip()):
        for piece, cut_before, cut_after in around:
            text = clean(piece)
            placed = _place(text, sought)
            if placed is None:
                continue
            idx, length = placed
            link = None if clean is _plain_text else next((m for m in _PLAIN_LINK_RE.finditer(text) if m.start() <= idx < m.end()), None)
            if link is not None:
                # Said by a link's address (`#ten_year`, the key of a value): a page shows the link's text there, and so does this
                before, label, after = _plain_text(text[: link.start()]), _plain_text(link.group(1)), _plain_text(text[link.end():])
                before += " " if before and text[link.start() - 1].isspace() else ""
                idx, length = len(before), len(label)
                text = before + label + (" " if after and text[link.end(): link.end() + 1].isspace() else "") + after
            start, end = max(0, idx - 45), idx + length + 85
            prefix = "…" if start > 0 or cut_before else ""
            suffix = "…" if end < len(text) or cut_after else ""
            return f"{prefix}{text[start:end].strip()}{suffix}"
    return None


def _is(record: Mapping[str, Any], kind: str) -> bool:
    return normalize_kind(str(record.get("kind") or "")) == kind


def _column_names(record: Mapping[str, Any]) -> list[str]:
    """A dataset's column names, as written."""
    columns = record.get("columns")
    if not _is(record, "dataframe") or not isinstance(columns, list):
        return []
    return [c["name"] for c in columns if isinstance(c, Mapping) and isinstance(c.get("name"), str)]


def _key_names(record: Mapping[str, Any]) -> list[str]:
    """The keys of a claim's values, as written."""
    values = record.get("values")
    return [str(key) for key in values] if _is(record, "claim") and isinstance(values, Mapping) else []


def _named(names: list[str], sought: _Sought) -> tuple[str, int] | None:
    """Of *names*, the one a search says, the one it names whole before one it is a part of; and how many more say it."""
    hits = [name for name in names if sought.is_in(folded(name))]
    if not hits:
        return None
    whole = [name for name in hits if folded(name) == sought.anywhere]
    begun = [name for name in hits if sought.anywhere is not None and folded(name).startswith(sought.anywhere)]
    return (whole or begun or hits)[0], len(hits) - 1


class _Part(NamedTuple):
    """What a record is found by that its own line does not say: a table's column, row or value, a source, or who maintains it."""

    what: str
    name: str


def _texts(value: Any) -> list[str]:
    return [one for one in (value if isinstance(value, list) else [value]) if isinstance(one, str) and one.strip()]


def _keepers_of(records: Iterable[Mapping[str, Any]]) -> dict[str, list[_Part]]:
    """By a pipeline's ID, who maintains it and who else worked on it (``keepersOf`` in web/src/search.ts)."""
    return {
        str(r.get("id")): [*(_Part("maintainer", one) for one in _texts(r.get("maintainer"))), *(_Part("contributor", one) for one in _texts(r.get("contributors")))]
        for r in records if _is(r, "pipeline")
    }


def _code_of(link: str) -> str:
    """The series or file a link to a source ends in: ``https://fred.stlouisfed.org/series/DGS10`` is DGS10. Its site and folders are no name of the data."""
    path = re.sub(r"#.*$", "", re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://[^/]*", "", link)).rstrip("/")
    return unquote(re.split("[/=]", path)[-1])


def _table_parts(record: Mapping[str, Any]) -> list[_Part]:
    """A table's columns, and the keys of its rows and of its values, as written; a claim's too where a table is its data."""
    from chartbook.writers.values import key_columns, row_key

    parts: list[_Part] = []
    table, values = record.get("table"), record.get("values")
    if isinstance(table, Mapping) and (_is(record, "table") or _is(record, "claim")):
        parts += [_Part("column", name) for name in _texts(table.get("columns"))]
        keys = key_columns(table)
        rows = table.get("rows")
        if keys and isinstance(rows, list):
            parts += [_Part("row", row_key(row, keys)) for row in rows if isinstance(row, Mapping)]
    if _is(record, "table") and isinstance(values, Mapping):
        parts += [_Part("value", str(key)) for key in values]
    return parts


def _source_parts(record: Mapping[str, Any]) -> list[_Part]:
    """What the data of a record comes from: its sources, its providers, and the code each link to one ends in."""
    names = [*_texts(record.get("sources")), *_texts(record.get("providers")), *filter(None, map(_code_of, _texts(record.get("provider_links"))))]
    return [_Part("source", name) for name in dict.fromkeys(names)]


def _said_by(among: list[_Part], sought: _Sought) -> tuple[_Part, int] | None:
    """Of *among*, the one a search says where a word starts, the one it names whole first; and how many more of its kind say it."""
    hits = [part for part in among if sought.at.search(folded(part.name))]
    if not hits:
        return None
    best = next((part for part in hits if folded(part.name) == sought.anywhere), hits[0])
    return best, sum(part.what == best.what for part in hits) - 1


class _Fields(NamedTuple):
    """A record's own words, folded: its name, tags, description and ID; a dataset's columns; a claim's body as its page shows it, and the keys of its values.

    ``id`` has each way the ID is written on a line of its own (:func:`_ids_of`), and ``local`` is its last part.
    """

    name: str
    tags: list[str]
    description: str
    id: str
    columns: list[str]
    body: str
    keys: list[str]
    local: str
    parts: list[_Part]  # of a table
    sources: list[_Part]
    keepers: list[_Part]


def _name_of(record: Mapping[str, Any]) -> str:
    """What a record is called where a site lists it: its name, and for an asset whose entry gives none, its key.

    A site shows such an asset by its key, never untitled (the React
    writer's view), and its search finds it by that name. The key is the
    last part of its ID; a pipeline's ID is not its name.
    """
    name = str(record.get("name") or "")
    if name.strip():
        return name
    _owner, colon, local = str(record.get("id") or "").rpartition(":")
    kind = normalize_kind(str(record.get("kind") or ""))
    return local.rpartition("/")[2] if colon and kind not in ("pipeline", "catalog", "note_collection") else name


def _ids_of(record: Mapping[str, Any]) -> tuple[str, str]:
    """A record's ID, folded, each way it is written on a line of its own; and its last part (``idsOf`` in web/src/search.ts).

    A dataset's ID is written with its kind, ``acme/rates:dataframe/yields``
    as ``chartbook search`` prints it, and without, ``acme/rates:yields`` as
    a site's page writes it in ``data.load``: a search finds it by either.
    The last part is what follows the last ``/`` or ``:``, so that letters
    typed are never found across a pipeline's name and an asset's.
    """
    written = folded(str(record.get("id") or ""))
    owner, colon, local = written.rpartition(":")
    forms = [written]
    if colon and _is(record, "dataframe"):
        if local.startswith("dataframe/"):
            forms.append(f"{owner}:{local[len('dataframe/'):]}")
        elif "/" not in local:
            forms.append(f"{owner}:dataframe/{local}")
    return "\n".join(forms), local.rpartition("/")[2]


def _fields_of(record: Mapping[str, Any], keepers: Mapping[str, list[_Part]]) -> _Fields:
    body = record.get("body") if _is(record, "claim") else None
    ids, local = _ids_of(record)
    return _Fields(
        name=folded(_name_of(record)),
        tags=[folded(str(t)) for t in (record.get("tags") or [])],
        description=folded(str(record.get("description") or "")),
        id=ids,
        columns=[folded(name) for name in _column_names(record)],
        body=folded(html.unescape(_AN_ADDRESS_RE.sub("]", body))) if isinstance(body, str) else "",
        keys=[folded(key) for key in _key_names(record)],
        local=local,
        parts=_table_parts(record),
        sources=_source_parts(record),
        keepers=keepers.get(_pipeline_id(record) or "", []),
    )


def _rank(record: Mapping[str, Any], query: _Query, f: _Fields) -> float:
    """How well a record matches, by RANKS, as the site's search ranks it (``score`` in web/src/search.ts); -1 is no match."""
    q = query.q
    if not q:
        return RANKS["name_starts"]
    # a tag as the site writes it, or with hyphens
    if q.startswith("#") and len(q) > 1 and not q[1].isspace() and any(f"#{t}".startswith(q) or ("#" + _WS_RE.sub("-", t)).startswith(q) for t in f.tags):
        return RANKS["tag"]
    if f.name.startswith(q):
        return RANKS["name_starts"]
    if q in f.name:
        return RANKS["name_says"]

    def each(*texts: str) -> bool:
        return bool(query.words) and all(any(word.is_in(text) for text in texts) for word in query.words)

    if each(f.name):
        return RANKS["name_words"]
    keyed = "\n".join(f.keys)
    if _is(record, "claim"):
        if q in f.body or any(q in key for key in f.keys):
            return RANKS["claim_says"]
        if each(f.name, f.body, keyed):
            return RANKS["claim_words"]
    tabled, sourced, kept = ([folded(part.name) for part in parts] for parts in (f.parts, f.sources, f.keepers))
    if q in f.columns or q in tabled:
        return RANKS["column"]
    if any(q in t for t in f.tags):
        return RANKS["tag"]
    if q in f.description:
        return RANKS["description"]
    if q in f.id:
        return RANKS["id"]

    def begins_a_word(texts: list[str]) -> bool:
        return any(query.whole.at.search(text) for text in texts)

    if ("\n" not in q and any(q in column for column in f.columns)) or begins_a_word(tabled):
        return RANKS["column_part"]
    if begins_a_word(sourced):
        return RANKS["source"]
    if begins_a_word(kept):
        return RANKS["maintainer" if _is(record, "pipeline") else "maintained"]
    words = folded(html.unescape(_text_of(record)))
    if q in words:
        return RANKS["text"]
    if each(f.name, "\n".join(f"#{t}" for t in f.tags), f.description, f.id, "\n".join(f.columns), keyed, words, *tabled, *sourced, *kept):
        return RANKS["words"]
    compact = "".join(q.split())
    if len(compact) >= 3 and (_abbreviates(compact, f.name) or _abbreviates(compact, f.local)):
        return RANKS["letters"]
    return -1


def _said(record: Mapping[str, Any], rank: float, query: _Query, f: _Fields) -> str | None:
    """What of a record said so, where its own line does not: the words around it, the dataset's column, the key of a claim's value, or another part of it: a table's column or row, a source, who maintains it."""

    def part(what: str, hit: tuple[str, int]) -> str:
        return f"{what} {hit[0]}" + (f" and {hit[1]} more" if hit[1] else "")

    def by(among: list[_Part], sought: _Sought) -> str | None:
        hit = _said_by(among, sought)
        return part(hit[0].what, (hit[0].name, hit[1])) if hit else None

    if rank in (RANKS["column"], RANKS["column_part"]):
        hit = _named(_column_names(record), query.whole)
        return part("column", hit) if hit else by(f.parts, query.whole)
    if rank == RANKS["source"]:
        return by(f.sources, query.whole)
    if rank in (RANKS["maintainer"], RANKS["maintained"]):
        return by(f.keepers, query.whole)
    if rank not in (RANKS["claim_says"], RANKS["claim_words"], RANKS["text"], RANKS["words"]):
        return None
    whole = _snippet(record, query.whole)
    if whole:
        return whole
    # else the first word that the result's own line does not say: a dataset's column of that name, the words around it, or the key of a claim's value
    line = (f.name, "\n".join(f"#{t}" for t in f.tags), f.description, f.id)
    for sought in (query.whole, *query.words):
        if any(sought.is_in(text) for text in line):
            continue
        column = _named(_column_names(record), sought)
        if column:
            return part("column", column)
        around = None if sought is query.whole else _snippet(record, sought)
        if around:
            return around
        key = _named(_key_names(record), sought)
        if key:
            return part("value", key)
        other = by([*f.parts, *f.sources, *f.keepers], sought)
        if other:
            return other
    return None


def _pipeline_id(record: Mapping[str, Any]) -> str | None:
    if record.get("pipeline"):
        return str(record["pipeline"])
    if normalize_kind(str(record.get("kind") or "")) == "pipeline":
        return str(record.get("id") or "")
    return None


def _matches_pipeline(pid: str | None, filters: set[str]) -> bool:
    if not filters:
        return True
    if not pid:
        return False
    low = pid.lower()
    short = low.rsplit("/", 1)[-1]
    return low in filters or short in filters


def _note_path(rec: Mapping[str, Any]) -> str:
    loc = rec.get("location")
    if isinstance(loc, Mapping):
        p = loc.get("path") or loc.get("resolved_path")
        if isinstance(p, str):
            return p
    return str(rec.get("id") or "")


def _is_notebook_record(rec: Mapping[str, Any]) -> bool:
    if normalize_kind(str(rec.get("kind") or "")) == "notebook":
        return True
    if rec.get("format") == "notebook":
        return True
    return _note_path(rec).lower().endswith(".ipynb")


def _lead_sort_key(rec: Mapping[str, Any]) -> tuple[int, int, str, str]:
    path = _note_path(rec).replace("\\", "/").lstrip("./")
    parts = [p for p in path.split("/") if p]
    depth = len(parts)
    basename = parts[-1].lower() if parts else ""
    is_nb = _is_notebook_record(rec)
    if rec.get("lead") is True:
        tier = 0
    elif basename == "index.md":
        tier = 1
    elif not is_nb:
        tier = 2
    else:
        tier = 3
    return (tier, depth, path.lower(), str(rec.get("name") or rec.get("id") or "").lower())


def build_note_collections(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Group notes/notebooks with ``collection`` set, choosing the lead note per the 4-step rule."""
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for rec in records:
        kind = normalize_kind(str(rec.get("kind") or ""))
        if kind not in ("note", "notebook"):
            continue
        col = rec.get("collection")
        if not isinstance(col, str) or not col.strip():
            continue
        pid = str(rec.get("pipeline") or "")
        groups.setdefault((pid, col.strip()), []).append(rec)

    out: list[dict[str, Any]] = []
    for (pid, col), items in sorted(groups.items()):
        ordered = sorted(items, key=_lead_sort_key)
        lead = ordered[0]
        tags: list[str] = []
        for item in ordered:
            for t in item.get("tags") or []:
                if str(t) not in tags:
                    tags.append(str(t))
        docs_text = "\n".join(f"{it.get('name', '')} {it.get('description', '')}" for it in ordered)
        out.append(
            {
                "kind": "note_collection",
                "id": f"{pid}:note_collection/{col}" if pid else f"note_collection/{col}",
                "collection": col,
                "pipeline": pid,
                "name": str(lead.get("name") or col),
                "description": str(lead.get("description") or f"{len(ordered)} notes in {col}"),
                "lead_id": str(lead.get("id") or ""),
                "note_count": len(ordered),
                "tags": tags,
                "docs_text": docs_text,
            }
        )
    return out


def search_records(
    records: Iterable[Mapping[str, Any]],
    *,
    query: str = "",
    kinds: Iterable[str] | None = None,
    pipelines: Iterable[str] | None = None,
    tags: Iterable[str] | None = None,
    sort: str = "relevance",
) -> dict[str, Any]:
    """Search and filter catalog/pipeline records, by the rules of the site's Search page."""
    asked = _query_of(query)
    kind_set = {normalize_kind(k) for k in (kinds or []) if str(k).strip()}
    pipe_set = {str(p).strip().lower() for p in (pipelines or []) if str(p).strip()}
    tag_set = {str(t).strip() for t in (tags or []) if str(t).strip()}  # GDP and Gdp are two tags
    sort_mode = (sort or "relevance").strip().lower()

    raw_list = list(records)
    collections = build_note_collections(raw_list)
    keepers = _keepers_of(raw_list)
    text_matched: list[tuple[Mapping[str, Any], float, _Fields]] = []
    for rec in [*raw_list, *collections]:
        kind = normalize_kind(str(rec.get("kind") or ""))
        if kind == "catalog":
            continue
        fields = _fields_of(rec, keepers)
        rank = _rank(rec, asked, fields)
        if rank >= 0:
            text_matched.append((rec, rank, fields))

    by_type: dict[str, int] = {}
    by_pipeline: dict[str, int] = {}
    filtered: list[tuple[Mapping[str, Any], float, _Fields]] = []

    for rec, rank, fields in text_matched:
        kind = normalize_kind(str(rec.get("kind") or ""))
        pid = _pipeline_id(rec)
        rec_tags = {str(t).strip() for t in (rec.get("tags") or [])}

        match_kind = not kind_set or kind in kind_set
        match_pipe = _matches_pipeline(pid, pipe_set)
        match_tag = not tag_set or tag_set.issubset(rec_tags)

        if match_pipe and match_tag:
            by_type[kind] = by_type.get(kind, 0) + 1
        if match_kind and match_tag and pid:
            by_pipeline[pid] = by_pipeline.get(pid, 0) + 1
        if match_kind and match_pipe and match_tag:
            filtered.append((rec, rank, fields))

    # of two that match as well, by name and then by ID, as the site lists them
    filtered.sort(key=lambda item: (item[1] if sort_mode == "relevance" else 0, item[2].name, str(item[0].get("id") or "")))

    items: list[dict[str, Any]] = []
    for rec, rank, fields in filtered:
        kind = normalize_kind(str(rec.get("kind") or ""))
        out: dict[str, Any] = {
            "kind": kind,
            "id": str(rec.get("id") or ""),
            "name": str(rec.get("name") or ""),
            "description": str(rec.get("description") or ""),
        }
        if rec.get("pipeline"):
            out["pipeline"] = str(rec["pipeline"])
        if rec.get("tags"):
            out["tags"] = list(rec["tags"])
        if kind == "note_collection":
            for extra in ("collection", "lead_id", "note_count"):
                if rec.get(extra) is not None:
                    out[extra] = rec[extra]
        snip = _said(rec, rank, asked, fields)
        if snip:
            out["snippet"] = snip
        items.append(out)

    return {
        "items": items,
        "total": len(items),
        "by_type": dict(sorted(by_type.items())),
        "by_pipeline": dict(sorted(by_pipeline.items())),
    }
