"""Fuzzy and full-text search across ChartBook catalog and pipeline records."""

from __future__ import annotations

import html
import re
from typing import Any, Iterable, Mapping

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


def _is_subsequence(needle: str, haystack: str) -> bool:
    if not needle:
        return False
    j = 0
    for ch in haystack:
        if ch == needle[j]:
            j += 1
            if j == len(needle):
                return True
    return False


def _text_of(record: Mapping[str, Any]) -> str:
    pages = record.get("pages")
    page_vals = list(pages.values()) if isinstance(pages, Mapping) else []
    parts = [record.get("body"), record.get("docs_text"), record.get("search_text"), *page_vals]
    return "\n\n".join(p for p in parts if isinstance(p, str) and p)


def _plain_text(raw: str) -> str:
    text = _PLAIN_LINK_RE.sub(r"\1", raw)
    text = _PLAIN_MARKUP_RE.sub("", text)
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def _snippet(record: Mapping[str, Any], token: str) -> str | None:
    if not token:
        return None
    raw = _text_of(record)
    if not raw:
        return None
    # Only what is around the word is cleaned: over a whole write-up of 1 MB with a `<` never closed, that took 30 s
    lowered, wanted, at, around = raw.lower(), token.lower(), -1, []
    for _ in range(5):  # one within a link's address or a tag is not in the text a page shows: the next may be
        at = lowered.find(wanted, at + 1)
        if at < 0:
            break
        first, last = max(0, at - 400), at + len(token) + 600
        around.append((raw[first:last], first > 0, last < len(raw)))
    if not around:  # written in the source as character references
        around.append((raw[:20_000], False, len(raw) > 20_000))
    for clean in (_plain_text, lambda piece: _WS_RE.sub(" ", html.unescape(piece)).strip()):
        for piece, cut_before, cut_after in around:
            text = clean(piece)
            idx = text.lower().find(wanted)
            if idx < 0:
                continue
            start, end = max(0, idx - 45), idx + len(token) + 85
            prefix = "…" if start > 0 or cut_before else ""
            suffix = "…" if end < len(text) or cut_after else ""
            return f"{prefix}{text[start:end].strip()}{suffix}"
    return None


def _columns_of(record: Mapping[str, Any]) -> list[str]:
    """A dataset's column names, in lowercase."""
    columns = record.get("columns")
    return [str(c.get("name") or "").lower() for c in columns if isinstance(c, Mapping)] if isinstance(columns, list) else []


def _score_exact(record: Mapping[str, Any], q: str, words: str) -> float:
    """How well a record matches the whole query, ranked as the site's search ranks it (``score`` in web/src/search.ts)."""
    name = str(record.get("name") or "").lower()
    if name.startswith(q):
        return 0
    if q in name:
        return 1
    columns = _columns_of(record)
    if q in columns:
        return 1.5
    tags = [str(t).lower() for t in (record.get("tags") or [])]
    if any(q in t for t in tags):
        return 2
    desc = str(record.get("description") or "").lower()
    if q in desc:
        return 3
    rid = str(record.get("id") or "").lower()
    if q in rid:
        return 4
    if any(q in column for column in columns):
        return 4.5
    if q in words:
        return 5
    return -1


def _score_record(record: Mapping[str, Any], q: str, tokens: list[str]) -> tuple[float, str | None]:
    if not q:
        return 0, None
    words = html.unescape(_text_of(record)).lower()
    exact = _score_exact(record, q, words)
    if exact >= 0:
        return exact, (q if exact == 5 else None)
    if len(tokens) > 1:
        name = str(record.get("name") or "").lower()
        tags = " ".join(str(t).lower() for t in (record.get("tags") or []))
        desc = str(record.get("description") or "").lower()
        rid = str(record.get("id") or "").lower()
        meta = f"{name} {tags} {desc} {rid}"
        columns = "\n".join(_columns_of(record))
        if all(t in meta or t in columns or t in words for t in tokens):
            text_tok = next((t for t in tokens if t not in meta and t in words), None)
            return 6, text_tok
    compact = q.replace(" ", "")
    if len(compact) >= 3:
        name = str(record.get("name") or "").lower()
        rid = str(record.get("id") or "").lower()
        local_id = rid.rsplit("/", 1)[-1]
        if _is_subsequence(compact, name) or _is_subsequence(compact, local_id):
            return 7, None
    return -1, None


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
    q = (query or "").strip().lower()
    tokens = [t for t in q.split() if t]
    kind_set = {normalize_kind(k) for k in (kinds or []) if str(k).strip()}
    pipe_set = {str(p).strip().lower() for p in (pipelines or []) if str(p).strip()}
    tag_set = {str(t).strip() for t in (tags or []) if str(t).strip()}  # GDP and Gdp are two tags
    sort_mode = (sort or "relevance").strip().lower()

    raw_list = list(records)
    collections = build_note_collections(raw_list)
    text_matched: list[tuple[Mapping[str, Any], float, str | None]] = []
    for rec in [*raw_list, *collections]:
        kind = normalize_kind(str(rec.get("kind") or ""))
        if kind == "catalog":
            continue
        rank, snip_tok = _score_record(rec, q, tokens)
        if rank >= 0:
            text_matched.append((rec, rank, snip_tok))

    by_type: dict[str, int] = {}
    by_pipeline: dict[str, int] = {}
    filtered: list[tuple[Mapping[str, Any], float, str | None]] = []

    for rec, rank, snip_tok in text_matched:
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
            filtered.append((rec, rank, snip_tok))

    filtered.sort(
        key=lambda item: (
            item[1] if sort_mode == "relevance" else 0,
            str(item[0].get("name") or "").lower(),
            str(item[0].get("id") or ""),
        )
    )

    items: list[dict[str, Any]] = []
    for rec, rank, snip_tok in filtered:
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
        snip = _snippet(rec, snip_tok) if snip_tok else None
        if rank in (1.5, 4.5):
            named = [str(c.get("name")) for c in rec["columns"] if isinstance(c, Mapping) and q in str(c.get("name") or "").lower()]
            exact = [name for name in named if name.lower() == q]
            snip = f"column {(exact or named)[0]}" + (f" and {len(named) - 1} more" if len(named) > 1 else "")
        if snip:
            out["snippet"] = snip
        items.append(out)

    return {
        "items": items,
        "total": len(items),
        "by_type": dict(sorted(by_type.items())),
        "by_pipeline": dict(sorted(by_pipeline.items())),
    }
