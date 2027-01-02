"""The line under a chart that says where its data are from: ``Sources: Bloomberg, FRED, Authors' analysis``.

Worked out from a pipeline's manifest, for its site and for a paper alike. A
chart lists no sources: its dataframes do, in ``sources``, and it is followed
back to them through ``depends_on``.
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple, Optional

from chartbook.refs import KIND_TABLES, AssetRef, parse_asset_ref


class NotKnownError(LookupError):
    """What another pipeline says of its assets cannot be read here. That is not that it says nothing."""


#: What was read of each pinned version, by where it is: a snapshot and a commit are never changed
_read: dict = {}


def _stored_elsewhere(pipeline: str, manifest: Mapping, base: Path) -> dict:
    """What another pipeline says of its assets, in the version a read here takes, as the records of an index: by ``kind/name``, and a series by ``dataframe/name#key``.

    Its owner says there what an asset's sources are, and what its series
    are called and are in. The lockfile has none of it. Of a pin from a store
    it is in the index of the snapshot; of one from a repository, in the
    ``chartbook.toml`` of the commit; of a linked folder, in that of the folder.

    :raises NotKnownError: Where it cannot be read here: why, and what to do.
    """
    from chartbook import links, lock
    from chartbook.manifest import read_merged_manifest, validate_dependencies
    from chartbook.resolve import locate_pipeline
    from chartbook.run import in_its_folder
    from chartbook.store import StoreError

    to_pin = f"To pin it:\n  chartbook lock inputs{in_its_folder(base)}"
    try:
        declared = manifest.get("dependencies") or {}
        if not any(key.startswith("_") for one in declared.values() if isinstance(one, Mapping) for key in one):
            declared = validate_dependencies(declared, base)  # of a manifest as it is typed
        where = locate_pipeline(pipeline, dependencies=declared)
        link = links.link_of(base, where.id)
        if link is not None:
            return _as_records(read_merged_manifest(link[1])[0], where.id)
        locked = lock.read_lock(base)
        entry = next((one for one in locked.dependencies if one.get("id") == where.id), None) if locked else None
        if entry is None:
            raise NotKnownError(f"{where.id} is not pinned yet. {to_pin}")
        return _at_its_pin(entry, where, base)
    except (OSError, ValueError, StoreError, lock.LockError) as error:
        raise NotKnownError(f"{pipeline} could not be read: {error}") from error
    except KeyError as error:
        raise NotKnownError(str(error.args[0]) if error.args else str(error)) from error


def _at_its_pin(entry: Mapping, where, base: Path) -> dict:
    """The records of a dependency in the version that *entry*, its own in the lockfile, names."""
    return _in_its_snapshot(entry, where, base) or _in_its_repository(entry, where.id, base)


def _in_its_snapshot(entry: Mapping, where, base: Path) -> dict:
    """The records of the index of the snapshot that a dependency is pinned to, or of a build of the same commit here; empty where there is none to read."""
    from chartbook import lock, snapshot
    from chartbook.multi_store import with_dependencies
    from chartbook.resolve import _folder_of, _snapshots_in

    if (entry.get("location") or {}).get("kind") not in ("store", "path"):
        return {}
    store = with_dependencies(base)
    for taken in lock.read_from(dict(entry), _snapshots_in(store), _folder_of(where)):
        at = (str(taken.path), (taken.index or {}).get("content_hash") if isinstance(taken.index, dict) else None)
        if at not in _read:
            found = {
                record["id"].partition(":")[2]: record
                for record in snapshot.stored_index(taken, store)[0] if isinstance(record, dict) and isinstance(record.get("id"), str) and ":" in record["id"]
            }
            if not found:
                continue
            _read[at] = found
        return _read[at]
    return {}


def _in_its_repository(entry: Mapping, key: str, base: Path) -> dict:
    """What the ``chartbook.toml`` of a dependency says at the commit that is pinned, read from git.

    :raises NotKnownError: Where that commit is not here, or the pin names none.
    """
    from chartbook.gitcache import GitError, default_git_cache, local_url
    from chartbook.resolve import reading_only
    from chartbook.reviews import _FULL_COMMIT_RE, _tree_reader
    from chartbook.run import in_its_folder
    from chartbook.snapshot import SnapshotError

    location = entry.get("location") or {}
    commit = location.get("commit")
    if location.get("kind") not in ("git", "path") or not isinstance(commit, str) or not _FULL_COMMIT_RE.match(commit):
        raise NotKnownError(f"the snapshot of {key} that chartbook.lock names is not in the store here, or has no index that can be read. To see what is missing:\n  chartbook run --check{in_its_folder(base)}")
    at = (str(location.get("url") or (base / str(location.get("path"))).resolve()), commit, key)
    if at not in _read:
        try:
            if location.get("kind") == "git":
                cache, url = default_git_cache(), local_url(str(location.get("url")), base)
                try:
                    entries = cache.tree_entries(url, commit)
                except GitError:
                    if reading_only():
                        raise  # a check fetches nothing
                    cache.fetch_commit(url, commit)
                    entries = cache.tree_entries(url, commit)
                tree = entries, lambda paths: cache.read_blobs(url, commit, paths, entries=entries)
            else:
                tree = _tree_reader(base, location, commit, None)
        except (GitError, SnapshotError, OSError, ValueError) as error:
            raise NotKnownError(f"the repository of {key} could not be read at the commit that is pinned, {commit[:7]}: {error}") from error
        if tree is None:
            raise NotKnownError(f"the folder of {key} is not here, and the snapshot of it that is pinned is not in the store.")
        _read[at] = _as_records(manifest_in_a_commit(*tree), key)
    return _read[at]


def manifest_in_a_commit(entries: Mapping, read) -> dict:
    """The ``chartbook.toml`` of a commit with the files it includes, as the loader merges them; each of its charts as the ChartBook that wrote it drew it."""
    from chartbook import tomlfile
    from chartbook.config import reading_a_stored_version
    from chartbook.lock import _posix_glob_match
    from chartbook.manifest import ENTITY_SECTIONS, with_normal_paths
    from chartbook.resolve import MANIFEST_NAME
    from chartbook.snapshot import safe_relative

    if MANIFEST_NAME not in entries:
        raise ValueError(f"the commit has no {MANIFEST_NAME}")
    with reading_a_stored_version():
        whole = with_normal_paths(tomlfile.loads(tomlfile.text_of(read([MANIFEST_NAME])[MANIFEST_NAME], MANIFEST_NAME)))
        project = whole.get("project") if isinstance(whole.get("project"), dict) else {}
        listed = project.get("includes", project.get("claims"))
        patterns = [plain for one in (listed if isinstance(listed, list) else ()) if isinstance(one, str) and (plain := safe_relative(one))]
        names = sorted(name for name in entries if name != MANIFEST_NAME and any(_posix_glob_match(name, one) for one in patterns))
        for name, blob in sorted(read(names).items()) if names else ():
            included = with_normal_paths(tomlfile.loads(tomlfile.text_of(blob, name)))
            for section in ENTITY_SECTIONS:
                if isinstance(included.get(section), dict):
                    whole[section] = {**(whole.get(section) or {}), **included[section]}
    return whole


def _as_records(manifest: Mapping, pipeline: str) -> dict:
    """What a manifest says of its assets, in the words of the index that a snapshot of it would hold."""
    from chartbook.hashing import _normalize_depends_on

    def here(reference: str) -> str:
        ref = parse_asset_ref(reference, require_kind=False)
        return str(ref.in_pipeline(pipeline) if ref.is_local else ref)

    found: dict = {}
    for kind, table in KIND_TABLES.items():
        for name, entry in (manifest.get(table) or {}).items():
            if not isinstance(entry, Mapping):
                continue
            ref = AssetRef(kind=kind, name=name).in_pipeline(pipeline)
            inputs = []
            for one in _normalize_depends_on(dict(entry), kind=kind):
                with contextlib.suppress(ValueError, TypeError):
                    inputs.append(here(one))
            record = {**{key: entry[key] for key in ("name", "date_col", "sources", "caption", "sources_line") if key in entry}, "id": str(ref), "inputs": inputs}
            found[str(ref).partition(":")[2]] = record
            for key, one in (entry.get("series") or {}).items() if kind == "dataframe" and isinstance(entry.get("series"), Mapping) else ():
                if isinstance(one, Mapping):
                    found[f"{name}#{key}"] = {"kind": "Series", "declared": True, "dataframe": str(ref), "ref": {"part": key}, "column": key, **{k: v for k, v in one.items() if k in ("column", "name", "unit")}}
    return found


def _by_address(records: Mapping, ref) -> Optional[dict]:
    """The record of an asset among those of :func:`_stored_elsewhere`: a dataframe's ID is written without its kind."""
    return records.get(f"{ref.kind}/{ref.name}") or (records.get(ref.name) if ref.kind == "dataframe" else None)


def entry_of(reference: str, manifest: Mapping, base: Path) -> dict:
    """What is declared of an asset: its entry here, or for another pipeline's what its pinned version has (``sources``; a dataframe's ``date_col``, and the name and unit of each series; its ``name``, and a chart's ``caption`` and ``sources_line``).

    :raises NotKnownError: Of another pipeline's, where it cannot be read here (:func:`_stored_elsewhere`).
    """
    ref = parse_asset_ref(reference, require_kind=True)
    if ref.is_local:
        return (manifest.get(KIND_TABLES[ref.kind]) or {}).get(ref.name) or {}
    return _entry_among(_stored_elsewhere(ref.pipeline_id, manifest, base), ref)


def _entry_among(records: Mapping, ref) -> dict:
    """What *records* (:func:`_stored_elsewhere`) say of one asset, as its entry would."""
    found = _by_address(records, ref)
    if found is None:
        raise NotKnownError(f"the version of {ref.pipeline_id} that is pinned says nothing of {ref.kind}/{ref.name}.")
    series = {
        record["ref"]["part"]: {key: record[key] for key in ("column", "name", "unit") if isinstance(record.get(key), str)}
        for record in records.values()
        if record.get("kind") == "Series" and record.get("declared") is True and record.get("dataframe") == found["id"]
        and isinstance(record.get("ref"), dict) and isinstance(record["ref"].get("part"), str)
    }
    return {**{key: found[key] for key in ("name", "date_col", "sources", "caption", "sources_line") if key in found}, "series": series}


def called_in(entry: Mapping) -> dict:
    """Of a dataframe's *entry*, what a chart written as text prints: its ``date_col``, and of each ``series`` the name and the unit, and its column where that is not its key.

    ``chartbook.lock`` keeps it as ``called``, in the pin of each dataframe that such a chart is drawn from
    (:func:`chartbook.lock._with_what_charts_print`). A review of the chart is of those words too, and it is to hold, or
    not, on a machine with none of the dependency's data as it does on any other.
    """
    dated = {"date_col": entry["date_col"]} if isinstance(entry.get("date_col"), str) else {}
    series = {}
    for key, one in sorted((entry.get("series") or {}).items()):
        said = {field: one[field] for field in ("column", "name", "unit") if isinstance(one.get(field), str) and (field, one[field]) != ("column", key)}
        series.update({key: said} if said else {})
    return {**dated, **({"series": series} if series else {})}


def printed_of(reference: str, manifest: Mapping, base: Path) -> Mapping:
    """What is declared of the dataframe that a chart written as text is drawn from, as far as the chart prints it: from ``chartbook.lock``, which needs nothing of the dependency here (:func:`called_in`).

    Of a folder that is linked it is what the folder says now, as the chart is drawn from it.

    :raises NotKnownError: Where the lockfile does not have it, and it cannot be read here either (:func:`entry_of`).
    """
    from chartbook import links, lock
    from chartbook.manifest import validate_dependencies
    from chartbook.resolve import locate_pipeline

    ref = parse_asset_ref(reference, require_kind=True)
    if not ref.is_local:
        with contextlib.suppress(OSError, ValueError, KeyError, lock.LockError):
            declared = manifest.get("dependencies") or {}
            if not any(key.startswith("_") for one in declared.values() if isinstance(one, Mapping) for key in one):
                declared = validate_dependencies(declared, base)
            key = locate_pipeline(ref.pipeline_id, dependencies=declared).id
            locked = lock.read_lock(base) if links.link_of(base, key) is None else None
            for record in locked.assets_of(key).values() if locked is not None else ():
                of = record.get("ref") or {}
                if (of.get("kind"), of.get("name"), of.get("rev")) == ("dataframe", ref.name, None) and isinstance(record.get("called"), Mapping):
                    return record["called"]
    return entry_of(reference, manifest, base)


class Behind(NamedTuple):
    """The sources behind an asset, each once; the pipelines that say none of theirs; and those of which that cannot be told here, each with why."""

    sources: list
    silent: list
    not_read: dict


def sources_behind(kind: str, name: str, manifest: Mapping, base: Path, elsewhere: Optional[dict] = None) -> Behind:
    """The sources behind an asset, by its pipeline's manifest.

    ``depends_on`` is followed as :func:`chartbook.provenance.drawn_from` follows it. For another
    pipeline, its pinned version says what its sources are (:func:`_stored_elsewhere`).

    :param elsewhere: What was read of each other pipeline, kept from one chart to the next.
    """
    def named(of: Mapping) -> list:
        found = of.get("sources")
        return [one.strip() for one in found if isinstance(one, str) and one.strip()] if isinstance(found, list) else []

    sources: dict = {}
    unknown: dict = {}
    not_read: dict = {}
    elsewhere = elsewhere if elsewhere is not None else {}
    pinned = manifest.get("dependencies") or {}
    seen, waiting = {(None, kind, name)}, [(None, kind, name)]
    while waiting:
        pipeline, kind, name = waiting.pop(0)
        if pipeline is None:
            of = (manifest.get(KIND_TABLES[kind]) or {}).get(name) or {}
            inputs = of.get("depends_on")
        else:
            if pipeline not in elsewhere:
                try:
                    elsewhere[pipeline] = _stored_elsewhere(pipeline, manifest, base)
                except NotKnownError as error:
                    elsewhere[pipeline] = error
            if isinstance(elsewhere[pipeline], NotKnownError):
                not_read[pipeline] = str(elsewhere[pipeline])
                continue
            of = _by_address(elsewhere[pipeline], AssetRef(kind=kind, name=name))
            if of is None:
                not_read[pipeline] = f"the version of {pipeline} that is pinned says nothing of {kind}/{name}."
                continue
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
            own = _by_address(elsewhere[pipeline], ref) if pipeline is not None else None
            if own is not None and own.get("id") == str(ref):
                owner = pipeline
            elif pipeline is not None and owner not in pinned:
                # A third pipeline's, which is not in the index of the one that names it, and which nothing here names
                if not said:
                    if owner:
                        not_read[owner] = f"{pipeline} reads {owner}, and this project does not. Name {owner} under [dependencies] as {pipeline} does, and its sources are read."
                    else:
                        unknown[pipeline] = None
                continue
            at = (owner, ref.kind or "dataframe", ref.name)
            if at not in seen:
                seen.add(at)
                waiting.append(at)
    return Behind(list(sources), [one for one in unknown if one not in not_read], not_read)


def sources_line(kind: str, name: str, manifest: Mapping, base: Path, elsewhere: Optional[dict] = None) -> Optional[str]:
    """The line under a chart that says where its data are from, ``Sources: FRED, Authors' analysis``; None where nothing says.

    Each source once, in alphabetical order whatever its capitals, and last
    what the project ends with (``[project] sources_last``). A chart's own
    ``sources_line`` is the whole line, as it is written.
    """
    entry = (manifest.get(KIND_TABLES[kind]) or {}).get(name) or {}
    if isinstance(entry.get("sources_line"), str) and entry["sources_line"].strip():
        return entry["sources_line"].strip()
    behind = sources_behind(kind, name, manifest, base, elsewhere)
    last = (manifest.get("project") or {}).get("sources_last")
    last = last.strip() if isinstance(last, str) else ""
    found = {*behind.sources, *(f"data of {one}" for one in (*behind.silent, *behind.not_read))}
    if not found:
        return None
    listed = sorted(found - {last}, key=lambda one: (one.casefold(), one))
    return f"Sources: {', '.join([*listed, *([last] if last else [])])}"
