"""The line under a chart that says where its data are from: ``Sources: Bloomberg, FRED, Authors' analysis``.

Worked out from a pipeline's manifest, for its site and for a paper alike. A
chart lists no sources: its dataframes do, in ``sources``, and it is followed
back to them through ``depends_on``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Optional

from chartbook.refs import KIND_TABLES, AssetRef, parse_asset_ref


def _stored_elsewhere(pipeline: str, manifest: Mapping, base: Path) -> dict:
    """The records of the index of another pipeline's snapshot, the one pinned here, by ``kind/name`` and a series by ``dataframe/name#key``; empty where there is none to read.

    What its owner says of an asset (its sources, the names and the units of
    its series) is in that index, and not in the lockfile.
    """
    from chartbook import lock, snapshot
    from chartbook.multi_store import with_dependencies
    from chartbook.resolve import _folder_of, _snapshots_in, locate_pipeline
    from chartbook.store import StoreError

    try:
        where = locate_pipeline(pipeline, dependencies=manifest.get("dependencies") or {})
        locked = lock.read_lock(base)
        entry = next((one for one in locked.dependencies if one.get("id") == where.id), None) if locked else None
        if entry is None:
            return {}
        store = with_dependencies(base)
        for taken in lock.read_from(entry, _snapshots_in(store), _folder_of(where)):
            records = snapshot.stored_index(taken, store)[0]
            if records:
                return {
                    record["id"].partition(":")[2]: record
                    for record in records if isinstance(record, dict) and isinstance(record.get("id"), str) and ":" in record["id"]
                }
    except (LookupError, OSError, ValueError, StoreError, lock.LockError):
        pass  # a store that is away: the sources are then not known, and the chart's line says whose data they are of
    return {}


def _by_address(records: Mapping, ref) -> Optional[dict]:
    """The record of an asset among those of :func:`_stored_elsewhere`: a dataframe's ID is written without its kind."""
    return records.get(f"{ref.kind}/{ref.name}") or (records.get(ref.name) if ref.kind == "dataframe" else None)


def entry_of(reference: str, manifest: Mapping, base: Path) -> dict:
    """What is declared of an asset: its entry here, or for another pipeline's what its pinned snapshot's index has (``sources``; a dataframe's ``date_col``, and the name and unit of each series; its ``name``, and a chart's ``caption`` and ``sources_line``)."""
    ref = parse_asset_ref(reference, require_kind=True)
    if ref.is_local:
        return (manifest.get(KIND_TABLES[ref.kind]) or {}).get(ref.name) or {}
    records = _stored_elsewhere(ref.pipeline_id, manifest, base)
    found = _by_address(records, ref)
    if found is None:
        return {}
    series = {
        record["ref"]["part"]: {key: record[key] for key in ("column", "name", "unit") if isinstance(record.get(key), str)}
        for record in records.values()
        if record.get("kind") == "Series" and record.get("declared") is True and record.get("dataframe") == found["id"]
        and isinstance(record.get("ref"), dict) and isinstance(record["ref"].get("part"), str)
    }
    return {**{key: found[key] for key in ("name", "date_col", "sources", "caption", "sources_line") if key in found}, "series": series}


def sources_behind(kind: str, name: str, manifest: Mapping, base: Path, elsewhere: Optional[dict] = None) -> tuple[list, list]:
    """The sources behind an asset, by its pipeline's manifest: those named, each once; and the pipelines whose sources are not known.

    ``depends_on`` is followed as :func:`chartbook.provenance.drawn_from` follows it. For another
    pipeline, its pinned snapshot's index says what its sources are.

    :param elsewhere: What was read of each other pipeline, kept from one chart to the next.
    """
    def named(of: Mapping) -> list:
        found = of.get("sources")
        return [one.strip() for one in found if isinstance(one, str) and one.strip()] if isinstance(found, list) else []

    sources: dict = {}
    unknown: dict = {}
    elsewhere = elsewhere if elsewhere is not None else {}
    seen, waiting = {(None, kind, name)}, [(None, kind, name)]
    while waiting:
        pipeline, kind, name = waiting.pop(0)
        if pipeline is None:
            of = (manifest.get(KIND_TABLES[kind]) or {}).get(name) or {}
            inputs = of.get("depends_on")
        else:
            if pipeline not in elsewhere:
                elsewhere[pipeline] = _stored_elsewhere(pipeline, manifest, base)
            of = _by_address(elsewhere[pipeline], AssetRef(kind=kind, name=name)) or {}
            inputs = of.get("inputs")
        said = named(of)
        sources.update(dict.fromkeys(said))
        if pipeline is not None:
            if not inputs and not said:
                unknown[pipeline] = None
        for reference in inputs if isinstance(inputs, list) else ():
            try:
                ref = parse_asset_ref(reference, require_kind=False)
            except (ValueError, TypeError):
                continue
            owner = ref.pipeline_id
            if pipeline is not None:
                # Inside another pipeline: its own assets are in its index, and a third pipeline's are not
                own = _by_address(elsewhere[pipeline], ref)
                if own is None or own.get("id") != str(ref):
                    if not said:
                        unknown[owner or pipeline] = None
                    continue
                owner = pipeline
            at = (owner, ref.kind or "dataframe", ref.name)
            if at not in seen:
                seen.add(at)
                waiting.append(at)
    return list(sources), list(unknown)


def sources_line(kind: str, name: str, manifest: Mapping, base: Path, elsewhere: Optional[dict] = None) -> Optional[str]:
    """The line under a chart that says where its data are from, ``Sources: FRED, Authors' analysis``; None where nothing says.

    Each source once, in alphabetical order whatever its capitals, and last
    what the project ends with (``[project] sources_last``). A chart's own
    ``sources_line`` is the whole line, as it is written.
    """
    entry = (manifest.get(KIND_TABLES[kind]) or {}).get(name) or {}
    if isinstance(entry.get("sources_line"), str) and entry["sources_line"].strip():
        return entry["sources_line"].strip()
    sources, unknown = sources_behind(kind, name, manifest, base, elsewhere)
    last = (manifest.get("project") or {}).get("sources_last")
    last = last.strip() if isinstance(last, str) else ""
    found = {*sources, *(f"data of {one}" for one in unknown)}
    if not found:
        return None
    listed = sorted(found - {last}, key=lambda one: (one.casefold(), one))
    return f"Sources: {', '.join([*listed, *([last] if last else [])])}"
