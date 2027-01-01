"""The provenance panel: what an asset is, where it is, what made it, from what.

Every dataframe, chart, model and files page carries a panel that answers, from the
index alone: what this is and where it is; its content hash, size and rows;
which pipeline built it and with what; what it was made from, at which
hashes, and whether those have moved since; and what is made from it. It is
the second reader of the index (``docs_src/design/index-schema.md``, "What
this unblocks"): the page generator builds the index first and hands each
page its record and the records around it. Nothing here reads a manifest
or a file; what the panel says is what ``index.json`` says. The one
exception: a record with no hash is "not built" only if nothing is at its
path, and a file there that could not be read is said so.
"""

from __future__ import annotations

import hashlib
import json
from typing import Optional


def _owner(asset_id: str) -> str:
    """The pipeline an asset ID belongs to: everything before the last colon."""
    return asset_id.rsplit(":", 1)[0] if ":" in asset_id else asset_id


def _short(content_hash: Optional[str]) -> str:
    return content_hash[:19] + "…" if content_hash else "(not built)"


def _cell(text: str) -> str:
    """Text for a Markdown table cell: a pipe would end the cell."""
    return text.replace("|", "\\|")


def _where(record: dict) -> str:
    location = record.get("location") or {}
    kind = location.get("kind")
    if kind == "table":
        return f"table `{location.get('identifier')}` in source `{location.get('source')}` ({location.get('backend')})"
    if kind == "query":
        return f"a query in source `{location.get('source')}` ({location.get('backend')})"
    if location.get("path"):
        return f"`{location['path']}`"
    return "(no location declared)"


def _content(record: dict) -> str:
    from chartbook.sitefiles import not_built

    parts = []
    if record.get("content_hash"):
        parts.append(f"`{record['content_hash']}`")
    elif record.get("definition_hash"):
        parts.append(f"definition `{record['definition_hash']}`")
    elif (record.get("location") or {}).get("resolved_path") and not not_built(record):
        # No hash, and yet a file is there: it could not be read
        parts.append("could not be read")
    else:
        parts.append("not built")
    if record.get("size_bytes") is not None:
        parts.append(f"{record['size_bytes']:,} bytes")
    if record.get("kind") == "File" and record.get("file_count") is not None:
        parts.append(f"{record['file_count']:,} file{'s' if record['file_count'] != 1 else ''}")
    if record.get("row_count") is not None:
        parts.append(f"{record['row_count']:,} rows")
    if record.get("columns"):
        parts.append(f"{len(record['columns'])} columns")
    return " · ".join(parts)


def drawn_from(record: dict, records: dict) -> dict:
    """The sources behind an asset, each once, in the order they are met: ``{"sources": [...], "pipelines": [...]}``.

    Its ``depends_on`` is followed through every asset on the way, a model, a
    table or another dataframe, to those that name a source. A forecast made
    from one series directly and from another through a model is of both. What
    another pipeline names as its source is taken as it says it, and what is
    behind that is not listed. *pipelines* are those an input is of that this
    index has no record of, as a pipeline's own site has none: their sources
    are not known here, and the line has to say so.
    """
    def field(of: dict, key: str) -> list:
        stored = of.get("stored")
        found = of.get(key) or (stored.get(key) if isinstance(stored, dict) else None)
        return [one for one in found if isinstance(one, str) and one.strip()] if isinstance(found, list) else []

    own_pipeline = records.get(record.get("pipeline"))
    sources: dict = {}
    pipelines: dict = {}
    seen, waiting = {record.get("id")}, [(record, True)]
    while waiting:
        at, own = waiting.pop(0)
        named = field(at, "sources")
        sources.update(dict.fromkeys(named))
        if named and not own:
            continue
        for input_id in field(at, "inputs"):
            if input_id in seen:
                continue
            seen.add(input_id)
            other = records.get(input_id)
            if other is None:
                # Its own index names it as [dependencies] does, which may be by a short name: a reader is told the ID
                through = (_dependency_for(own_pipeline, input_id) or {}).get("location") or {}
                pipelines[through.get("pipeline") or _owner(input_id)] = None
            else:
                waiting.append((other, other.get("pipeline") == record.get("pipeline")))
    return {"sources": list(sources), "pipelines": [one for one in pipelines if one != record.get("pipeline")]}


def sources_line(record: dict, records: dict) -> str:
    """The line under a chart that says where its data are from, whole, or "" where nothing says: the record's own, or for one an earlier ChartBook recorded, made from :func:`drawn_from`."""
    stored = record.get("stored") if isinstance(record.get("stored"), dict) else {}
    line = record.get("sources_line") or stored.get("sources_line")
    if isinstance(line, str) and line.strip():
        return line.strip()
    found = drawn_from(record, records)
    named = sorted([*found["sources"], *(f"data of {pipeline}" for pipeline in found["pipelines"])], key=lambda one: (one.casefold(), one))
    return f"Sources: {', '.join(named)}" if named else ""


def _dependency_for(pipeline: Optional[dict], input_id: str) -> Optional[dict]:
    """The dependency entry of the pipeline that an input of another pipeline came through."""
    for entry in (pipeline or {}).get("dependencies") or []:
        if isinstance(entry, dict) and input_id.startswith(f"{entry.get('id')}:"):
            return entry
    return None


def reverse(records: dict) -> dict:
    """What the index says about each asset from the other side: who uses it,
    and how many of its columns are documented (by a series table: every
    column has a Series record). Built once for a whole index,
    so that every panel of a build is linear in the number of records."""
    used_by: dict = {}
    series: dict = {}
    for other_id, other in records.items():
        for input_id in other.get("inputs") or []:
            used_by.setdefault(input_id, []).append(other_id)
        if other.get("kind") == "Series" and other.get("dataframe") and other.get("declared") is True:
            series[other["dataframe"]] = series.get(other["dataframe"], 0) + 1
    return {"used_by": {k: sorted(v) for k, v in used_by.items()}, "series": series}


def panel(record_id: str, records: dict, reversed_index: Optional[dict] = None) -> Optional[dict]:
    """The facts a page's provenance panel shows for one asset.

    :param record_id: The asset's ID in the index.
    :param records: Every record of the index, by ID.
    :param reversed_index: :func:`reverse` of the records, when many panels
        are made from one index; worked out here otherwise.
    :returns: Plain values for a template, or None when the index has no
        such record (an asset skipped, or a build without an index).
    """
    record = records.get(record_id)
    if record is None:
        return None
    if reversed_index is None:
        reversed_index = reverse(records)
    pipeline_id = record.get("pipeline") or _owner(record_id)
    pipeline = records.get(pipeline_id)
    build = ((pipeline or {}).get("scripts") or {}).get("build")

    inputs = []
    pinned = record.get("pinned_inputs") or {}
    trained_with = record.get("trained_with") or {}
    stale = set(record.get("stale_inputs") or [])
    for input_id in record.get("inputs") or []:
        other = records.get(input_id)
        cross = _owner(input_id) != pipeline_id
        dependency = _dependency_for(pipeline, input_id) if cross else None
        # `trained_with` and `stale_inputs` may be keyed by canonical ID, bare local name, or dependency alias key
        _, sep, local = input_id.rpartition(":")
        candidate_keys = [input_id]
        if sep:
            if not cross:
                candidate_keys.append(local)
            elif dependency and dependency.get("key"):
                candidate_keys.append(f"{dependency['key']}:{local}")
        matched_trained = next((trained_with[k] for k in candidate_keys if k in trained_with), None)
        is_stale = any(k in stale for k in candidate_keys)
        entry = {
            "id": input_id,
            "kind": (other or {}).get("kind"),
            "in_site": other is not None,
            "cross": cross,
            "hash_now": (other or {}).get("content_hash"),
            "pinned": pinned.get(input_id),
            "trained_with": matched_trained,
            "stale": is_stale,
        }
        if dependency:
            location = dependency.get("location") or {}
            entry["pin"] = {
                "commit": location.get("commit"),
                "snapshot": dependency.get("snapshot"),
                "via": dependency.get("via"),
            }
        entry["words"] = _input_words(entry)
        inputs.append(entry)

    used_by = reversed_index["used_by"].get(record_id, [])
    series = reversed_index["series"].get(record_id, 0) if record.get("kind") == "Dataframe" else 0

    version = None
    if record.get("kind") == "Model" and record.get("content_hash"):
        for candidate in record.get("versions") or []:
            if candidate.get("content_hash") == record["content_hash"]:
                version = {
                    "name": candidate.get("version"),
                    "made_at": candidate.get("made_at"),
                    "commit": candidate.get("commit"),
                    "labels": list(candidate.get("labels") or []),
                }
                break

    return {
        "kind": record.get("kind"),
        "id": record_id,
        "pipeline": pipeline_id,
        "where": _cell(_where(record)),
        "content": _cell(_content(record)),
        "build": _cell(build) if isinstance(build, str) else build,
        "inputs": inputs,
        "used_by": used_by,
        "series": series,
        "version": version,
        "stale": sorted(stale),
        "links": (pipeline or {}).get("links", []),
    }


def _input_words(entry: dict) -> str:
    """One line about an input: at which hash, pinned from where, moved or not."""
    parts = []
    if entry["pinned"]:
        parts.append(f"pinned at `{_short(entry['pinned'])}`")
        pin = entry.get("pin") or {}
        if pin.get("commit"):
            when = f", made {pin['snapshot'][:10]}" if pin.get("snapshot") else ""
            parts.append(f"from the snapshot at `{pin['commit'][:7]}`{when}")
        if entry["in_site"] and entry["hash_now"] and entry["hash_now"] != entry["pinned"]:
            parts.append(f"now at `{_short(entry['hash_now'])}` in this site: the upstream has moved on since the pin")
    elif entry["in_site"]:
        parts.append(f"now at `{_short(entry['hash_now'])}`")
    else:
        parts.append("not in this site")
    if entry["trained_with"] and entry["stale"]:
        parts.append(f"**moved since this was trained** (trained with `{_short(entry['trained_with'])}`)")
    elif entry["trained_with"]:
        parts.append("as trained")
    return "; ".join(parts)


def digest(pipeline_id: str, records: dict) -> str:
    """A hash of everything the panels of one pipeline's pages say.

    A pipeline's pages read other pipelines' records: an input's hash now,
    the assets made from this one. So whether its pages can be reused from
    an earlier build depends on this digest as well as on its own files;
    the incremental build mixes it into the pipeline's fingerprint.
    """
    reversed_index = reverse(records)
    said = {
        record_id: panel(record_id, records, reversed_index)
        for record_id, record in sorted(records.items())
        if record.get("pipeline") == pipeline_id and record.get("kind") in ("Dataframe", "Chart", "Model", "File")
    }
    # In a catalog a page links an input of another pipeline into a version's
    # site: which versions are shown and built, and what a model was trained
    # from, are what those links read
    owners = sorted({
        _owner(entry["id"])
        for facts in said.values() if facts
        for entry in facts["inputs"] if entry.get("cross")
    })
    linked = {
        "shown": {owner: (records.get(owner) or {}).get("snapshots") for owner in owners},
        "trained_from": {record_id: records[record_id].get("trained_from") for record_id in said},
        "model_versions": {
            record_id: records[record_id].get("versions")
            for record_id in said
            if records[record_id].get("kind") == "Model"
        },
        "cited_by": {
            record_id: record.get("cited_by")
            for record_id, record in sorted(records.items())
            if record.get("pipeline") == pipeline_id and record.get("cited_by")
        },
    }
    text = json.dumps({"said": said, "linked": linked}, sort_keys=True, default=str, allow_nan=True)
    return hashlib.sha256(text.encode()).hexdigest()
