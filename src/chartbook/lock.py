"""The lockfile: ``chartbook.lock``, the exact bytes a pipeline depends on.

A pipeline declares which pipelines it reads from in ``[dependencies]``.
*Pinning* freezes what it reads: the content hash of every asset each of
those pipelines declares is written to ``chartbook.lock`` beside the
manifest, and the bytes are in the store (:mod:`chartbook.store`). The
lockfile is source. Commit it: a change to what a project depends on then
shows up in a diff, and someone who clones the project can see exactly
which data it was built against.

**Where the bytes come from.** Never from another pipeline's working
directory, which may be in any state. A ``path`` dependency is pinned from
a **snapshot**: what its owner declared ready, at a commit
(:mod:`chartbook.snapshot`). A ``git`` dependency is pinned from
ChartBook's own clean copy of a commit. The lockfile records the commit
either way.

::

    from chartbook import lock

    report = lock.pin("path/to/pipeline")       # pin what has no pin yet
    report = lock.update("path/to/pipeline")    # move every pin forward

``pin`` never moves a pin that exists. It pins a dependency that has no
pin yet. ``update`` is the one thing that moves a pin: to the dependency's
newest snapshot, or to what its ``rev`` means now.

The file is JSON in the index's own format: the same envelope, and records
with the same field names (``docs_src/design/index-schema.md``). It holds
this pipeline's ``Pipeline`` record, cut down to its ``dependencies``, and
one record for each asset of each dependency that code reads, cut down to
its ``id``, its declared ``path`` and its ``content_hash``: its
``inputs``. One that is a folder has one hash, as a glob has, and no list
of its files, where a snapshot in the store lists them
(:func:`locked_form`). Its ``outputs`` are the hashes of this pipeline's
own dataframes (``chartbook lock outputs``). There is no timestamp, no
ChartBook version and no absolute path in it, so pinning twice with
nothing changed writes the same bytes.

**What is in it, by kind** (:func:`in_lockfile`;
``docs_src/design/pins-and-rebuilds.md``). A dataframe and a model always.
A chart, a notebook, a note or a plain file only when its owner's manifest
says ``lock = true``: each is drawn from the data, and drawn anew by every
build, so no rebuild gives its bytes again. An asset that is not in the
lockfile is still read from the snapshot the lockfile names
(:func:`chartbook.resolve.resolve`).

The pin of a dataframe that a chart written as text is drawn from has,
besides, what its series are called and are in (``called``), since the
chart prints them: a review of the chart holds, or not, with none of the
dependency's data on the computer (:func:`_with_what_charts_print`).

An asset the other pipeline declares and has not built is recorded without
a ``content_hash``. It is not pinned, and asking for it will fail.

A dependency that is a git repository is fetched first
(:mod:`chartbook.gitcache`) and pinned from its checkout. The lockfile
records the commit, ``pin`` stays at it, and ``update`` asks the repository
what the ``rev`` means now. Such a dependency has only what its repository
commits, so data it builds and git-ignores is "not built" here.

A pin is stored as a copy-on-write clone, or as a copy where the disk has
no clones (:data:`PIN_LINKS`), and never as a link to the other pipeline's
own file, so it cannot change when that file is rewritten.

A reference to another pipeline's asset, ``data.path("rates:treasury")``,
resolves through the lockfile to the pinned copy
(:func:`chartbook.resolve.resolve`). The design is "Pinning and isolation"
in ``docs_src/design/asset-graph.md``.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import errno
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Mapping, Optional, Sequence, Union

if TYPE_CHECKING:
    import threading

    from chartbook import rowhash

from chartbook import _say, code, formats, hashing, jsonfile, snapshot, standins, tomlfile
from chartbook.gitcache import GIT as _GIT
from chartbook.gitcache import GIT_LOCATION_VARIABLES as _GIT_LOCATION_VARIABLES
from chartbook.gitcache import GitCache, GitError, check_git_url, default_git_cache, local_url
from chartbook.identity import (
    derive_pipeline_id,
    get_git_remote_url,
    id_from_address,
    CAPITALS_COUNT,
    close_to,
    repository_key,
    strip_url_credentials,
    validate_pipeline_id,
)
from chartbook.index import RECORD_VERSION, SCHEMAS_DIR
from chartbook.manifest import (
    _read_manifest_file,
    admits_before,
    later_form_said,
    raised_to,
    resolve_project_type,
    validate_dependencies,
    with_normal_paths,
    with_requires_chartbook,
)
from chartbook.refs import KIND_TABLES, AssetRef, parse_asset_ref
from chartbook.replacing import replace_when_let, rewrite_when_let
from chartbook.resolve import MANIFEST_NAME, _same_directory, declared_files, locate_pipeline
from chartbook.snapshot import asset_record as _asset_record
from chartbook.store import LINKS as STORE_LINKS
from chartbook.store import (
    COMPANIONS, record_companions, without_companions,
    ObjectNotFoundError, ReadOnlyStoreError, Store, StoredObject, StoreError, StoreNotAvailableError, TidyError, default_store, increment_note,
    where_said,
)
from chartbook.utils import and_also

#: The lockfile's name, beside ``chartbook.toml``.
LOCK_FILE = "chartbook.lock"

#: The version of the lockfile's envelope. Version 4 (0.8) splits upstream
#: dependency locks (`inputs`) from this pipeline's own output locks (`outputs`).
SCHEMA = "chartbook/lock/v4"

#: The version of a lockfile that held a record for every asset of every dependency (:data:`READS`).
EVERY_ASSET_SCHEMA = "chartbook/lock/v1"

#: The versions of a lockfile this version reads. Versions 1–3 hold only
#: upstream dependency locks in a flat `records` array; they are read into
#: `inputs` and rewritten as version 4 on the next write.
READS = (EVERY_ASSET_SCHEMA, "chartbook/lock/v2", "chartbook/lock/v3", SCHEMA)

#: The first ChartBook that reads a lockfile of this version (:data:`SCHEMA`).
#: One before it stops at such a lockfile and says only which version it
#: reads; told by the manifest's ``requires_chartbook`` that it is too old,
#: it says how to upgrade. So a manifest that says which ChartBook it needs
#: is kept to this one or later (:func:`see_to_the_floor`).
SINCE = "0.8.0"

#: The first ChartBook whose snapshots record a dataframe's rows (lockfile v2): one made before it is pinned by its file alone
ROWS_SINCE = "0.6.0"

#: The kinds of asset a lockfile holds whatever their owner says: what code
#: reads. Any other kind is in it only when its entry in its owner's
#: manifest says ``lock = true``.
LOCKED_KINDS = frozenset({"dataframe", "model", "claim"})

#: The dependency modes a ``[dependencies]`` entry may name: ``results`` pins only what a commit holds as
#: plain text (claims and structured tables, :func:`in_results_mode`), read from git with no build.
MODES = ("results",)

#: The kinds of link a pin may be stored with: a copy-on-write clone, or a
#: copy. Decided by the maintainer: a pin must not change when the other
#: pipeline rewrites its file, so it is never a hard link or a symlink,
#: which are that file. On a disk with no clones a pin costs the file's size.
#: A snapshot's files are stored the same way.
PIN_LINKS = snapshot.LINKS

#: An unreferenced object stored more recently than this is not removed by
#: :func:`plan_gc`. Someone may be in the middle of pinning it: it is in
#: the store before the lockfile that names it is written.
RECENT_SECONDS = 3600


def schema_path() -> Path:
    """The JSON Schema file for the lockfile's envelope.

    An asset record in a lockfile fits the index's schema for its kind
    (:func:`chartbook.index.schema_path`), with fields left out.
    """
    return SCHEMAS_DIR / "lock" / "v4.json"


class LockError(Exception):
    """Raised when a lockfile cannot be read, or a project cannot be pinned."""


def in_lockfile(record: dict) -> bool:
    """Whether a lockfile holds an asset's record.

    The lockfile is about what code reads: a dataframe and a model are
    always in it. A chart, a notebook, a note or a plain file is drawn from
    the data, and drawn anew by every build (a Plotly chart has a random id
    in its page, an executed notebook the time of each cell), so it is in
    it only when its owner's manifest says ``lock = true``, which a
    snapshot's record carries. Decided by the maintainer on 2026-11-15
    (``docs_src/design/pins-and-rebuilds.md``): there is no setting for a
    whole kind.

    This is the rule for a dependency pinned from a snapshot, which each
    person may have to build again. One pinned from its repository
    (``git``) is pinned whole, as it always was: its bytes are its
    commit's, the same for everyone, and nothing but the lockfile names
    them.

    A structured table (Tier 2 or 3, ``location.kind = "table_bundle"``)
    is read as code reads a dataframe, so it is in it too; a display-only
    table follows a chart's rule.

    :param record: An asset's record, as a snapshot or a lockfile has it.
    """
    ref = record.get("ref")
    kind = ref.get("kind") if isinstance(ref, dict) else None
    return kind in LOCKED_KINDS or _structured_table(record) or record.get("lock") is True


def _structured_table(record: dict) -> bool:
    ref = record.get("ref")
    location = record.get("location")
    return (
        isinstance(ref, dict) and ref.get("kind") == "table"
        and isinstance(location, dict) and location.get("kind") == "table_bundle"
    )


def locked_form(record: dict) -> dict:
    """An asset's record as a lockfile holds it: of a folder, how many files it has, and not each of them.

    ``content_hash`` names a folder exactly, being the hash of the listing
    of its files' hashes (:mod:`chartbook.hashing`), and the lockfile is
    committed to git, where a list of 100,000 files is tens of megabytes.
    So ``files`` is empty here, with ``file_count`` beside it. An empty
    ``files`` still says that the asset is a folder, as a full one does in
    a snapshot's record: a folder may hold one file, and a glob or a single
    file has no ``files`` at all. ChartBook 0.8.0 reads it so too. The
    snapshot in the store keeps each file's path, size and hash, and that
    is what a read and the check for a sync not finished go by.

    A claim and a structured table keep their two or three files. So does a
    folder that no snapshot in the store names, whose files nothing else
    lists: a record is given this form by a pin, which asks the store
    (:func:`_as_the_store_lists_it`), and never by reading a lockfile. One
    that 0.8.0 wrote, with a folder's files listed, is read as it is, and
    has this form once a pin writes it again.
    """
    files = record.get("files")
    location = record.get("location")
    if (
        not isinstance(files, list) or not files or record.get("kind") == "Claim"
        or (isinstance(location, dict) and location.get("kind") in ("claim", "table_bundle"))
    ):
        return record
    found: dict = {}
    for name, value in record.items():
        if name == "files":
            found["file_count"] = len(files)
            found["files"] = []
        elif name != "file_count":
            found[name] = value
    return found


def _as_the_store_lists_it(store: Store, record: dict, entry: Optional[dict]) -> dict:
    """A record as the lockfile is to hold it: a folder's list of files goes only where the store has the list (:func:`locked_form`).

    That is where a snapshot of the pipeline it is pinned from (*entry*, its
    dependency's) names the folder. Bytes that no snapshot names, as in a
    store moved from an earlier layout, are checked against the lockfile's
    own list, which stays; so it does where the store cannot be asked.
    """
    short = locked_form(record)
    if short is record:
        return record
    try:
        listed = store.listing(record["content_hash"], False, pipeline=pinned_pipeline(entry))
    except (KeyError, OSError, StoreError):
        return record
    return record if listed is None else short


def as_0_8_0_listed_it(store: Store, record: dict, entry: Optional[dict]) -> dict:
    """The record :func:`locked_form` was given, with the folder's list of files as the store's snapshot has it; as it is where the store has none."""
    if "file_count" not in record or record.get("files") != []:
        return record
    try:
        listed = store.listing(record["content_hash"], False, pipeline=pinned_pipeline(entry))
    except (KeyError, OSError, StoreError, ValueError):
        return record
    if listed is None:
        return record
    files = [{"path": file.path, "size_bytes": file.size_bytes, "content_hash": file.content_hash} for file in listed]
    return {**{name: value for name, value in record.items() if name != "file_count"}, "files": files}


def in_results_mode(record: dict) -> bool:
    """Whether a ``mode = "results"`` dependency pins an asset: a claim, a structured table, or a table its owner marks ``lock = true``.

    What a commit holds as plain text, read from git with no build: never a
    dataframe or a model. Every one of them is also in a full pin
    (:func:`in_lockfile`), so a dependency moved between the modes keeps them.
    """
    ref = record.get("ref")
    kind = ref.get("kind") if isinstance(ref, dict) else None
    return kind == "claim" or _structured_table(record) or (kind == "table" and record.get("lock") is True)


def pinned_pipeline(entry: Optional[dict], folder: Optional[Union[str, Path]] = None) -> Optional[str]:
    """The pipeline a dependency's pins came from, by its own ID.

    As its entry in the lockfile says it. An entry written before 0.3.0
    does not say. With *folder*, for a dependency named by its folder, it
    is then guessed: the pipeline that folder holds now, where the folder
    is on this machine. The guess is for finding which snapshots a pin is
    read from (:func:`read_from`) and nothing else: the folder's ID may
    have changed since the pin. Every question asked by a hash (is it in
    the store, where, is it whole) is asked with no *folder*, so that an
    entry that names no pipeline is asked of the whole store, by a read
    and by ``chartbook lock inputs --check`` alike.

    :param folder: The folder of a ``path`` dependency, as the manifest resolves it.
    """
    if not isinstance(entry, dict):
        return None
    location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
    found = entry.get("pinned_from") or location.get("pipeline")
    if isinstance(found, str) and found:
        return found
    if folder is not None and location.get("kind") == "path":
        try:
            return snapshot.pipeline_in(folder)
        except (snapshot.SnapshotError, OSError, ValueError):
            return None
    return None


def read_from(entry: Optional[dict], snapshots: list, folder: Optional[Union[str, Path]] = None) -> list:
    """The snapshots an asset that a lockfile does not hold is read from, for one dependency, in the order they are tried.

    The snapshot its entry names, alone, where the store has it: a
    snapshot is taken whole, and that one is the pin. Where the store does
    not have it, your own builds of that pipeline at that commit, newest
    first (:func:`chartbook.snapshot.builds_at`). One rule, for a read
    (:func:`chartbook.resolve.resolve`), for the checks that say whether a
    read will work, for what ``store gc`` keeps, and for which records of
    an earlier lockfile stay in it.

    :param snapshots: The store's snapshots that owners made.
    """
    location = entry.get("location") if isinstance(entry, dict) and isinstance(entry.get("location"), dict) else {}
    named = (entry or {}).get("snapshot")
    found = snapshot.builds_at(snapshots, pinned_pipeline(entry, folder), location.get("commit"), named)
    exact = [taken for taken in found if isinstance(named, str) and taken.same_moment(location.get("commit"), named)]
    return exact or found


def has_named(entry: Optional[dict], snapshots: list, folder: Optional[Union[str, Path]] = None) -> bool:
    """Whether the store has the snapshot a dependency's entry names, by its commit and its time.

    Where it has, that snapshot is the pin: what the store lacks of it is
    lost, or not synced yet, and no other build of that commit is read in
    its place (:mod:`chartbook.standins`).
    """
    if not names_a_snapshot(entry):
        return False
    commit, named = entry["location"]["commit"], entry["snapshot"]
    return any(taken.same_moment(commit, named) for taken in read_from(entry, snapshots, folder))


def from_a_snapshot(entry: Optional[dict]) -> bool:
    """Whether a dependency is pinned from a snapshot (its entry's ``location.kind`` is ``store`` or ``path``), which each person may have to build again; and not from its repository or a commit-pinned ``mode = "results"`` entry."""
    if not isinstance(entry, dict):
        return False
    if entry.get("mode") == "results" and not entry.get("snapshot"):
        return False
    location = entry.get("location")
    return isinstance(location, dict) and location.get("kind") in ("store", "path")


def names_a_snapshot(entry: Optional[dict]) -> bool:
    """Whether a lockfile's entry for a dependency names the snapshot it was pinned from, by its commit and its time.

    That is the pin of a dependency none of whose assets is in the lockfile
    (one that makes only charts, say): its entry is all the lockfile has of
    it, and what is read of it is read from that snapshot.
    """
    if not isinstance(entry, dict) or not isinstance(entry.get("location"), dict):
        return False
    location = entry["location"]
    return (
        location.get("kind") in ("store", "path")
        and isinstance(location.get("commit"), str) and bool(location["commit"])
        and isinstance(entry.get("snapshot"), str) and bool(entry["snapshot"])
    )


def with_hashes_to_review(project_dir: Union[str, Path], assets: Mapping[str, dict], wanted: Iterable[str], store: Optional[Store] = None) -> dict[str, dict]:
    """Those of *wanted* whose record in *assets*, pins of a lockfile, lacks what a review of it names, each with that.

    A lockfile that a ChartBook from before 0.9.2 wrote does not say it, and
    the snapshot pinned holds what it is made from
    (:func:`chartbook.snapshot.hashes_to_review`). The lockfile stays as it
    is until an update. One is left out where its snapshot is not at hand.
    """
    of_each: dict[str, list[dict]] = {}
    for asset_id in wanted:
        record = assets.get(asset_id)
        if isinstance(record, dict) and record.get("content_hash") and not record.get("method_hash") and not (record.get("ref") or {}).get("rev"):
            of_each.setdefault(asset_id.partition(":")[0], []).append(record)
    found: dict[str, dict] = {}
    if not of_each:
        return found
    try:
        locked = read_lock(project_dir)
        entries = [one for one in locked.dependencies if one.get("id") in of_each and from_a_snapshot(one)] if locked is not None else []
        if not entries:
            return found
        if store is None:
            from chartbook.multi_store import with_dependencies

            store = with_dependencies(project_dir)
        every = snapshot.readable_snapshots(store)[0]
    except (OSError, ValueError, LockError, StoreError, snapshot.SnapshotError):
        return found  # away, or not to be read: what asks says that the lockfile does not have it
    for entry in entries:
        taken = next(iter(read_from(entry, every)), None)
        if taken is None:
            continue
        records = {snapshot.local_name(record): record for record in of_each[entry["id"]]}
        hashes = snapshot.hashes_to_review(taken, store, records)
        found.update({records[name]["id"]: snapshot.with_hashes_to_review(records[name], said) for name, said in hashes.items()})
    return found


def snapshot_at_hand(project_dir: Union[str, Path], entry: dict) -> bool:
    """Whether a store that can be read here has the snapshot that a dependency's *entry* names, or another of that commit."""
    from chartbook.multi_store import with_dependencies

    try:
        return bool(read_from(entry, snapshot.readable_snapshots(with_dependencies(project_dir))[0]))
    except (OSError, ValueError, StoreError, snapshot.SnapshotError):  # a store that is away: it has it no more than one that was lost
        return False


@dataclass
class Lock:
    """What a lockfile holds.

    Attributes:
        root: The ID of the pipeline the lockfile belongs to.
        dependencies: Its dependencies, as its ``Pipeline`` record lists
            them: ``id``, ``via``, ``location``, and ``pinned_hash`` when
            something of it is pinned. ``pinned_from`` is the pipeline the
            pins came from by its own ID, whatever the key: the snapshot's,
            or the one a ``git`` dependency's clone holds. A pin made before
            0.3.0 has none until it is made again or moved.
        assets: One record for each asset of each dependency that a
            lockfile holds (:func:`in_lockfile`), by asset ID. A record
            with a ``content_hash`` is a pin.
        read_as: The version of the file this was read from
            (:data:`READS`); :data:`SCHEMA` for one made here.
        left_out: For a file of an earlier version: how many records it
            held that this version does not (its charts, notebooks, notes
            and plain files), by the plural of their kind.
        earlier: Those records, by asset ID. They are no pins. What they
            name is not let go, though: while the file is still of the
            earlier version a read falls back on one where the store does
            not have the snapshot its dependency names, and ``store gc``
            keeps its bytes; and when the file is written again, one whose
            bytes the store has and that snapshot would not give stays in
            it, a pin as it was (:func:`still_pinned`). A file of this
            version has none.
    """

    root: str
    dependencies: list[dict] = field(default_factory=list)
    assets: dict[str, dict] = field(default_factory=dict)
    outputs: dict[tuple[str, str], dict] = field(default_factory=dict)
    read_as: str = field(default=SCHEMA, compare=False)
    left_out: dict = field(default_factory=dict, compare=False)
    earlier: dict = field(default_factory=dict, compare=False)

    @property
    def has_inputs(self) -> bool:
        """Whether the lockfile holds any upstream dependency pins or records."""
        return bool(self.dependencies or self.assets or self.earlier)

    @property
    def has_outputs(self) -> bool:
        """Whether the lockfile holds any locked own output records."""
        return bool(self.outputs)

    def hashes(self) -> set[str]:
        """The content hash of every pinned asset, of the display file and preview a pinned table's record names, and of what a file of an earlier version still names: what the store must keep."""
        records = [record for record in (*self.assets.values(), *self.earlier.values()) if record.get("content_hash")]
        return {record["content_hash"] for record in records} | {
            part["content_hash"] for record in records for _, part in record_companions(record) if part.get("content_hash")
        }

    def snapshots(self) -> set[tuple[str, str, str]]:
        """The snapshots it pins, each ``(pipeline, commit, made_at)``: what a note of it records for ``store gc``.

        The pipeline is the one the pins came from, by its own ID
        (``pinned_from``); for a pin made before that was recorded, the
        dependency's key. Only a full commit names one: a commit cut short
        or in capitals (a lockfile edited by hand) names no snapshot a store
        keeps.
        """
        from chartbook.store import _FULL_COMMIT

        return {
            (
                entry["pinned_from"] if isinstance(entry.get("pinned_from"), str) and entry["pinned_from"] else entry["id"],
                entry["location"]["commit"],
                entry["snapshot"],
            )
            for entry in self.dependencies
            if isinstance(entry.get("id"), str)
            and isinstance(entry.get("location"), dict)
            and isinstance(entry["location"].get("commit"), str)
            and _FULL_COMMIT.match(entry["location"]["commit"])
            and isinstance(entry.get("snapshot"), str)
        }

    def commits(self) -> set[tuple[str, str]]:
        """Each ``(pipeline, commit)`` it pins from a repository, and so from no snapshot: what a note of it records for ``store gc``."""
        found = set()
        for entry in self.dependencies:
            location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
            commit, pipeline = location.get("commit"), pinned_pipeline(entry)
            if isinstance(commit, str) and commit and not entry.get("snapshot") and pipeline:
                found.add((pipeline, commit))
        return found

    def labelled(self) -> set[tuple[str, str, str, str]]:
        """The model versions it pins by label, each ``(commit, made_at, name, content_hash)``: what a note of it records for ``store gc``.

        A label (``rates:model/m@champion``) resolves to a version that an
        older snapshot of the pipeline may hold, not the one the dependency
        is pinned to by its moment, so ``gc`` keeps a snapshot holding each
        (:func:`chartbook.snapshot.plan_removals`). The moment is the
        dependency's, so that the version is looked for among that
        pipeline's snapshots; empty for a pin that names no snapshot.
        """
        from chartbook.store import _FULL_COMMIT

        moments = {
            entry["id"]: (entry["location"]["commit"], entry["snapshot"])
            for entry in self.dependencies
            if isinstance(entry.get("id"), str)
            and isinstance(entry.get("location"), dict)
            and isinstance(entry["location"].get("commit"), str)
            and _FULL_COMMIT.match(entry["location"]["commit"])
            and isinstance(entry.get("snapshot"), str)
        }
        found = set()
        for record in self.assets.values():
            if not record.get("content_hash") or not (record.get("ref") or {}).get("rev"):
                continue
            try:
                name = snapshot.local_name(record)
            except (KeyError, TypeError, ValueError):
                continue
            commit, made_at = moments.get(record.get("pipeline"), ("", ""))
            found.add((commit, made_at, name, record["content_hash"]))
        return found

    def assets_of(self, dependency: str) -> dict[str, dict]:
        """The records of one dependency's assets, by asset ID."""
        return {
            asset_id: record
            for asset_id, record in self.assets.items()
            if record.get("pipeline") == dependency
        }

    def earlier_of(self, dependency: str) -> dict[str, dict]:
        """The records a file of an earlier version held of one dependency that this version does not, by asset ID."""
        return {
            asset_id: record
            for asset_id, record in self.earlier.items()
            if record.get("pipeline") == dependency
        }

    def to_document(self) -> dict:
        """The lockfile as it is written: ``schema``, ``root``, and optional ``inputs`` / ``outputs``."""
        doc: dict = {
            "schema": SCHEMA,
            "root": self.root,
        }
        if self.dependencies or self.assets:
            doc["inputs"] = {
                "dependencies": sorted(self.dependencies, key=lambda entry: entry["id"]),
                "records": [self.assets[key] for key in sorted(self.assets)],
            }
        if self.outputs:
            doc["outputs"] = {
                "records": [self.outputs[key] for key in sorted(self.outputs)],
            }
        return doc


def read_lock(path: Union[str, Path]) -> Optional[Lock]:
    """Read a lockfile.

    One of an earlier version (:data:`READS`) is read as this version
    would have written it: the records it held of the charts, notebooks,
    notes and plain files of a dependency pinned from a snapshot are left
    out (:func:`in_lockfile`), counted in ``left_out`` and kept in
    ``earlier``, and each dependency's ``pinned_hash`` is the hash over
    what is left. Nothing is written here; the next command that writes
    the lockfile writes it in this version, and says so.

    :param path: A ``chartbook.lock``, or the directory holding one.
    :returns: What it holds, or None if there is no such file.
    :raises LockError: If the file is not a lockfile this version reads.
    """
    path = Path(path)
    if path.is_dir() and path.name != LOCK_FILE:
        path = path / LOCK_FILE
    if not path.is_file():
        if os.path.lexists(path):  # taken for no lockfile, its pins were unknown to every command
            raise LockError(f"Cannot read {path}: it is {'a folder' if path.is_dir() else 'a link to a file that is not there'}, not a lockfile. Delete it, or put the project's own back from git")
        return None
    try:
        # As an editor may have saved it after a merge: a byte-order mark at its start is read past
        with open(path, "rb", opener=jsonfile.small) as f:
            document = jsonfile.record(tomlfile.text_of(f.read(), path))
    except tomlfile.NotUtf8Error as error:
        raise LockError(str(error)) from None  # it names the file, and says how to save it
    except ValueError as error:
        marks = merge_marks_said(path)
        raise LockError(f"Cannot read {path}: {marks or f'{error}. {_NOT_JSON}'}") from None
    except OSError as error:
        raise LockError(f"Cannot read {path}: {error}") from None
    return _lock_from_document(document, str(path))


#: What to do about a lockfile that was cut short or edited by hand
_NOT_JSON = "The file is not JSON, as ChartBook writes it: restore it from git, or remove it and run `chartbook lock inputs` (or `chartbook lock outputs`)"


def merge_marks_said(path: Path) -> Optional[str]:
    """What is wrong with a lockfile that a git merge left its conflict marks in, and what to type, a command to a line; None where it holds none."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if not any(line.startswith(("<<<<<<< ", "=======", ">>>>>>> ")) for line in text.splitlines()):
        return None
    git, there = _git_and_folder(path.parent)
    lines = [
        f"{git} checkout --ours {LOCK_FILE}", f"chartbook lock inputs{there}", f"chartbook run{there}", f"chartbook lock outputs --update{there}",
        f"{git} add {LOCK_FILE}",
    ]
    return (
        "it holds the marks a git merge leaves where it could not join two changes.\n"
        "Take one side, with --ours or --theirs, then lock and build again. The second line adds the pins that only the other side moved:\n"
        + "\n".join(f"  {line}" for line in lines)
    )


def _git_and_folder(project_dir: Union[str, Path]) -> tuple[str, str]:
    """How a line to type begins for git, and what ends one for ChartBook, about a project that may not be the folder the person stands in."""
    from chartbook.missing import _quoted
    from chartbook.run import in_its_folder

    there = in_its_folder(project_dir)
    return f"git -C {_quoted(project_dir, batch=False)}" if there else "git", there


def git_begins(project_dir: Union[str, Path]) -> str:
    """How a git command about a project begins, typed from here: ``git``, or ``git -C FOLDER``."""
    return _git_and_folder(project_dir)[0]


def committed(project_dir: Union[str, Path]) -> Optional[Lock]:
    """The lockfile as the last commit has it; None where that cannot be told."""
    try:
        code = snapshot.code_of(Path(project_dir))
    except snapshot.SnapshotError:
        return None
    return _lockfile_at_tip(code.top, "HEAD", f"{code.subdirectory}/{LOCK_FILE}" if code.subdirectory else LOCK_FILE)[0]


#: Where a pin comes from, as a dependency's entry in a lockfile says it
_LOCATION_KINDS = ("store", "path", "git")


def _check_dependency_entries(dependencies: list, text, *, strict_v4: bool = False) -> Optional[str]:
    seen: set = set()
    for entry in dependencies:
        if not isinstance(entry, dict):
            continue  # said by the reader, as a dependency without an id
        name = entry.get("id")
        if not text(name):
            continue  # said by the reader, as a dependency without an id
        if name in seen:
            return f"it lists the dependency {name!r} twice"
        seen.add(name)
        for field_name in ("via", "snapshot", "pinned_from", "pinned_hash", "commit", "first_commit", "repository", "mode"):
            if field_name in entry and not text(entry[field_name]):
                return f"its entry of {name!r} has a {field_name} that is not text"
        allowed_modes = MODES if strict_v4 else (*MODES, "claims")
        if "mode" in entry and entry["mode"] not in allowed_modes:
            return f"its entry of {name!r} has an unknown mode {entry['mode']!r}"
        location = entry.get("location")
        if "location" not in entry:
            return f"its entry of {name!r} has no location"
        if isinstance(location, dict):
            if location.get("kind") not in _LOCATION_KINDS:
                return f"its entry of {name!r} has a location of kind {location.get('kind')!r}, which is none of {', '.join(_LOCATION_KINDS)}"
            for field_name in ("commit", "path", "url", "ref", "pipeline", "first_commit", "repository", "subdirectory"):
                if field_name in location and not text(location[field_name]):
                    return f"its entry of {name!r} has a location.{field_name} that is not text"
    return None


def _shape_problem(document: dict) -> Optional[str]:
    """What makes a lockfile's JSON one ChartBook did not write, where its values are of the wrong kind; None where none is.

    Each value a pin is read by is checked for its type, so that a hand edit
    is said as one, and is not a TypeError in a later sort, a pin kept as it
    was written, or one record quietly read in place of another.
    """
    def text(value) -> bool:
        return isinstance(value, str)

    if "root" in document and not text(document["root"]):
        return "its root is not the name of a pipeline"

    if document.get("schema") == SCHEMA:
        extra_top = sorted(set(document) - {"schema", "root", "inputs", "outputs"})
        if extra_top:
            return f"it has unknown top-level {'key' if len(extra_top) == 1 else 'keys'} {', '.join(extra_top)}"
        if "inputs" in document:
            inputs = document["inputs"]
            if not isinstance(inputs, dict):
                return "its inputs section is not an object"
            extra_in = sorted(set(inputs) - {"dependencies", "records"})
            if extra_in:
                return f"its inputs section has unknown {'key' if len(extra_in) == 1 else 'keys'} {', '.join(extra_in)}"
            deps = inputs.get("dependencies")
            if not isinstance(deps, list):
                return "its inputs.dependencies is not a list"
            problem = _check_dependency_entries(deps, text, strict_v4=True)
            if problem is not None:
                return problem
            records = inputs.get("records")
            if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
                return "its inputs.records is not a list of objects"
            ids: set = set()
            for record in records:
                problem = snapshot.misshapen(record, is_output=False, strict_v4=True)
                if problem is not None:
                    return problem
                if record["id"] in ids:
                    return f"it has two input records of {record['id']!r}"
                ids.add(record["id"])
        if "outputs" in document:
            outputs = document["outputs"]
            if not isinstance(outputs, dict):
                return "its outputs section is not an object"
            extra_out = sorted(set(outputs) - {"records"})
            if extra_out:
                return f"its outputs section has unknown {'key' if len(extra_out) == 1 else 'keys'} {', '.join(extra_out)}"
            out_records = outputs.get("records")
            if not isinstance(out_records, list) or not all(isinstance(r, dict) for r in out_records):
                return "its outputs.records is not a list of objects"
            seen_keys: set = set()
            for record in out_records:
                problem = snapshot.misshapen(record, is_output=True, strict_v4=True)
                if problem is not None:
                    return problem
                local_key = (record["ref"]["kind"], record["ref"]["name"])
                if local_key in seen_keys:
                    return f"it has two output records of {local_key[0]}/{local_key[1]!r}"
                seen_keys.add(local_key)
        return None

    # Legacy v1/v2/v3 flat records format
    records = document.get("records")
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        return None
    pipelines = [record for record in records if record.get("kind") == "Pipeline"]
    if len(pipelines) > 1:
        return f"it has {len(pipelines)} Pipeline records, and a lockfile has one"
    problem = _check_dependency_entries((pipelines[0].get("dependencies") or []) if pipelines else [], text)
    if problem is not None:
        return problem
    ids: set = set()
    for record in records:
        if record.get("kind") == "Pipeline":
            continue
        problem = snapshot.misshapen(record, is_output=False)
        if problem is not None:
            return problem
        name = record["id"]
        if name in ids:
            return f"it has two records of {name!r}"
        ids.add(name)
    return None


def _lock_from_document(document: dict, where: str) -> Lock:
    """A :class:`Lock` from a lockfile's JSON, as :func:`read_lock` builds it.

    :param where: Named in the error when the document is not a lockfile
        this version reads (a path, or ``git show``).
    """
    try:
        if not isinstance(document, dict):
            raise TypeError(document)
        if document.get("schema") not in READS:
            here = os.path.normcase(os.path.dirname(os.path.realpath(where))) == os.path.normcase(os.path.realpath(os.getcwd()))
            later = later_form_said(os.path.basename(where) if here else where, document.get("schema"), SCHEMA)
            if later:
                raise LockError(later)
            raise ValueError(f"its schema is {document.get('schema')!r}, and this version of ChartBook reads {SCHEMA!r}")
        problem = _shape_problem(document)
        if problem is not None:
            raise ValueError(
                f"{problem}. The file is not one ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs`"
            )
        lock = Lock(root=document["root"], read_as=document["schema"])
        if document["schema"] == SCHEMA:
            inputs = document.get("inputs") or {}
            lock.dependencies = list(inputs.get("dependencies", []))
            for entry in lock.dependencies:
                if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]:
                    raise ValueError(
                        "it lists a dependency without an id that is a name. The file is not one "
                        "ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs`"
                    )
                if "location" in entry and not isinstance(entry["location"], dict):
                    raise ValueError(
                        "it lists a dependency with a location that is not an object. The file is not one "
                        "ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs`"
                    )
            for record in inputs.get("records", []):
                for field_name in ("ref", "location"):
                    if field_name in record and not isinstance(record[field_name], dict):
                        raise ValueError(
                            f"its record of {record['id']!r} has a {field_name} that is not an object. The file is not "
                            f"one ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs`"
                        )
                lock.assets[record["id"]] = record
            outputs = document.get("outputs") or {}
            for record in outputs.get("records", []):
                for field_name in ("ref", "location"):
                    if field_name in record and not isinstance(record[field_name], dict):
                        raise ValueError(
                            f"its output record of {record['id']!r} has a {field_name} that is not an object. The file is not "
                            f"one ChartBook wrote: restore it from git, or remove it and run `chartbook lock outputs`"
                        )
                ref = record["ref"]
                lock.outputs[(ref["kind"], ref["name"])] = record
            return lock

        # Legacy v1/v2/v3 flat records format
        earlier = document["schema"] == EVERY_ASSET_SCHEMA
        for record in document["records"]:
            if record.get("kind") == "Pipeline":
                lock.dependencies = list(record.get("dependencies", []))
                for entry in lock.dependencies:
                    if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]:
                        raise ValueError(
                            "it lists a dependency without an id that is a name. The file is not one "
                            "ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs`"
                        )
                    if "location" in entry and not isinstance(entry["location"], dict):
                        raise ValueError(
                            "it lists a dependency with a location that is not an object. The file is not one "
                            "ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs`"
                        )
                    if entry.get("mode") == "claims":
                        entry["mode"] = "results"  # a lockfile of 0.6 (v2): the mode's name then
        # Pinned from a snapshot, which each person may build again; one from its repository is pinned whole
        from_snapshots = {
            entry["id"] for entry in lock.dependencies
            if isinstance(entry.get("location"), dict) and entry["location"].get("kind") in ("store", "path")
        }
        for record in document["records"]:
            if record.get("kind") != "Pipeline" and "id" in record:
                for field_name in ("ref", "location"):
                    if field_name in record and not isinstance(record[field_name], dict):
                        raise ValueError(
                            f"its record of {record['id']!r} has a {field_name} that is not an object. The file is not "
                            f"one ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs`"
                        )
                ref = record.get("ref")
                kind = ref.get("kind") if isinstance(ref, dict) else None
                if earlier and kind in KIND_TABLES and not in_lockfile(record) and record.get("pipeline") in from_snapshots:
                    # A chart, a notebook, a note or a file: no pin in this version
                    lock.left_out[KIND_TABLES[kind]] = lock.left_out.get(KIND_TABLES[kind], 0) + 1
                    lock.earlier[record["id"]] = record
                    continue
                lock.assets[record["id"]] = record
        if lock.left_out:
            # One hash over what is pinned of each dependency, as this version makes it
            for position, entry in enumerate(lock.dependencies):
                entry = {k: v for k, v in entry.items() if k != "pinned_hash"}
                overall = pinned_hash(lock.assets_of(entry["id"]).values())
                if overall is not None:
                    entry["pinned_hash"] = overall
                lock.dependencies[position] = entry
    except ValueError as error:
        raise LockError(f"Cannot read {where}: {error}") from None
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        # JSON of another shape: a list, a string, a record that is not an object, a field left out. Said as what it
        # is, and not in Python's words (`'list' object has no attribute 'get'`, found by writing `[]` there)
        missing = f" (it has no {error.args[0]!r})" if isinstance(error, KeyError) and error.args else ""
        raise LockError(
            f"Cannot read {where}: it is JSON, and not a lockfile as ChartBook writes it{missing}. Restore it from "
            f"git, or remove it and run `chartbook lock inputs`"
        ) from None
    return lock


def holds_a_pin(entry: Optional[dict], records: dict) -> bool:
    """Whether a lockfile pins something of a dependency, so that ``pin`` leaves it where it is.

    Bytes of it: a record with a content hash. Or the snapshot its entry
    names (:func:`names_a_snapshot`): a snapshot is taken whole, so that is
    a pin whatever of it the lockfile holds, and all there is of one whose
    assets are all outside it (one that makes only charts).

    :param records: The lockfile's records of it, those a file of an
        earlier version held among them (:meth:`Lock.earlier_of`).
    """
    return (
        any(isinstance(record, dict) and record.get("content_hash") for record in records.values())
        or names_a_snapshot(entry)
    )


def still_pinned(
    earlier: dict, entry: Optional[dict], store: Store, snapshots: Callable[[], list],
    folder: Optional[Union[str, Path]] = None,
) -> dict:
    """The records an earlier lockfile held of a dependency that stay in it when it is written again, by asset ID.

    This version does not pin a chart, a notebook, a note or a plain file:
    it is read from the snapshot the dependency's entry names, or from
    your own build of that commit (:func:`chartbook.snapshot.builds_at`).
    So an earlier record of one is let go wherever such a snapshot in the
    store holds the asset, and wherever the store does not have the
    record's bytes, there being nothing to keep. That is every lockfile a
    team shares through a store, and every one whose reader builds the
    other pipeline themselves, so the file comes out the same on each of
    their machines.

    Where the store has the bytes and no snapshot to read the asset from
    (a pin made before pins named snapshots, or one whose snapshot's
    record is gone from the store), the record is all that is left to
    read it by: it stays, a pin as it was, so that the asset is still read
    and ``store gc`` keeps it.

    A record that stays has no ``lock = true`` of its owner's, and is a
    pin only where the store has its bytes: on a machine that does not,
    the asset is read as any that the lockfile does not hold, from a build
    of that commit, and the check passes over the record
    (:func:`in_lockfile`). So writing a lockfile again takes no read away,
    on the machine that writes it or on another.

    :param earlier: The earlier records of the dependency (:meth:`Lock.earlier_of`).
    :param entry: Its entry in the lockfile.
    :param snapshots: Gives the store's snapshots; asked only if needed.
    :param folder: The folder of a ``path`` dependency (:func:`pinned_pipeline`).
    """
    kept: dict = {}
    builds = None
    for asset_id, record in sorted(earlier.items()):
        content_hash = record.get("content_hash")
        try:
            if not content_hash or not store.has(content_hash, pinned_pipeline(entry)):
                continue
            if builds is None:
                builds = read_from(entry, snapshots(), folder)
            name = snapshot.local_name(record)
            read = any(
                (taken.assets.get(name) or {}).get("content_hash") and store.has(taken.assets[name]["content_hash"], taken.pipeline)
                for taken in builds
            )
        except (OSError, StoreError, snapshot.SnapshotError, KeyError, TypeError, ValueError):
            read = False  # it cannot be told, as with a store that is away: kept, which loses nothing
        if not read:
            kept[asset_id] = record
    return kept


def kept_here_only(project_dir: Union[str, Path], what: str = "pins") -> str:
    """Why nobody is told to commit a project's lockfile, in words to follow a clause or stand in brackets; empty where git takes the file, or nothing can tell.

    Each sentence that ends in "commit chartbook.lock" asks this: a file
    that git ignores is not one to commit, and what it holds is then no
    record for anyone else.

    :param what: What the lockfile was to hold: ``pins``, or ``locks`` of outputs.
    """
    if snapshot.ignored_by_git(Path(project_dir) / LOCK_FILE) is not True:
        return ""
    return f".gitignore leaves {LOCK_FILE} out, so the {what} hold on this computer only"


def written_again_said(shown: str, left_out: dict, kept: int = 0) -> str:
    """What to say, once, when a lockfile of an earlier version is written again in this one.

    :param left_out: What it held that is no longer in it, by the plural of the kind.
    :param kept: How many such records stay in it (:func:`still_pinned`).
    """
    gone = left_out_said(left_out)
    one = sum(left_out.values()) == 1
    without = (
        f" without its {gone}: {'it is' if one else 'they are'} not pinned, and {'is' if one else 'are'} read "
        f"from the snapshot the lockfile names, or from your own build of that commit where the store does "
        f"not have that snapshot."
        if gone else "."
    )
    stays = (
        f" {kept} of its records of charts, notebooks, notes and files stay{'s' if kept == 1 else ''} pinned as "
        f"{'it was' if kept == 1 else 'they were'}: the store has {'its' if kept == 1 else 'their'} bytes, and "
        f"no snapshot there to read {'it' if kept == 1 else 'them'} from."
        if kept else ""
    )
    return f"{shown} was in an earlier form, which pinned every asset. It is written again{without}{stays}"


def _left_out(locked: Lock, kept: set) -> dict:
    """What an earlier lockfile held that this version does not, by the plural of the kind, less the records that stay in it (:func:`still_pinned`)."""
    found: dict = {}
    for asset_id, record in locked.earlier.items():
        if asset_id in kept:
            continue
        kind = KIND_TABLES.get((record.get("ref") or {}).get("kind"), "others")
        found[kind] = found.get(kind, 0) + 1
    return found


def left_out_said(left_out: dict) -> str:
    """The records an earlier lockfile held that this version does not, as words: ``10 charts and 7 notebooks``."""
    order = list(KIND_TABLES.values())
    parts = [
        f"{count} {kind if count != 1 else kind[:-1]}"
        for kind, count in sorted(left_out.items(), key=lambda item: order.index(item[0]) if item[0] in order else len(order))
    ]
    if len(parts) > 1:
        return ", ".join(parts[:-1]) + " and " + parts[-1]
    return parts[0] if parts else ""


@dataclass
class Floor:
    """A manifest whose ``requires_chartbook`` admits a ChartBook that cannot read its lockfile, and what was done about it.

    Attributes:
        manifest: The manifest's path.
        was: What it says, or said; empty where it said nothing of versions.
        now: What it says now, or is to say.
        written: Whether the manifest was written.
        asked: Whether the command is one that writes it: ``chartbook lock inputs``,
            ``chartbook lock inputs --update`` and ``add``, which a person runs to change what the
            project pins. A build and a read never write a manifest, and
            say which command does.
        why_not: Where it was to be written and was not, or could not be
            by ``chartbook lock inputs`` either, why. The line is then the user's
            to write.
        by_pin: Whether ``chartbook lock inputs`` can write it
            (:func:`cannot_be_raised`), so that a build and a read can
            name that command as what raises it.
    """

    manifest: Path
    was: str
    now: str
    written: bool = False
    asked: bool = False
    why_not: str = ""
    by_pin: bool = True


def floor_of(manifest_file: Union[str, Path], since: str = SINCE) -> Optional[tuple[str, str, str]]:
    """A manifest's text, what its ``requires_chartbook`` says, and what it is to say, where it admits a ChartBook from before *since*; None otherwise.

    A manifest that does not have the key says nothing of versions, and has
    nothing here to be kept true: None. So does one that cannot be read, or
    whose value is no specifier, which whatever reads the manifest says.
    """
    try:
        with open(manifest_file, encoding="utf-8", newline="") as f:  # as it is, line endings included
            text = f.read()
        project = tomlfile.loads(text).get("project")
        was = project.get("requires_chartbook") if isinstance(project, dict) else None
        if not isinstance(was, str) or not was.strip() or not admits_before(was, since):
            return None
        return text, was, raised_to(was, since)
    except Exception:  # noqa: BLE001 - packaging's errors among them; nothing of this stops a pin
        return None


def floor_wanted(project_dir: Union[str, Path]) -> Optional[tuple[str, str, str]]:
    """:func:`floor_of` a pipeline's manifest, where its lockfile is one that reaches other people; None where it reaches no one.

    A lockfile that git ignores, beside a manifest that it does not, is
    this machine's alone: the project is shared through git with its
    lockfile left out, so each person's ChartBook writes their own, in the
    version it reads, and nobody on an earlier ChartBook is handed this
    one. Raising the manifest there would make them upgrade for nothing.
    Where git ignores the manifest too (a project under a repository that
    leaves the whole of it out), git says nothing of how it is shared, and
    it is held to its lockfile as any other is.
    """
    project_dir = Path(project_dir)
    found = floor_of(project_dir / MANIFEST_NAME)
    if found is None:
        return None
    # Both answers are needed, and each as git gives it: where either cannot be told, the manifest is held to its lockfile
    if snapshot.ignored_by_git(project_dir / LOCK_FILE) is True and snapshot.ignored_by_git(project_dir / MANIFEST_NAME) is False:
        return None
    return found


def cannot_be_raised(manifest_file: Union[str, Path], text: str, now: str) -> str:
    """Why ``chartbook lock inputs`` could not write a manifest's ``requires_chartbook``; empty where it can.

    Asked before anything is written, and by what only tells (a build, a
    read, ``chartbook run --check``), so that none of them names a command that
    would then say it could not. The manifest is written by moving a new
    file over it (:func:`_write_in_its_place`), which needs its folder to
    be writable, and which a file with a second name (a hard link) is not
    given: the other name would keep the old text.
    """
    if with_requires_chartbook(text, now) is None:
        return "its line there is not one that can be rewritten in place" if "requires_chartbook" in text else "no place for the line was found"
    target = Path(os.path.realpath(manifest_file))
    try:
        links = target.stat().st_nlink
    except OSError:
        links = 1
    if links > 1:
        return "the file has a second name (a hard link), which a new file moved over this one would leave with the old text"
    if not os.access(target, os.W_OK) or not os.access(target.parent, os.W_OK):
        # A file its owner has made read-only is not written over by moving another into its place
        return f"the file could not be written ({os.strerror(errno.EACCES)})"
    return ""


#: A file that a write of the manifest, a catalog or a lockfile makes beside it, then moves over it
_BESIDE = re.compile(r"(?:catalog|chartbook(?:\.links)?)\.(?:lock|toml)\.[0-9a-f]{32}\.tmp")

#: How old such a file is before it is no write's own any more
_LEFT_AFTER_SECONDS = 3600


def left_by_a_write(path: Union[str, Path]) -> bool:
    """Whether a file is what a write of ``chartbook.toml``, ``catalog.toml``, ``chartbook.links.toml`` or ``chartbook.lock`` makes beside it, which a killed one leaves."""
    return _BESIDE.fullmatch(os.path.basename(path)) is not None


def _clear_what_writes_left(folder: Path) -> None:
    """Remove what killed writes left in a folder (:func:`left_by_a_write`); one of the last hour may be another process's, still at work."""
    with contextlib.suppress(OSError):
        for name in os.listdir(folder):
            if left_by_a_write(name):
                with contextlib.suppress(OSError):
                    if time.time() - os.stat(folder / name).st_mtime > _LEFT_AFTER_SECONDS:
                        os.unlink(folder / name)


def _write_in_its_place(path: Path, text: str) -> None:
    """Write a file's new text so that it is whole or as it was: to a file beside it, moved over it.

    A manifest opened for writing is empty until its text is in it, and a
    disk that fills then leaves it cut short. The file a link points at is
    the one replaced, so the link stays; its mode is kept. A file with a
    second name (a hard link), or in a folder that takes no new file, is
    written over where it is. One that says *text* already is left alone.

    :raises PermissionError: If the file is read-only.
    """

    target = Path(os.path.realpath(path))
    if not os.access(target, os.W_OK):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(target))
    if target.read_bytes() == text.encode("utf-8"):
        return
    if target.stat().st_nlink > 1 or not os.access(target.parent, os.W_OK):
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return
    _clear_what_writes_left(target.parent)
    temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8", newline="") as f:  # the text has its own line endings
            f.write(text)
        with contextlib.suppress(OSError, AttributeError):  # AttributeError: Windows has no groups of this kind
            os.chown(temporary, -1, target.stat().st_gid)
        shutil.copymode(target, temporary)
        replace_when_let(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


def see_to_the_floor(project_dir: Union[str, Path], write: bool = False) -> Optional[Floor]:
    """See that a manifest which says which ChartBook it needs asks for one that reads its lockfile.

    For a pipeline whose lockfile is of this version (:data:`SCHEMA`),
    which a ChartBook before :data:`SINCE` cannot read. Such a one says only
    ``its schema is 'chartbook/lock/v2', and this version of ChartBook reads
    'chartbook/lock/v1'``; given a ``requires_chartbook`` it does not meet,
    it says which version to install, and the command that installs it.
    So ``requires_chartbook = ">=0.5.0"`` is to become ``">=0.6.0"``.

    :param write: Whether to write it: in the manifest's own text, with
        every other character of the file as it was
        (:func:`chartbook.manifest.with_requires_chartbook`). For
        ``chartbook lock inputs``, ``chartbook lock inputs --update`` and ``add``. A build (``chartbook
        run``) and a read never write a manifest: a run that snapshots
        must leave the folder as its commit has it, and a dependency built
        in ChartBook's own copy has a manifest that is nobody's to commit.
        They are told what is wanted, and which command writes it.
    :returns: What is wanted, and what was done, for the command to say;
        None where the manifest asks for nothing, or already for enough,
        or the lockfile is one git ignores (:func:`floor_wanted`).
    """
    manifest_file = Path(project_dir) / MANIFEST_NAME
    found = floor_wanted(project_dir)
    if found is None:
        return None
    return _raise_the_floor(manifest_file, *found, write=write)


def _raise_the_floor(manifest_file: Path, text: str, was: str, now: str, write: bool) -> Floor:
    floor = Floor(manifest_file, was, now, asked=write)
    floor.why_not = cannot_be_raised(manifest_file, text, now)
    if floor.why_not:
        floor.by_pin = False
        return floor
    if not write:
        return floor
    try:
        _write_in_its_place(manifest_file, with_requires_chartbook(text, now))
    except OSError as error:
        floor.why_not = f"the file could not be written ({error.strerror or error})"
        return floor
    with contextlib.suppress(Exception):
        from chartbook import built
        built.note_manifest_written(manifest_file.parent, text)
    floor.written = True
    return floor


def with_no_floor(manifest_file: Path, since: str) -> Optional[tuple[str, str, str]]:
    """As :func:`floor_of`, of a manifest with no ``requires_chartbook``: its text, nothing, and what it is to say; None where it has one or cannot be read."""
    try:
        with open(manifest_file, encoding="utf-8", newline="") as f:
            text = f.read()
        project = tomlfile.loads(text).get("project", {})
    except (OSError, ValueError):
        return None
    return (text, "", f">={since}") if isinstance(project, dict) and "requires_chartbook" not in project else None


def raise_the_floor_to(project_dir: Union[str, Path], since: str) -> Optional[Floor]:
    """Have a manifest ask for *since* or later, where it admits an earlier ChartBook: for what else than a lockfile such a one cannot read. One that says nothing of versions is given the line."""
    manifest_file = Path(project_dir) / MANIFEST_NAME
    found = floor_of(manifest_file, since) or with_no_floor(manifest_file, since)
    return None if found is None else _raise_the_floor(manifest_file, *found, write=True)


def floor_said(floor: Floor, shown: str, lockfile: str = LOCK_FILE, where: str = "") -> str:
    """What to say of a manifest whose ``requires_chartbook`` admits a ChartBook that cannot read its lockfile (:func:`see_to_the_floor`).

    :param shown: The manifest's path, as it is to be printed.
    :param where: For a build or a read in another folder than the
        manifest's: `` --project-dir FOLDER``, to follow ``chartbook lock inputs``
        (:func:`where_to_pin`).
    """
    why = f"since a ChartBook from before {SINCE} cannot read this {lockfile}"
    if floor.written:
        return f'{shown} now has requires_chartbook = "{floor.now}" (it was "{floor.was}"), {why}.{"" if kept_here_only(floor.manifest.parent) else " Commit both files."}'
    if floor.asked or not floor.by_pin:
        return (
            f'{shown}: write requires_chartbook = "{floor.now}" under [project], in place of "{floor.was}", {why}. '
            f"It was not written for you: {floor.why_not}."
        )
    return f'{shown} has requires_chartbook = "{floor.was}", and is to have "{floor.now}", {why}.\nTo raise it: chartbook lock inputs{where}'


def where_to_pin(floor: Floor) -> str:
    """`` --project-dir FOLDER`` for a manifest that is not in the folder a command is run in, to follow ``chartbook lock inputs``; else empty.

    Quoted as this system's shells take it, as every command a message
    prints is (:func:`chartbook.missing._quoted`), so that it can be pasted.
    """
    from chartbook.missing import _quoted  # here: that module reads this one

    folder = floor.manifest.parent
    try:
        if folder.resolve() == Path.cwd().resolve():
            return ""
    except OSError:
        pass
    return f" --project-dir {_quoted(folder)}"


def _from_before_rows(taken) -> bool:
    """Whether a snapshot was made by a ChartBook from before rows were recorded (:data:`ROWS_SINCE`).

    Going by what it says made it, and by what it says: one that records
    the rows of any dataframe, or why one has none, is not from before,
    whatever version it names (a build of this ChartBook made before it
    had its number).
    """
    from packaging.version import InvalidVersion, Version

    if any("rows" in record or "not_hashed" in record for record in (getattr(taken, "assets", None) or {}).values()):
        return False
    made_by = (getattr(taken, "built_with", None) or {}).get("chartbook")
    try:
        return Version(str(made_by)) < Version(ROWS_SINCE)
    except InvalidVersion:
        return True  # one that does not say is from before snapshots said


def pinned_before_rows(after: Lock, before: Lock, snapshots: dict) -> list[str]:
    """The dataframes a lockfile pins by their files alone because their snapshots are from before rows were recorded, by asset ID.

    Of dependencies pinned from a snapshot (one pinned from its repository
    records no rows by design). A record that says nothing of its rows is
    counted where the snapshot it was pinned from in this run says an
    earlier ChartBook made it (*snapshots*, by dependency), or where it is
    as a lockfile of the earlier version had it, which recorded none. One
    whose rows are not hashed says why, and is not of these; nor is a file
    this ChartBook's own snapshot found to be no table.

    Only what this run pinned, moved, or wrote again from a lockfile of the
    earlier version: a record that a lockfile of this version already had,
    as it is, was told of when it was made, and is not told of again each
    time another dependency moves.
    """
    from_snapshots = {
        entry["id"] for entry in after.dependencies
        if isinstance(entry.get("location"), dict) and entry["location"].get("kind") in ("store", "path")
    }
    found = []
    for asset_id, record in after.assets.items():
        ref = record.get("ref")
        if (ref.get("kind") if isinstance(ref, dict) else None) != "dataframe" or record.get("pipeline") not in from_snapshots:
            continue
        if not record.get("content_hash") or "rows" in record or "not_hashed" in record:
            continue
        if before.read_as != EVERY_ASSET_SCHEMA and locked_form(before.assets.get(asset_id) or {}) == locked_form(record):
            continue
        taken = snapshots.get(record.get("pipeline"))
        if taken is not None:
            if _from_before_rows(taken):
                found.append(asset_id)
        elif before.read_as == EVERY_ASSET_SCHEMA and (before.assets.get(asset_id) or {}).get("content_hash") == record["content_hash"]:
            found.append(asset_id)
    return sorted(found)


def rows_pinned_now(after: Lock, before: Lock) -> list[str]:
    """The dataframes pinned to the same file as before whose record now says its rows, and said nothing of them, by asset ID.

    The pin has not moved, so ``chartbook lock inputs --update`` says ``already pinned``
    of it, and writes the lockfile all the same: this is why.
    """
    found = []
    for asset_id, record in after.assets.items():
        had = before.assets.get(asset_id)
        if not had or not record.get("content_hash") or had.get("content_hash") != record["content_hash"]:
            continue
        if "rows" in record and "rows" not in had and "not_hashed" not in had:
            found.append(asset_id)
    return sorted(found)


def companions_recorded_now(after: Lock, before: Lock) -> list[str]:
    """The tables pinned to the same data as before whose record now names a display file or preview it did not, by asset ID.

    A lockfile of ChartBook 0.8.0 or earlier names none. The pin has not
    moved, and the lockfile is written all the same: this is why.
    """
    found = []
    for asset_id, record in after.assets.items():
        had = before.assets.get(asset_id)
        if not had or not record.get("content_hash") or had.get("content_hash") != record["content_hash"]:
            continue
        if {which for which, _ in record_companions(record)} - {which for which, _ in record_companions(had)}:
            found.append(asset_id)
    return sorted(found)


def companions_now_said(now: list) -> str:
    """What to say, when a lockfile is written, of the tables whose display file or preview it names from now on (:func:`companions_recorded_now`)."""
    one = len(now) == 1
    return (
        f"{len(now)} table{' has its' if one else 's have their'} display file or preview recorded in the lockfile now, "
        f"beside {'its' if one else 'their'} data: a read is given that file and no other."
    )


def folders_shortened_now(after: Lock, before: Lock) -> list[str]:
    """The folders pinned to the same files as before whose record listed each of them and has one hash now (:func:`locked_form`), by asset ID.

    A lockfile of ChartBook 0.8.0 lists them. git shows the list as lines
    deleted, thousands for a large folder, and no pin has moved.
    """
    return sorted(
        asset_id for asset_id, record in after.assets.items()
        if "file_count" in record and (had := before.assets.get(asset_id)) and had.get("files")
        and had.get("content_hash") == record.get("content_hash")
    )


def folders_now_said(now: list, project_dir: Union[str, Path]) -> str:
    """What to say, when a lockfile is written, of the folders whose files it no longer lists (:func:`folders_shortened_now`)."""
    one = len(now) == 1
    return (
        f"{len(now)} folder{' has one hash' if one else 's have one hash each'} in the lockfile now, in place of a list of "
        f"{'its files. The store keeps the list, and the pin is' if one else 'their files. The store keeps the lists, and their pins are'} the same."
        + ("" if kept_here_only(project_dir) else " git shows a list as deleted lines: commit the lockfile.")
    )


def rows_not_hashed_now(after: Lock, before: Lock) -> list[tuple[str, str]]:
    """The dataframes pinned to the same file as before whose record now says why its rows are not hashed, and said nothing of them: ``(asset ID, why)``.

    The other outcome of a snapshot made again by a ChartBook that hashes
    rows: a table it cannot hash (a column of lists, say) stays pinned by
    its file alone, and the lockfile is written to say why.
    """
    found = []
    for asset_id, record in after.assets.items():
        had = before.assets.get(asset_id)
        if not had or not record.get("content_hash") or had.get("content_hash") != record["content_hash"]:
            continue
        if isinstance(record.get("not_hashed"), str) and "rows" not in had and "not_hashed" not in had:
            found.append((asset_id, record["not_hashed"]))
    return sorted(found)


def called_otherwise(after: Lock, before: Lock, units_said: Mapping[str, str]) -> dict:
    """What a chart written as text now prints otherwise of each dataframe it is drawn from, in a few words, by asset ID: ``the name of 'ten' was '10-year' and is '10y'``.

    The pin holds these words (``called``, :func:`_with_what_charts_print`), and no hash of the data says that one changed.

    :param units_said: The dataframes of which a changed unit is said already (:attr:`PinReport.units_said`).
    """
    from chartbook.identity import plain_line

    def words(called: Mapping) -> dict:
        series = {key: {"column": key, **one} for key, one in (called.get("series") or {}).items() if isinstance(one, Mapping)}
        return {("date_col", None): called.get("date_col"), **{(word, key): one.get(word) for key, one in series.items() for word in ("name", "unit", "column")}}

    found = {}
    for asset_id, record in after.assets.items():
        was, now = ((one or {}).get("called") for one in (before.assets.get(asset_id), record))
        if not isinstance(was, Mapping) or not isinstance(now, Mapping) or was == now:
            continue
        then, since = words(was), words(now)
        told = []
        for what_of, key in dict.fromkeys([*since, *then]):
            old, new = (of.get((what_of, key), key if what_of == "column" else None) for of in (then, since))
            if old != new and not (what_of == "unit" and asset_id in units_said):
                what = "its date_col" if key is None else f"the {what_of} of {plain_line(key, 60)!r}"
                told.append(f"{what} " + " and ".join([f"was {plain_line(old, 60)!r}" if old else "was not given", f"is {plain_line(new, 60)!r}" if new else "is not given"]))
        if told:
            found[asset_id] = "; ".join(told[:5]) + (f"; and {len(told) - 5} more" if len(told) > 5 else "")
    return found


def rows_now_said(now: list) -> str:
    """What to say, when a lockfile is written, of the dataframes whose pins record their rows from now on (:func:`rows_pinned_now`)."""
    one = len(now) == 1
    return (
        f"{len(now)} dataframe{' has its' if one else 's have their'} rows pinned now, as well as "
        f"{'its file' if one else 'their files'}: a build of someone's own that holds the same rows meets the pin."
    )


def without_rows_said(without: list) -> str:
    """What to say, when a lockfile is written, of the dataframes it pins from snapshots made before rows were recorded (:func:`pinned_before_rows`)."""
    one = len(without) == 1
    return (
        f"{len(without)} dataframe{' is' if one else 's are'} pinned by {'its file' if one else 'their files'} alone: "
        f"{'its snapshot is' if one else 'their snapshots are'} from before ChartBook {ROWS_SINCE}, which recorded no rows, "
        f"and no rebuild meets such a pin. To pin {'its' if one else 'their'} rows: `chartbook snapshot` again in "
        f"{'its pipeline' if one else 'each of their pipelines'}, with this version, then `chartbook lock inputs --update` here. "
        f"Nothing has to be built again: where a table's rows can be recorded, the same commit and the same files make "
        f"a new snapshot, once."
    )


def write_lock(lock: Lock, path: Union[str, Path]) -> bool:
    """Write a lockfile, if what it would hold is not already there.

    :returns: True if the file was written; False if it already said this.
    """
    path = Path(path)
    text = jsonfile.dumps(lock.to_document(), indent=2, ensure_ascii=False) + "\n"
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except (OSError, UnicodeError):  # not there; or not text that this could have written
        pass
    # A name of its own, so that two pins at once do not write over each
    # other's half-written file and then rename it away
    _clear_what_writes_left(path.parent)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8", newline="\n")
        rewrite_when_let(temporary, path)
    finally:
        if temporary.exists():
            from chartbook.replacing import unlink_when_let

            with contextlib.suppress(OSError):
                unlink_when_let(temporary, missing_ok=True)
    return True


def pinned_hash(records: Iterable[dict]) -> Optional[str]:
    """One hash over everything pinned of a dependency.

    It is the SHA-256 of a listing with a line per pinned asset,
    ``<hex of its content hash>``, two spaces, ``<its ID>``, newline, sorted
    by ID: the form a directory is hashed in. It changes when any pin of
    the dependency does, so one line of a diff says a dependency moved.

    A table's display file and preview (:data:`chartbook.store.COMPANIONS`)
    are not in it: a pin's hash is of what is pinned as data, every
    ChartBook works it out again to tell a merged lockfile
    (:func:`mixed_said`), and the snapshots made so far record it.

    :returns: The hash, or None if nothing of the dependency is pinned.
    """
    lines = []
    for record in records:
        content_hash = record.get("content_hash")
        if not content_hash:
            continue
        if not isinstance(content_hash, str) or ":" not in content_hash:
            raise ValueError(f"Invalid content_hash {content_hash!r} for {record.get('id')!r}")
        lines.append((record["id"], content_hash.split(":", 1)[1]))
    lines.sort()
    if not lines:
        return None
    listing = "".join(f"{digest}  {asset_id}\n" for asset_id, digest in lines)
    return hashing.format_hash(hashlib.sha256(listing.encode("utf-8")).hexdigest())


#: How many of a folder's files a line names, of those that changed, that are new and that are gone
_FILES_NAMED = 3


def files_changed_said(before: dict, after: dict) -> Optional[str]:
    """Which files of a folder differ between two snapshots of it, in a few words: ``1 file changed (y=1/p.parquet), 1 new file (y=2/p.parquet)``; None where nothing can be told.

    A lockfile does not say (:func:`locked_form`): the two snapshots'
    records do, which list each file with its hash.

    :param before: The folder's record in the earlier snapshot.
    :param after: Its record in the later one.
    """
    listed = []
    for record in (before, after):
        files, location = record.get("files"), record.get("location")
        if not isinstance(files, list) or not files or (location or {}).get("kind") in ("claim", "table_bundle"):
            return None
        listed.append({file["path"]: file.get("content_hash") for file in files if isinstance(file, dict) and isinstance(file.get("path"), str)})
    was, now = listed
    changed = sorted(path for path in was.keys() & now.keys() if was[path] != now[path])
    parts = []
    for paths, one, several in (
        (changed, "file changed", "files changed"), (sorted(now.keys() - was.keys()), "new file", "new files"),
        (sorted(was.keys() - now.keys()), "file gone", "files gone"),
    ):
        if paths:
            more = ", …" if len(paths) > _FILES_NAMED else ""
            parts.append(f"{len(paths):,} {one if len(paths) == 1 else several} ({', '.join(paths[:_FILES_NAMED])}{more})")
    return ", ".join(parts) or None


def mixed_said(entry: dict, records: Iterable[dict]) -> str:
    """What is wrong with a dependency's pins in a lockfile where they are not all of the snapshot its entry names, as a git merge can leave them; empty where nothing is.

    git joins two changed lockfiles line by line: the entry of one branch,
    and a record of the other. The entry's hash over its pins tells.
    """
    expected, made = entry.get("pinned_hash"), pinned_hash(records)
    if not expected or made is None or made == expected:
        return ""  # with no bytes of it pinned at all, that is what is said
    from chartbook.missing import _quoted

    return (
        f"has pins of more than one snapshot in {LOCK_FILE}, as a git merge can leave them. "
        f"`chartbook lock inputs --update {_quoted(entry['id'])}` pins it whole from its newest snapshot; or take one "
        f"branch's {LOCK_FILE} whole (`git checkout BRANCH -- {LOCK_FILE}`)"
    )


@dataclass(frozen=True)
class PinEvent:
    """One thing pinning did, or found.

    Attributes:
        status: What happened. For an asset: ``pinned``, ``restored`` (put
            back in a store that had lost it), ``kept`` (already pinned),
            ``stale`` (already pinned, and the other pipeline has something
            else now), ``moved`` (an update changed the pin), ``redrawn``
            (an update kept a table's data and changed its display file or
            preview: ``detail`` says which, ``old`` and ``new`` are that
            file's hashes), ``display_away`` (beside the event of the
            table's data, which is there: the store cannot give the display
            file or preview the lockfile names, and ``detail`` says what to
            do; no problem of the pin's, since only a read of that file
            stops), ``not_built``
            (declared, with no file to pin), ``lost`` (pinned, not in the
            store, and the other pipeline no longer has those bytes),
            ``dropped`` (no longer declared, so no longer pinned),
            ``outside`` (declared with a path that reaches outside the
            dependency's own files, which is not pinned),
            ``passed_over`` (a dependency named by its ID: a newer snapshot
            of its ID was made in another repository, and not taken),
            ``unchecked`` (one taken from a snapshot that names no
            repository, so not checked against the one first pinned from),
            ``id_changed`` (a dependency named by its ID: the store has newer
            snapshots of the same repository and folder under another ID,
            which the pipeline probably calls itself now),
            ``let_go`` (an update moved a ``git`` dependency to another
            commit, and this was built from the one before and is not built
            at the new one, so it is no longer pinned), ``unsynced`` (its
            object is in the store with other than the bytes its record
            says: a store in a synced folder whose sync has not finished),
            ``unlocked`` (an asset that is not in the lockfile, a chart say,
            which every build draws anew: it is read from the snapshot the
            dependency is pinned to, and not pinned; ``detail`` is its kind),
            ``stood_in`` (already pinned; the store does not have its bytes,
            and a snapshot of yours of the pinned commit holds the same
            rows, up to the pin's last date, which is ``detail``),
            ``differs`` (already pinned; the store does not have its bytes,
            and your snapshot of the pinned commit does not hold its rows:
            ``detail`` says where).
            For a
            whole dependency: ``removed`` (no longer in ``[dependencies]``;
            ``detail`` says so where it had no pin),
            ``held`` (no longer there either, and its pins stay in the
            lockfile until ``detail``, one that has none, has a pin),
            ``renamed`` (the one of ``detail``, under another key now, with
            the pins it had),
            ``other_side`` (in a merge that is not finished: its pins are
            taken from the other side, which alone moved them, to the commit
            ``detail``), ``both_sides`` (both sides moved it, and it stays as
            the side taken has it; ``detail`` says at which commit, and
            what the other has: ``kept at 0db8051; --theirs has 1f2e3d4``),
            ``at_snapshot`` (it stays pinned to the snapshot its entry names,
            and none of its assets is in the lockfile),
            ``unreachable`` (its directory holds no pipeline), ``fetched`` (a
            ``git`` dependency was got from its repository), ``unfetched``
            (it could not be), ``relocated`` (the manifest says it is
            somewhere other than where it was pinned from, which only an
            update follows), ``no_snapshot`` (a ``path`` dependency has no
            snapshot to pin from), ``store_away`` (an update left its pin
            where it is: a store of the catalog could not be reached, the
            snapshot it is pinned to is in none of those that could, and
            the newest they have is older; ``detail`` names the store),
            ``still_used`` (an update left its pin where it is: the newest
            snapshot lacks something that this project cites or loads, and
            ``detail`` names it, with the lines).
        dependency: The dependency's key in ``[dependencies]``.
        asset: The asset's ID, or None when the event is about the whole
            dependency.
        old: The content hash it was pinned at, if it was.
        new: The content hash it is pinned at now, if it is.
        detail: More to say: a path, or why.
    """

    status: str
    dependency: str
    asset: Optional[str] = None
    old: Optional[str] = None
    new: Optional[str] = None
    detail: str = ""


#: The statuses that mean a project is not fully pinned, and should fail CI.
PROBLEM_STATUSES = frozenset(
    {"lost", "unsynced", "unreachable", "unfetched", "no_snapshot", "store_away", "still_used", "outside", "glob_name", "lfs", "differs"}
)

#: Said of a file a claim's or a table's entry names that the commit a pin reads from git does not hold
NOT_COMMITTED = (
    "is not in the commit: git ignores it, or it was never committed. Its owner commits it (a write-up is part "
    "of what the claim or table means, and is hashed with it)"
)
#: As :data:`NOT_COMMITTED`, for a dependency's files on disk (:func:`_sync_dependency`): its checkout at the commit
#: pinned, or the folder ChartBook built it in (`chartbook run`), which holds what its build wrote beside the commit
NOT_IN_ITS_FILES = (
    "is not in its files at the commit pinned: the commit does not hold it (git ignores it, or it was never "
    "committed), and no build of it there wrote it. Its owner commits it (a write-up is part of what the claim "
    "or table means, and is hashed with it)"
)


#: Said of a pin whose bytes neither the store nor the folder it was pinned from has any more
GONE_FROM_BOTH = "the other pipeline no longer has those bytes"
#: And of one from a ``git`` dependency, by what ChartBook's copy of its repository at the commit pinned has
#: (:func:`_not_in_its_copy`). `chartbook run` builds there what the repository does not hold; a pin builds nothing
NOT_BUILT_HERE = "not built on this computer yet"
OTHER_BYTES = "what its repository gives here has other bytes than the pinned ones"

#: What to do about an object a snapshot names that the store does not have.
#: In a store that machines share through a sync service, the likeliest
#: cause is a sync that has not finished, on one side or the other.
NOT_SYNCED_YET = "If the store is shared, its sync may not be done: wait for it, and try again"


def _incomplete(store: Store, record: dict, pipeline: Optional[str] = None) -> Optional[str]:
    """Why the store's object of a record with a hash does not hold all of its bytes yet; None if it does, or that cannot be told.

    Of the asset's own object alone. A table's display file and preview are
    asked for apart (:func:`companions_gone`): only a read of that file
    needs it.
    """
    return snapshot.not_whole(store, without_companions(record), pipeline)


@dataclass
class PinReport:
    """What a ``pin`` or an ``update`` did.

    Attributes:
        lockfile: The lockfile's path.
        events: Everything that happened, in order: by dependency, then by
            asset.
        written: True if the lockfile was written; False if it already said
            what it would have.
        git: The dependencies that are git repositories, by key. One of
            these has only what its repository commits.
        snapshots: The snapshot each ``path`` dependency was pinned from in
            this run, by key.
        unrooted: Why the store's note of this lockfile could not be
            written or removed, when it could not: the store is read-only
            for this user, as a store a team shares may be for everyone but
            its owner. The lockfile is written all the same; the store's
            ``gc`` goes by the note it has, if any.
        refused: Why the lockfile was not written, when the pin's guard
            refused it (the default one refuses a lockfile that would make
            the pipeline's dependencies cyclic; a caller's
            ``before_writing`` takes its place): neither the lockfile, nor
            the store's note of it, nor any object was written. Empty
            otherwise.
        earlier: The version the lockfile was in, when this run wrote one
            of an earlier version again in this one (:data:`READS`). Empty
            otherwise.
        left_out: What that earlier lockfile held that this one does not,
            by the plural of the kind (:attr:`Lock.left_out`).
        stood_in: For each dependency whose pinned bytes the store does not
            all have, what a snapshot of yours of the pinned commit makes
            of its pins (:class:`chartbook.standins.Found`), by key: it
            stands in, or does not, and why.
        kept_earlier: How many such records stay in this one, pins as they
            were, the store having their bytes and no snapshot that names
            them (:func:`still_pinned`).
        rows_said: For each dataframe whose pin moved, what its rows are
            beside the pin it had, by asset ID: new rows, or earlier rows
            changed (:func:`chartbook.standins.since`).
        files_said: For each folder whose pin moved, how its files differ
            from those of the snapshot it was pinned to, by asset ID, where
            the store has both (:func:`files_changed_said`).
        units_said: For each dataframe of a dependency that moved, the
            columns whose declared unit is another than in the snapshot it
            was pinned to, by asset ID (:func:`chartbook.snapshot.units_changed`).
        called_said: For each dataframe that a chart written as text is
            drawn from, by asset ID, what the chart now prints of it
            otherwise (:func:`called_otherwise`).
        floor: What was done about a manifest whose ``requires_chartbook``
            admitted a ChartBook that cannot read this lockfile
            (:func:`see_to_the_floor`); None where there was nothing to do.
        without_rows: When the lockfile was written: the dataframes it pins
            by their files alone, their snapshots being from before rows
            were recorded (:func:`pinned_before_rows`), by asset ID.
        rows_now: When the lockfile was written: the dataframes whose pin
            is of the same file as before and now records its rows, which
            it did not (:func:`rows_pinned_now`), by asset ID. What the
            reader's ``chartbook lock inputs --update`` does once an upstream has been
            snapshotted again by a ChartBook that records them.
        not_hashed_now: And those whose pin now says why its rows are not
            hashed (:func:`rows_not_hashed_now`), each with why.
        companions_now: And the tables whose pin is of the same data and now
            names a display file or preview it did not
            (:func:`companions_recorded_now`), by asset ID.
        folders_now: And the folders whose pin is of the same files, which
            the lockfile listed and no longer does
            (:func:`folders_shortened_now`), by asset ID.
        not_in_store: Where something could not be pinned for want of a
            pipeline to build: what this pipeline reads that is not in the
            store, in the order to build it
            (:class:`chartbook.missing.Listing`). Set by the commands that
            make the list, ``chartbook run`` and ``chartbook lock inputs``; None
            otherwise.
        moved_on: The dependencies pinned to another snapshot than before,
            by key. Its assets may all be the same ones, and then no event
            says that the pin moved.
        linked: For a run's pin: the dependencies its build reads from
            working folders, by ``chartbook.links.toml``, each by its key
            with the ID its link is written under
            (:func:`chartbook.links.followed`). What could not be pinned
            of one of these does not stop the run. A pin by itself goes
            by the store alone, and has none.
    """

    lockfile: Path
    events: list[PinEvent] = field(default_factory=list)
    written: bool = False
    git: set = field(default_factory=set)
    #: By the key of a dependency some of whose bytes the store does not have: what a person is told of it, in lines
    #: (:func:`not_in_store_said`), which `chartbook lock inputs --check` says too
    absent_said: dict = field(default_factory=dict)
    #: The pipeline each dependency's pins are of, by its own ID, as its entry before this pin says it
    #: (pinned_pipeline): whose snapshots "is it in the store" is asked of, as a read asks it
    pipelines: dict = field(default_factory=dict)
    snapshots: dict = field(default_factory=dict)
    moved_on: set = field(default_factory=set)
    unrooted: str = ""
    refused: str = ""
    earlier: str = ""
    left_out: dict = field(default_factory=dict)
    stood_in: dict = field(default_factory=dict)
    kept_earlier: int = 0
    rows_said: dict = field(default_factory=dict)
    files_said: dict = field(default_factory=dict)
    units_said: dict = field(default_factory=dict)
    called_said: dict = field(default_factory=dict)
    floor: Optional["Floor"] = None
    without_rows: list = field(default_factory=list)
    rows_now: list = field(default_factory=list)
    not_hashed_now: list = field(default_factory=list)
    companions_now: list = field(default_factory=list)
    folders_now: list = field(default_factory=list)
    not_in_store: Optional[object] = None
    linked: dict = field(default_factory=dict)

    def count(self, *statuses: str) -> int:
        """How many events have one of these statuses."""
        return sum(event.status in statuses for event in self.events)

    @property
    def displays_to_say(self) -> list[PinEvent]:
        """The ``display_away`` events that are to be said: none that a build reads by a link."""
        return [event for event in self.events if event.status == "display_away" and event.dependency not in self.linked]

    @property
    def problems(self) -> list[PinEvent]:
        """The events that mean something could not be pinned."""
        return [event for event in self.events if event.status in PROBLEM_STATUSES]


def store_has_for(
    entry: dict, snapshots: Callable[[], list], first_commit: Optional[str] = None, from_repository: bool = False
) -> bool:
    """Whether the store has a snapshot a pin of a dependency named by its ID could take, so its repository is not wanted.

    Of the ID, at the entry's ``commit`` if it names one; from the
    repository the entry names, if it names one; and, for one pinned from
    its repository before, from that repository (*first_commit*), so that
    another that gives itself the same ID is no reason not to go back to
    it. One pinned from its repository whose first commit is not known
    (*from_repository* with no *first_commit*) has nothing in the store
    known to be its own. Two repositories' snapshots of the ID with nothing
    to choose between them are something: pin says which to name, rather
    than clone. A snapshot dated after now is not one a pin takes.
    """
    pipeline, at, named = entry["_store"], entry.get("commit"), entry.get("_repository")
    every = [t for t in snapshots() if t.pipeline == pipeline and not snapshot.made_in_the_future(t)]

    def at_it(taken) -> bool:
        return not at or taken.commit.startswith(at)

    if named:
        return any(at_it(t) and repository_key(t.repository) == repository_key(named) for t in every)
    if first_commit:
        # Its repository as all its snapshots tell it, at the commit asked for
        groups, _ = snapshot.repository_groups(every)
        return any(
            ("first", first_commit) in set().union(*(snapshot.identity_keys(t) for t in group)) and any(at_it(t) for t in group)
            for group in groups
        )
    if from_repository:
        return False
    return any(at_it(t) for t in every)


def choose_for_rev(
    entry: dict,
    root: str,
    was: Optional[dict],
    may_move: bool,
    snapshots: Callable[[], list],
    host: str,
    git_cache: GitCache,
    project_dir: Path,
    *,
    pinned: bool,
    store: Optional[Store] = None,
) -> tuple:
    """For a dependency named by its ID with a ``rev``: what to pin it from.

    ``"acme/rates" = { rev = "main" }`` takes the newest snapshot at or
    before the commit ``main`` is in its repository, which only the
    repository can say: the one the entry names with ``repository``, or
    ``<default_host>/<id>``. Its history is walked back from that commit to
    the nearest one the store has a snapshot of, from that repository (by
    its first commit); with none, it is pinned from the clone at that
    commit, and ``chartbook run`` builds it, as a ``git`` dependency is. A
    plain pin keeps what is pinned. Pin and run's plan both ask this.

    :returns: ``("entry", entry)`` to pin it by the entry given (a store
        entry to keep, or a ``git`` one); ``("snapshot", (snapshot,
        identity))`` to pin it from that snapshot; or ``("none", why)``.
    """
    from chartbook.config import clone_url_for

    pipeline, rev = entry["_store"], entry["rev"]
    location = (was or {}).get("location", {})
    same = location.get("pipeline") == pipeline
    named = entry.get("repository") if entry.get("_repository") else None
    url = named or clone_url_for(pipeline, host)
    converted = (
        {"git": url, "_from_id": pipeline, "rev": rev,
         "_from": "the repository its entry names" if named else "[resolve] default_host"}
        if url else None
    )
    if converted and entry.get("_repository"):
        converted["_repository"] = entry["_repository"]
    if converted and entry.get("mode"):
        converted["mode"] = entry["mode"]
    recorded_commit = same and bool(location.get("commit"))
    if not may_move and pinned and same and location.get("kind") == "store":
        return "entry", entry  # a plain pin keeps a snapshot it pinned (a snapshot always holds bytes)
    if not may_move and (pinned or recorded_commit) and same and location.get("kind") == "git" and converted:
        return "entry", converted  # and a commit of its repository, built or not
    if pipeline == root:
        return "none", f"{pipeline} is this pipeline itself: a pipeline cannot depend on itself"
    if converted is None:
        return "none", (
            f"rev = {rev!r} asks its repository which commit that is, and none is known here: set "
            f"[resolve] default_host, or name it with repository = \"...\""
        )
    try:
        check_git_url(url)
        checkout = git_cache.get(local_url(url, project_dir), rev)
    except (GitError, ValueError, OSError) as error:
        return "none", f"could not ask {strip_url_credentials(url)} what {rev!r} is: {error}"
    named_id = _project_id_in(Path(checkout.path))
    if named_id and named_id != pipeline:
        said = named_id if named_id.startswith(("a [project]", "an id ")) else f"the ID {named_id}"
        return "none", f"{strip_url_credentials(url)}'s chartbook.toml gives {said}, not {pipeline}"
    first = _first_commit_of(git_cache, local_url(url, project_dir), checkout.commit)
    recorded = location.get("first_commit") if same and not entry.get("_repository") else None
    if first and recorded and first != recorded:
        return "none", (
            f"{strip_url_credentials(url)}'s history begins at {first[:7]}, not at {recorded[:7]} as the one "
            f"it was pinned from: another repository, or its history rewritten. Name it with repository = "
            f"\"...\", or remove it from chartbook.lock and `chartbook lock inputs --update`"
        )
    # Its snapshots, from this repository, by commit
    every = [t for t in snapshots() if t.pipeline == pipeline and not snapshot.made_in_the_future(t)]
    if named:
        mine = [t for t in every if repository_key(t.repository) == repository_key(entry["_repository"])]
    elif first or repository_key(url):
        # Its repository's snapshots: by its first commit, or by its address
        # (a snapshot made in a shallow clone records only that); the walk
        # back along its history keeps to commits of this repository
        groups, unnamed = snapshot.repository_groups(every)
        keys = {("first", first)} if first else set()
        if repository_key(url):
            keys.add(("address", repository_key(url)))
        mine = [
            taken for group in groups
            if keys & set().union(*(snapshot.identity_keys(t) for t in group))
            for taken in group
        ] + (unnamed if len(groups) <= 1 else [])
    else:
        mine = []  # which snapshots are this repository's cannot be told
    by_commit: dict = {}
    for taken in mine:
        by_commit.setdefault(taken.commit, []).append(taken)
    # One whose record cannot be read, at that commit or nearer to what `rev` names, is not passed over
    unread = snapshot.unreadable_newer(store, pipeline, passes=True) if store is not None else ""
    if by_commit or unread:
        passed: set = set()
        for commit in _history(git_cache, local_url(url, project_dir), checkout.commit):
            newest = max(by_commit[commit], key=lambda t: t.made_at) if commit in by_commit else None
            passed.add(commit[:12])
            if newest is not None:
                if unread:
                    nearer = (
                        snapshot.unreadable_newer(store, pipeline, commits=passed - {commit[:12]}, passes=True)
                        or snapshot.unreadable_newer(store, pipeline, newest, commits={commit[:12]}, passes=True)
                    )
                    if nearer:
                        return "none", snapshot.CannotTell(nearer)
                return "snapshot", (newest, {"repository": newest.repository, "first_commit": first or newest.first_commit})
        nearer = snapshot.unreadable_newer(store, pipeline, commits=passed, passes=True) if unread else ""
        if nearer:
            return "none", snapshot.CannotTell(nearer)
    return "entry", converted


def _history(git_cache: GitCache, url: str, commit: str, limit: int = 200000) -> list:
    """The commits of a repository back from *commit*, newest first, from its clone in the git cache."""
    import subprocess

    from chartbook.gitcache import _FULL_COMMIT

    if not _FULL_COMMIT.match(commit or ""):
        return []
    environment = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARIABLES}
    try:
        result = subprocess.run(
            [*_GIT, f"--git-dir={git_cache.repo_path(url)}", "rev-list", f"--max-count={limit}", commit],
            capture_output=True, text=True, timeout=120, env={**environment, "GIT_OPTIONAL_LOCKS": "0"}, encoding="utf-8", errors="replace"
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    return result.stdout.split() if result.returncode == 0 else []


def clone_instead(
    entry: dict,
    root: str,
    was: Optional[dict],
    may_move: bool,
    snapshots: Callable[[], list],
    host: str,
    built_here: Iterable[str] = (),
    *,
    pinned: bool,
    store: Optional[Store] = None,
) -> dict:
    """The entry to pin a dependency by: for one named by its ID that is to be got from its repository, a ``git`` one.

    Decision 1a: a pipeline named by its ID is read from its snapshots in
    the store, and its repository is wanted only when the store has no
    snapshot of it at all. Then, with a default host set (``[resolve]
    default_host``), it is cloned from ``<host>/<id>``, or from the
    repository its entry names, at the commit its entry names if it names
    one, and pinned and built as a ``git`` dependency is.

    A pin keeps where a dependency was pinned from: one pinned from the
    store stays there, and one pinned from its repository stays there, even
    when the store has a snapshot of it now. An update, or a first pin,
    looks again. A bare ID, the pipeline itself, and a pipeline built here
    (*built_here*, a catalog's own, by ID) are never cloned.

    :param was: Its entry in the lockfile, if it has one.
    :param snapshots: The store's readable snapshots, read when asked for.
    :param pinned: Whether the lockfile holds bytes of it (a content
        hash). An entry with nothing pinned, as a failed first read or a
        failed clone leaves, is looked at afresh, as a first pin is.
    """
    from chartbook.config import clone_url_for

    pipeline = entry.get("_store")
    if not pipeline or not host or pipeline == root or pipeline in set(built_here):
        return entry
    location = (was or {}).get("location", {})
    # Got from its repository before: a commit of it is recorded (a failed
    # clone records none, and says nothing of which repository it is)
    from_repository = location.get("kind") == "git" and location.get("pipeline") == pipeline and bool(location.get("commit"))
    pinned_from_repository = pinned and from_repository
    if not may_move and pinned and location.get("kind") in ("store", "path"):
        return entry  # pinned from the store (or a folder, before): a pin keeps it there
    # The repository it was pinned from, by its first commit, whether or not
    # any bytes of it are pinned yet (one not built is still that repository's)
    own_first = (
        location.get("first_commit")
        if from_repository or (pinned and location.get("kind") == "store" and location.get("pipeline") == pipeline)
        else None
    )
    if (may_move or not pinned_from_repository) and store_has_for(entry, snapshots, own_first, from_repository):
        return entry
    if not from_repository and store is not None and snapshot.unreadable_newer(store, pipeline, at=entry.get("commit") or "", passes=True):
        return entry  # the store has one that cannot be read, which the pin then says
    named = entry.get("_repository")
    # The repository the entry names, as it was written (an ssh address,
    # a port), or the pipeline's on the default host
    named = entry.get("repository") if named else None
    url = named or clone_url_for(pipeline, host)
    if url is None:
        return entry
    try:
        from chartbook.gitcache import check_git_url

        check_git_url(url)
    except ValueError:
        return entry
    converted = {"git": url, "_from_id": pipeline, "_from": "the repository its entry names" if named else "[resolve] default_host"}
    if entry.get("commit"):
        converted["rev"] = entry["commit"]
    if entry.get("_repository"):
        converted["_repository"] = entry["_repository"]
    if entry.get("mode"):
        converted["mode"] = entry["mode"]
    return converted


def _project_id_in(directory: Path) -> Optional[str]:
    """The ID a folder's chartbook.toml gives itself in ``[project] id``, if it gives one; a description of it if it is no name.

    A ``[project]`` that is not a table, or an ``id`` that is not a
    non-empty string, is not "no ID": it is something other than the ID
    a dependency is named by, and is refused as such.
    """
    try:
        project = _read_manifest_file(Path(directory)).get("project")
    except (OSError, ValueError):
        return None
    if project is None:
        return None
    if not isinstance(project, dict):
        return "a [project] that is not a table"
    if "id" not in project:
        return None
    named = project["id"]
    return named if isinstance(named, str) and named else f"an id that is no name ({named!r:.40})"


def _pipeline_of_clone(directory: Path, entry: dict, project_dir: Path) -> Optional[str]:
    """The ID of the pipeline a ``git`` dependency's copy holds, as a clone of its repository derives it; None if nothing names one.

    A checkout is one commit's files, with no ``.git`` of its own, in a
    folder named after the commit, so the folder gives no ID. It is the ID
    the checkout's ``[project] id`` gives; else the one it was named by in
    ``[dependencies]``; else the one the repository's address gives, as
    for any pipeline at the top of its repository: ``repo_url`` in its
    manifest, else the address it was fetched from. A repository that is a
    folder on this disk, with no address, is named as that folder names
    itself.
    """
    named = _project_id_in(directory)
    try:
        if named:
            return validate_pipeline_id(named)
        if entry.get("_from_id"):
            return validate_pipeline_id(entry["_from_id"])
        project = _read_manifest_file(directory).get("project")
        project = project if isinstance(project, dict) else {}
        written = project.get("repo_url")
        for address in (written if isinstance(written, str) else "", entry.get("git") or ""):
            from_address = id_from_address(address) if address else None
            if from_address:
                return validate_pipeline_id(from_address)
        url = local_url(entry["git"], project_dir) if entry.get("git") else ""
        if url.startswith("file://"):
            from urllib.parse import urlparse
            from urllib.request import url2pathname

            # file:///C:/x is C:\x on Windows, where the path alone has no drive
            url = url2pathname(urlparse(url).path)
        if url and "://" not in url and Path(url).is_dir():
            derived = derive_pipeline_id(project, Path(url))
            # A bare repository's folder is named as its clone is, with .git
            if derived.endswith(".git") and Path(url).name.endswith(".git") and len(derived) > 4:
                derived = validate_pipeline_id(derived[:-4])
            return derived
    except (OSError, ValueError):
        pass
    return None


def _has_commit(git_cache: GitCache, url: str, commit: str, fetch: bool = False) -> bool:
    """Whether a repository's clone in the git cache has a commit; with *fetch*, after asking the repository for it by its hash.

    The cache fetches branches and tags, so a commit on none of them (a
    branch since deleted, a pull request's merge) is asked for by itself.
    The commit comes from a lockfile, which anyone can edit: only a full
    commit hash ever reaches git, never something it could read as an
    option.
    """
    import subprocess

    from chartbook.gitcache import _FULL_COMMIT

    if not isinstance(commit, str) or not _FULL_COMMIT.match(commit):
        return False

    environment = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARIABLES}

    def present() -> bool:
        try:
            result = subprocess.run(
                [*_GIT, f"--git-dir={git_cache.repo_path(url)}", "cat-file", "-e", f"{commit}^{{commit}}"],
                capture_output=True, text=True, timeout=60, env={**environment, "GIT_OPTIONAL_LOCKS": "0"}, encoding="utf-8", errors="replace"
            )
        except (OSError, subprocess.SubprocessError, ValueError):
            return False
        return result.returncode == 0

    if present():
        return True
    if not fetch:
        return False
    try:
        git_cache._git(f"--git-dir={git_cache.repo_path(url)}", "fetch", "--quiet", url, commit, url=url)
    except (GitError, ValueError, OSError):
        return False
    return present()


def _first_commit_of(git_cache: GitCache, url: str, commit: str) -> str:
    """A repository's first commit, back from *commit* by first parents, from its clone in the git cache; empty if not known."""
    import subprocess

    from chartbook.gitcache import _FULL_COMMIT

    if not isinstance(commit, str) or not _FULL_COMMIT.match(commit):
        return ""  # only a full commit hash reaches git

    # The bare clone, named outright: a GIT_DIR in the environment (a git hook
    # sets one) would otherwise be asked instead
    environment = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARIABLES}
    try:
        result = subprocess.run(
            [*_GIT, f"--git-dir={git_cache.repo_path(url)}", "rev-list", "--max-parents=0", "--first-parent", commit],
            capture_output=True, text=True, timeout=60, env={**environment, "GIT_OPTIONAL_LOCKS": "0"}, encoding="utf-8", errors="replace"
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    roots = result.stdout.split() if result.returncode == 0 else []
    return roots[-1] if roots and len(roots[-1]) == 40 else ""


def _read_pipeline(project_dir: Path) -> tuple[str, dict]:
    """A pipeline's ID and its ``[dependencies]``, from its manifest alone.

    Only what pinning needs is read and checked, so a manifest with
    something else wrong in it can still be pinned.
    """
    source = project_dir / ("catalog.toml" if (project_dir / "catalog.toml").is_file() else MANIFEST_NAME)
    try:
        raw = _read_manifest_file(project_dir)
        project_type = resolve_project_type(raw, source=str(source))
    except FileNotFoundError:
        from chartbook.errors import no_manifest_said

        raise LockError(no_manifest_said(project_dir)) from None
    if project_type != "pipeline":
        raise LockError(
            f"{source} is a catalog. A catalog depends on no pipeline, so it "
            f"has nothing to pin; run this in the pipeline that has the "
            f"[dependencies]."
        )
    try:
        dependencies = validate_dependencies(raw.get("dependencies") or {}, project_dir)
    except ValueError as error:
        raise type(error)(f"{source}: {error}") from None
    return derive_pipeline_id(raw.get("project", {}), project_dir), dependencies


def _refuse_an_emptied_manifest(project_dir: Path, locked: Optional[Lock]) -> None:
    """Stop before a lockfile's pins are let go for a ``chartbook.toml`` that lost what it said: one with nothing in it, or with no ``[project]`` and no ``[dependencies]``.

    A file cut to nothing by an editor or a sync reads as a project that
    depends on nothing any more. One that says ``[project]`` is taken at
    its word: a dependency taken out of it lets its pins go.

    :raises LockError: Saying what the lockfile holds, and what to do.
    """
    if locked is None:
        return
    raw = _read_manifest_file(project_dir)
    if "project" in raw or "dependencies" in raw or not (locked.has_inputs or (locked.outputs and not raw)):
        return
    names = [entry["id"] for entry in locked.dependencies]
    held = f"pins what this project reads from {_say.a_few(names, 3)}" if names else "locks what this project builds"
    raise LockError(
        f"{project_dir / MANIFEST_NAME} {'has nothing in it' if not raw else 'has no [project] and no [dependencies]'}, and {LOCK_FILE} {held}: "
        f"nothing was changed. Put {MANIFEST_NAME} back as it was, from git or a copy. If the project is to read no other pipeline now, "
        f"write [project] in it, and `chartbook lock inputs` lets the pins go."
    )


def _dependency_entry(key: str, entry: dict) -> dict:
    """A dependency as the lockfile lists it: no absolute path, no password."""
    extra = {"mode": entry["mode"]} if entry.get("mode") else {}
    if entry.get("_store"):
        location = {"kind": "store", "pipeline": entry["_store"]}
        if entry.get("commit"):
            location["at"] = entry["commit"]
        if entry.get("rev"):
            location["rev"] = entry["rev"]
        if entry.get("_repository"):
            location["repository"] = entry["_repository"]
        return {"id": key, "via": "store", "location": location, **extra}
    if entry.get("_from_id"):
        # Named by its ID, and got from its repository: by its ID, not by an
        # address, which each machine works out from its own default host
        location = {"kind": "git", "pipeline": entry["_from_id"]}
        if entry.get("rev"):
            location["rev"] = entry["rev"]
        if entry.get("_repository"):
            location["repository"] = entry["_repository"]
        return {"id": key, "via": "rev", "location": location, **extra}
    if "git" in entry:
        location = {"kind": "git", "url": strip_url_credentials(entry["git"])}
        if entry.get("rev"):
            location["rev"] = entry["rev"]
        return {"id": key, "via": "rev", "location": location, **extra}
    return {"id": key, "via": "path", "location": {"kind": "path", "path": entry["path"]}, **extra}


_in_process_locks: dict[str, "threading.Lock"] = {}


def held_elsewhere(lock_path: Path) -> bool:
    """Whether another thread or process holds :func:`_one_at_a_time`'s lock for this path now; False where that cannot be told.

    Asked without waiting, so that a command can say it is about to wait.
    """
    from chartbook.config import get_cache_path

    name = hashlib.sha256(os.path.realpath(lock_path).encode()).hexdigest()[:24]
    guard = _in_process_locks.get(name)
    if guard is not None and guard.locked():
        return True
    # Only "someone holds it" counts: a filesystem with no locks says
    # something else, and there nothing waits
    held = (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES, errno.EDEADLK)
    try:
        path = get_cache_path() / "locks" / f"{name}.lock"
        if not path.exists():
            return False
        with open(path, "a+b") as handle:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as error:
                    return error.errno in held
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                return False
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                return error.errno in held
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return False
    except (OSError, ValueError):
        return False


@contextlib.contextmanager
def _one_at_a_time(lock_path: Path):
    """Hold a lockfile while it is read, worked out and written, across threads and processes.

    Two pins of one pipeline at once, as two first reads by a notebook's
    threads or two parallel tasks would make, otherwise each write what the
    other did not see. The lock is a file under the cache, not beside the
    lockfile, so the pipeline's folder gains nothing to ignore. Where it
    cannot be made, the pin goes ahead without it.
    """
    import threading

    from chartbook.config import get_cache_path

    name = hashlib.sha256(os.path.realpath(lock_path).encode()).hexdigest()[:24]
    guard = _in_process_locks.setdefault(name, threading.Lock())
    with guard:
        handle = None
        try:
            folder = get_cache_path() / "locks"
            folder.mkdir(parents=True, exist_ok=True)
            handle = open(folder / f"{name}.lock", "a+b")
        except (OSError, ValueError):
            pass  # no cache to lock in, or a [cache] setting that is no path
        if handle is None:
            yield
            return
        with handle:
            locked = False
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    while not locked:
                        try:
                            # It tries for ten seconds, and then says so: try again
                            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                            locked = True
                        except OSError as error:
                            if error.errno not in (errno.EDEADLK, errno.EACCES):
                                break
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                    locked = True
            except OSError:
                pass
            try:
                yield
            finally:
                if locked and os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _sync(
    project_dir: Union[str, Path],
    store: Optional[Store],
    move: Optional[Iterable[str]],
    git_cache: Optional[GitCache] = None,
    only: Optional[Iterable[str]] = None,
    clone_missing: bool = True,
    built_here: Iterable[str] = (),
    before_writing: Optional[Callable[[Lock], Optional[str]]] = None,
    raise_floor: bool = False,
    stops_for: Optional[Callable[[PinReport], object]] = None,
) -> PinReport:
    """:func:`_sync_now`, one at a time for each lockfile."""
    with _one_at_a_time(Path(project_dir) / LOCK_FILE):
        return _sync_now(project_dir, store, move, git_cache, only, clone_missing, built_here, before_writing, raise_floor, stops_for)


def _place_of(entry: dict) -> tuple[Optional[str], Optional[str]]:
    """What a dependency's entry in the manifest leads to, to know it again under another key: the pipeline's own ID, and for a ``git`` one its repository's address."""
    if entry.get("_store"):
        return entry["_store"], None
    if entry.get("_resolved_path"):
        try:
            return snapshot.pipeline_in(entry["_resolved_path"]), None
        except (snapshot.SnapshotError, OSError, ValueError):
            return None, None
    url = _dependency_entry("", entry)["location"].get("url")
    return None, repository_key(url) or (_one_spelling(url) if isinstance(url, str) else None)


def _under_new_names(before: Lock, dependencies: dict, only: Optional[Iterable[str]] = None) -> tuple[Lock, dict[str, str]]:
    """A lockfile with the pins of each dependency that has another key in the manifest now under that key; and each such key with the one it had.

    A key is this pipeline's own name for the other one, and naming it
    anew moves no pin: without this, the pins of the old key were let go
    and the new key was pinned from the newest snapshot, so a rename took
    new data with nothing asked. The two are one where the old key is gone
    from the manifest, or names another pipeline there now (two keys that
    were swapped), the new one has no pin of what it names, and both lead
    to one pipeline, by its own ID, or to one repository. Where several
    would do, none is guessed.

    :param only: The keys being looked at (:func:`_sync_now`): no other is
        renamed, and nothing is taken from a key the manifest still has.
    """
    locked = {entry["id"]: entry for entry in before.dependencies}
    if set(locked) == set(dependencies) and (
        only is not None or not any(_declared_elsewhere(entry, _dependency_entry(key, dependencies[key])) for key, entry in locked.items())
    ):
        return before, {}

    def pinned(key: str) -> bool:
        return key in locked and holds_a_pin(locked[key], {**before.assets_of(key), **before.earlier_of(key)})

    def place_of_pins(key: str) -> tuple[Optional[str], Optional[str]]:
        url = (locked[key].get("location") or {}).get("url")
        return pinned_pipeline(locked[key]), repository_key(url) or (_one_spelling(url) if isinstance(url, str) else None)

    places = {
        key: _place_of(entry) for key, entry in dependencies.items()
        if (only is None or key in set(only)) and (not pinned(key) or (only is None and _declared_elsewhere(locked[key], _dependency_entry(key, entry))))
    }

    def names_another(key: str) -> bool:
        """Whether a key that has pins is known to name something else now: one that cannot be told keeps them."""
        both = [(one, other) for one, other in zip(place_of_pins(key), places[key]) if one is not None and other is not None]
        return bool(both) and all(one != other for one, other in both)

    another = {key for key in places if pinned(key) and names_another(key)}
    free = [key for key in locked if pinned(key) and (key not in dependencies or key in another)]
    pairs = [
        (key, old) for old in free for key, now in places.items() if (not pinned(key) or key in another)
        and any(one is not None and one == other for one, other in zip(place_of_pins(old), now))
    ]
    names = {
        old: key for key, old in pairs
        if sum(1 for one, _ in pairs if one == key) == 1 and sum(1 for _, one in pairs if one == old) == 1
    }
    if not names:
        return before, {}
    taken = set(names.values())

    def moved(records: dict) -> dict:
        found = []
        for record in records.values():
            key = names.get(record.get("pipeline"))
            if key is None and record.get("pipeline") in taken:
                continue  # of what the key named before, which nothing names now
            if key is not None:
                # With a model's label (`rev`), which is part of what was asked for
                ref = AssetRef.from_dict({part: record["ref"][part] for part in ("kind", "name", "rev") if record["ref"].get(part)}).in_pipeline(key)
                record = {**record, "id": str(ref), "ref": ref.to_dict(), "pipeline": key}
            found.append(record)
        return {record["id"]: record for record in found}

    after = dataclasses.replace(before, dependencies=[], assets=moved(before.assets), earlier=moved(before.earlier))
    for entry in before.dependencies:
        old, key = entry["id"], names.get(entry["id"])
        if key is None and old in taken:
            continue
        if key is not None:
            entry = {**entry, "id": key}
            # The hash over its pins is of their IDs too. One that was not of these pins stays wrong, and is said (mixed_said)
            overall = pinned_hash(after.assets_of(key).values())
            if overall is not None and not mixed_said({**entry, "id": old}, before.assets_of(old).values()):
                entry["pinned_hash"] = overall
        after.dependencies.append(entry)
    return after, {key: old for old, key in names.items()}


#: What git leaves in its folder while a merge, a rebase, a cherry-pick or a `git stash pop` has files it could not join
_WHILE_GIT_JOINS = ("AUTO_MERGE", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


def _git_is_joining(folder: Path) -> bool:
    """Whether the repository a folder is in may have a merge in progress, told from git's own files: git itself is asked only then."""
    for parent in (folder, *folder.parents):
        found = parent / ".git"
        if found.is_dir():
            break
        try:
            _, colon, named = found.read_text(encoding="utf-8").partition("gitdir:")  # a worktree, or a submodule
        except (OSError, ValueError):
            continue
        if not colon:
            continue
        found = parent / named.strip()
        break
    else:
        return False
    return any((found / name).exists() for name in _WHILE_GIT_JOINS)


def _sides_of_a_merge(project_dir: Path) -> dict[int, Lock]:
    """The lockfiles of a merge that git could not join and that is not resolved yet: 1 is the one both sides had, 2 ``--ours`` and 3 ``--theirs``."""
    if not _git_is_joining(project_dir):
        return {}
    try:
        listed = snapshot._git(project_dir, "ls-files", "--unmerged", "-z", "--", LOCK_FILE)
        blobs = {}
        for one in filter(None, listed.split("\0")):
            _mode, blob, stage = one.partition("\t")[0].split(" ")
            blobs[int(stage)] = blob
        texts = snapshot._git_objects(project_dir, list(blobs.values())) if blobs else []
        return {stage: _lock_from_text(text.decode("utf-8")) for stage, text in zip(blobs, texts) if text is not None}
    except (snapshot.SnapshotError, LockError, ValueError):
        return {}


def _with_the_other_side(project_dir: Path, now: Lock, dependencies: dict) -> tuple[Lock, list]:
    """A lockfile taken from one side of an unfinished merge, with the pins that the other side alone moved; and an event for each.

    ``git checkout --ours chartbook.lock`` takes the whole file of one side.
    What a colleague moved in it, or a dependency they added, went with the
    other, and nothing said so: the dependency was back at its old pin, or
    was pinned anew from the newest snapshot. A pin that both sides changed
    stays as the side taken has it, and its event says what the other has.
    """
    sides = _sides_of_a_merge(project_dir)

    def pins_of(locked: Lock) -> dict:
        return {entry["id"]: (entry, locked.assets_of(entry["id"])) for entry in locked.dependencies}

    if 2 not in sides or 3 not in sides:
        return now, []
    here, ours, theirs = pins_of(now), pins_of(sides[2]), pins_of(sides[3])
    if ours == theirs or here not in (ours, theirs):  # nothing to join, or it is joined already, or edited since
        return now, []
    other, flag = (theirs, "--theirs") if here == ours else (ours, "--ours")
    base = pins_of(sides[1]) if 1 in sides else {}
    taken, events = {}, []
    for key in sorted(set(other) & set(dependencies)):
        if other[key] in (here.get(key), base.get(key)):
            continue
        entry, records = other[key]
        commit = (entry.get("location") or {}).get("commit") or "none"
        if key not in here or here[key] == base.get(key):
            taken[key] = other[key]
            events.append(PinEvent("other_side", key, detail=commit))
        else:
            kept = (here[key][0].get("location") or {}).get("commit") or "none"
            events.append(PinEvent("both_sides", key, detail=f"kept at {kept}; {flag} has {commit}"))
    if not taken:
        return now, events
    return dataclasses.replace(
        now,
        dependencies=[entry for entry in now.dependencies if entry["id"] not in taken] + [entry for entry, _ in taken.values()],
        assets={
            **{asset: record for asset, record in now.assets.items() if record.get("pipeline") not in taken},
            **{asset: record for _, records in taken.values() for asset, record in records.items()},
        },
    ), events


def of_a_merge(project_dir: Union[str, Path], locked: Lock, dependencies: dict, committed: bool = True) -> tuple[dict, dict]:
    """What a merge leaves out of a lockfile, for a check to say: a dict of what fails it and one of what is only said, each by the dependency.

    The first: in a merge that is not finished, with one side's file taken
    whole, the pins that the other side alone moved. ``chartbook lock
    inputs`` adds them, and until then every check said OK.

    The second: the file was added or committed so, and git has forgotten
    the sides. The merge's two parents still tell that it kept the older pin
    where only one of them had moved it, which git never does by itself. It may
    have been chosen, so it fails nothing, and it is said while that merge
    is the last commit.

    :param committed: Whether to ask git for those two parents. What fails
        the check does not need them.
    """
    project_dir = Path(project_dir).resolve()
    waiting, said = {}, {}
    joining = _git_is_joining(project_dir)
    for event in _with_the_other_side(project_dir, locked, dependencies)[1] if joining else ():
        if event.status == "other_side":
            waiting[event.dependency] = f"the other side of the merge alone changed its pin, to {event.detail[:7]}, and that is not in this lockfile yet."
        else:
            kept, _, other = event.detail.removeprefix("kept at ").partition("; ")
            said[event.dependency] = f"both sides of the merge changed its pin. It is at {kept[:7]} here, and at {other.rpartition(' ')[2][:7]} on the other side"
    if waiting or said or not committed:
        return waiting, said
    here = {entry["id"]: (entry.get("location") or {}).get("commit") for entry in locked.dependencies}
    base, *sides = _pins_of_the_parents(project_dir, joining)
    for key in sorted(set(here) & set(dependencies)):
        was = base.get(key)
        moved = {side.get(key) for side in sides} - {was, None}
        if was and here[key] == was and len(moved) == 1 and any(side.get(key) == was for side in sides):
            said[key] = (
                f"the merge kept its pin at {was[:7]}, and the branch that alone had moved it has {moved.pop()[:7]}. "
                f"If that was not meant, `chartbook lock inputs --update {key}` moves it forward"
            )
    return waiting, said


def _pins_of_the_parents(project_dir: Path, joining: bool) -> list[dict]:
    """The commit each dependency was pinned to where the two sides of a merge parted, and on each side; empty dicts where the last commit is no merge, or git cannot tell."""
    none: list = [{}, {}, {}]
    try:
        merging = snapshot._git(project_dir, "rev-parse", "--verify", "-q", "MERGE_HEAD").split() if joining else []
    except snapshot.SnapshotError:
        merging = []  # another kind of join: a rebase, a cherry-pick
    try:
        parents = ["HEAD", *merging] if merging else snapshot._git(project_dir, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        if len(parents) != 2:
            return none
        parted = snapshot._git(project_dir, "merge-base", "--all", *parents).split()
        if len(parted) != 1:
            return none  # two branches that were merged both ways: no one commit they parted at
        found = []
        for commit in (parted[0], *parents):
            locked = _lock_from_text(snapshot._git(project_dir, "show", f"{commit}:./{LOCK_FILE}"))
            found.append({entry["id"]: (entry.get("location") or {}).get("commit") for entry in locked.dependencies})
        return found
    except (snapshot.SnapshotError, LockError, ValueError, KeyError):
        return none  # a shallow clone, or a side with no lockfile


def other_side_lines(project_dir: Union[str, Path], flag: str) -> list[str]:
    """The commands that take one side of a merge's lockfile, ``--ours`` or ``--theirs``, and then what the other side alone moved."""
    git, there = _git_and_folder(project_dir)
    return [f"{git} checkout {flag} {LOCK_FILE}", f"chartbook lock inputs{there}"]


def read_for(project_dir: Union[str, Path], dependencies: dict) -> Optional[Lock]:
    """A pipeline's lockfile as a pin will take it: each dependency under the key the manifest gives it now (:func:`_under_new_names`)."""
    locked = read_lock(Path(project_dir) / LOCK_FILE)
    return None if locked is None else _under_new_names(locked, dependencies)[0]


def _stays_as_pinned_from_a_store(entry: dict, was: Optional[dict], had: dict, listed: dict) -> bool:
    """Whether a ``git`` dependency is pinned from a snapshot, and so stays so until an update: its repository is neither fetched nor built for it."""
    return (
        "git" in entry
        and not entry.get("_from_id")
        and ((was or {}).get("location", {}).get("kind") in ("path", "store") or (was is not None and was.get("mode") != listed.get("mode")))
        and holds_a_pin(was, had)
    )


def _with_what_charts_print(project_dir: Path, dependencies: dict, before: Lock, after: Lock) -> None:
    """Give the pin of each dataframe that a chart written as text is drawn from what the chart prints of it, as ``called`` (:func:`chartbook.sourcing.called_in`), and take it from any other.

    Of a pin that has not moved it stays as it is. What cannot be read here is left out, and a check then says so.
    """
    from chartbook import code, sourcing, textcharts
    from chartbook.manifest import read_merged_manifest

    drawn: dict[str, set] = {}
    for name, chart in (read_merged_manifest(project_dir)[0].get("charts") or {}).items():
        if textcharts.is_text(chart, name) and isinstance(chart.get("data"), str):
            with contextlib.suppress(ValueError, KeyError):
                ref = parse_asset_ref(chart["data"].strip(), require_kind=True)
                if not ref.is_local and ref.kind == "dataframe":
                    drawn.setdefault(locate_pipeline(ref.pipeline_id, dependencies=dependencies).id, set()).add(ref.name)

    def version(entry: Mapping) -> tuple:
        return (entry.get("location") or {}).get("commit"), entry.get("snapshot")

    as_it_was = {entry["id"]: version(entry) for entry in before.dependencies}
    for entry in after.dependencies:
        key = entry["id"]
        for asset_id, record in after.assets_of(key).items():
            ref = record.get("ref") or {}
            reads = ref.get("kind") == "dataframe" and not ref.get("rev") and ref.get("name") in drawn.get(key, ())
            was = (before.assets.get(asset_id) or {}).get("called")
            kept = {field: one for field, one in record.items() if field != "called"}
            if reads and not (was is not None and as_it_was.get(key) == version(entry)):
                was = None
                with contextlib.suppress(sourcing.NotKnownError, OSError, ValueError, KeyError, StoreError, LockError):
                    records = sourcing._at_its_pin(entry, locate_pipeline(key, dependencies=dependencies), project_dir)
                    was = sourcing.called_in(sourcing._entry_among(records, AssetRef(kind="dataframe", name=ref["name"]).in_pipeline(key)))
            if reads and was is not None:
                code._before_its_content(kept, "called", was)
            after.assets[asset_id] = kept


def needs_its_repository(key: str, entry: dict, locked: Optional[Lock]) -> bool:
    """Whether pinning a ``git`` dependency asks its repository for anything: not where its pins are a snapshot's, and stay."""
    listed = _dependency_entry(key, entry)
    was = next((one for one in locked.dependencies if one["id"] == key), None) if locked is not None else None
    return locked is None or not _stays_as_pinned_from_a_store(entry, was, locked.assets_of(key), listed)


def _sync_now(
    project_dir: Union[str, Path],
    store: Optional[Store],
    move: Optional[Iterable[str]],
    git_cache: Optional[GitCache] = None,
    only: Optional[Iterable[str]] = None,
    clone_missing: bool = True,
    built_here: Iterable[str] = (),
    before_writing: Optional[Callable[[Lock], Optional[str]]] = None,
    raise_floor: bool = False,
    stops_for: Optional[Callable[[PinReport], object]] = None,
) -> PinReport:
    """Bring a pipeline's lockfile and the store in line with its manifest.

    :param move: None to leave every existing pin where it is (``pin``).
        Otherwise the dependencies whose pins may move (``update``); empty
        means all of them.
    :param only: The keys of the dependencies to look at; the others keep
        what the lockfile had for them, and nothing of them is fetched.
        All of them by default.
    :param clone_missing: Whether a dependency named by its ID that the
        store has no snapshot of is cloned from the default host
        (:func:`clone_instead`). A read pins with it off: a read never fetches.
    :param built_here: The IDs of pipelines built in the same run (a
        catalog's own), which are never cloned.
    :param git_cache: Where ``git`` dependencies are fetched to; this
        user's by default.
    :param before_writing: Called with the lockfile as it would be written,
        whether or not that is what it holds now. What it returns, if
        anything, is why it is not to be written: then nothing is written,
        neither the lockfile, nor the store's note of it, nor any object
        (what the pin puts in the store is held until then), and the
        report's ``refused`` says why. By default a lockfile whose new or
        moved entries would close a cycle of dependencies, or lead into
        one, is refused (:func:`_refuse_a_cycle`); a caller that gives its
        own guard decides instead.
    :param raise_floor: Whether to write the manifest's
        ``requires_chartbook`` where it admits a ChartBook that cannot
        read the lockfile (:func:`see_to_the_floor`). Without it the
        report says what is wanted, and nothing of the manifest is written.
    :param stops_for: Asked, before the lockfile is written, whether what
        could not be pinned stops the caller. Then the lockfile stays as
        it was, or absent, and the report has only what could not be pinned.
    """
    project_dir = Path(project_dir).resolve()
    root, dependencies = _read_pipeline(project_dir)
    from chartbook.multi_store import with_dependencies
    store = with_dependencies(project_dir, store)
    the_store = store
    if not isinstance(store, _PutLater):
        # What the pin puts in the store is put only once the lockfile may be written
        store = _PutLater(store)
    # The store's snapshots, read once for every dependency named by its ID
    read = []

    def snapshots_in_store() -> list:
        if not read:
            read.append(snapshot.readable_snapshots(store)[0])
        return read[0]

    lock_path = project_dir / LOCK_FILE
    there_now = read_lock(lock_path)
    _refuse_an_emptied_manifest(project_dir, there_now)
    of_the_merge: list = []
    if there_now is not None and only is None:
        there_now, of_the_merge = _with_the_other_side(project_dir, there_now, dependencies)
    before, renamed = _under_new_names(there_now or Lock(root=root), dependencies, only)
    if before_writing is None:
        before_writing = _refuse_a_cycle(project_dir, root, the_store, git_cache, read, before)

    moving: set = set()
    if move is not None:
        named = list(move)
        try:
            moving = {
                locate_pipeline(name, dependencies=dependencies).id for name in named
            }
        except KeyError as error:
            raise LockError(
                f"{error.args[0]} `chartbook lock inputs --update` takes the names of this "
                f"pipeline's dependencies."
            ) from None
        if not named:
            moving = set(dependencies)

    report = PinReport(lockfile=lock_path)
    report.events += of_the_merge
    report.events += [PinEvent("renamed", key, detail=old) for key, old in sorted(renamed.items())]
    after = Lock(root=root, outputs=dict(before.outputs))
    kept_earlier: dict = {}  # the records of an earlier lockfile that stay in this one
    cache = hashing.HashCache()

    with tempfile.TemporaryDirectory(prefix="chartbook-pin-claims-") as claim_staging_str:
        claim_staging = Path(claim_staging_str)
        return _sync_body(
            project_dir, root, dependencies, store, the_store, snapshots_in_store,
            before, moving, only, clone_missing, built_here, git_cache,
            before_writing, raise_floor, lock_path, report, after, kept_earlier,
            cache, claim_staging, stops_for,
        )


def _sync_body(
    project_dir: Path,
    root: str,
    dependencies: dict,
    store,
    the_store: Store,
    snapshots_in_store: Callable[[], list],
    before: Lock,
    moving: set,
    only: Optional[Iterable[str]],
    clone_missing: bool,
    built_here: Iterable[str],
    git_cache: Optional[GitCache],
    before_writing: Optional[Callable[[Lock], Optional[str]]],
    raise_floor: bool,
    lock_path: Path,
    report: PinReport,
    after: Lock,
    kept_earlier: dict,
    cache: hashing.HashCache,
    claim_staging: Path,
    stops_for: Optional[Callable[[PinReport], object]] = None,
) -> PinReport:
    host: Optional[str] = None

    def stopped() -> bool:
        """Whether what could not be pinned stops the caller: its report then has nothing of the pins that were not written."""
        if stops_for is None or not stops_for(report):
            return False
        report.events[:] = [
            event for event in report.events
            if event.status in PROBLEM_STATUSES or (event.asset is None and event.status not in ("at_snapshot", "removed"))
        ]
        return True

    locked_before = {entry["id"] for entry in before.dependencies}
    for key in sorted(locked_before - set(dependencies)):
        if only is not None:
            # Only what was asked is looked at: the rest stays as it was
            gone = dict(next(entry for entry in before.dependencies if entry["id"] == key))
            stays = still_pinned(before.earlier_of(key), gone, store, snapshots_in_store) if before.earlier else {}  # its folder is no longer declared
            had_gone = {**before.assets_of(key), **stays}
            if stays:
                records = [v for v in had_gone.values() if isinstance(v, dict) and v.get("content_hash")]
                if records:
                    gone["pinned_hash"] = pinned_hash(records)
            after.dependencies.append(gone)
            after.assets.update(had_gone)
            kept_earlier.update(stays)
            continue
        gone = next(entry for entry in before.dependencies if entry["id"] == key)
        report.events.append(PinEvent("removed", key, detail="" if holds_a_pin(gone, before.assets_of(key)) else "nothing of it was pinned"))

    locked = {entry["id"]: entry for entry in before.dependencies}
    for key in sorted(dependencies):
        entry = dependencies[key]
        may_move = key in moving
        had = before.assets_of(key)
        if key in locked and not may_move and (only is None or key in only):
            mixed = mixed_said(locked[key], had.values())
            if mixed:
                raise LockError(f"{key} {mixed}. Nothing was pinned.")
        stays = {}
        if before.earlier:
            # What an earlier lockfile held of it that this one does not: one that
            # nothing else names stays a pin, as it was (still_pinned)
            stays = still_pinned(before.earlier_of(key), locked.get(key), store, snapshots_in_store, entry.get("_resolved_path"))
            had = {**had, **stays}
            kept_earlier.update(stays)
        if only is not None and key not in only:
            if key in locked:
                kept_entry = dict(locked[key])
                if stays:
                    records = [v for v in had.values() if isinstance(v, dict) and v.get("content_hash")]
                    if records:
                        kept_entry["pinned_hash"] = pinned_hash(records)
                after.dependencies.append(kept_entry)
                after.assets.update(had)
            continue
        # A label's record is pinned from a snapshot and only from one; a
        # pin from a repository lets go of any it had
        had_labels = {k: v for k, v in had.items() if (v.get("ref") or {}).get("rev")}
        had_assets = {k: v for k, v in had.items() if k not in had_labels}
        was = locked.get(key)
        report.pipelines[key] = pinned_pipeline(was)  # as the entry names it: with no name, the whole store is asked
        kept_as_it_is = False
        chosen = None  # the snapshot a `rev` walked back to
        rev_failure = None
        if entry.get("_store"):
            if host is None:
                from chartbook.config import get_default_host

                host = get_default_host()
            was_location = (was or {}).get("location", {})
            has_bytes = holds_a_pin(was, had)
            from_repository = (
                has_bytes and was_location.get("kind") == "git" and was_location.get("pipeline") == entry["_store"]
            )
            if entry.get("rev") and entry["_store"] in set(built_here):
                rev_failure = (
                    f"rev = {entry['rev']!r} is not followed for {entry['_store']}, which this run builds "
                    f"itself from its folder: build this pipeline outside the catalog's run (`chartbook run` "
                    f"in its folder), which pins and builds what the rev names, or leave out its rev"
                )
            elif entry.get("rev"):
                if not clone_missing:
                    rev_failure = f"rev = {entry['rev']!r} is resolved by `chartbook lock inputs`, which asks its repository"
                else:
                    if git_cache is None:
                        git_cache = default_git_cache()
                    kind, value = choose_for_rev(
                        entry, root, was, may_move, snapshots_in_store, host, git_cache, project_dir, pinned=has_bytes, store=store
                    )
                    if kind == "entry":
                        entry = value
                    elif kind == "snapshot":
                        chosen = value
                    else:
                        rev_failure = value
            elif clone_missing:
                entry = clone_instead(entry, root, was, may_move, snapshots_in_store, host, built_here, pinned=has_bytes, store=store)
            if from_repository and "git" not in entry and chosen is None and rev_failure is None and (
                not may_move
                or (not host and not store_has_for(entry, snapshots_in_store, was_location.get("first_commit"), True))
            ):
                # Pinned from its repository, and that repository is not to be
                # asked here (no default host, a read, or a pipeline this run
                # builds itself), nor has the store anything to take instead:
                # the pin stays as it is
                kept_as_it_is = True
        listed = _dependency_entry(key, entry)
        commit_moved = False
        if was is not None and not may_move and not from_a_snapshot(was):
            had_assets = _companions_as_read(had_assets, was, snapshots_in_store, store)
            had = {**had, **had_assets}

        if rev_failure is not None:
            # What `rev` means could not be asked, or what it means is not to be taken
            pinned_now = holds_a_pin(was, had)
            was_location = (was or {}).get("location", {})
            recorded = was_location.get("pipeline") == entry.get("_store") and (
                was_location.get("commit") or was_location.get("first_commit")
            )
            if was is not None and (pinned_now or recorded):
                records = dict(had)
                listed = {**was, "location": dict(was.get("location", {}))}
                for asset_id, record in sorted(had.items()):
                    _report_kept(record, key, store, report)
            else:
                records = {}
            if may_move or not pinned_now:
                report.events.append(PinEvent("no_snapshot", key, detail=rev_failure))
        elif kept_as_it_is:
            records = dict(had)
            if _declared_elsewhere(was, listed):
                report.events.append(PinEvent("relocated", key, detail=_described_now(was, listed)))
            listed = {**was, "location": dict(was["location"])}
            report.git.add(key)
            for asset_id, record in sorted(had.items()):
                content_hash = record.get("content_hash")
                if not content_hash:
                    continue
                if store.has(content_hash, report.pipelines.get(key)):
                    unsynced = _incomplete(store, record, report.pipelines.get(key))
                    report.events.append(
                        PinEvent("unsynced", key, asset_id, old=content_hash, new=content_hash, detail=unsynced)
                        if unsynced
                        else PinEvent("kept", key, asset_id, old=content_hash, new=content_hash)
                    )
                else:
                    report.events.append(
                        PinEvent(
                            "lost", key, asset_id, old=content_hash,
                            detail=(
                                "it was pinned from its repository, which is not asked here"
                                + ("" if host else ": no [resolve] default_host is set")
                            ),
                        )
                    )
        elif not may_move and _stays_as_pinned_from_a_store(entry, was, had, listed):
            if _declared_elsewhere(was, listed):
                report.events.append(PinEvent("relocated", key, detail=_described_now(was, listed)))
            for asset_id, record in sorted(had.items()):
                if record.get("content_hash"):
                    _report_kept(record, key, store, report)
                else:
                    report.events.append(
                        PinEvent("not_built", key, asset_id, detail=record.get("missing") or "not built when it was pinned")
                    )
            records = dict(had)
            listed = {**was, "location": dict(was["location"])}
            listed = {k: v for k, v in listed.items() if k != "pinned_hash"}
            overall = pinned_hash(records.values())
            if overall is not None:
                listed["pinned_hash"] = overall
            after.dependencies.append(listed)
            after.assets.update(records)
            continue
        elif "git" in entry and entry.get("mode") == "results":
            if git_cache is None:
                git_cache = default_git_cache()
            report.git.add(key)
            records, listed = _sync_results_only_git(
                key, entry, was, listed, had_assets, may_move, project_dir, git_cache, store, report, claim_staging,
                found=snapshots_in_store,
            )
            for asset_id, record in sorted(had_labels.items()):
                report.events.append(
                    PinEvent(
                        "dropped", key, asset_id, old=record.get("content_hash"),
                        detail='mode = "results" pins only claims and tables, so model labels are dropped',
                    )
                )
        elif "git" in entry:
            if git_cache is None:
                git_cache = default_git_cache()
            directory, listed, failure = _fetch(
                key, entry, was, listed, may_move, project_dir, git_cache, report
            )
            # Fetched at a commit of its own, not kept at the one it was pinned at
            fetched_now = listed is not was
            report.git.add(key)
            if entry.get("_from_id"):
                source = f"{strip_url_credentials(entry['git'])} ({entry.get('_from', '[resolve] default_host')})"
                if any(record.get("content_hash") for record in had.values()) and (was or {}).get("location", {}).get("kind") == "git":
                    why = f"it was pinned from its repository, {source}"
                else:
                    at = f" at {entry['rev']}" if entry.get("rev") else ""
                    why = f"the store has no snapshot of {entry['_from_id']}{at}, so it is got from its repository, {source}"
                if failure:
                    failure = f"{why}: {failure}"
                elif directory is not None:
                    named = _project_id_in(Path(directory))
                    commit = listed.get("location", {}).get("commit")
                    # Which repository it is, by its first commit: the one it was
                    # pinned from, in the store or its repository, unless the entry
                    # names the repository to take
                    url = local_url(entry["git"], project_dir)
                    first = _first_commit_of(git_cache, url, commit) if commit else ""
                    # What the pin recorded of its repository, when it was this same
                    # pipeline and the entry does not name the repository to take
                    pinned_at = (was or {}).get("location", {})
                    same = pinned_at.get("pipeline") == entry["_from_id"] and not entry.get("_repository")
                    recorded = pinned_at.get("first_commit") if same else None
                    pinned_commit = pinned_at.get("commit") if same else None
                    way_out = (
                        f"To take it, name it with repository = \"...\" in its [dependencies] entry, or remove "
                        f"{key!r} from chartbook.lock and run `chartbook lock inputs --update {key}`"
                    )
                    if named and named != entry["_from_id"]:
                        said = named if named.startswith(("a [project]", "an id ")) else f"the ID {named}"
                        failure = f"{why}, and that repository's chartbook.toml gives {said}, not {entry['_from_id']}"
                    elif first and recorded and first != recorded:
                        failure = (
                            f"{why}, and that repository's history begins at {first[:7]}, not at {recorded[:7]} as the "
                            f"one it was pinned from: another repository, or its history rewritten. {way_out}"
                        )
                    elif not recorded and pinned_commit and not _has_commit(git_cache, url, pinned_commit, fetch=True):
                        # Nothing of its first commit was recorded (a snapshot from a
                        # shallow clone): the commit it was pinned at must be in this one
                        failure = (
                            f"{why}, and that repository does not have {pinned_commit[:7]}, the commit it was "
                            f"pinned at, on any branch or tag or by its hash: another repository, or that commit "
                            f"gone from it. {way_out}"
                        )
                    elif first:
                        listed = {**listed, "location": {**listed["location"], "first_commit": first}}
                    if failure:
                        directory = None
                        # Nothing of a refused clone is recorded: not its commit either
                        listed = was if was is not None else _dependency_entry(key, entry)
            if directory is None and listed is was and (was or {}).get("location", {}).get("kind") == "store":
                # Not got from its repository: the store pin stays as it was, labels and all
                report.git.discard(key)
                lost = any(r.get("content_hash") and not store.has(r["content_hash"], report.pipelines.get(key)) for r in had.values())
                if may_move or not any(r.get("content_hash") for r in had.values()) or lost:
                    report.events.append(PinEvent("unfetched", key, detail=failure))
                for asset_id, record in sorted(had.items()):
                    if record.get("content_hash"):
                        _report_kept(record, key, store, report)
                    else:
                        report.events.append(
                            PinEvent("not_built", key, asset_id, detail=record.get("missing") or "not built when it was pinned")
                        )
                records = dict(had)
                listed = {**was, "location": dict(was["location"])}
                listed = {k: v for k, v in listed.items() if k != "pinned_hash"}
                overall = pinned_hash(records.values())
                if overall is not None:
                    listed["pinned_hash"] = overall
                after.dependencies.append(listed)
                after.assets.update(records)
                continue
            commit_was = (was or {}).get("location", {}).get("commit")
            commit_now = listed.get("location", {}).get("commit")
            commit_moved = bool(commit_was and commit_now and commit_was != commit_now)
            pinned = any(record.get("content_hash") for record in had.values())
            lost = failure is not None and any(
                record.get("content_hash") and not store.has(record["content_hash"], report.pipelines.get(key)) for record in had.values()
            )
            if failure and (may_move or not pinned or lost):
                # With pins in the store and nothing asked to move, a
                # repository that cannot be reached is no trouble: that is
                # what the pins are for
                report.events.append(PinEvent("unfetched", key, detail=failure))
            # A repository is only read. Nothing it declares may reach
            # outside its own files.
            records = _sync_dependency(
                key, directory, had_assets, may_move, store, cache, report, commit_moved,
                within=directory,
                claim_staging=claim_staging,
            )
            if directory is not None and (fetched_now or records != had_assets):
                # The pipeline its copy holds, by its own ID, whatever the key:
                # when it was fetched again, or something in it was pinned
                of_clone = _pipeline_of_clone(Path(directory), entry, project_dir)
                listed = {k: v for k, v in listed.items() if k != "pinned_from"}
                if of_clone:
                    listed["pinned_from"] = of_clone
            for asset_id, record in sorted(had_labels.items()):
                # A git dependency has no versions: a label pinned while this
                # was a path dependency is let go
                report.events.append(
                    PinEvent(
                        "let_go", key, asset_id, old=record.get("content_hash"),
                        detail="a git dependency has no versions, so none of its labels is pinned",
                    )
                )
        elif entry.get("_store") == root or (
            entry.get("_resolved_path") and _same_directory(entry["_resolved_path"], project_dir)
        ):
            records = {}
            itself = f"{project_dir}, this pipeline's own folder" if entry.get("_resolved_path") else f"{root}, this pipeline itself"
            report.events.append(
                PinEvent("no_snapshot", key, detail=f"{key!r} is {itself}: a pipeline cannot depend on itself")
            )
        elif entry.get("_store"):
            # Named by its ID alone: its snapshots are found in the store by
            # that ID, with no folder of it here and no clone. It keeps to the
            # repository the manifest names, or else the one it was first
            # pinned from
            pinned_from = (was or {}).get("location", {})
            if pinned_from.get("pipeline") != entry["_store"]:
                pinned_from = {}  # another pipeline then: nothing of its repository carries over
            elif pinned_from.get("kind") == "git":
                # Pinned from its repository: an update keeps to that repository's snapshots
                pinned_from = {"first_commit": pinned_from.get("first_commit")} if pinned_from.get("first_commit") else {}
            elif not (pinned_from.get("kind") == "store" and pinned_from.get("commit")):
                pinned_from = {}
            named = bool(entry.get("_repository"))
            # The repository the manifest names, by its address alone; or
            # the one it was first pinned from, by address or first commit
            repository = entry["_repository"] if named else (pinned_from.get("repository") or None)
            first_commit = None if named else (pinned_from.get("first_commit") or None)
            if entry.get("first_commit"):
                # The manifest says which repository by its first commit, as it does for one with no
                # remote: that alone decides, whatever the pin before was taken from
                repository, first_commit = None, entry["first_commit"]
            stays = not may_move and (names_a_snapshot(was) or any(record.get("content_hash") for record in had.values()))
            records, listed = _sync_from_snapshots(
                key, None, was, listed, had, may_move, store, report,
                newest_of=(lambda chosen=chosen: (chosen[0], "", chosen[1])) if chosen is not None else (
                    lambda entry=entry, repository=repository, first_commit=first_commit, named=named, declared=bool(entry.get("first_commit")), stays=stays: _newest_in_store(
                        entry["_store"], entry.get("commit"), store, repository,
                        found=snapshots_in_store(), first_commit=first_commit, named=named, first_commit_declared=declared,
                        quiet=stays,  # what is pinned and stays hears of no leftover
                    )
                ),
                found=snapshots_in_store,
                declared=entry,
                results_only=(entry.get("mode") == "results"),
            )
        elif entry.get("mode") == "results":
            records, listed = _sync_results_only_path(
                key, Path(entry["_resolved_path"]), was, listed, had_assets, had_labels, may_move, store, report, claim_staging
            )
        else:
            records, listed = _sync_from_snapshots(
                key, Path(entry["_resolved_path"]), was, listed, had, may_move, store, report,
                found=snapshots_in_store,
            )
        if not may_move and not from_a_snapshot(listed):
            _companions_from_git(project_dir, key, listed, records, store, report, entry.get("_resolved_path"), claim_staging)
        listed = {k: v for k, v in listed.items() if k != "pinned_hash"}
        overall = pinned_hash(records.values())
        if overall is not None:
            listed["pinned_hash"] = overall
        after.dependencies.append(listed)
        after.assets.update(records)
    waits = [
        entry["id"] for entry in after.dependencies
        if not holds_a_pin(entry, after.assets_of(entry["id"])) and not (entry["location"].get("kind") == "git" and entry["location"].get("commit"))
    ]
    if waits and only is None:
        # A key with nothing to pin may be a slip in the name of one that was there: its pins stay until that is put
        # right, however often this is run before, or the key as it was would be pinned anew, from the newest
        # snapshot, with nothing asked. (A repository that was fetched is no slip, and may commit nothing to pin)
        for entry in before.dependencies:
            had = before.assets_of(entry["id"])
            if entry["id"] not in dependencies and holds_a_pin(entry, had):
                after.dependencies.append(dict(entry))
                after.assets.update(had)
                report.events[report.events.index(PinEvent("removed", entry["id"]))] = PinEvent("held", entry["id"], detail=waits[0])
    entries = {entry["id"]: entry for entry in after.dependencies}
    after.assets = {
        asset_id: _as_the_store_lists_it(store, record, entries.get(record.get("pipeline")))
        for asset_id, record in after.assets.items()
    }

    if before_writing is not None:
        refused = before_writing(after)
        if refused:
            report.refused = refused
            store.forget_held(report)
            return report
        if stopped():
            store.forget_held(report)
            return report
        store.put_held(after, report)
        store = the_store
        if stopped():  # what a clone was to put in the store could not be
            return report
    for dependency in after.dependencies:
        if not from_a_snapshot(dependency):
            # The same on the first pin and on an update as on one that stays (above): named by one and let go by
            # the other, a file git ignores would go in and out of the lockfile, each time with nothing changed.
            # Asked once the store has given each record its hash, which is how its snapshot is found
            of_it = {asset_id: record for asset_id, record in after.assets.items() if record.get("pipeline") == dependency["id"]}
            after.assets.update(_companions_as_read(of_it, dependency, snapshots_in_store, store))
    _see_to_companions(project_dir, dependencies, only, before, after, store, snapshots_in_store, report)
    _with_what_charts_print(project_dir, dependencies, before, after)
    report.called_said = called_otherwise(after, before, report.units_said)

    # Only keep chartbook.lock when either inputs or outputs is non-empty;
    # preserve existing outputs when rewriting inputs, and skip root notes on
    # standalone pipelines with no inputs.
    if after.has_inputs or after.has_outputs:
        if lock_path.exists() or (
            dependencies and (only is None or after.assets or any(names_a_snapshot(entry) for entry in after.dependencies))
        ):
            report.written = write_lock(after, lock_path)
            if report.written:
                from chartbook import built

                built.pins_written(project_dir, after)
            if report.written and before.read_as == EVERY_ASSET_SCHEMA:
                # A lockfile of an earlier version, written again once in this one
                report.earlier, report.left_out = before.read_as, _left_out(before, set(after.assets))
                report.kept_earlier = sum(1 for asset_id in kept_earlier if asset_id in after.assets)
            if report.written:
                # Said when pins are made or moved, and when an earlier lockfile is written again: never by a pin that changes nothing
                report.without_rows = pinned_before_rows(after, before, report.snapshots)
                report.rows_now = rows_pinned_now(after, before)
                report.not_hashed_now = rows_not_hashed_now(after, before)
                report.companions_now = companions_recorded_now(after, before)
                report.folders_now = folders_shortened_now(after, before)
    elif lock_path.exists():
        from chartbook.replacing import unlink_when_let

        unlink_when_let(lock_path, missing_ok=True)
        report.written = True
    if after.has_inputs or before.has_inputs:
        try:
            # A snapshot it names is kept too, with what the lockfile does not hold of it;
            # and what every local branch and tag of its clone pins (:func:`write_note`)
            report.unrooted = write_note(lock_path, after, store)
        except (OSError, StoreError) as error:
            from chartbook.config import without_credentials

            # What the system says names the store's path, which may carry a password (//user:pw@host)
            raise LockError(
                f"{lock_path} was written, and the store's note of it for `gc` "
                f"could not be: {without_credentials(str(error)).rstrip('.')}. The pins are in the store and the lockfile "
                f"names them; `chartbook lock inputs` again, once the store can be written, "
                f"leaves the note."
                if report.written else
                f"The store's note of {lock_path} for `gc` could not be written: {without_credentials(str(error)).rstrip('.')}. "
                f"The lockfile is as it was; `chartbook lock inputs` again, once the store can be written, leaves the note."
            ) from None
    else:
        _, report.unrooted = note_other_branches(project_dir, root, the_store, take_back=True)
    if lock_path.exists() and (report.written or before.read_as != EVERY_ASSET_SCHEMA):
        # The lockfile is of this version, which a ChartBook before SINCE cannot read: a manifest that
        # says which one it needs is to say so too, whether the lockfile was written just now or before.
        # Last, so that nothing that stops a pin leaves a manifest written and unsaid
        report.floor = see_to_the_floor(project_dir, write=raise_floor)
    return report


def label_remedy(missing: Optional[str], key: str, there: str = "") -> str:
    """What puts bytes behind a label pinned without them, given why it was; *there* as in :func:`not_in_store_said`."""
    if "share that start" in (missing or ""):
        return f"its owner gives the label more digits of the hash, and makes a snapshot; then `chartbook lock inputs --update {key}{there}`"
    return f"when its owner has made a snapshot that holds that version, `chartbook lock inputs --update {key}{there}`"


def is_read_only(error: Exception) -> bool:
    """Whether an error says the store could not be written for want of permission.

    A folder store raises an ``OSError`` for that; a remote store a
    :class:`chartbook.store.ReadOnlyStoreError`.
    """
    if isinstance(error, ReadOnlyStoreError):
        return True
    return isinstance(error, OSError) and (
        isinstance(error, PermissionError) or error.errno in (errno.EROFS, errno.EACCES, errno.EPERM)
    )


def _may_not_write_notes(store, error: Exception) -> bool:
    """Whether a note could not be written because this user may only read the store, and not because its file was held open for a moment (by a sync service, say, on Windows)."""
    if not is_read_only(error):
        return False
    if isinstance(error, ReadOnlyStoreError) or not hasattr(store, "roots_path"):
        return True
    folder = store.roots_path()
    while not os.path.isdir(folder) and folder != folder.parent:  # no error for one in a folder that may not be opened
        folder = folder.parent
    try:
        with tempfile.TemporaryFile(dir=folder):
            return False
    except OSError:
        return True


@dataclass
class FrozenProblem:
    """One reason a pipeline cannot be built from its lockfile alone.

    Attributes:
        dependency: The dependency's key in ``[dependencies]``; empty when
            the problem is the lockfile itself.
        asset: The asset's ID, or None when it is about the dependency.
        message: What is wrong, and what to run.
        kind: ``"not_built"`` for an asset pinned without bytes because the
            other pipeline had not built it (or a label, or a table, that
            came without them): nothing can have read it. ``"nothing_pinned"``
            for a dependency with no asset in the lockfile, which may be one
            that declares none. ``"not_in_store"`` for a pin whose bytes the
            store does not have: of a snapshot, with no build of yours of
            that commit to compare (said once for its dependency:
            :attr:`FrozenReport.not_in_store`), or of a repository. ``"differs"`` for a
            dependency whose pins a build of yours of that commit does not
            meet. ``"display"`` for a table's display file or preview that
            the store cannot give, while it has the table's data: a check
            fails for it, and no build does (:attr:`FrozenReport.stops`).
            ``"other_side"`` for a dependency whose pin only the other side
            of an unfinished merge moved, and which the side taken does not
            have; ``"merge"`` for the warning that a merge kept the older pin,
            or that both sides moved it (:func:`of_a_merge`). Empty otherwise.
        companions: The hashes of those display files and previews.
        is_a_warning: Whether a check says it and does not fail for it
            (:attr:`FrozenReport.warnings`).
    """

    dependency: str
    asset: Optional[str]
    message: str
    kind: str = ""
    companions: tuple = ()
    is_a_warning: bool = False


@dataclass
class FrozenReport:
    """What :func:`verify` found: whether every pin can be had, with nothing written but a note for ``store gc``.

    Attributes:
        lockfile: The lockfile's path.
        dependencies: How many dependencies the manifest declares.
        pins: How many pinned assets are in the store.
        problems: Everything that stands in the way, in order.
        noted: Whether the store's note of this lockfile on this machine
            was written now, to name what it pins (:func:`note_this_machine`).
        unrooted: Why that note could not be written, when it could not.
        earlier: The version the lockfile is in, when it is an earlier one
            than this version writes (:data:`READS`): it is checked as this
            version would have written it. Empty otherwise.
        left_out: What that earlier lockfile holds that this version does
            not, and that was therefore not checked, by the plural of the
            kind (:attr:`Lock.left_out`).
        stood_in: The dependencies whose pinned bytes the store does not
            all have, and that a snapshot of yours of the pinned commit
            stands in for, each with how it meets every pin
            (:class:`chartbook.standins.Found`), by key.
        by_entry: How many dependencies are pinned by their entry alone,
            none of their assets being in the lockfile, with a snapshot of
            the commit it names in the store.
        not_in_store: For each dependency with pins from a snapshot that
            the store does not have, and no build of yours of that commit
            to compare: what to say of it once, in lines
            (:func:`not_in_store_said`). Each such pin is a problem of
            kind ``"not_in_store"`` as well.
        warnings: What is said and stops nothing: of kind ``"merge"``, what
            a merge left of the pins (:func:`of_a_merge`), and of kind
            ``"display"``: a pinned table's display file or preview that
            no snapshot in the store holds, which only a read of that
            file needs (:func:`_displays_no_snapshot_holds`), or that only
            a new build could make again (:func:`companions_gone`).
        kept_earlier: How many records of an earlier lockfile that this
            version would leave out are checked all the same, as the pins
            they stay when it is written again (:func:`still_pinned`).
        passed_over: How many records such a lockfile kept, written again
            on another machine, that this store does not have the bytes
            of: no pins here, and read as any asset a lockfile does not
            hold.
    """

    lockfile: Path
    dependencies: int = 0
    pins: int = 0
    problems: list[FrozenProblem] = field(default_factory=list)
    noted: bool = False
    unrooted: str = ""
    earlier: str = ""
    left_out: dict = field(default_factory=dict)
    by_entry: int = 0
    kept_earlier: int = 0
    passed_over: int = 0
    stood_in: dict = field(default_factory=dict)
    not_in_store: dict = field(default_factory=dict)
    warnings: list[FrozenProblem] = field(default_factory=list)

    @property
    def stops(self) -> list[FrozenProblem]:
        """The problems a build and a snapshot stop for: all but a display file the store cannot give, which only a read of that file needs."""
        return [problem for problem in self.problems if problem.kind != "display"]

    @property
    def without_displays(self) -> list[FrozenProblem]:
        """What a build and a snapshot say, and go on from: each such display file, whether a check fails for it or warns of it."""
        return [problem for problem in [*self.problems, *self.warnings] if problem.kind == "display"]

    @property
    def of_a_merge(self) -> list[FrozenProblem]:
        """The warnings of what a merge left of the pins (:func:`of_a_merge`)."""
        return [problem for problem in self.warnings if problem.kind == "merge"]

    @property
    def by_your_build(self) -> int:
        """How many pins are met by a snapshot of yours and not by the pinned bytes."""
        return sum(met.record is not None for stood in self.stood_in.values() for met in stood.met.values())


def your_build(entry: dict, assets: dict, store: Store, snapshots: Callable[[], list], folder: Optional[Union[str, Path]] = None):
    """What a snapshot of yours makes of a dependency of which the store does not have a pinned file (:mod:`chartbook.standins`).

    None when the store has every pinned file of it, which is the cheapest
    check and reads nothing (one it has in part is on its way, and is said
    so). None when the store has the snapshot the lockfile names: that one
    is the pin, and what the store lacks of it is lost, or not synced yet.
    And None when the store has no other snapshot of that pipeline at the
    pinned commit to compare, so that what is said is that the bytes are
    not there. Else what was found: the snapshot that stands in, or the
    newest that does not, with why.

    :param snapshots: Gives the store's snapshots; asked only if needed.
    :param folder: The folder of a ``path`` dependency, as the manifest
        resolves it (:func:`pinned_pipeline`).
    """
    from chartbook import standins

    if not from_a_snapshot(entry):
        return None  # pinned from its repository: its bytes are its commit's, and `chartbook lock inputs` puts them back
    absent = [
        record for record in assets.values()
        # One kept of an earlier lockfile is a pin only where its bytes are (still_pinned)
        if record.get("content_hash") and not store.has(record["content_hash"], pinned_pipeline(entry)) and in_lockfile(record)
    ]
    if not absent:
        return None
    try:
        found = standins.find(entry, assets, store, snapshots(), folder)
    except (OSError, StoreError, snapshot.SnapshotError):
        return None  # a store that is away or cannot be read now: said as bytes that are not there
    return found if found.snapshot is not None else None


def to_build_it(entry: Optional[dict], folder: Optional[Union[str, Path]] = None) -> tuple:
    """How to build a dependency yourself, at the commit its pin names, where the store does not have what was pinned.

    Where to be, the commit to check out, and what to type there. Each
    empty for one pinned from its repository, whose bytes are its
    commit's and are put back by ``chartbook lock inputs``, and for a pin that
    names no commit.

    :param folder: The dependency's folder, where it is named by its path.
        One whose manifest has no ``build`` script commits what it
        declares, and is given ``chartbook snapshot``, as the list of what
        to build gives it: ``chartbook run --snapshot`` there stops for the
        script it lacks (found by pasting it).
    """
    import re

    from chartbook.identity import plain_line, validate_pipeline_id, web_link

    location = (entry or {}).get("location")
    location = location if isinstance(location, dict) else {}
    commit = location.get("commit")
    if location.get("kind") not in ("store", "path") or not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        return "", "", ""
    # A lockfile is anyone's, and this is shown: a pipeline's name only if it is an ID, an address
    # only if it is a plain web address, and a path as one line of text
    pipeline, repository = location.get("pipeline"), web_link(location.get("repository"))
    try:
        pipeline = validate_pipeline_id(pipeline) if isinstance(pipeline, str) and pipeline == plain_line(pipeline) else ""
    except ValueError:
        pipeline = ""
    path = plain_line(location.get("path"), 300)
    # Named by its ID, it may be one folder of a repository of several: said, unless the
    # repository is named as the pipeline is, and so is its own
    of = ""
    if pipeline:
        named = repository.rstrip("/").rsplit("/", 1)[-1]
        named = named[:-4] if named.endswith(".git") else named
        if named != pipeline.rsplit("/", 1)[-1]:
            of = f", in the folder of {pipeline}"
    if location.get("kind") == "path" and path:
        where = f"in {folder_said(path, folder)}"
    elif repository:
        where = f"in a clone of {repository}{of}"
    else:
        where = f"in a clone of its repository{of}"
    return where, commit[:7], make_said(location, folder)


def if_git_lacks_it() -> str:
    """What to do where git does not know a commit that a line says to check out: a fetch brings what was pushed, and one that nobody pushed, or that a rebase replaced, stays unknown to it.

    Git's own words, ``pathspec '1f2e3d4' did not match any file(s)``, name nothing to do.
    """
    return "If git lacks the commit after a fetch, ask whoever made it to push it or to share the store."


def folder_said(path: str, folder: Optional[Union[str, Path]]) -> str:
    """A dependency's folder as a person reaches it from where the command was typed: *path*, as ``[dependencies]`` names it, where that is right from there, and the whole of *folder* where it is not."""
    from chartbook.identity import plain_line

    if folder is None or os.path.realpath(path) == os.path.realpath(folder):
        return path
    return plain_line(str(folder), 4096)


def make_said(location: dict, folder: Optional[Union[str, Path]]) -> str:
    """The command that makes a dependency's snapshot again at its pinned commit, after `git checkout`.

    A pipeline with no build script declares files nothing builds; after a
    checkout they are on disk as the user left them, and no build of
    ``chartbook run`` noted them, so a plain ``chartbook snapshot`` is
    refused: ``--as-is`` takes them as they are (:mod:`chartbook.built`).
    """
    if location.get("kind") == "path" and not _has_a_build(folder):
        return "chartbook snapshot --as-is"
    return "chartbook run --snapshot"


def _has_a_build(folder: Optional[Union[str, Path]]) -> bool:
    """Whether the pipeline in a folder has a ``build`` script; True where that cannot be told, as its own run then says."""
    from chartbook.manifest import BUILD_SCRIPT, _read_manifest_file, read_scripts

    if folder is None:
        return True
    try:
        return BUILD_SCRIPT in read_scripts(_read_manifest_file(Path(folder)))
    except Exception:  # noqa: BLE001 - no manifest there, or one that cannot be read
        return True


def one_to_move_to(entry: dict, folder: Optional[Union[str, Path]], store: Store, snapshots: Callable[[], list]) -> bool:
    """Whether ``chartbook lock inputs --update`` would find a snapshot of a dependency other than the one it is pinned to, so that offering it is no false lead.

    For a dependency named by its folder, as ``update`` looks: the newest
    snapshot at the commit the folder is on, or before it
    (:func:`chartbook.snapshot.newest_for`); none where the folder is not
    on this machine. For one named by its ID, any other snapshot of its
    pipeline in the store.
    """
    location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
    commit, made = location.get("commit"), entry.get("snapshot")
    if location.get("kind") == "path":
        if folder is None:
            return False
        try:
            newest, _ = snapshot.newest_for(folder, store)
        except (snapshot.SnapshotError, StoreError, OSError, ValueError):
            return False
        return newest is not None and not newest.same_moment(commit, made)
    theirs = pinned_pipeline(entry, folder)
    return any(taken.pipeline == theirs and not taken.same_moment(commit, made) for taken in snapshots())


def whose_trash(store, pipeline: str, commit: str) -> Optional[str]:
    """Whose store has a snapshot of *pipeline* at *commit* in its trash (``store gc`` moved it there): its owner, empty for this user; None where none has."""
    from chartbook.config import get_person, same_person

    if not pipeline or not commit:
        return None  # a lockfile of before 0.3.0 names no pipeline of a git dependency
    owners = []
    for one in [entry.store for entry in getattr(store, "entries", None) or ()] or [store]:
        try:
            if hasattr(one, "in_trash") and one.in_trash(pipeline, commit):
                owners.append(one.owner())
        except (StoreError, OSError):
            continue  # a store that is away or cannot be read now
    if not owners:
        return None
    return "" if any(not owner or same_person(owner, get_person() or "") for owner in owners) else owners[0]


def in_trash_said(store, pipeline: str, commit: str) -> str:
    """Where a snapshot that is missed is in a store's trash: that it is, and who puts it back with what; else empty."""
    from chartbook.missing import _plain

    owner = whose_trash(store, pipeline, commit)
    if owner is None:
        return ""
    said = f"`chartbook store gc` moved its snapshot at {commit[:7]} to the store's trash, and `chartbook store gc --undo` puts back what the last gc moved"
    return f"{said}." if not owner else f"{said}: the store is {_plain(owner)}'s, who alone can do that."


def on_its_way(store: Store, pipeline: str, commit: str) -> str:
    """That a snapshot of the commit pinned is in the store and cannot be read yet, where it is (:class:`chartbook.snapshot.CannotTell`): it is waited for, and not built again. Else empty.

    So is one that a catalog's stores may have, where the settings name the catalog and it is not there.
    """
    missing = getattr(store, "missing_catalog", None)
    if missing is not None:
        from chartbook.config import catalog_not_there_said

        return snapshot.CannotTell(catalog_not_there_said(missing).rstrip("."))
    said = snapshot.unreadable_newer(store, pipeline, commits={commit[:12]}, holding=True, passes=True) if pipeline and commit else ""
    return snapshot.CannotTell(said) if said else ""


def wait_for_its_sync(one: bool, commit: str) -> list:
    """What to do where a store has a snapshot and not all of its files: wait first, and only then have it made again.

    A folder that a sync service is still filling looks so, and what it
    lacks is never called lost: it may come in a minute.

    :param one: Whether one file is missing, and not several.
    """
    return [
        f"  The snapshot is there. {NOT_SYNCED_YET}.",
        f"  If {'it never comes' if one else 'they never come'}, its owner makes the snapshot again, in its folder at {commit[:7]}:",
        "    chartbook snapshot",
    ]


def under_its_line(said: list) -> str:
    """The lines of :func:`not_in_store_said` below its first, as an event says them of one asset: as far to the left as they go."""
    return "\n".join(line.removeprefix("  ") for line in said[1:])


def not_in_store_said(
    key: str, entry: dict, absent: list, pinned: int, store: Store, movable: bool = True, named_here: bool = False,
    in_part: Iterable[str] = (), folder: Optional[Union[str, Path]] = None, there: str = "",
) -> list:
    """What ``chartbook lock inputs --check`` says of a dependency whose pinned bytes the store does not have, with no build of yours to stand in: once for the dependency, and each way on in a line.

    :param movable: Whether the store has a snapshot of that pipeline for
        ``chartbook lock inputs --update`` to move the pin to (:func:`one_to_move_to`);
        with none, it is not offered.
    :param named_here: Whether the store has the snapshot the pins are of
        (:func:`has_named`): then they are most likely not synced yet
        (:func:`wait_for_its_sync`), and no build of yours is read in their place.
    :param in_part: The pins of it whose file the store has in part. While
        there are any, no build is read in the place of the others: the
        store is taken to be on its way to having them.
    :param there: What a command named here says the pipeline's own folder with
        (:func:`chartbook.run.in_its_folder`).
    """
    one = len(absent) == 1
    commit = (entry.get("location") or {}).get("commit") or ""
    it, names = "it" if one else "them", _say.a_few((asset.split(":", 1)[-1] for asset in absent), 10)
    where = where_said(store)
    counted = (
        f"its one pin is not {where}" if pinned == 1
        else f"{len(absent)} of its {pinned} pins {'is' if one else 'are'} not {where}"
    )
    said = f"{counted}: {names}"
    if named_here:
        lines = [said, *wait_for_its_sync(one, commit)]
        if movable:
            lines += ["  To move the pin to another snapshot the store has:", f"    chartbook lock inputs --update {key}{there}"]
        return lines
    waiting = _say.a_few(asset.split(":", 1)[-1] for asset in in_part)
    if waiting:
        # Said for what it is: a build of yours may well hold these, and is not read while the store is arriving
        lines = [said, f"  No build is read in {'its' if one else 'their'} place while {waiting} is in the store in part."]
    else:
        lines = [said, f"  No build of yours at {commit[:7]} stands in."]
    pipeline = (entry.get("location") or {}).get("pipeline") or key
    waits = on_its_way(store, pipeline, commit)
    away = getattr(store, "not_reached", lambda: [])()
    if away and not waits:
        # Those stores are asked first: what to build is another matter, and is not said with it
        counted = "its one pin is" if pinned == 1 else f"{len(absent)} of its {pinned} pins {'is' if one else 'are'}"
        return [
            f"{counted} not in a store that can be reached: {names}",
            f"  The store{'' if len(away) == 1 else 's'} {', '.join(away)} cannot be reached, and may have {it}.",
            *(f"  {line}" for line in once_it_is_there(away, f"chartbook lock inputs --check{there}")),
        ]
    if waits:
        return [said, f"{waits[0].upper()}{waits[1:]}."]  # prose, so with no indent: a terminal folds it
    binned = in_trash_said(store, pipeline, commit)
    if binned:
        lines.append(f"  {binned}")
    lines.append("  If the store is shared, its sync may not be done, here or on the machine that made the pin.")
    if os.environ.get("CHARTBOOK_STORE", "").strip():
        lines.append(f"  If another store has {it}, point CHARTBOOK_STORE at that one.")
    else:
        lines += [f"  If another store has {it}, add that one:", "    chartbook store add NAME FOLDER"]
    place, at, make = to_build_it(entry, folder)
    if place:
        here = folder is not None and _has_commit_in(folder, commit)
        # By its hash: a clone, and a plain fetch, leave out a commit whose branch was rebased, or squashed and deleted
        fetch = [] if here or len(commit) != 40 else [f"    git fetch origin {commit}"]
        lines += [
            f"  To build it yourself, {place}:", *fetch, f"    git checkout {at}", f"    {make}",
            *([] if here else [f"  {if_git_lacks_it()}"]),
            "  Then, back on its branch, make a snapshot again: the newest is the one made last.",
            # This check fetches nothing, so it names what this pipeline lacks and no more
            "  To see all there is to build, in order, with what it reads in turn:", f"    chartbook run{there}",
        ]
    if movable:
        lines += ["  To move the pin to a snapshot the store has:", f"    chartbook lock inputs --update {key}{there}"]
    return lines


def index_column_said(assets: list) -> str:
    """What to say of tables of yours that do not meet a pin and have the column pandas makes of an index with no name: it may be the whole difference."""
    from chartbook import rowhash

    return (
        f"{', '.join(assets)}: has the column pandas makes of an index with no name "
        f"({rowhash.INDEX_COLUMN}), which may be the whole difference: where it holds row positions, they "
        f"shift when a pull has more rows. Its owner drops it with to_parquet(index=False), or keeps it "
        f"under a name with reset_index()"
    )


def read_yours_said(key: str, stood) -> str:
    """The way on from a build of yours that does not match a pin: ``chartbook lock inputs --update`` reads it instead; empty where only versions pinned by a label are unmet, which no update finds in your build."""
    if all(unmet.label for unmet in stood.unmet):
        return ""
    return f"To read your build instead: chartbook lock inputs --update {key}"


def does_not_match(key: str, stood) -> str:
    """What to say of a dependency whose pins a snapshot of yours does not meet: each asset and where it differs, and the way on."""
    from chartbook import standins

    lines = [f"your build of {standins.build_said(stood.snapshot)}, does not match the pin"]
    for unmet in stood.unmet:
        lines.append(f"  {unmet.asset.split(':', 1)[-1]}: {unmet.why}")
    with_index = [unmet.asset.split(":", 1)[-1] for unmet in stood.unmet if unmet.index_column]
    if with_index:
        lines.append(f"  {index_column_said(with_index)}")
    if read_yours_said(key, stood):
        lines.append(f"  {read_yours_said(key, stood)}")
    return "\n".join(lines)


def _noted_as(project: str) -> Optional[str]:
    """The name this machine's notes of its lockfiles go under: None for its own; under CI with no ``CHARTBOOK_MACHINE_ID``, one of the project alone.

    A runner with a fresh home each run would have a new name each run,
    and leave a note under each, which nothing would replace. Under the
    project and the path, each run of a project at the same checkout path
    replaces the last one's note, and never another project's that was
    checked out at that path (``/app`` in every container); and ``store
    gc`` on a runner whose store lasts keeps what its own checkout pins. Runners given one ``CHARTBOOK_MACHINE_ID``
    replace their note under that name.
    """
    from chartbook.config import MACHINE_ENV_VAR, in_ci

    if in_ci() and not os.environ.get(MACHINE_ENV_VAR, "").strip():
        return f"ci {project}"
    return None


def note_this_machine(lock_path: Path, locked: Lock, store: Store, pins: Optional[NotePins] = None, only_there: bool = False) -> tuple[bool, str]:
    """Leave the store's note that this user's project uses what its lockfile pins, and when, as a pin does.

    A project that only reads (``run --frozen``, a read through the
    lockfile) is kept this way: ``store gc`` goes by the notes alone. The
    note is replaced with what the lockfile pins now (and what every local
    branch and tag of its clone pins: :func:`write_note`), so it follows
    the project's pulls; nothing is written where it says so already, but
    the day, once a day.

    :param pins: What it pins, where that was asked already.
    :param only_there: Whether a store that is yet to be made is left so.
    :returns: Whether a note was written now, and, in a sentence for a
        person, what no note could be written of; empty where all were.
    """
    from chartbook.config import without_credentials

    unseen: list[str] = []
    try:
        wrote = _put_note(
            store, lock_path, pins or pins_for_note(lock_path, locked), _noted_as(locked.root), if_changed=True, unseen=unseen, only_there=only_there,
        )
    except Exception as error:  # noqa: BLE001 - a note is best effort, whatever the store raised
        why = without_credentials(str(error))
        if "\nUpgrade: " in why:
            return False, why  # the store is a later ChartBook's, and there is one thing to do
        said = f"The store's note that {locked.root or 'this project'} uses it could not be written: {why}"
        return False, and_also(said, "`chartbook store gc` goes by the note it has.")
    return wrote, _unseen_said(unseen, locked)


def note_other_branches(project_dir: Path, project: str, store: Optional[Store] = None, take_back: bool = False) -> tuple[bool, str]:
    """Leave the store's note of a project whose lockfile pins nothing here, for what its other branches and tags pin.

    A branch with no dependencies is used like any other, and ``store gc``
    goes by the notes alone: with none, it would take what a tag pins. No
    store is looked at where none of them pins anything, and none is made.

    :param project: The project's ID, for one with no lockfile here.
    :param take_back: Whether a note that is there goes where none of them
        pins anything any more (``chartbook lock inputs``).
    :returns: Whether a note was written now, and what none could be written of, as :func:`note_this_machine` says it.
    """
    from chartbook.multi_store import with_dependencies

    lock_path = Path(project_dir) / LOCK_FILE
    try:
        locked = read_lock(lock_path) or Lock(root=project)
        if locked.has_inputs:
            return False, ""  # its own pins are noted where they are read
        pins = pins_for_note(lock_path, locked)
        if not pins.hashes and not pins.snapshots and not take_back:
            return False, ""
        store = with_dependencies(project_dir, store)
    except (LockError, StoreError, OSError, ValueError):
        return False, ""  # said by what reads them, a store that is away too
    return note_this_machine(lock_path, locked, store, pins, only_there=True)


class Unseen(str):
    """That a project uses snapshots of stores this user may only read, which their owners cannot see: said once of each snapshot (:func:`not_told_yet`)."""

    stores: tuple
    project: str
    snapshots: tuple


def _unseen_said(unseen: list, locked: Lock) -> str:
    """What is said of stores this user cannot leave a note in, each as :func:`_unseen_in` gives it; empty where there is none.

    A gc of the owner's goes by the notes of the store, so it can clear a
    snapshot that is pinned here: the owner is to be asked, and by name.
    Of what *locked* pins now, and of nothing that only another branch or
    the last commit pins: that is no longer what the project reads.
    """
    now = {(pipeline, commit) for pipeline, commit, _ in locked.snapshots()}
    if not unseen or not now:
        return ""
    # A store that could not be read now shows none of them: what is pinned is asked for all the same
    used = {(pipeline, commit) for _, found in unseen for pipeline, commit, _ in found}
    if used and not used & now:
        return ""
    return _asked_of_the_owner(tuple(name for name, _ in unseen), locked.root, tuple(sorted(used & now or now)))


def _asked_of_the_owner(stores: tuple, project: str, snapshots: tuple) -> Unseen:
    """The words of :func:`_unseen_said`, with what the owner types to keep each snapshot: a git tag, which `store gc` keeps by."""
    one = len(stores) == 1
    names = stores[0] if one else f"{', '.join(stores[:-1])} and {stores[-1]}"
    lines = [
        f"{names[0].upper() + names[1:] if names.startswith('the store at') else names} {'is' if one else 'are'} read-only for you, "
        f"so {'its owner' if one else 'their owners'} cannot see that {project or 'this project'} uses {'it' if one else 'them'}, and "
        f"`chartbook store gc` there could clear what you are pinned to."
    ]
    of_commit: dict = {}
    for pipeline, commit in snapshots:
        of_commit.setdefault(commit, []).append(pipeline)
    whose = (project or "used").rpartition("/")[2]
    for commit, pipelines in of_commit.items():
        lines += [
            f"Ask the owner{'' if one else 's'} to keep {' and '.join(pipelines)} at {commit[:7]}. In a clone of {'it' if len(pipelines) == 1 else 'them'}:",
            f"  git tag {whose}-{commit[:7]} {commit[:7]}",
        ]
    said = Unseen("\n".join(lines))
    said.stores, said.project, said.snapshots = stores, project, snapshots
    return said


def _unseen_in(store, snapshots) -> tuple:
    """A store that no note can be left in: its name for a sentence, and which of these pinned snapshots it holds, so far as it can be read now."""
    try:
        held = store.snapshot_commits()
    except (StoreError, OSError):  # away since the note was refused: which it holds is not known, and "the snapshots that you use" is said
        held = set()
    return _store_named(store), [one for one in snapshots if one[1] in held]


def not_told_yet(said: str) -> str:
    """What is said of stores that may only be read, for the snapshots that were not named before on this computer; empty where all were.

    What was told is kept in the cache, for all projects together: a tag
    keeps a snapshot whoever reads it. Any other sentence is given back as it is.
    """
    if not isinstance(said, Unseen):
        return said
    from chartbook.config import get_cache_path

    try:
        kept = get_cache_path() / "told-of-read-only-stores" / "snapshots.txt"
        told = set(kept.read_text(encoding="utf-8").splitlines()) if kept.is_file() else set()
        new = tuple(one for one in said.snapshots if " ".join(one) not in told)
        if not new:
            return ""
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text("\n".join(sorted(told | {" ".join(one) for one in new})) + "\n", encoding="utf-8", newline="\n")
    except (OSError, ValueError):
        return said  # it is said again
    return _asked_of_the_owner(said.stores, said.project, new)


def _store_named(store) -> str:
    """A store as a sentence names it: by its name in the catalog, or where it is."""
    from chartbook.config import without_credentials

    return getattr(store, "catalog_name", None) or f"the store at {without_credentials(str(store))}"


@dataclass
class NotePins:
    """What a store's note of a lockfile should hold.

    Attributes:
        hashes: Content hashes to keep.
        snapshots: Snapshot pins, each ``(pipeline, commit, made_at)``.
        labelled: Model versions pinned by label.
        commits: Commits pinned from a repository, each ``(pipeline, commit)``.
        project: The project's ID.
        complete: Whether every local branch and tag tip answered (lockfile
            resolved or clearly absent). True also when the project is not
            in a git clone. False means merge into the note that is there;
            True means replace it.
        keep_newest: Whether a note that already keeps the newest snapshot
            holding each of its objects must go on doing so. Set only when
            merging a partial answer into such a note.
    """

    hashes: set[str] = field(default_factory=set)
    snapshots: set[tuple[str, str, str]] = field(default_factory=set)
    labelled: set[tuple[str, str, str, str]] = field(default_factory=set)
    commits: set[tuple[str, str]] = field(default_factory=set)
    project: str = ""
    complete: bool = True
    keep_newest: bool = False


def pins_for_note(lock_path: Path, locked: Lock) -> NotePins:
    """What the store's note of *lock_path* should name: this lockfile's pins, and what every local branch and tag pins.

    In a git clone, each tip of ``refs/heads`` and ``refs/tags`` is asked
    for the lockfile at the same path relative to the repository top
    (``git show <tip>:…/chartbook.lock``). Only the snapshot that tip's
    lockfile names is taken: no other snapshot of its commit. Where every
    tip answered (the lockfile resolved or was clearly absent), the note
    may replace what it held; where any tip failed, the answer is partial
    and must be merged into the note that is there so pins are not dropped.

    Outside a clone, only this lockfile's pins are returned, and the note
    may replace.
    """
    pins = NotePins(
        hashes=set(locked.hashes()),
        snapshots=set(locked.snapshots()),
        labelled=set(locked.labelled()),
        commits=set(locked.commits()),
        project=locked.root,
        complete=True,
    )
    try:
        code = snapshot.code_of(lock_path.parent)
    except snapshot.NotInARepository:
        return pins
    except snapshot.SnapshotError:
        # Git could not say where the folder is: keep what we have, and merge
        pins.complete = False
        return pins
    relative = f"{code.subdirectory}/{LOCK_FILE}" if code.subdirectory else LOCK_FILE
    _add_tips(code.top, relative, pins)
    return pins


def _add_tips(top: Path, relative: str, pins: NotePins) -> None:
    """Add to *pins* what the lockfile at *relative* pins on each local branch and tag of the repository at *top*.

    *pins* is marked partial where git could not answer for a tip, or for
    the list of tips.
    """
    try:
        tips = snapshot._git(top, "for-each-ref", "--format=%(objectname)", "refs/heads", "refs/tags")
    except snapshot.SnapshotError:
        pins.complete = False
        return
    tips = sorted(set(tips.split()))
    at_once, asked = _lockfiles_at(top, tips, relative)
    for tip in asked:
        found, status = _lockfile_at_tip(top, tip, relative)
        if status == "failed":
            pins.complete = False
        elif found is not None:  # else clearly absent at that tip: answered
            at_once.append(found)
    for found in at_once:
        pins.hashes |= found.hashes()
        pins.snapshots |= found.snapshots()
        pins.labelled |= found.labelled()
        pins.commits |= found.commits()


def _lockfiles_at(top: Path, tips: list[str], relative: str) -> tuple[list[Lock], list[str]]:
    """The lockfiles at *relative* on these tips, each version once, and the tips to ask one by one (:func:`_lockfile_at_tip`).

    Asked of git in one question for each folder on the way to it, and one
    for the lockfiles, whatever the number of tips. A run of a repository
    with hundreds of tags would otherwise start git once for each.
    """
    if "\n" in relative:
        return [], tips
    at = {tip: f"{tip}^{{tree}}" for tip in tips}
    found, one_by_one = [], []
    try:
        for name in relative.split("/"):
            names = sorted(set(at.values()))
            listings = dict(zip(names, snapshot._git_objects(top, names))) if names else {}
            one_by_one += [tip for tip in at if listings[at[tip]] is None]
            below = {tip: _named_in_tree(listings[of], name, len(tip) // 2) for tip, of in at.items() if listings[of] is not None}
            at = {tip: named for tip, named in below.items() if named is not None}  # else clearly absent at that tip
        versions = {blob: tip for tip, blob in at.items()}
        for tip, text in zip(versions.values(), snapshot._git_objects(top, list(versions)) if versions else []):
            try:
                found.append(_lock_from_text((text or b"").decode("utf-8")))
            except (LockError, ValueError):
                one_by_one.append(tip)
    except (snapshot.SnapshotError, ValueError):
        return [], tips
    return found, one_by_one


def _named_in_tree(listing: bytes, name: str, size: int) -> Optional[str]:
    """The object a folder of a commit has under *name*, from the folder as git keeps it: ``<mode> <name>``, a zero byte and the object's hash of *size* bytes, for each entry."""
    wanted, at = name.encode("utf-8", "surrogateescape"), 0
    while at < len(listing):
        zero = listing.index(b"\0", at)
        _, _, entry = listing[at:zero].partition(b" ")
        at = zero + 1 + size
        if entry == wanted:
            return listing[zero + 1:at].hex()
    return None


def _lockfile_at_tip(top: Path, tip: str, relative: str) -> tuple[Optional[Lock], str]:
    """The lockfile at *relative* on *tip*, and whether git answered: ``ok``, ``absent``, or ``failed``."""
    try:
        text = snapshot._git(top, "-c", "i18n.logOutputEncoding=UTF-8", "show", f"{tip}:{relative}")
    except snapshot.SnapshotError as error:
        said = str(error).lower()
        # Git's words when the path is not in that commit: a clear answer, not a failure
        if "does not exist" in said or "exists on disk" in said or "not in '" in said or 'not in "' in said:
            return None, "absent"
        try:
            listed = snapshot._git(top, "ls-tree", "--", tip, relative)
        except snapshot.SnapshotError:
            return None, "failed"
        if not listed.strip():
            return None, "absent"
        return None, "failed"
    try:
        return _lock_from_text(text), "ok"
    except LockError:
        return None, "failed"


def _lock_from_text(text: str) -> Lock:
    """A lockfile as :func:`read_lock` would give it, from the text ``git show`` printed."""
    try:
        document = jsonfile.record(tomlfile.unmarked(text))  # as read_lock reads the file: past a byte-order mark
    except (ValueError, TypeError) as error:
        raise LockError(f"Cannot read lockfile text: {error}") from None
    return _lock_from_document(document, "git show")


def _writable_stores(store):
    """Every store a note may be written to: this one, or each writable store of a catalog."""
    listed = getattr(store, "writable_stores", None)
    if listed is None:
        return [store]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # a store that is away was said when the pins were read
        return list(listed())


def _note_targets(store, hashes, snapshots):
    """The stores among :func:`_writable_stores` that a note of these pins is written to."""
    listed = getattr(store, "note_targets", None)
    if listed is None:
        return [store]
    return list(listed(hashes, () if snapshots is None else snapshots))


def _says_so_already(root, pins: NotePins, person: str) -> bool:
    """Whether the note *root* records *pins* for this person and project already, and that they were used today."""
    from chartbook.config import same_person
    from chartbook.store import today

    return (
        root is not None
        and same_person(root.person, person)
        and root.project == pins.project
        and root.last_used == today()
        and set(root.hashes) == pins.hashes
        and set(root.labelled or ()) == pins.labelled
        and set(root.commits) == pins.commits
        and set(root.snapshots or ()) == pins.snapshots
        and root.keeps_newest() == bool(pins.keep_newest)
    )


def _put_note(
    store, lock_path: Path, pins: NotePins, machine: Optional[str], *, if_changed: bool, unseen: Optional[list] = None,
    only_there: bool = False,
) -> bool:
    """Write *pins* onto each store that should hold the note. A partial answer is merged per store.

    Hashes and listed snapshots are the union of the answer and every note
    already held, so one store's pins are not dropped from another's. A note
    that keeps the newest snapshot of each object keeps doing so on that
    store: the snapshots the partial answer saw are recorded beside that
    rule, and a store whose note already listed its snapshots is not given
    the rule. A complete answer replaces every target note.

    A store that shows none of the pins now and holds the note keeps it,
    with what the lockfile pins now: a record that a sync has brought part
    of, or that is held open, shows nothing, and ``store gc`` there would
    remove what the note kept. The note goes from a store only where the
    store shows a pin that the note names and the lockfile holds no more,
    every record of that store can be read, and every pin the lockfile
    holds now is shown by some store that can be read
    (:func:`chartbook.multi_store.lets_go_of_note`).

    :param if_changed: Whether a note that already says this is left as it is.
    :param unseen: Given each store that holds a pin and that this user may
        only read, with the pinned snapshots it holds (:func:`_unseen_in`):
        no note can be left there, and that is no failure.
    :param only_there: Whether a store that is yet to be made is left so.
    :returns: Whether a note was written or removed.
    """
    from chartbook.config import get_person_said

    unseen = [] if unseen is None else unseen
    wrote = False
    pairs = []
    first_error = None
    for one in _writable_stores(store):
        if only_there and not getattr(one, "is_made", lambda: True)():
            continue
        try:
            before = one.root_of(lock_path, machine=machine)
            if before is None and not pins.complete:
                # Written over with a partial answer, one that is there and cannot be read just now would lose the rest.
                # Only this project's own is asked about: another's is no matter of a build of this one
                unread = one.root_unread(lock_path, machine=machine)
                if unread:
                    raise StoreError(unread)
            pairs.append((one, before))
        except (StoreError, OSError) as error:
            if first_error is None:
                first_error = error
    roots = [root for _, root in pairs if root is not None]
    merged = NotePins(set(pins.hashes), set(pins.snapshots), set(pins.labelled), set(pins.commits), pins.project, pins.complete)
    if not pins.complete:
        # A partial answer must not drop pins any of these notes already held
        for root in roots:
            merged.hashes |= set(root.hashes)
            merged.snapshots |= set(root.snapshots or ())
            merged.labelled |= set(root.labelled or ())
            merged.commits |= set(root.commits)
    if not merged.hashes and not merged.snapshots:
        if pins.complete:
            for one, before in pairs:
                if before is not None:
                    try:
                        if one.remove_root(lock_path, machine=machine):
                            wrote = True
                    except (StoreError, OSError) as error:
                        if first_error is None and not is_read_only(error):
                            first_error = error
        if first_error is not None:
            raise first_error
        return wrote
    targets = {id(one) for one in _note_targets(store, merged.hashes, merged.snapshots)}
    from chartbook.multi_store import lets_go_of_note, named_and_not_there, only_shown_by_read_only, shows_a_pin

    person = get_person_said()
    for one, before in pairs:
        if before is None and named_and_not_there(one):
            continue  # it holds nothing that a note could keep, and a note would make a store of a slip in its name
        if id(one) not in targets:
            if not pins.complete or before is None:
                continue
            # A store that shows none of these pins just now (a record a sync has brought part of, or has not
            # brought yet; a file held open) may hold one all the same, and `store gc` there keeps what its note
            # names: the note goes only where the store shows that what it was there for is pinned no more, and
            # every pin the lockfile holds now is shown by some store. Otherwise it stays, with what the
            # lockfile pins now
            if lets_go_of_note(one, before, merged.hashes, merged.snapshots, among=store):
                with contextlib.suppress(StoreError, OSError):
                    if one.remove_root(lock_path, machine=machine):
                        wrote = True
                continue
        # Only the note that had the rule keeps it. A complete answer replaces the note.
        merged.keep_newest = not pins.complete and before is not None and before.keeps_newest()
        if if_changed and _says_so_already(before, merged, person):
            continue
        # No list and the rule: leave the list out, as the note was written. A list and the rule: record both.
        try:
            one.add_root(
                lock_path, merged.hashes, None if merged.keep_newest and not merged.snapshots else merged.snapshots,
                machine=machine, labelled=merged.labelled, project=merged.project, person=person,
                commits=merged.commits, keep_newest=merged.keep_newest and bool(merged.snapshots),
            )
            wrote = True
        except (StoreError, OSError) as error:
            if _may_not_write_notes(one, error):
                # A note that is there and names these pins says to the owner all but the day
                seen = before is not None and merged.hashes <= set(before.hashes) and merged.snapshots <= set(before.snapshots or ())
                if not seen and shows_a_pin(one, merged.hashes, merged.snapshots):
                    unseen.append(_unseen_in(one, merged.snapshots))
            elif first_error is None:
                first_error = error
    unseen += [_unseen_in(one, merged.snapshots) for one in only_shown_by_read_only(store, merged.hashes)]
    if first_error is not None:
        raise first_error
    return wrote


def write_note(lock_path: Path, locked: Lock, store: Store) -> str:
    """Write the store's note of a lockfile: what it pins, and what every local branch and tag of its clone pins.

    Replaces the note when git answered for the whole clone (or the project
    is not in one). Merges into the note that is there when the answer is
    partial, so pins are not dropped, and a note that keeps the newest
    snapshot of each object goes on doing so. Removes the note when nothing
    is pinned.

    :returns: A sentence about the stores this user may only read, where
        no note can be left; empty where there is none.
    """
    unseen: list[str] = []
    _put_note(store, lock_path, pins_for_note(lock_path, locked), _noted_as(locked.root), if_changed=False, unseen=unseen)
    return _unseen_said(unseen, locked)


def verify(
    project_dir: Union[str, Path] = ".",
    store: Optional[Store] = None,
    note: bool = False,
    fetch: bool = False,
    read_results: bool = False,
    after_a_merge: bool = True,
) -> FrozenReport:
    """Say whether a pipeline can be built from its lockfile alone.

    This is ``chartbook lock inputs --check``, and the gate ``run --frozen`` passes before it
    builds: what CI runs, and what anyone with a store they may only read
    runs. It pins nothing and does not write the lockfile. With *fetch*
    (``run --frozen`` alone, which builds and needs its inputs) it opens a
    repository for a ``mode = "results"`` dependency pinned from git whose
    claims and tables the store lacks: those are its committed files, read
    from git at the commit pinned, hashed against the lockfile and put in
    the store (:func:`fill_results_from_git`), as no build of it is needed.
    Without it (``chartbook lock inputs --check``, ``chartbook audit``, lineage) nothing is
    fetched and nothing written: such a pin is said to be missing, with
    ``chartbook lock inputs`` to fetch it. It reads the manifest's
    ``[dependencies]``, the lockfile and the store, and reports a problem
    for

    - a lockfile that is not there while the manifest has dependencies;
    - a dependency in the manifest and not in the lockfile, or in the
      lockfile and no longer in the manifest, or pinned from one place
      while the manifest now says another;
    - a dependency with nothing pinned: no asset of it, and no snapshot
      named for what the lockfile does not hold of it (:func:`in_lockfile`);
    - an asset that was declared and not built when it was pinned;
    - a pinned asset that the store does not have.

    A pinned table's display file or preview is checked by the hash the
    lockfile gives it (:func:`companions_gone`): one the store does not
    have is a problem of its own kind, which fails a check and stops no
    build and no snapshot (:attr:`FrozenReport.stops`), since only a read
    of that file needs it. It is a warning
    (:attr:`FrozenReport.warnings`) where only a build could make it again:
    git does not hold it at the commit pinned, or your own build of that
    commit is read in its place, and drew another. A lockfile that
    names none (from ChartBook 0.8.0 or earlier) is checked as it was: one
    that git tracks at the commit a ``git`` dependency is pinned at, and
    that no snapshot of that commit holds
    (:func:`_displays_no_snapshot_holds`), is a warning.

    The stricter choice the design kept for this check: where ``pin``
    records an unbuilt asset and goes on, ``verify`` counts it a problem,
    since the build that follows may need it.

    :param project_dir: The pipeline's directory.
    :param store: The store the pins should be in; this user's by default.
    :param note: Whether to make the store's note of the lockfile on this
        machine name what it pins (:func:`note_this_machine`), so that
        ``store gc`` on another machine keeps it: the one thing ``run
        --frozen`` writes, and only when the note lacks something. ``pin
        --check`` passes False. Nothing is written without it.
    :param fetch: Whether a ``mode = "results"`` pin from git that the
        store lacks is read from git at its commit and put in the store:
        ``run --frozen`` alone passes True.
    :param read_results: Whether a ``mode = "results"`` pin the store lacks
        is read from git on this machine at its commit, into a scratch store
        that is thrown away, fetching nothing and writing nothing: met where
        git has it (``chartbook audit``, which reads as a check reads).
    :param after_a_merge: Whether to ask git what a merge that is the last
        commit kept back (:func:`of_a_merge`), for the warnings. What shows
        none of them passes False.
    :returns: What was found. Nothing in :attr:`FrozenReport.stops` means
        the build can go ahead.
    :raises LockError: If *project_dir* is not a pipeline, or its lockfile
        is there and cannot be read.
    :raises ValueError: If its ``[dependencies]`` table is malformed.
    """
    project_dir = Path(project_dir).resolve()
    root, dependencies = _read_pipeline(project_dir)
    lock_path = project_dir / LOCK_FILE
    report = FrozenReport(lockfile=lock_path, dependencies=len(dependencies))
    locked = read_lock(lock_path)
    _refuse_an_emptied_manifest(project_dir, locked)
    if not dependencies and (locked is None or not locked.has_inputs):
        if note:
            report.noted, report.unrooted = note_other_branches(project_dir, root, store)
        return report
    from chartbook.multi_store import with_dependencies
    from chartbook.run import in_its_folder

    there = in_its_folder(project_dir)
    store = with_dependencies(project_dir, store)
    if locked is None:
        if dependencies:
            here_only = kept_here_only(project_dir)
            report.problems.append(
                FrozenProblem(
                    "",
                    None,
                    f"{lock_path} does not exist, and {MANIFEST_NAME} declares "
                    f"{len(dependencies)} dependenc{'y' if len(dependencies) == 1 else 'ies'}. "
                    + (f"{here_only}. Run `chartbook lock inputs{there}`." if here_only else f"Run `chartbook lock inputs{there}` and commit the lockfile."),
                )
            )
        return report
    if any(not isinstance(entry.get("id"), str) for entry in locked.dependencies):
        raise LockError(
            f"{lock_path} lists a dependency without an id. The file is not one "
            f"ChartBook wrote: restore it from git, or remove it and run `chartbook lock inputs{there}`."
        )
    if locked.read_as == EVERY_ASSET_SCHEMA:
        report.earlier, report.left_out = locked.read_as, dict(locked.left_out)
    kept_earlier: dict = {}
    entries = {entry["id"]: entry for entry in locked.dependencies}
    read: list = []

    def snapshots_in_store() -> list:
        """The store's snapshots, read once, and only if a pin's bytes are not in it."""
        if not read:
            read.append(snapshot.readable_snapshots(store)[0])
        return read[0]

    under_new_names = _under_new_names(locked, dependencies)[1]
    tables_read: Optional[dict] = None  # the tables and queries with no pin that the project names, looked for once
    waiting, said_of_the_merge = of_a_merge(project_dir, locked, dependencies, committed=after_a_merge)
    report.warnings += [FrozenProblem(key, None, said, "merge") for key, said in said_of_the_merge.items()]
    for key in sorted(dependencies):
        entry = entries.get(key)
        if key in waiting:
            report.problems.append(FrozenProblem(key, None, f"{waiting[key]} Run `chartbook lock inputs{there}`.", "other_side"))
            continue
        if entry is not None and key in under_new_names:
            report.problems.append(
                FrozenProblem(
                    key, None, f"names what {under_new_names[key]} is in the lockfile, whose pins it takes. Run `chartbook lock inputs{there}`.",
                )
            )
            continue
        if entry is None:
            report.problems.append(
                FrozenProblem(key, None, f"is in [dependencies] and not in the lockfile. Run `chartbook lock inputs{there}`.")
            )
            continue
        listed = _dependency_entry(key, dependencies[key])
        if _declared_elsewhere(entry, listed):
            report.problems.append(
                FrozenProblem(
                    key,
                    None,
                    f"is pinned from {_describe_entry(entry)} and "
                    f"[dependencies] now says {_described_now(entry, listed)}. "
                    f"`chartbook lock inputs --update {key}{there}` follows it.",
                )
            )
        elif moved := _results_folder_moved(entry, dependencies[key].get("_resolved_path")):
            from chartbook.missing import _quoted  # here: that module reads this one

            report.problems.append(
                FrozenProblem(
                    key,
                    None,
                    f"is pinned from the folder {moved[0]} of its repository, and its path, "
                    f"{entry['location'].get('path')}, now names {moved[1]}. "
                    f"`chartbook lock inputs --update {_quoted(key)}{there}` follows it.",
                )
            )
        assets = locked.assets_of(key)
        mixed = mixed_said(entry, assets.values())
        if mixed:
            report.problems.append(FrozenProblem(key, None, f"{mixed}."))
        if locked.earlier:
            # Checked as this version would write it: what stays a pin then is one now
            stays = still_pinned(locked.earlier_of(key), entry, store, snapshots_in_store, dependencies[key].get("_resolved_path"))
            assets = {**assets, **stays}
            kept_earlier.update(stays)
        # One whose assets are all drawn anew by every build has none in the
        # lockfile: its entry names the snapshot they are read from
        if not assets and not names_a_snapshot(entry):
            report.problems.append(
                FrozenProblem(key, None, f"has nothing pinned. Run `chartbook lock inputs{there}`, and see what it says.", "nothing_pinned")
            )
        elif not assets and names_a_snapshot(entry):
            # Its entry is the whole of its pin: what is read of it is read
            # from a build of that commit, the one a read would take, so the store must have one
            commit = entry["location"]["commit"]
            taken = read_from(entry, snapshots_in_store(), dependencies[key].get("_resolved_path"))
            # Its snapshot holds what a lockfile always records (a dataframe, a model): the lockfile has lost
            # them, in a merge, say, and a read of one would find no pin
            lost = sorted(
                name for name, record in (taken[0].assets if taken else {}).items()
                if record.get("content_hash") and in_lockfile(record)
            )
            if lost:
                shown = ", ".join(f"{key}:{name}" for name in lost[:6]) + (f" and {len(lost) - 6} more" if len(lost) > 6 else "")
                report.problems.append(
                    FrozenProblem(
                        key, None,
                        f"is pinned to its snapshot at {commit[:7]}, and the lockfile has no record of {shown}, which "
                        f"that snapshot holds, so a read of it finds no pin: the lockfile has lost them (in a merge, "
                        f"say). Restore chartbook.lock from git, or `chartbook lock inputs --update {key}{there}` pins its newest snapshot whole.",
                        "nothing_pinned",
                    )
                )
            elif taken:
                report.by_entry += 1
            else:
                folder = dependencies[key].get("_resolved_path")
                make = make_said(entry["location"], folder)
                report.problems.append(
                    FrozenProblem(
                        key, None,
                        f"is pinned to its snapshot at {commit[:7]}, with none of its assets in the lockfile, "
                        f"and the store at {store} has no snapshot of it at that commit to read them from. "
                        f"{NOT_SYNCED_YET}. Otherwise build that commit yourself (`{make}` "
                        f"there), or `chartbook lock inputs --update {key}{there}` moves to a snapshot the store has.",
                    )
                )
        # A results pin from git needs no store of its own: what the store lacks of it is read from git at its commit
        from_git = (
            fill_results_from_git(project_dir, key, dependencies[key], entry, assets, store)
            if fetch and results_from_git(entry) else None
        )
        # Or, for a check (read_results), into a scratch store thrown away, with nothing fetched
        aside: Optional[Store] = None
        held_aside: set = set()
        companions_aside: set = set()
        if read_results and not fetch and results_pinned_at_a_commit(entry) and any(
            _lacks_bytes(store, record, pinned_pipeline(entry)) for record in assets.values()
        ):

            from chartbook.store import FolderStore

            aside_dir = tempfile.mkdtemp(prefix="chartbook-check-results-")
            aside = FolderStore(aside_dir)
            try:
                if results_from_path(entry):
                    from_git = fill_results_from_path(
                        project_dir, key, dependencies[key].get("_resolved_path"), entry, assets, aside
                    )
                else:
                    from_git = fill_results_from_git(project_dir, key, dependencies[key], entry, assets, aside, fetch=False)
                held_aside = {
                    asset_id for asset_id, record in assets.items()
                    if record.get("content_hash") and aside.has(record["content_hash"], pinned_pipeline(entry))
                }
                companions_aside = {
                    part["content_hash"] for record in assets.values() for _, part in record_companions(record)
                    if aside.has(part["content_hash"], pinned_pipeline(entry))
                }
            finally:
                shutil.rmtree(aside_dir, ignore_errors=True)
        # Pinned bytes the store does not have, nor the snapshot they are of: a
        # snapshot of yours of that commit may hold the same rows, and stand in for it
        stood = your_build(entry, assets, store, snapshots_in_store, dependencies[key].get("_resolved_path"))
        in_part: list = []  # its pins whose file the store has in part
        if stood is not None and stood.stands_in:
            report.stood_in[key] = stood
        elif stood is not None:
            report.problems.append(FrozenProblem(key, None, does_not_match(key, stood), "differs"))
        for asset_id in sorted(assets):
            content_hash = assets[asset_id].get("content_hash")
            if content_hash and not in_lockfile(assets[asset_id]) and from_a_snapshot(entry) and not store.has(content_hash, pinned_pipeline(entry)):
                # A record kept of an earlier lockfile, for a store that had its bytes and no snapshot
                # to read it from (still_pinned): here it is no pin, and is read as any asset the
                # lockfile does not hold. No rebuild gives a chart's bytes again
                report.passed_over += 1
                continue
            if content_hash and stood is not None:
                if stood.stands_in:
                    report.pins += 1  # met: by its bytes in the store, or by your build
                    continue
                met = stood.met.get(asset_id)
                if met is None or met.record is not None:
                    continue  # its bytes are not in the store: its dependency's one line says what your build makes of it
            if not content_hash and assets[asset_id].get("label"):
                report.problems.append(
                    FrozenProblem(
                        key,
                        asset_id,
                        f"is a label pinned without its bytes: "
                        f"{assets[asset_id].get('missing') or 'the store could not supply the version it names'}. "
                        f"{label_remedy(assets[asset_id].get('missing'), key, there)[0].upper()}"
                        f"{label_remedy(assets[asset_id].get('missing'), key, there)[1:]}.",
                        "not_built",
                    )
                )
            elif not content_hash and assets[asset_id].get("location", {}).get("kind") in ("table", "query"):
                # No build gives it a pin, so it stops only a project that reads it
                if tables_read is None:
                    tables_read = _tables_read(project_dir, root, locked, dependencies)
                if asset_id in tables_read:
                    report.problems.append(
                        FrozenProblem(
                            key, asset_id, f"is used in {_say.a_few(tables_read[asset_id], 5)}, and is a table or query in a source with no "
                            f"pinned copy. {to_pin_a_table(key, entry, there)}",
                            "not_built",
                        )
                    )
            elif not content_hash:
                # A git dependency is built in ChartBook's own clone, by `chartbook run`: there is no "there" of yours
                in_git = ((entry or {}).get("location") or {}).get("kind") == "git"
                report.problems.append(
                    FrozenProblem(
                        key, asset_id,
                        "was declared and not built when it was pinned. Where its repository has a build script, "
                        f"`chartbook run{there}` here builds it in a clean copy and pins it; otherwise it has only what its "
                        "repository commits, and its owner commits it (one kept in Git LFS is not fetched)."
                        if in_git else
                        f"was declared and not built when it was pinned. Build it there, declare it ready, and `chartbook lock inputs --update{there}`.",
                        "not_built",
                    )
                )
            elif aside is not None and not store.has(content_hash, pinned_pipeline(entry)):
                if asset_id in held_aside:
                    report.pins += 1  # read from git at its commit, as a check reads it
                    continue
                report.problems.append(FrozenProblem(key, asset_id, results_not_read_said(key, entry, dependencies[key], from_git, there)))
            elif not store.has(content_hash, pinned_pipeline(entry)) and results_from_git(entry) and not fetch:
                # Read from git and not from a store: no sync is waited for, and a check fetches nothing
                report.problems.append(
                    FrozenProblem(
                        key, asset_id,
                        f"is pinned at {content_hash[:19]}… from {strip_url_credentials(entry['location'].get('url') or key)} "
                        f"at {entry['location']['commit'][:7]} (mode = \"results\"), and is not in the store at {store}. "
                        f"`chartbook lock inputs{there}` fetches it from git at the pinned commit.",
                    )
                )
            elif not store.has(content_hash, pinned_pipeline(entry)) and results_from_git(entry):
                # Read from git and not from a store: no sync is waited for
                report.problems.append(
                    FrozenProblem(
                        key, asset_id,
                        f"is pinned at {content_hash[:19]}… from {strip_url_credentials(entry['location'].get('url') or key)} "
                        f"at {entry['location']['commit'][:7]}, and could not be read from there: {from_git or 'it was not put in the store'}. "
                        f"Where the repository cannot be reached, `chartbook lock inputs{there}` fetches it once it can; "
                        f"where it can and the lockfile was changed, `chartbook lock inputs --update {key}{there}` pins it again.",
                    )
                )
            elif not store.has(content_hash, pinned_pipeline(entry)):
                plain = False  # a pin from a snapshot, by its bytes: how to have it is said once, for its dependency
                # A file that the repository does not hold is built in ChartBook's copy of it, which a run does and a pin does not
                in_git = entry["location"].get("kind") == "git" and entry.get("mode") != "results"
                back = (
                    f"Where the store can be written, it is taken from the repository again, and built first if it has to be. Run `chartbook run{there}`."
                    if in_git and _has_a_build(project_dir) else
                    f"Where the store can be written, it is put back from the repository. Run `chartbook lock inputs{there}`."
                )
                if assets[asset_id].get("label"):
                    remedy = f"Its owner makes a snapshot that holds that version again. Then run `chartbook lock inputs --update {key}{there}`."
                elif entry.get("via") == "rev" and not entry.get("location", {}).get("url"):
                    remedy = back.replace("written,", "written and `[resolve] default_host` is set,")
                elif entry.get("via") == "rev" or (entry.get("mode") == "results" and not entry.get("snapshot")):
                    remedy = back
                elif entry.get("location", {}).get("commit"):
                    plain, remedy = True, ""
                else:
                    # The pin names no commit (a lockfile changed by hand,
                    # or from before every pin came from a snapshot)
                    remedy = f"Its owner makes a snapshot again. Then run `chartbook lock inputs --update {key}{there}`."
                shared = "" if plain else f" In a shared store, it may not have arrived yet: wait for its sync. {remedy}"
                report.problems.append(
                    FrozenProblem(
                        key, asset_id, f"is pinned at {content_hash[:19]}…, and is not {where_said(store)}.{shared}",
                        "not_in_store" if plain or in_git else "",
                    )
                )
            elif unsynced := _incomplete(store, assets[asset_id], pinned_pipeline(entry)):
                in_part.append(asset_id)
                report.problems.append(
                    FrozenProblem(key, asset_id, f"is pinned at {content_hash[:19]}…, and {unsynced}.")
                )
            else:
                report.pins += 1
        of_table: dict[str, list[CompanionGone]] = {}
        for gone in companions_gone(project_dir, entry, assets, store, snapshots_in_store, dependencies[key]):
            if gone.content_hash not in companions_aside:  # else read from git at its commit, as a check reads its table
                of_table.setdefault(gone.asset, []).append(gone)
        for asset_id, parts in of_table.items():
            warned = not any(gone.is_a_problem for gone in parts)
            (report.warnings if warned else report.problems).append(FrozenProblem(
                key, asset_id, f"{_gone_of_one_table(parts, store)}.", "display", tuple(gone.content_hash for gone in parts), warned,
            ))
        for asset_id, which, declared in _displays_no_snapshot_holds(project_dir, entry, assets, store, snapshots_in_store, dependencies[key].get("_resolved_path")):
            # A warning: a build that reads the table's data reads no display. A read of it (tables.path) fails, and says so
            report.warnings.append(
                FrozenProblem(
                    key, asset_id,
                    f"has its {which} file {declared}, which git tracks at {entry['location']['commit'][:7]}, in no snapshot "
                    f"of the store at {store} (a `store gc` removed the one that held it), so a read of that file "
                    f"(tables.path) fails; its data reads as before. `chartbook lock inputs{there}` puts it back from the repository.",
                    "display", is_a_warning=True,
                )
            )
        absent = [problem.asset for problem in report.problems if problem.dependency == key and problem.kind == "not_in_store"]
        if absent and entry["location"].get("kind") != "git":
            pinned = sum(1 for record in assets.values() if record.get("content_hash"))
            # `chartbook lock inputs --update` is a way on only where it would find a snapshot to move to
            folder = dependencies[key].get("_resolved_path")
            named_here = has_named(entry, snapshots_in_store(), folder)
            movable = one_to_move_to(entry, folder, store, snapshots_in_store)
            report.not_in_store[key] = not_in_store_said(key, entry, absent, pinned, store, movable, named_here, in_part, folder, there)
    for key in sorted(set(entries) - set(dependencies)):
        report.problems.append(
            FrozenProblem(key, None, f"is in the lockfile and no longer in [dependencies] of chartbook.toml. Run `chartbook lock inputs{there}`.")
        )
    if locked.read_as == EVERY_ASSET_SCHEMA:
        report.left_out, report.kept_earlier = _left_out(locked, set(kept_earlier)), len(kept_earlier)
    if note:
        report.noted, report.unrooted = note_this_machine(lock_path, locked, store)
    return report


def _tables_read(project_dir: Path, project: str, locked: Lock, dependencies: dict) -> dict[str, list[str]]:
    """The tables and queries in a source that have no pin and that this project names, each with the lines that do."""
    from chartbook.cited import lines_that_use

    unpinned = {
        asset_id for asset_id, record in locked.assets.items()
        if not record.get("content_hash") and (record.get("location") or {}).get("kind") in ("table", "query")
    }
    keys = {pipeline: entry["id"] for entry in locked.dependencies if (pipeline := pinned_pipeline(entry))}
    return lines_that_use(project_dir, project, unpinned, dependencies, keys)


def to_pin_a_table(key: str, entry: Optional[dict], there: str = "") -> str:
    """What gives a pin to a table or query in a source, which only a snapshot writes out as a file.

    A dependency declared with ``git`` is pinned from its repository
    whatever snapshots there are, so it has to be named by its ID first.
    """
    from chartbook.missing import _quoted  # here: that module reads this one

    location = (entry or {}).get("location") or {}
    by_id = ""
    if location.get("kind") == "git" and location.get("url") and not location.get("pipeline"):
        pipeline = pinned_pipeline(entry) or key
        line = f'"{key}" = {{}}' if pipeline == key else f'"{key}" = {{ id = "{pipeline}" }}'
        by_id = f" Name it by its ID in {MANIFEST_NAME}, `{line}`, so that it is read from its snapshots."
    return (
        f"Only a snapshot has one, from a DuckDB file: `chartbook snapshot` in that pipeline's folder makes it.{by_id} "
        f"Then `chartbook lock inputs --update {_quoted(key)}{there}` pins it."
    )


def _companion_away(store: Store, record: dict, which: str, part: dict, pipeline: Optional[str]) -> Optional[str]:
    """Whether the store cannot give a display file or preview that a record names: ``"gone"``, ``"in part"`` (there, and not of its size), or None where it can."""
    if not store.has(part["content_hash"], pipeline):
        return "gone"
    return "in part" if snapshot.not_whole(store, snapshot.companion_record(record, which, part) or {}, pipeline) else None


def _lacks_bytes(store: Store, record: dict, pipeline: Optional[str]) -> bool:
    """Whether the store lacks what a record pins: its object, or the display file or preview it names."""
    if not record.get("content_hash"):
        return False
    return not store.has(record["content_hash"], pipeline) or any(
        _companion_away(store, record, which, part, pipeline) for which, part in record_companions(record)
    )


@dataclass(frozen=True)
class CompanionGone:
    """A pinned table's display file or preview that the lockfile names and the store cannot give (:func:`companions_gone`).

    Attributes:
        asset: The table's asset ID.
        which: ``display`` or ``preview``.
        path: The file's path in its pipeline, as the lockfile has it.
        content_hash: Its hash, as the lockfile has it.
        in_part: Whether the store has it, and not of its size.
        remedy: What there is to do, in sentences with no full stop at the
            end: each command it names works here.
        is_a_problem: Whether ``chartbook lock inputs --check`` fails for
            it: the pinned file can still be recovered, or the pin itself
            is broken. Not where there is only a new drawing, made or to
            be made. Nothing else stops for it.
    """

    asset: str
    which: str
    path: str
    content_hash: str
    in_part: bool
    remedy: str
    is_a_problem: bool


def companions_gone(
    project_dir: Path, entry: Optional[dict], assets: dict, store: Store, snapshots_in_store, declared: Optional[dict] = None,
) -> list[CompanionGone]:
    """Of a dependency's pinned tables, each display file or preview the lockfile names by its hash that the store cannot give.

    A table whose own data the store does not have whole, with no build of
    yours in its place, is said for its data alone. No other file is ever
    given for one that is gone: a read of it (``tables.path``) stops, and
    what reads the table's data goes on.

    :param declared: The dependency's entry in the manifest, as
        :func:`chartbook.manifest.validate_dependencies` gives it.
    """
    from chartbook.run import in_its_folder

    there = in_its_folder(project_dir)
    declared = declared or {}
    folder = declared.get("_resolved_path")
    pipeline = pinned_pipeline(entry)
    wanted = [
        (asset_id, record, which, part, away)
        for asset_id, record in sorted(assets.items()) if record.get("content_hash")
        for which, part in record_companions(record) if (away := _companion_away(store, record, which, part, pipeline))
    ]
    if not wanted:
        return []
    every = snapshots_in_store() if from_a_snapshot(entry) else []
    yours = from_a_snapshot(entry) and not has_named(entry, every, folder) and bool(read_from(entry, every, folder))
    if not yours:
        wanted = [
            one for one in wanted if store.has(one[1]["content_hash"], pipeline) and not _incomplete(store, one[1], pipeline)
        ]
    if not wanted:
        return []
    in_git = _as_git_has_them(project_dir, entry, [part["path"] for _, _, _, part, _ in wanted], folder)
    newest = _taken_by_an_update(entry, declared, store, every) if from_a_snapshot(entry) else None
    if newest is not None and names_a_snapshot(entry) and newest.same_moment(entry["location"]["commit"], entry["snapshot"]):
        newest = None  # the one pinned: an update goes nowhere, and what its record says now is not what it said
    found = []
    for asset_id, record, which, part, away in wanted:
        # Whether git holds the very bytes pinned at the commit pinned; None where it cannot be asked here
        blob = None if in_git is None else in_git.get(part["path"], b"")
        in_lfs = blob is not None and _lfs_hash(blob) == part["content_hash"]
        held = None if blob is None else "sha256:" + hashlib.sha256(blob).hexdigest() == part["content_hash"]
        if from_a_snapshot(entry):
            theirs = (newest.assets.get(snapshot.local_name(record)) or {}) if newest is not None else {}
            moves = any(
                name == which and _companion_away(store, theirs, name, its, newest.pipeline) is None
                for name, its in record_companions(theirs)
            )
            remedy, problem = _said_of_a_snapshots(entry, folder, yours, held, moves, there), not yours and held is not False
        else:
            lacking = in_git is not None and part["path"] not in in_git
            remedy, problem = _said_of_a_repositorys(entry, folder, in_git is not None, held, in_lfs, lacking, there)
        found.append(CompanionGone(asset_id, which, part["path"], part["content_hash"], away == "in part", remedy, problem))
    return found


def _said_of_a_snapshots(entry: dict, folder, yours: bool, held: Optional[bool], moves: bool, there: str) -> str:
    """What to do about a display file of a snapshot's that the store cannot give (:func:`companions_gone`).

    :param yours: Whether your own build stands in for the snapshot pinned.
    :param held: Whether git holds the file at the commit pinned; None where the folder is not here to ask.
    :param moves: Whether an update would take a snapshot that has one.
    """
    from chartbook.missing import _quoted

    commit = entry["location"]["commit"][:7]
    update = f"`chartbook lock inputs --update {_quoted(entry['id'])}{there}`"
    sync = "If the store is in a synced folder, its sync may not have finished"
    if yours:
        return f"{sync}. Otherwise " + (
            f"{update} pins the one the store has, of your own build of {commit}" if moves
            else f"your own build of {commit}, read in the place of the snapshot pinned, has none"
        )
    ways = []
    if held:
        # Never --as-is: what git ignores there may be of a later build, which that flag takes for this commit's
        ways.append(f"`chartbook snapshot` in {folder}, with {commit} checked out, puts it back")
    if moves:
        ways.append(f"{update} moves to the newest snapshot, which has its own")
    if not ways:
        ways.append(
            f"only its owner can give it: `chartbook snapshot` at {commit} puts it back where their folder still has the file"
            if held is None else
            "only its owner can give it, since git does not hold it: a new build and `chartbook snapshot` there, and "
            f"then {update} here, pin the one that build draws"
        )
    return f"{sync}. Otherwise {', or '.join(ways)}"


def _said_of_a_repositorys(entry: dict, folder, asked: bool, held: Optional[bool], in_lfs: bool, lacking: bool, there: str) -> tuple[str, bool]:
    """What to do about a display file pinned from git that the store cannot give, and whether a check fails for it (:func:`companions_gone`).

    :param asked: Whether git here has the commit pinned.
    :param held: Whether it holds the file there, with the bytes pinned.
    :param in_lfs: Whether what it holds is the file's Git LFS pointer.
    :param lacking: Whether it has no file there at all, as where its owner has git ignore what a build draws.
    """
    from chartbook.missing import _quoted

    commit = entry["location"]["commit"][:7]
    update = f"`chartbook lock inputs --update {_quoted(entry['id'])}{there}`"
    if held:
        return f"`chartbook lock inputs{there}` puts it back from git, at {commit}", True
    if results_from_path(entry):
        if folder is None or not Path(folder).is_dir():
            return f"`chartbook lock inputs{there}` puts it back once {folder or 'its folder'} is on this machine", True
        if not asked:
            return f"Git in {folder} no longer has {commit}: {update} pins the commit it is at", True
        if in_lfs:
            return f"It is kept in Git LFS: `git lfs pull` in {folder}, with {commit} checked out, and then `chartbook lock inputs{there}`, put it back", True
    elif not asked:
        return f"`chartbook lock inputs{there}`, where it can reach the repository, puts it back if git holds it at {commit}", True
    if entry.get("mode") == "results" and lacking:
        # No build is made with this mode: the file was in a snapshot of the commit, which is how the pin has its hash
        return (
            f"Git has no such file at {commit}, so it was pinned from a snapshot that this store does not have. "
            f"If the store is in a synced folder, its sync may not have finished. Otherwise {update} pins the table with the file of a "
            "snapshot that is here, or without one"
        ), False
    if entry.get("mode") == "results":
        return f"Git holds another file at {commit}, so chartbook.lock was changed by hand, or merged from two: {update} pins it again", True
    return (
        f"Git does not hold it at {commit}: a build of ChartBook's own copy drew it, and a build may draw another each time. "
        f"{update}, and then `chartbook run{there}`, pin the one drawn here"
    ), False


def companion_gone_said(gone: CompanionGone, store: Store) -> str:
    """What is wrong with a display file or preview the store cannot give, and what to do, with no full stop."""
    file = f"its {gone.which} file {gone.path} (pinned at {gone.content_hash[:19]}…)"
    lead = f"the store at {store} has {file} in part" if gone.in_part else f"the store at {store} does not have {file}"
    return f"{lead}. {gone.remedy}"


def displays_said(gone: Iterable[tuple[str, str]], of: str = "") -> list[str]:
    """The warning of display files and previews that the store cannot give, each ``(asset ID, what is said of it)``, in lines: each once, and then what does not stop.

    :param of: The pipeline whose pins they are, where the output is of several.
    """
    lines = [f"{f'{of}: ' if of else ''}warning: {asset}: {said.rstrip('.')}." for asset, said in gone]
    one = len(lines) == 1
    return lines + [
        f"  The data of {'this table' if one else 'these tables'} is read as before. Only a read of {'that file' if one else 'such a file'} (tables.path) stops."
    ] if lines else []


def _taken_by_an_update(entry: dict, declared: dict, store: Store, every: list) -> Optional["snapshot.Snapshot"]:
    """The snapshot ``chartbook lock inputs --update`` would take of a dependency now; None where there is none, or that cannot be told here."""
    from chartbook.multi_store import refuse_a_missing_catalog

    try:
        refuse_a_missing_catalog(store)
        if declared.get("_resolved_path"):
            return snapshot.newest_for(declared["_resolved_path"], store)[0]
        if not declared.get("_store") or declared.get("rev"):
            return None
        location = entry.get("location") or {}
        named = bool(declared.get("_repository"))
        first = declared.get("first_commit")
        newest, _, _ = _newest_in_store(
            declared["_store"], declared.get("commit"), store,
            None if first else declared["_repository"] if named else location.get("repository"),
            found=every, first_commit=first or (None if named else location.get("first_commit")),
            named=named, first_commit_declared=bool(first), quiet=True,
        )
        return newest
    except (snapshot.SnapshotError, StoreError, OSError, ValueError):
        return None


def _see_to_companions(
    project_dir: Path, dependencies: dict, only: Optional[Iterable[str]], before: Lock, after: Lock,
    store: Store, snapshots_in_store, report: PinReport,
) -> None:
    """Say of each dependency a pin looked at what became of its tables' display files and previews.

    Drawn again upstream with the same data, and moved to by an update
    (``redrawn``); or named by the lockfile and missing from the
    store (``display_away``), which is no problem of the pin's.
    """
    of_table = {event.asset: at for at, event in enumerate(report.events) if event.asset is not None}
    for entry in after.dependencies:
        key = entry.get("id")
        if key not in dependencies or (only is not None and key not in only):
            continue
        assets = after.assets_of(key)
        for asset_id, record in assets.items():
            had = before.assets.get(asset_id) or {}
            at = of_table.get(asset_id)
            if at is None or report.events[at].status != "kept" or had.get("content_hash") != record.get("content_hash"):
                continue
            was, now = dict(record_companions(had)), dict(record_companions(record))
            changed = [
                (which, was[which]["content_hash"], (now.get(which) or {}).get("content_hash"))
                for which in was if (now.get(which) or {}).get("content_hash") != was[which]["content_hash"]
            ]
            if changed:
                said = "; ".join(
                    f"its {which} file, {old[:19]}… -> {new[:19]}…" if new else f"its {which} file is not in what this moved to"
                    for which, old, new in changed
                )
                report.events[at] = PinEvent("redrawn", key, asset_id, old=changed[0][1], new=changed[0][2], detail=said)
        of_asset: dict[str, list[CompanionGone]] = {}
        for gone in companions_gone(project_dir, entry, assets, store, snapshots_in_store, dependencies[key]):
            of_asset.setdefault(gone.asset, []).append(gone)
        for asset_id, parts in of_asset.items():
            detail = _gone_of_one_table(parts, store)
            back = [
                gone.which for gone in parts
                if _restoring_gives(project_dir, key, asset_id, gone, before, store, snapshots_in_store, dependencies[key].get("_resolved_path"))
            ]
            if back:
                one = len(back) == 1
                detail += (
                    f".\n  The {' and '.join(back)} file{'' if one else 's'} pinned before {'is' if one else 'are'} still in the store: "
                    f"restoring {LOCK_FILE} from git goes back to {'it' if one else 'them'}"
                )
            report.events.append(PinEvent(
                "display_away", key, asset_id, old=" ".join(gone.content_hash for gone in parts), detail=detail,
            ))


def _restoring_gives(
    project_dir: Path, key: str, asset_id: str, gone: CompanionGone, before: Lock, store: Store, snapshots_in_store, folder,
) -> bool:
    """Whether the lockfile before this pin named another display file (or preview) of the table, which can be read now, and git has that lockfile's pin.

    So an update left a file that reads for one that is missing. Of the last
    commit's lockfile, which is what restoring it gives.
    """

    def named(locked: Optional[Lock]) -> Optional[tuple[str, str]]:
        """What a lockfile pins of the table, its data and this file, where the store gives both."""
        record = (locked.assets.get(asset_id) if locked is not None else None) or {}
        entry = next((one for one in locked.dependencies if one.get("id") == key), None) if record else None
        if entry is None or not record.get("content_hash"):
            return None
        pipeline = pinned_pipeline(entry)
        if not store.has(record["content_hash"], pipeline) or _incomplete(store, record, pipeline):
            return None
        parts = [dict(record_companions(record)).get(gone.which)]
        if not list(record_companions(record)):  # of ChartBook 0.8.0 or earlier: read from a snapshot of its commit
            parts = [held.get(gone.which) for _, held in drawn_at_the_pin(entry, record, snapshots_in_store(), store, folder)]
        for part in parts:
            if isinstance(part, dict) and isinstance(part.get("content_hash"), str) and _companion_away(store, record, gone.which, part, pipeline) is None:
                return record["content_hash"], part["content_hash"]
        return None

    was = named(before)
    if was is None or was[1] == gone.content_hash:
        return False
    try:
        return named(_lock_from_text(snapshot._git(project_dir, "show", f"HEAD:./{LOCK_FILE}"))) == was
    except (LockError, snapshot.SnapshotError, GitError, OSError, ValueError):
        return False


def _gone_of_one_table(parts: list[CompanionGone], store: Store) -> str:
    """What is said of a table whose display file, preview or both the store cannot give: once, with the first said whole and the other named."""
    also = "".join(f". Its {gone.which} file {gone.path} is missing too" for gone in parts[1:])
    return f"{companion_gone_said(parts[0], store)}{also}"


def _displays_no_snapshot_holds(
    project_dir: Path, entry: Optional[dict], assets: dict, store: Store, snapshots_in_store, folder: Optional[Union[str, Path]] = None,
) -> list[tuple[str, str, str]]:
    """Of a ``git`` dependency's pinned structured tables, each display file or preview that git tracks at the commit pinned and no snapshot of that commit holds: ``(asset ID, which, its path)``.

    For a lockfile that does not name the file by its hash, as one of
    ChartBook 0.8.0 or earlier does not: one that does is asked for by it
    (:func:`companions_gone`). Such a display is read from a snapshot of the
    commit pinned, its owner's or
    one a pin made (:func:`chartbook.resolve.pinned_companion`); one git
    ignores is in none, and is never said. Whether git tracks it is asked of
    the repository's clone in the git cache, offline: where the clone lacks
    the commit nothing is said.
    """
    location = entry.get("location") if isinstance(entry, dict) and isinstance(entry.get("location"), dict) else {}
    commit, url = location.get("commit"), location.get("url")
    if location.get("kind") != "git" or entry.get("snapshot") or not isinstance(commit, str) or not isinstance(url, str):
        return []
    wanted = []
    for asset_id, record in sorted(assets.items()):
        where = record.get("location") if isinstance(record.get("location"), dict) else {}
        name = (record.get("ref") or {}).get("name")
        if where.get("kind") != "table_bundle" or not record.get("content_hash") or not isinstance(name, str):
            continue
        for which, field_name in (("display", "display_path"), ("preview", "preview_path")):
            if which in record:
                continue  # named by its hash
            if isinstance(where.get(field_name), str) and snapshot.safe_relative(where[field_name]) is not None:
                wanted.append((asset_id, name, record["content_hash"], which, where[field_name]))
    if not wanted:
        return []
    pipeline = pinned_pipeline(entry, folder)
    candidates = list(read_from(entry, snapshots_in_store(), folder))
    for path in store.pinned_snapshot_files():
        try:
            taken = snapshot.read(path)
        except snapshot.SnapshotError:
            continue
        if taken.pipeline == pipeline and taken.commit == commit:
            candidates.append(taken)

    def held(name: str, content_hash: str, which: str) -> bool:
        for taken in candidates:
            record = taken.assets.get(f"table/{name}") or {}
            part = record.get(which)
            if record.get("content_hash") == content_hash and isinstance(part, dict) and isinstance(part.get("content_hash"), str):
                with contextlib.suppress(StoreError, ValueError, TypeError):
                    if store.has(part["content_hash"], taken.pipeline):
                        return True
        return False

    unheld = [(asset_id, which, declared) for asset_id, name, content_hash, which, declared in wanted if not held(name, content_hash, which)]
    return sorted(_tracked_at_the_pin(project_dir, entry, unheld) or ()) if unheld else []


def _tracked_at_the_pin(project_dir: Path, entry: dict, files: list[tuple[str, str, str]]) -> Optional[set[tuple[str, str, str]]]:
    """Of files of a ``git`` dependency, each ``(asset ID, which, its path)``, those git holds at the commit pinned; None where the clone here cannot say.

    One kept in Git LFS is in no snapshot a pin makes, and no pin puts it
    back: left out.
    """
    blobs = _as_git_has_them(project_dir, entry, [declared for _, _, declared in files])
    if blobs is None:
        return None
    return {(asset_id, which, declared) for asset_id, which, declared in files if declared in blobs and not blobs[declared].startswith(hashing.LFS_POINTER)}


def _as_git_has_them(project_dir: Path, entry: dict, files: Iterable[str], folder: Optional[Union[str, Path]] = None) -> Optional[dict[str, bytes]]:
    """Files of a pinned dependency, by their declared paths, each as git has it at the commit pinned: the bytes, and not that a path is tracked there.

    Asked offline: of the repository's clone in the git cache for a ``git``
    dependency, and of the repository *folder* is in for a ``path`` one. A
    file git does not hold is left out. None where git here cannot say: no
    clone, no such folder, or no such commit in it. One kept in Git LFS is
    its pointer, unless *folder* has the file it stands for.
    """
    from chartbook.gitcache import read_blobs_in_repo, tree_entries_in_repo

    location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
    commit, url = location.get("commit"), location.get("url")
    plain = {declared: path for declared in files if (path := snapshot.safe_relative(declared)) is not None}
    if not isinstance(commit, str) or not commit:
        return None
    try:
        if location.get("kind") == "git" and isinstance(url, str):
            git_cache = default_git_cache()
            repository = local_url(url, project_dir)
            if not _has_commit(git_cache, repository, commit):
                return None
            prefix = (location.get("subdirectory") or "").strip("/")
            at = {declared: f"{prefix}/{path}" if prefix else path for declared, path in plain.items()}
            entries = git_cache.tree_entries(repository, commit)
            blobs = git_cache.read_blobs(repository, commit, sorted(set(at.values()) & set(entries)), entries=entries)
        elif location.get("kind") == "path" and folder is not None and Path(folder).is_dir():
            code = snapshot.code_of(folder)
            if not _has_commit_in(code.top, commit):
                return None
            at, subdirectory = plain, location.get("subdirectory", code.subdirectory)
            entries = tree_entries_in_repo(code.top, commit, subdirectory)
            blobs = _with_lfs_files(read_blobs_in_repo(
                code.top, commit, sorted(set(at.values()) & set(entries)), subdirectory=subdirectory, entries=entries,
            ), Path(folder))
        else:
            return None
    except (snapshot.SnapshotError, GitError, OSError, ValueError):
        return None
    return {declared: blobs[path] for declared, path in at.items() if path in blobs}


def _lfs_hash(blob: bytes) -> Optional[str]:
    """The hash of the file a Git LFS pointer stands for; None for what is no pointer."""
    named = re.search(rb"^oid sha256:([0-9a-f]{64})\s*$", blob, re.MULTILINE) if blob.startswith(hashing.LFS_POINTER) else None
    return f"sha256:{named.group(1).decode()}" if named else None


def results_from_git(entry: Optional[dict]) -> bool:
    """Whether a dependency is pinned in ``mode = "results"`` from its repository at a commit: what it pins is read from git, never built."""
    location = entry.get("location") if isinstance(entry, dict) and isinstance(entry.get("location"), dict) else {}
    return (
        isinstance(entry, dict) and entry.get("mode") == "results" and not entry.get("snapshot")
        and location.get("kind") == "git" and bool(location.get("commit"))
    )


def _source_moved(was: Optional[dict], now: Optional[dict]) -> bool:
    """Whether a dependency's lockfile entry *was* names another source than *now*: another repository, or another folder of it.

    A ``git`` one by its address; a ``path`` one by its folder in its
    repository (the subdirectory, none at the top), not by how ``path`` is
    written, which ``../a`` and ``../a/`` write two ways.
    """
    before = (was or {}).get("location") if isinstance((was or {}).get("location"), dict) else None
    after = (now or {}).get("location") if isinstance((now or {}).get("location"), dict) else None
    if not before or not after:
        return False
    if before.get("kind") != after.get("kind"):
        return True
    if after.get("kind") == "path":
        return (before.get("subdirectory") or "").strip("/") != (after.get("subdirectory") or "").strip("/")
    return bool(before.get("url") and after.get("url") and before.get("url") != after.get("url"))


def _results_folder_moved(was: Optional[dict], resolved: Optional[Union[str, Path]]) -> Optional[tuple[str, str]]:
    """Where a results pin of a ``path`` now is in its repository, when its ``path`` names another folder than the one pinned.

    Such a pin records its folder in the repository (``subdirectory``),
    which no manifest writes, so :func:`_declared_elsewhere` cannot tell
    it: ``../dep`` names another folder once the pipeline that cites it
    has moved. The folder pinned and the folder now, each relative to the
    repository's top ("the top" for the top itself); None when it is the
    folder pinned, or git cannot say.
    """
    if not results_from_path(was) or not resolved or not Path(resolved).is_dir():
        return None
    try:
        now = (snapshot.code_of(Path(resolved)).subdirectory or "").strip("/")
    except (snapshot.SnapshotError, GitError, OSError, ValueError):
        return None
    before = (was["location"].get("subdirectory") or "").strip("/")
    return None if before == now else (before or "the top", now or "the top")


def results_from_path(entry: Optional[dict]) -> bool:
    """Whether a dependency is pinned in ``mode = "results"`` from a folder's git at a commit: what it pins is read from git, never built."""
    location = entry.get("location") if isinstance(entry, dict) and isinstance(entry.get("location"), dict) else {}
    return (
        isinstance(entry, dict) and entry.get("mode") == "results" and not entry.get("snapshot")
        and location.get("kind") == "path" and bool(location.get("commit"))
    )


def results_not_read_said(key: str, entry: dict, declared: dict, why: Optional[str], there: str = "") -> str:
    """Why a ``mode = "results"`` pin could not be read from git on this machine at its commit, and what gets it; no store or build is asked for."""
    from chartbook.missing import _quoted

    location = entry.get("location") or {}
    commit = str(location.get("commit") or "")[:7]
    if results_from_path(entry):
        folder = declared.get("_resolved_path") or location.get("path")
        if why == COMMIT_NOT_HERE:
            return (
                f"is pinned from {folder} at {commit} (mode = \"results\"), and git there does not have that commit. "
                f"`git -C {_quoted(str(folder), batch=False)} fetch` gets it, or `chartbook lock inputs --update {key}{there}` pins the commit it is at."
            )
        return (
            f"is pinned from {folder} at {commit} (mode = \"results\"), and could not be read from git there: {why}. "
            f"`chartbook lock inputs --update {key}{there}` pins it again from what is committed."
        )
    shown = strip_url_credentials(location.get("url") or key)
    if why == COMMIT_NOT_HERE:
        return (
            f"is pinned from {shown} at {commit} (mode = \"results\"), and ChartBook's clone of it on this machine does "
            f"not have that commit; a check fetches nothing. `chartbook lock inputs{there}` fetches it, and moves no pin."
        )
    return (
        f"is pinned from {shown} at {commit} (mode = \"results\"), and could not be read from git there: {why}. "
        f"`chartbook lock inputs --update {key}{there}` pins it again."
    )


def results_pinned_at_a_commit(entry: Optional[dict]) -> bool:
    """Whether a ``mode = "results"`` pin is read from git at its commit, a repository's (:func:`results_from_git`) or a folder's (:func:`results_from_path`)."""
    return results_from_git(entry) or results_from_path(entry)


#: What :func:`fill_results_from_git` and :func:`fill_results_from_path` give where git on this machine lacks the commit pinned
COMMIT_NOT_HERE = "git on this machine does not have the commit pinned"


def _has_commit_in(top: Union[str, Path], commit: str) -> bool:
    """Whether the git repository at *top* has a commit, asked without fetching. Only a full commit hash reaches git."""
    from chartbook.gitcache import _FULL_COMMIT

    if not isinstance(commit, str) or not _FULL_COMMIT.match(commit):
        return False
    environment = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARIABLES}
    try:
        result = subprocess.run(
            [*_GIT, "-C", str(top), "cat-file", "-e", f"{commit}^{{commit}}"],
            capture_output=True, text=True, timeout=60, env={**environment, "GIT_OPTIONAL_LOCKS": "0"},
            encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return result.returncode == 0


def _results_put(
    key: str, entry: dict, assets: dict[str, dict], missing: list, store: Store, report: "PinReport", later: "_PutLater"
) -> Optional[str]:
    """After a ``mode = "results"`` pin was read from git into *later*: None where the store has every record now; else why not."""
    pipeline = pinned_pipeline(entry)
    for event in report.events:
        if event.status in ("unfetched", "unreachable"):
            return event.detail or event.status
    still = [asset_id for asset_id in missing if not store.has(assets[asset_id]["content_hash"], pipeline)]
    if not still:
        for asset_id in missing:
            for which, part in record_companions(assets[asset_id]):
                if not store.has(part["content_hash"], pipeline):
                    return f"the {which} file of {asset_id} at that commit is not the one the lockfile pins"
        return None
    said = {event.asset: event for event in report.events if event.asset in still and event.status in ("lost", "not_built", "let_go", "outside")}
    first = still[0]
    if first in said and said[first].status == "lost":
        return f"{first} at that commit is not what the lockfile pins: the lockfile, or the repository's history, was changed"
    if first in said and said[first].detail:
        return f"{first}: {said[first].detail}"
    return f"{first} could not be read from it"


def fill_results_from_path(
    project_dir: Union[str, Path],
    key: str,
    folder: Optional[Union[str, Path]],
    entry: dict,
    assets: dict[str, dict],
    store: Store,
) -> Optional[str]:
    """As :func:`fill_results_from_git`, for a ``path`` dependency in ``mode = "results"``: read from the folder's git at the commit pinned.

    Nothing is fetched: where the folder's repository lacks the commit,
    :data:`COMMIT_NOT_HERE` is given.
    """
    from chartbook.gitcache import read_blobs_in_repo, tree_entries_in_repo

    if not results_from_path(entry):
        return None
    pipeline = pinned_pipeline(entry)
    missing = sorted(asset_id for asset_id, record in assets.items() if _lacks_bytes(store, record, pipeline))
    if not missing:
        return None
    if folder is None or not Path(folder).is_dir():
        return f"its folder, {folder}, is not on this machine"
    commit = entry["location"]["commit"]
    try:
        code = snapshot.code_of(Path(folder))
    except (snapshot.SnapshotError, GitError, ValueError, OSError) as error:
        return f"{folder} is not a git checkout that can be read ({error})"
    if not _has_commit_in(code.top, commit):
        return COMMIT_NOT_HERE
    project_dir = Path(project_dir).resolve()
    report = PinReport(lockfile=project_dir / LOCK_FILE)
    report.pipelines[key] = pipeline
    later = store if isinstance(store, _PutLater) else _PutLater(store)
    subdirectory = entry["location"].get("subdirectory", code.subdirectory)
    try:
        with tempfile.TemporaryDirectory(prefix="chartbook-results-") as staging:
            pin_entries = tree_entries_in_repo(code.top, commit, subdirectory)
            _, merged, blobs, outside = _read_claims_from_tree(
                pin_entries,
                lambda paths: _with_lfs_files(read_blobs_in_repo(code.top, commit, paths, subdirectory=subdirectory, entries=pin_entries), Path(folder)),
                f"{folder}@{commit[:7]}",
            )
            records = _pin_claims_from_tree(key, merged, blobs, outside, dict(assets), False, later, report, Path(staging))
            after = Lock(root="", dependencies=[entry], assets={asset_id: records.get(asset_id, record) for asset_id, record in assets.items()})
            later.put_held(after, report)
    except (GitError, StoreError, OSError, ValueError) as error:
        return str(error).rstrip(".")
    return _results_put(key, entry, assets, missing, store, report, later)


def fill_results_from_git(
    project_dir: Union[str, Path],
    key: str,
    declared: dict,
    entry: dict,
    assets: dict[str, dict],
    store: Store,
    git_cache: Optional[GitCache] = None,
    fetch: bool = True,
) -> Optional[str]:
    """Put in the store what a ``mode = "results"`` dependency pins and the store lacks, read from git at the commit pinned; why not, where it could not be.

    Such a dependency needs no build, no store and no credentials of its
    own: its claims and tables are its committed files. On a machine whose
    store has never held them (a fresh clone with its lockfile), they are
    read from the repository's clone in the git cache, at the commit the
    lockfile names, as ``chartbook lock inputs`` reads them (fetched once where the
    clone lacks that commit; offline once it has it), hashed, and put only
    where the hash is the lockfile's. No pin moves and the lockfile is not
    written: ``run --frozen`` takes this, as ``chartbook lock inputs --check`` and a read do.

    :param declared: The dependency as ``[dependencies]`` declares it, validated.
    :param entry: Its entry in the lockfile.
    :param assets: Its records in the lockfile, by asset ID.
    :returns: None where every record with a hash is in the store now; else why one is not.
    """
    import tempfile

    if not results_from_git(entry):
        return None
    pipeline = pinned_pipeline(entry)
    missing = sorted(asset_id for asset_id, record in assets.items() if _lacks_bytes(store, record, pipeline))
    if not missing:
        return None
    if declared.get("git") is None:
        declared = {**declared, "git": entry["location"].get("url")}
    project_dir = Path(project_dir).resolve()
    if git_cache is None:
        git_cache = default_git_cache()
    if not fetch and not _has_commit(
        git_cache, local_url(entry["location"].get("url") or declared["git"], project_dir), entry["location"]["commit"]
    ):
        return COMMIT_NOT_HERE  # a check fetches nothing
    report = PinReport(lockfile=project_dir / LOCK_FILE)
    report.pipelines[key] = pipeline
    later = store if isinstance(store, _PutLater) else _PutLater(store)
    try:
        with tempfile.TemporaryDirectory(prefix="chartbook-results-") as staging:
            records, _ = _sync_results_only_git(
                key, declared, entry, _dependency_entry(key, declared), dict(assets), False, project_dir,
                git_cache if git_cache is not None else default_git_cache(), later, report, Path(staging),
            )
            after = Lock(root="", dependencies=[entry], assets={asset_id: records.get(asset_id, record) for asset_id, record in assets.items()})
            later.put_held(after, report)
    except (GitError, StoreError, OSError, ValueError) as error:
        return str(error).rstrip(".")
    return _results_put(key, entry, assets, missing, store, report, later)


def _declared_elsewhere(was: dict, now: dict) -> bool:
    """Whether a dependency's place or mode in the manifest is not the one that was locked.

    The commit a ``git`` dependency resolved to is not part of where the
    manifest says it is, so it is left out of the comparison. Toggling
    ``mode = "results"`` on or off always counts as a change.
    """
    if was.get("mode") != now.get("mode"):
        return True

    # A dependency named by its ID is the same dependency whether it was
    # pinned from the store or, with no snapshot there, from its repository
    # on the default host
    kinds = {was.get("location", {}).get("kind"), now.get("location", {}).get("kind")}
    if kinds == {"store", "git"} and was["location"].get("pipeline") and now["location"].get("pipeline"):

        def by_id(location: dict) -> tuple:
            return (
                location.get("pipeline"),
                location.get("at") or location.get("rev"),
                repository_key(location.get("repository")),
            )

        return by_id(was["location"]) != by_id(now["location"])

    # A dependency named by its ID records the repository its snapshot came
    # from; that is where the manifest says it is only when it names one.
    # Its first commit the manifest never names.
    named = "repository" in now.get("location", {}) and bool(was.get("location", {}).get("commit"))

    def declared(entry: dict) -> dict:
        # A results pin of a folder below its repository's top records that folder (`subdirectory`), which no
        # manifest writes: a folder that moved in its repository is told by _source_moved, not here
        location = {
            k: v for k, v in entry.get("location", {}).items()
            if k not in ("commit", "first_commit", "subdirectory") and (named or k != "repository")
        }
        if "repository" in location:
            location["repository"] = repository_key(location["repository"])
        # One folder or address however it is written: ../a, ../a/ and ./../a; a URL with .git or
        # a final slash
        if isinstance(location.get("path"), str):
            location["path"] = _one_spelling(location["path"])
        if isinstance(location.get("url"), str):
            # A host's address as its key; a local one only as one spelling: /srv/r.git and /srv/r are two folders
            location["url"] = repository_key(location["url"]) or _one_spelling(location["url"])
        location.pop("at", None)
        return location

    return declared(was) != declared(now) or not _one_commit(
        was.get("location", {}).get("at"), now.get("location", {}).get("at")
    )


def _one_spelling(path: str) -> str:
    """A folder or a local address as one spelling: ``../a/`` and ``./../a`` are ``../a``."""

    head, rest = ("file://", path[len("file://"):]) if path.startswith("file://") else ("", path)
    if not rest:
        return path
    # A start of exactly two slashes is a network share (//server/share), as posixpath keeps it
    root = "//" if rest.startswith("//") and not rest.startswith("///") else "/" if rest.startswith("/") else ""
    # Empty parts and "." go; ".." stays, as it reads the disk (a link above it)
    kept = [part for part in rest.split("/") if part not in ("", ".")]
    return head + (root + "/".join(kept) if root or kept else ".")


def _one_commit(was: Optional[str], now: Optional[str]) -> bool:
    """Whether two commits a manifest gives are one: the same, or one the other's start, as git takes a short hash."""
    if was == now:
        return True
    if not isinstance(was, str) or not isinstance(now, str) or min(len(was), len(now)) < 7:
        return False
    was, now = was.lower(), now.lower()
    return was.startswith(now) or now.startswith(was)


def _where(record: dict) -> str:
    """Where an asset's record says it is: its path, or its table or query in a source."""
    location = record.get("location") or {}
    if location.get("kind") == "table":
        return f"table {location.get('identifier')} in source {location.get('source')!r}"
    if location.get("kind") == "query":
        return f"query in source {location.get('source')!r}"
    return str(location.get("path"))


def by_its_id(key: str, pinned: Optional[dict], found: Callable[[], list]) -> str:
    """The ``[dependencies]`` line that names a ``path`` dependency by its ID instead, for a message.

    The ID is the one its pinned snapshot carries, when the lockfile names
    a snapshot that *found* (the store's snapshots) has; otherwise a key
    with a scope is taken for the ID, and one without is given a place for it.

    :param pinned: The dependency's entry in the lockfile, if it has one.
    """
    location = (pinned or {}).get("location", {})
    pipeline_id = None
    if location.get("commit") and (pinned or {}).get("snapshot"):
        try:
            pipeline_id = next(
                (t.pipeline for t in found() if t.same_moment(location["commit"], pinned["snapshot"])), None
            )
        except (StoreError, snapshot.SnapshotError, OSError, ValueError):
            pipeline_id = None  # a store that is away or cannot be read: the key is said instead
    if pipeline_id is None and "/" not in key:
        return f'"{key}" = {{ id = "<its ID>" }}'
    if pipeline_id is None or pipeline_id == key:
        return f'"{key}" = {{}}'
    return f'"{key}" = {{ id = "{pipeline_id}" }}'


def name_it_by_its_id(key: str, pinned: Optional[dict], found: Callable[[], list]) -> str:
    """What to say of a ``path`` dependency whose folder is not on this machine: how to name it so that it is read from the store."""
    return (
        f"A pipeline in another repository is named by its ID, and read from a store this machine "
        f"shares with the one it is on: {by_its_id(key, pinned, found)} in [dependencies]"
    )


def _describe(location: dict) -> str:
    """Where a dependency is, in a few words, for a message."""
    if location.get("kind") == "store":
        at = f" at {location['at']}" if location.get("at") else ""
        at += f" at {location['rev']}" if location.get("rev") else ""
        made_in = f", made in {location['repository']}" if location.get("repository") else ""
        return f"{location.get('pipeline')}{at}, from the store{made_in}"
    if location.get("kind") == "git":
        rev = f" at {location['rev']}" if location.get("rev") else ""
        if not location.get("url"):
            return f"{location.get('pipeline')}{rev}, from its repository"
        return f"{location['url']}{rev}"
    return str(location.get("path"))


def _describe_entry(entry: dict) -> str:
    """Where a dependency is, and its mode if ``mode = "results"``."""
    base = _describe(entry.get("location", {}))
    if entry.get("mode") == "results":
        return f'{base} (mode = "results")'
    return base


def _described_now(was: Optional[dict], listed: dict) -> str:
    """:func:`_describe_entry` of a dependency as the manifest lists it now, and what was taken out of it since it was pinned: with the ``commit`` gone, both read ``acme/rates, from the store``."""
    before, now = (((entry or {}).get("location") or {}) for entry in (was, listed))
    gone = [] if now.get("at") or now.get("rev") else [f"`{name}`" for key, name in (("at", "commit"), ("rev", "rev")) if before.get(key)]
    if (was or {}).get("mode") and not listed.get("mode"):
        gone.append("`mode`")
    return _describe_entry(listed) + (f" (its {' and its '.join(gone)} {'was' if len(gone) == 1 else 'were'} taken out)" if gone else "")


def _fetch(
    key: str,
    entry: dict,
    was: Optional[dict],
    listed: dict,
    may_move: bool,
    project_dir: Path,
    git_cache: GitCache,
    report: PinReport,
) -> tuple[Optional[Path], dict, Optional[str]]:
    """Get a ``git`` dependency's files onto this disk, at the commit to pin.

    A dependency that has a commit in the lockfile is pinned at that commit,
    whatever its branch has done since: ``pin`` never moves a pin. An update,
    or a dependency with no commit yet, asks the repository what its ``rev``
    means now.

    :param was: The dependency's entry in the lockfile, if it has one.
    :param listed: Its entry as the manifest has it now.
    :returns: The directory its files are in, or None if they could not be
        got; the entry the lockfile should list; and, if they could not be
        got, why.
    """
    url = local_url(entry["git"], project_dir)
    shown = strip_url_credentials(entry["git"])
    rev = entry.get("rev")
    locked_commit = (was or {}).get("location", {}).get("commit")

    try:
        if locked_commit and not may_move:
            if _declared_elsewhere(was, listed):
                # The manifest names another repository or revision now.
                # Following it would move the pins, which is an update's job.
                report.events.append(
                    PinEvent("relocated", key, detail=_described_now(was, listed))
                )
            was_loc = (was or {}).get("location") or {}
            if was_loc.get("kind") == "git" and was_loc.get("url"):
                url = local_url(was_loc["url"], project_dir)
                shown = strip_url_credentials(was_loc["url"])
            # Still the commit it was pinned at. The network is used only
            # if this disk has lost its copy of it. A working copy, where
            # `chartbook run` built it, has more in it than the checkout.
            directory = git_cache.files(url, locked_commit)
            if directory is None:
                # Branches and tags, then the commit itself when none of them lead to it.
                git_cache.fetch_commit(url, locked_commit)
                directory = git_cache.checkout(url, locked_commit)
                report.events.append(
                    PinEvent("fetched", key, detail=f"{shown} at {locked_commit[:7]}")
                )
            return directory, was, None
        checkout = git_cache.get(url, rev)
    except (GitError, ValueError, OSError) as error:
        # What the lockfile says stays as it is; so do its pins
        failure = f"could not fetch {shown}: {_said_of(strip_url_credentials(url), error)}"
        return None, (was if was is not None else listed), failure

    named = f" ({rev})" if rev and rev != checkout.commit else ""
    report.events.append(
        PinEvent("fetched", key, detail=f"{shown} at {checkout.commit[:7]}{named}")
    )
    listed = {**listed, "location": {**listed["location"], "commit": checkout.commit}}
    built = git_cache.find_work(url, checkout.commit)
    return (built or checkout.path), listed, None


def _said_of(shown: str, error: Exception) -> str:
    """A fetch's error after ``could not fetch URL:``: the address once, and no full stop, as more may follow it."""
    text = str(error).strip().rstrip(".")
    if text.startswith(f"{shown}: "):
        return text[len(shown) + 2:]
    if text.startswith(f"{shown} "):
        return f"it{text[len(shown):]}"
    return text


def _made_in(taken: "snapshot.Snapshot") -> str:
    """The repository a snapshot says it was made in, for a message."""
    if taken.repository:
        return taken.repository
    if taken.first_commit:
        return f"a repository with no remote whose first commit is {taken.first_commit[:7]}"
    return "a ChartBook that did not record its repository"


def _newest_in_store(
    pipeline_id: str,
    at: Optional[str],
    store: Store,
    repository: Optional[str] = None,
    found: Optional[list] = None,
    first_commit: Optional[str] = None,
    named: bool = False,
    first_commit_declared: bool = False,
    quiet: bool = False,
) -> tuple[Optional["snapshot.Snapshot"], str, dict]:
    """The newest snapshot of a pipeline in the store, by its ID; None, and why, if there is none to take.

    "Newest" is the one made last, by its owner's clock, on whatever branch;
    *at*, the start of a commit, narrows it to that commit's snapshots. A
    snapshot dated after now is never the newest.

    Two repositories can give themselves one ID by accident, a copy of a
    project say, so the snapshots are kept to one repository, as
    :func:`chartbook.snapshot.repository_groups` groups them by address and
    first commit:

    - *named*: the manifest names *repository*. Only snapshots made at that
      address are taken, and those with no address whose first commit is
      one of theirs (a clone whose remote is a path). This is how one
      repository is told from its fork.
    - Otherwise *repository* and *first_commit* are what the dependency was
      first pinned from, and its repository is the group either is in: it
      may have moved, or had its history rewritten, and still be found.
    - With neither, an ID that more than one repository claims is not
      pinned until the manifest says which.

    A snapshot that names no repository, made by a ChartBook from before
    snapshots named one, is the repository's when only one claims the ID,
    and is taken by no pin when more than one does.

    This guards against an accident only: anyone who can write to a store
    can write a record that claims any repository.

    :returns: The snapshot; why there is none; and what to record of its
        repository (``repository``, ``first_commit``), with a note of any
        newer snapshot of the ID that another repository made and that was
        not taken (``passed_over``), and the newest snapshot of the same
        pipeline under another ID, when it is newer than any of this one
        (``under_another_id``, see :func:`_under_another_id`).
    """
    from chartbook.multi_store import refuse_a_missing_catalog

    if not quiet:  # what is pinned and stays is found by its hash, and takes no newest
        refuse_a_missing_catalog(store)
    if found is None:
        found, _ = snapshot.readable_snapshots(store)
    every = [t for t in found if t.pipeline == pipeline_id]
    of_it = [t for t in every if not at or t.commit.startswith(at)]
    ahead = [t for t in of_it if snapshot.made_in_the_future(t)]
    mine = [t for t in of_it if t not in ahead]
    where = f" at a commit starting {at}" if at else ""
    dated = f"; {len(ahead)} dated after now are not taken" if ahead else ""
    groups, _ = snapshot.repository_groups(every)
    group_of = {id(t): index for index, group in enumerate(groups) for t in group}
    keys_of = [set().union(*(snapshot.identity_keys(t) for t in group)) for group in groups]
    known = set()
    if repository_key(repository):
        known.add(("address", repository_key(repository)))
    if first_commit and not named:
        known.add(("first", first_commit))

    def unnamed_of(index_matches, none_named_is_one: bool = False) -> bool:
        # One that names no repository was made by a ChartBook from before
        # snapshots named one: it is the repository's when only one claims
        # the ID, or, for a pin that recorded its repository, when none does
        if not groups:
            return none_named_is_one
        return len(groups) == 1 and index_matches(0)

    if named:
        wanted = repository_key(repository)
        firsts = {t.first_commit for t in every if repository_key(t.repository) == wanted and t.first_commit}

        def made_there(taken) -> bool:
            if taken.repository:
                return repository_key(taken.repository) == wanted
            if taken.first_commit:
                return taken.first_commit in firsts
            return unnamed_of(lambda index: ("address", wanted) in keys_of[index])

        there = repository
    elif known:
        chosen = {index for index, keys in enumerate(keys_of) if keys & known}

        def made_there(taken) -> bool:
            if id(taken) in group_of:
                return group_of[id(taken)] in chosen
            return unnamed_of(lambda index: index in chosen, none_named_is_one=True)

        there = (
            f"the repository [dependencies] names (first commit {first_commit[:7]})" if first_commit_declared and first_commit
            else f"the repository it was first pinned from ({repository or f'first commit {first_commit[:7]}'})"
        )
    else:
        claiming = sorted({group_of[id(t)] for t in mine if id(t) in group_of})
        if len(claiming) > 1:
            # Each with the line that names it: an address, or, for a repository with no remote, its first commit
            lines = "\n".join(
                f"  {one['line']}  # {snapshot.said_of_claiming(one)}"
                for one in snapshot.claiming([t for t in mine if id(t) in group_of])
            )
            return None, (
                f"snapshots from {len(claiming)} repositories claim the ID {pipeline_id}.\n"
                f"Say which in its [dependencies] entry, with one of these:\n{lines}\nOr name a commit of it: commit = \"...\""
            ), {}

        def made_there(taken) -> bool:
            if not claiming:
                return True
            if id(taken) in group_of:
                return group_of[id(taken)] == claiming[0]
            return unnamed_of(lambda index: index == claiming[0])

        there = None

    taken = [t for t in mine if made_there(t)]
    unread = snapshot.unreadable_newer(store, pipeline_id, max(taken, key=lambda t: t.made_at) if taken else None, at or "", passes=True, quiet=quiet)
    if unread:
        return None, snapshot.CannotTell(unread), {}
    accepted = sorted((t for t in every if made_there(t)), key=lambda t: t.made_at, reverse=True)
    if not taken:
        others = sorted({_made_in(t) for t in mine})
        claim = f"; snapshots from {', '.join(others)} claim its ID too, and are not taken" if others and there else ""
        # Its repository goes on under another ID, perhaps: said beside why there is nothing here
        elsewhere = {} if at else _under_another_id(pipeline_id, accepted, known, "", found, named, store)
        binned = in_trash_said(store, pipeline_id, at) if at else ""
        if binned:
            return None, f"the store at {store} has no snapshot of {pipeline_id}{where}{dated}. {binned}", elsewhere
        if there:
            remedy = (
                "If that is not its first commit, correct first_commit in its [dependencies] entry, or take it out"
                if first_commit_declared and first_commit
                else "If it has moved, say where with repository = \"...\" in its [dependencies] entry"
            )
            return None, (
                f"the store at {store} has no snapshot of {pipeline_id}{where} made in {there}{claim}{dated}. {remedy}"
            ), elsewhere
        other = None if every else close_to({t.pipeline for t in found}, pipeline_id)
        if other:
            why = CAPITALS_COUNT[:-1] if other.casefold() == pipeline_id.casefold() else "If not, its owner makes one with `chartbook snapshot`"
            return None, f"the store at {store} has no snapshot of {pipeline_id}{where}{dated}. Did you mean {other}? {why}", elsewhere
        return None, (
            f"the store at {store} has no snapshot of {pipeline_id}{where}{dated}. Its owner makes one "
            f"with `chartbook snapshot`; on another machine, the store must be the one theirs "
            f"syncs with or shares ([store] url)"
        ), elsewhere
    newest = max(taken, key=lambda t: t.made_at)

    # What to record of its repository: its own address and first commit;
    # for one made in a shallow clone or a clone with no address, what was
    # known already, which is never lost, or what the snapshots it was
    # taken with say
    identity = {
        "repository": newest.repository
        or (repository if ("address", repository_key(repository)) in known else "")
        or next((t.repository for t in accepted if t.repository), ""),
        "first_commit": newest.first_commit
        or (first_commit if first_commit and ("first", first_commit) in known else "")
        or next((t.first_commit for t in accepted if t.first_commit), ""),
    }
    if known and not snapshot.identity_keys(newest):
        against = "the one [dependencies] names" if named else "the one it was first pinned from"
        identity["unchecked"] = (
            f"taken from a snapshot of {pipeline_id} that names no repository, made by a ChartBook that "
            f"did not record one, so it could not be checked against {against}"
        )
    newer = [t for t in mine if not made_there(t) and t.made_at > newest.made_at]
    if newer:
        identity["passed_over"] = (
            f"{_say.count(len(newer), 'newer snapshot')} of {pipeline_id}, from {', '.join(sorted({_made_in(t) for t in newer}))}, "
            f"not taken: another repository's. If it is the one now, say so with repository = \"...\" in its "
            f"[dependencies] entry, then `chartbook lock inputs --update`"
        )
    if not at:
        identity.update(_under_another_id(pipeline_id, accepted, known, newest.made_at, found, named, store))
    return newest, "", identity


def _under_another_id(
    pipeline_id: str, of_it: list, known: set, after: str, found: list, named: bool = False, store: Optional[Store] = None
) -> dict:
    """The newest snapshot of the same pipeline under another ID, made after *after*: ``{"under_another_id": it}``, or nothing.

    A pipeline's ID can change under the pipelines that depend on it: it
    gets a remote, so a scope; its folder's name was its name, and the
    repository's is now; it is given ``[project] id``. Its snapshots then
    go on under the new ID, and a dependency named by the old one stays at
    the last snapshot of that, with nothing newer to move to. The same
    pipeline is the same repository (:func:`_made_in_one_of`), or the
    same clone of it set to a new address (:func:`_repointed`), and the
    same folder in it.

    :param of_it: The snapshots of the ID taken as the dependency's.
    :param known: What the pin recorded of its repository, or the address
        its entry names, as :func:`chartbook.snapshot.identity_keys` gives them.
    :param after: Only one made after this time counts; ``""`` for any.
    :param named: Whether the entry names its repository: then only that
        address is the dependency's, and a first commit only that address's
        snapshots record, as :func:`_newest_in_store` takes them.
    :param store: Where the snapshots are, to ask which folders they were made in.
    """
    addresses = {value for kind, value in known if kind == "address"}
    addresses |= {repository_key(t.repository) for t in of_it if repository_key(t.repository)}
    if named:
        firsts = {t.first_commit for t in of_it if t.first_commit and repository_key(t.repository) in addresses}
    else:
        firsts = {value for kind, value in known if kind == "first"} | {t.first_commit for t in of_it if t.first_commit}
    folders = {t.subdirectory for t in of_it}
    if not (addresses or firsts) or not folders:
        return {}
    repointed = _repointed(store, of_it, addresses)
    later = [
        t for t in found
        if t.pipeline != pipeline_id
        and t.subdirectory in folders
        and t.made_at > after
        and not snapshot.made_in_the_future(t)
        and (_made_in_one_of(t, addresses, firsts) or (t.first_commit in firsts and repointed(t)))
    ]
    newest = max(later, key=lambda t: t.made_at, default=None)
    return {"under_another_id": newest} if newest is not None else {}


def _repointed(store: Optional[Store], of_it: list, addresses: set):
    """What says whether a snapshot of another address was made in a clone the dependency's own snapshots were made in, its remote since set to that address.

    That is a repository moved on its host, transferred to another owner or
    renamed, and its clone's remote changed to match: one repository at a
    new address. A fork's clone is another folder; and while any folder
    the dependency's snapshots were made in still has their address, that
    repository is still there, and the other is not it. Only the folders
    the store notes are asked, and their remotes on this machine.
    """
    tops: dict = {}  # each folder the dependency's snapshots were made in, and its remote's address now
    looked: list = []

    def known_tops() -> dict:
        if not looked and store is not None:
            looked.append(True)
            for moment in {(t.commit, t.subdirectory): t for t in of_it}.values():
                try:
                    tops.update({top: repository_key(get_git_remote_url(top)) for top in snapshot.origins(store, moment)})
                except (StoreError, OSError):
                    continue
        return tops

    def made_there(taken) -> bool:
        now = known_tops()
        if not now or any(address in addresses for address in now.values()):
            return False
        try:
            theirs = snapshot.origins(store, taken)
        except (StoreError, OSError):
            return False
        return any(now.get(top) == repository_key(taken.repository) for top in theirs)

    return made_there


def _noted_tops(store: Store, taken: "snapshot.Snapshot") -> list[Path]:
    """The folders a snapshot was made from (:func:`chartbook.snapshot.origins`); none where the store's note of them may not be opened."""
    try:
        return snapshot.origins(store, taken)
    except PermissionError:
        return []


def _made_in_one_of(taken: "snapshot.Snapshot", addresses: set, firsts: set) -> bool:
    """Whether a snapshot was made in the repository these addresses and first commits name.

    By its address where it and the repository both have one, so that a
    fork, which shares its original's first commit and has an address of
    its own, is another repository; by its first commit where either has
    none (a remote added since, a clone whose remote is a path).
    """
    address = repository_key(taken.repository)
    if address and addresses:
        return address in addresses
    return bool(taken.first_commit) and taken.first_commit in firsts


def _under_another_id_note(key: str, declared: dict, taken: "snapshot.Snapshot") -> str:
    """What to say of a dependency whose pipeline now makes its snapshots under another ID, and the entry to write."""
    from chartbook.manifest import dependency_line

    kept = {name: declared[name] for name in ("commit", "rev", "repository") if isinstance(declared.get(name), str)}
    if "repository" in kept and repository_key(kept["repository"]) != repository_key(taken.repository):
        # Its snapshots under the new ID name another address, or none: an entry naming this one would take none
        del kept["repository"]
    line = dependency_line(key, kept if key == taken.pipeline else {"id": taken.pipeline, **kept})
    made = f"{taken.made_at[:10]} {taken.made_at[11:16]} UTC"
    return (
        f"the store has newer snapshots of the same repository and folder under another ID, {taken.pipeline} "
        f"(the newest made {made}): the pipeline probably calls itself that now, as one does when it gets a "
        f"git remote or a [project] id. To follow it, write {line} under [dependencies], then "
        f"`chartbook lock inputs --update {key}`"
    )


def _when_said(made_at: str) -> str:
    """A snapshot's time as a person reads it: 2026-10-13 18:22 UTC."""
    return f"{made_at[:10]} {made_at[11:16]} UTC"


def _left_for_a_store_away(
    key: str, away: list, store: Store, newest: "snapshot.Snapshot", commit: str, made_at: str, lockfile: Optional[Path] = None
) -> str:
    """What an update says of a pin it left because a store is away: why, in the first line, and each way on below it.

    Three ways, since the store that is away need not be where the pinned
    snapshot is (a lockfile from a colleague names one no store here ever
    had): wait for the store; take it out of the catalog; or take the older
    snapshot all the same, which is an update with that store alone,
    ``CHARTBOOK_STORE`` naming its folder. That last is one line in a POSIX
    shell and none that ``cmd.exe`` and PowerShell both take, so on Windows
    it is said in words. Read alone, that store is all the update sees: a
    pin of another dependency that is in another store of the catalog is
    not looked at, and is left as it is, though the update says it lost,
    and that is said beside the line.

    :param lockfile: The lockfile's path: each command printed names its
        folder with ``--project-dir`` where that is not the folder the
        command was typed in.
    """
    from chartbook.missing import _quoted  # here: that module reads this one

    where = ""
    if lockfile is not None:
        try:
            if Path(lockfile).parent.resolve() != Path.cwd().resolve():
                where = f" --project-dir {_quoted(Path(lockfile).parent)}"
        except OSError:
            where = f" --project-dir {_quoted(Path(lockfile).parent)}"
    one = len(away) == 1
    update = f"chartbook lock inputs --update {key}{where}"
    lines = [
        f"the store{'' if one else 's'} {', '.join(away)} cannot be reached, and no other has the snapshot it is pinned to, "
        f"made {_when_said(made_at)} at {commit[:7]}",
        f"The newest there is, made {_when_said(newest.made_at)} at {newest.commit[:7]}, is older, so the pin was left as it was.",
        *once_it_is_there(away, update),
    ]
    # The store that has the older snapshot, by its folder: read alone, it is all an update sees
    entries = {entry.name: entry for entry in getattr(store, "entries", ())}
    name = getattr(store, "name_of", lambda path: None)(newest.path) if newest.path is not None else None
    root = getattr(getattr(entries.get(name), "store", None), "root", None)
    if isinstance(root, Path):
        older = f"To take that older snapshot while {'the store is' if one else 'they are'} away"
        if os.name == "nt":
            lines += [f"{older}, set CHARTBOOK_STORE to the folder of the store that has it ({name}), {root}, and type:", f"  {update}"]
        else:
            lines += [f"{older}, read the store that has it ({name}) alone:", f"  CHARTBOOK_STORE={_quoted(root)} {update}"]
        lines.append("That one says that pins in your other stores are lost, and leaves them as they are.")
    return "\n".join([*lines, *_or_make_its_folder(away, store)])


def once_it_is_there(away: list, command: str) -> list:
    """The two ways on where a store is away: wait for it, or take it out of the catalog."""
    from chartbook.missing import _quoted

    return [
        f"Once {'it' if len(away) == 1 else 'they'} can be reached (a drive to mount, a sync to start):", f"  {command}",
        f"If {away[0]} is gone for good, take it out of your catalog, and then type that:", f"  chartbook store remove {_quoted(away[0])}",
    ]


def _or_make_its_folder(away: list, store: Store) -> list:
    """The third way, for the catalog's default store, whose folder is missing: away by what is known of it, and perhaps a new one."""
    entry = store.default_entry() if hasattr(store, "default_entry") else None
    if entry is None or entry.name not in away or os.path.isdir(getattr(entry.store, "root", os.curdir)) or entry.unavailable:
        return []
    return [f"If {entry.name} is a new store that has never been made, make its folder: {entry.store}"]


def _none_where_a_store_is_away(
    key: str, pipeline: str, away: list, store: Store, pinned: bool, lockfile: Optional[Path] = None
) -> str:
    """What a pin or an update says where a store of the catalog is away and no store that can be reached has a snapshot of the pipeline: its snapshots may all be in the one that is away.

    Never that the repository may have moved, nor that a pin is lost: the
    pins stay as they are, and the store is named, with the ways on.
    """
    from chartbook.missing import _quoted  # here: that module reads this one

    where = ""
    if lockfile is not None:
        try:
            if Path(lockfile).parent.resolve() != Path.cwd().resolve():
                where = f" --project-dir {_quoted(Path(lockfile).parent)}"
        except OSError:
            where = f" --project-dir {_quoted(Path(lockfile).parent)}"
    one = len(away) == 1
    command = f"chartbook lock inputs --update {key}{where}" if pinned else f"chartbook lock inputs{where}"
    return "\n".join([
        f"the store{'' if one else 's'} {', '.join(away)} cannot be reached, and no other has a snapshot of {pipeline}",
        "The pins were left as they are." if pinned else "Nothing of it was pinned.",
        *once_it_is_there(away, command), *_or_make_its_folder(away, store),
    ])


def _while_a_store_is_away(store: Store) -> str:
    """What is said beside `chartbook lock inputs --update` where it is offered while a store of the catalog is away, so that the advice does not lead into a refusal unannounced; empty with none away."""
    away = getattr(store, "not_reached", lambda: [])()
    if not away:
        return ""
    one = len(away) == 1
    return f"while the store{'' if one else 's'} {', '.join(away)} cannot be reached, that moves a pin only to a newer snapshot"


def _behind(
    directory, newest: "snapshot.Snapshot", locked_commit: Optional[str], locked_made: Optional[str] = None
) -> bool:
    """Whether a path dependency's newest snapshot is of a commit before the pinned one, by git's history in its folder.

    By the commits, not by when the snapshots were made: a snapshot made
    later of an older commit is behind, and a clock that is off is no
    matter. The pinned commit itself is not behind it. Where git cannot
    say (a clone that has not fetched the pinned commit, a shallow one, no
    git), by when they were made.
    """
    if not locked_commit or not getattr(newest, "commit", None) or _one_commit(newest.commit, locked_commit):
        return False
    from chartbook.identity import git_environment_for

    try:
        found = subprocess.run(
            ["git", "-C", str(directory), "merge-base", "--is-ancestor", newest.commit, locked_commit],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=git_environment_for(directory),
        )
    except OSError:
        found = None
    if found is not None and found.returncode in (0, 1):
        return found.returncode == 0
    return bool(locked_made) and _made_before(newest, locked_made)


def _behind_said(newest: "snapshot.Snapshot", locked_commit: str, what: str) -> str:
    """What a pin or an update says of a path dependency whose folder is on a commit behind the pin."""
    if what == "stays":
        return (
            f"its folder is on a commit whose newest snapshot, at {newest.commit[:7]}, is older than the one pinned "
            f"at {locked_commit[:7]}: nothing changed upstream, and the pin stays. `chartbook lock inputs --update` would "
            f"move it back; check out a newer commit there to move forward"
        )
    return (
        f"moved back to the snapshot at {newest.commit[:7]}, older than the one pinned at {locked_commit[:7]}, as "
        f"its folder is on a commit behind the pin. Check out a newer commit there, and update again, to move forward"
    )


def _made_before(taken: "snapshot.Snapshot", made_at: str) -> bool:
    """Whether a snapshot was made before a time a lockfile records; False where either is no time."""
    from datetime import datetime, timezone

    try:
        return snapshot._made_at(taken) < datetime.fromisoformat(made_at.rstrip("Z")).replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError, TypeError):
        return False


def _companion_as_locked(path: str, content_hash: str, size_bytes: Optional[int]) -> dict:
    """A display file or preview as a lockfile's record names it: its path, its hash and its size, and not where a store keeps it."""
    return {"path": path, "content_hash": content_hash, **({"size_bytes": size_bytes} if isinstance(size_bytes, int) else {})}


def _companions_as_locked(record: dict) -> dict:
    """The companions of a snapshot's record of a structured table, as a lockfile's record of it names them, by which each is."""
    return {
        which: _companion_as_locked(part["path"], part["content_hash"], part.get("size_bytes"))
        for which, part in record_companions(record)
        if isinstance(part.get("path"), str) and part["path"] and isinstance(part.get("content_hash"), str) and part["content_hash"]
    }


def _companions_not_named(record: dict) -> list[str]:
    """Which of a pinned structured table's display file and preview it declares and its record does not name by a hash.

    A lockfile of ChartBook 0.8.0 or earlier names none; and one that was
    never drawn, or that git ignores, is named by no pin.
    """
    if not record.get("content_hash") or not _structured_table(record):
        return []
    return [which for which in COMPANIONS if which not in record and isinstance(record["location"].get(f"{which}_path"), str)]


def _companions_as_read(had: dict[str, dict], was: Optional[dict], snapshots: Callable[[], list], store: Store) -> dict[str, dict]:
    """The records of a pin from git that stays, with each display file and preview a lockfile of ChartBook 0.8.0 or earlier did not name, taken from the snapshot it has been read from.

    That is the snapshot the pin made at that commit, or one of its
    owner's (:func:`drawn_at_the_pin`). ChartBook's own copy of the
    repository may have been built again since, for another project, and
    have drawn another: it is asked only where no snapshot has one.
    """
    found = {}
    for asset_id, record in had.items():
        wanted = _companions_not_named(record)
        for taken, theirs in drawn_at_the_pin(was, record, snapshots(), store) if wanted else ():
            for which, part in _companions_as_locked(theirs).items():
                if which in wanted and which not in record and _companion_away(store, theirs, which, part, taken.pipeline) is None:
                    record = {**record, which: part}
        found[asset_id] = record
    return found


def drawn_at_the_pin(entry: Optional[dict], record: dict, snapshots: list, store: Store, folder: Optional[Union[str, Path]] = None) -> list[tuple]:
    """The snapshots a pinned table's display file is looked for in where the lockfile does not name it, in the order they are tried, each with its record of the table.

    The snapshot the pin came from, or your own build of that commit, and
    then those a pin made of that commit, newest first; of these, the ones
    that hold the same data. One rule, for a read
    (:func:`chartbook.resolve.pinned_companion`) and for what a pin then
    writes in the lockfile (:func:`_companions_as_read`), so that writing
    it changes nothing that is read.
    """
    location = entry.get("location") if isinstance(entry, dict) and isinstance(entry.get("location"), dict) else {}
    pipeline, commit = pinned_pipeline(entry), location.get("commit")
    tried = list(read_from(entry, snapshots, folder))
    if pipeline and isinstance(commit, str) and commit:
        made_by_pins = []
        for path in store.pinned_snapshot_files():
            with contextlib.suppress(snapshot.SnapshotError):
                taken = snapshot.read(path)
                if taken.pipeline == pipeline and taken.commit == commit:
                    made_by_pins.append(taken)
        tried += sorted(made_by_pins, key=lambda taken: taken.made_at, reverse=True)
    name = f"table/{(record.get('ref') or {}).get('name')}"
    return [
        (taken, taken.assets[name]) for taken in tried
        if (taken.assets.get(name) or {}).get("content_hash") == record.get("content_hash")
    ]


def _companions_from_the_snapshot(had: dict[str, dict], was: Optional[dict], snapshots: Callable[[], list], folder, store: Store) -> dict[str, dict]:
    """The records of a pin that stays, with each display file and preview a lockfile of ChartBook 0.8.0 or earlier did not name taken from the snapshot the pin names.

    From that snapshot alone, where its record is of the same data and the
    store has the file whole: no pin moves, and no other build's file is
    taken for the pinned one.
    """
    wanted = {asset_id: _companions_not_named(record) for asset_id, record in had.items()}
    if not any(wanted.values()) or not names_a_snapshot(was):
        return had
    commit, named = was["location"]["commit"], was["snapshot"]
    taken = next((taken for taken in read_from(was, snapshots(), folder) if taken.same_moment(commit, named)), None)
    if taken is None:
        return had
    found = {}
    for asset_id, record in had.items():
        theirs = taken.assets.get(snapshot.local_name(record)) or {} if wanted[asset_id] else {}
        if theirs and theirs.get("content_hash") == record["content_hash"]:
            for which, part in _companions_as_locked(theirs).items():
                if which in wanted[asset_id] and _companion_away(store, theirs, which, part, taken.pipeline) is None:
                    record = {**record, which: part}
        found[asset_id] = record
    return found


def _redrawn_said(which: list[str]) -> str:
    """What changed of a table whose data did not: its display file, its preview, or both."""
    return f"its {' and '.join(which)} file{'s' if len(which) > 1 else ''}, and not its data"


def _against_newer(record: dict, theirs: dict, drawn: dict, of_which: str = "the newest snapshot here", at_a_commit: bool = False) -> tuple[str, str]:
    """What a newer snapshot has of a pinned asset: ``stale``, with why where there is more to say than that it changed, or ``kept``.

    One rule for a pin from the store and for one from git with ``mode =
    "results"``, so that both are told in the same words.

    :param theirs: The newer snapshot's hashes (:meth:`chartbook.snapshot.Snapshot.content`).
    :param drawn: The hashes of its display files and previews (``companion_content``).
    """
    if not in_lockfile(record):
        return "kept", ""  # a chart is other bytes in every build: only what code reads is said to have changed
    name = snapshot.local_name(record)
    now = theirs.get(name)
    if now is None:
        # One the newer snapshot no longer has, or has not built, has changed too: an update would let it go
        return "stale", (
            f"{of_which} did not build it" if name in theirs else f"{of_which} {'does not declare' if at_a_commit else 'no longer declares'} it"
        )
    if now != record.get("content_hash"):
        return "stale", ""
    redrawn = [which for which, part in record_companions(record) if drawn.get(f"{name}#{which}") != part["content_hash"]]
    return ("stale", _redrawn_said(redrawn)) if redrawn else ("kept", "")


def _sync_from_snapshots(
    key: str,
    directory: Optional[Path],
    was: Optional[dict],
    listed: dict,
    had: dict[str, dict],
    may_move: bool,
    store: Store,
    report: PinReport,
    newest_of=None,
    found=None,
    declared: Optional[dict] = None,
    results_only: bool = False,
) -> tuple[dict[str, dict], dict]:
    """Work out a dependency's records from its snapshots: a ``path`` dependency's, or one named by its ID.

    The dependency's folder is somebody's working directory, and nothing in
    it is read here but where it is in git. What is pinned is a snapshot:
    what its owner declared ready, at a commit (:mod:`chartbook.snapshot`).

    A dependency is pinned to one snapshot, whole. ``pin`` takes the newest
    when nothing is pinned yet, and otherwise stays where it is and says
    what a newer one would change. ``update`` moves to the newest.

    :param was: The dependency's entry in the lockfile, if it has one.
    :param listed: Its entry as the manifest has it now.
    :param had: The records the lockfile has for it now, by asset ID.
    :param may_move: Whether its existing pins may move (an update).
    :param newest_of: For a dependency named by its ID: what finds its
        newest snapshot, and why there is none; *directory* is then None.
    :param declared: For a dependency named by its ID: its entry in the
        manifest, to say what to write when its pipeline's snapshots go on
        under another ID.
    :returns: Its records as they should be, by asset ID, and the entry the
        lockfile should list: with the snapshot's commit and time.
    """
    from chartbook.run import in_its_folder

    there = in_its_folder(report.lockfile.parent)
    # A label's record, `key:model/x@champion`, is pinned beside the assets
    # and judged apart from them: it follows the owner's labels, not the
    # snapshot's content
    had_labels = {k: v for k, v in had.items() if (v.get("ref") or {}).get("rev")}
    had = {k: v for k, v in had.items() if k not in had_labels}
    pinned = [record for record in had.values() if record.get("content_hash")]
    # Pinned, too, with nothing of it in the lockfile: one whose assets are
    # all drawn anew by every build is pinned by the snapshot its entry names
    is_pinned = bool(pinned) or names_a_snapshot(was)
    locked_commit = (was or {}).get("location", {}).get("commit")
    locked_made = (was or {}).get("snapshot")
    why = ""
    code = None
    identity: dict = {}
    if newest_of is not None:
        newest, why, identity = newest_of()
        if may_move or not is_pinned:
            # Said when the choice is made, not on every pin after it
            for status in ("passed_over", "unchecked"):
                if identity.get(status):
                    report.events.append(PinEvent(status, key, detail=identity[status]))
        if identity.get("under_another_id") is not None:
            # Said on every pin and update: nothing newer comes of this ID until its entry changes
            report.events.append(
                PinEvent("id_changed", key, detail=_under_another_id_note(key, declared or {}, identity["under_another_id"]))
            )
    else:
        try:
            newest, code = snapshot.newest_for(directory, store)
        except snapshot.SnapshotError as error:
            newest, code, why = None, None, str(error)
            if not Path(directory).is_dir():
                # Another machine's folder, most likely: said with the entry that works here
                found_now = found if found is not None else (lambda: snapshot.readable_snapshots(store)[0])
                why = f"{why}. {name_it_by_its_id(key, was, found_now)}"

    def as_it_was() -> dict:
        """The listing, still naming the snapshot the pins came from, and the repository it came from."""
        was_location = (was or {}).get("location", {})
        if was is not None and (
            was_location.get("kind") == "git"
            or (was_location.get("pipeline") and was_location.get("pipeline") != listed.get("location", {}).get("pipeline"))
            or _declared_elsewhere(was, listed)
        ):
            # Pinned from its repository, or as another pipeline, or moved in the manifest
            # without moving the pins: it says where the pins came from, not where the
            # manifest points now.
            return {**was, "location": dict(was_location)}
        kept = dict(listed)
        if locked_commit:
            kept["location"] = {**listed["location"], "commit": locked_commit}
        if kept["location"].get("kind") == "store":
            # The repository the pins came from, whatever the manifest names
            # now: only a pin from a snapshot records one
            had_location = (was or {}).get("location", {})
            location = {k: v for k, v in kept["location"].items() if k not in ("repository", "first_commit")}
            for name in ("repository", "first_commit"):
                if had_location.get(name):
                    location[name] = had_location[name]
            kept["location"] = location
        if locked_made:
            kept["snapshot"] = locked_made
        if (was or {}).get("pinned_from"):
            # Still the pipeline the pins came from
            kept["pinned_from"] = was["pinned_from"]
        return kept

    if is_pinned and not may_move:
        # `pin` does not move a pin. It says what a newer snapshot has.
        if not had and not had_labels:
            # Nothing of it is in the lockfile: its entry is the pin
            report.events.append(PinEvent("at_snapshot", key, detail=(locked_commit or "")[:7]))
        if was is not None and _declared_elsewhere(was, listed):
            # The manifest names another folder now. Following it would
            # move the pins, which is an update's job; the lockfile keeps
            # saying where these came from.
            report.events.append(
                PinEvent("relocated", key, detail=_described_now(was, listed))
            )
            listed = {**listed, "via": was.get("via", listed.get("via")), "location": dict(was["location"])}
        newer = newest is not None and not newest.same_moment(locked_commit, locked_made)
        if newer and directory is not None and _behind(directory, newest, locked_commit, locked_made):
            # The folder is on a commit behind the pin: its newest snapshot is an older one, and
            # nothing changed upstream since the pin
            newer = False
            report.events.append(PinEvent("behind", key, detail=_behind_said(newest, locked_commit, "stays")))
        theirs = newest.content() if newer else {}
        # [dependencies] may name a commit: the snapshot compared with is then that commit's, and no newest one
        at_a_commit = isinstance((declared or {}).get("commit"), str)
        of_which = f"the snapshot at {newest.commit[:7]}, which [dependencies] names," if at_a_commit and newer else "the newest snapshot here"
        drawn = newest.companion_content() if newer else {}
        # Pinned bytes the store does not have: a snapshot of yours of that
        # commit may hold the same rows, and stand in for the one pinned
        every = found if found is not None else (lambda: snapshot.readable_snapshots(store)[0])
        had = _companions_from_the_snapshot(had, was, every, directory, store)
        stood = your_build(was or {}, {**had, **had_labels}, store, every, directory)
        if stood is not None:
            report.stood_in[key] = stood

        absent: list = []  # what the store does not have, whose events say why once they are all known
        for record in had.values():
            old = record.get("content_hash")
            if not old:
                # Built since, perhaps: say so, as for a pin that has changed
                built = theirs.get(snapshot.local_name(record))
                said = f"a newer snapshot has it: `chartbook lock inputs --update{there}` pins it" if built else _where(record)
                report.events.append(PinEvent("not_built", key, record["id"], detail=said))
            elif not in_lockfile(record) and not store.has(old, report.pipelines.get(key)):
                # Kept of an earlier lockfile, on a machine whose store had its bytes: here
                # it is read as any asset the lockfile does not hold, and is no pin
                report.events.append(PinEvent("unlocked", key, record["id"], detail=(record.get("ref") or {}).get("kind", "")))
            elif stood is not None and not store.has(old, report.pipelines.get(key)):
                met = stood.met.get(record["id"])
                if met is not None:
                    report.events.append(PinEvent("stood_in", key, record["id"], old=old, new=old, detail=met.as_of or ""))
                else:
                    why = next((unmet.why for unmet in stood.unmet if unmet.asset == record["id"]), "your build does not hold it")
                    report.events.append(PinEvent("differs", key, record["id"], old=old, detail=why))
            elif not store.has(old, report.pipelines.get(key)):
                absent.append(record["id"])
                report.events.append(PinEvent("lost", key, record["id"], old=old))
            elif unsynced := _incomplete(store, record, report.pipelines.get(key)):
                report.events.append(PinEvent("unsynced", key, record["id"], old=old, new=old, detail=unsynced))
            else:
                status, gone = _against_newer(record, theirs, drawn, of_which, at_a_commit) if newer else ("kept", "")
                report.events.append(PinEvent(status, key, record["id"], old=old, new=old, detail=gone))
        if absent:
            why = on_its_way(store, report.pipelines.get(key) or "", locked_commit or "")
            if not why:
                # To the newest one, only where that would work: it may lack the same file (two snapshots kept as
                # increments on one complete snapshot that lacks it), and a snapshot is taken whole or not at all
                whole = newer and all(
                    store.has(asset["content_hash"], newest.pipeline) and not _incomplete(store, asset, newest.pipeline)
                    for asset in newest.assets.values() if asset.get("content_hash")
                )
                said = not_in_store_said(
                    key, was or {}, absent, len(pinned), store, bool(whole), has_named(was, every(), directory),
                    [event.asset for event in report.events if event.dependency == key and event.status == "unsynced"], directory, there,
                )
                report.absent_said[key], why = said, under_its_line(said)
            report.events[:] = [
                dataclasses.replace(event, detail=why) if event.dependency == key and event.status == "lost" and event.asset in absent else event
                for event in report.events
            ]
        for asset_id, record in sorted(had_labels.items()):
            # A label the owner has since moved is stale, like changed data
            old = record.get("content_hash")
            now = (newest.labels.get(snapshot.local_name(record)) or {}).get(record.get("label")) if newer else None
            moved = bool(old and now and not old.split(":", 1)[-1].startswith(now))
            if old and stood is not None and not store.has(old, report.pipelines.get(key)):
                # A version no build of this commit gives: met by its own file only
                why = next((unmet.why for unmet in stood.unmet if unmet.asset == asset_id), "the store does not have it")
                report.events.append(PinEvent("differs", key, asset_id, old=old, detail=why))
            elif old and not store.has(old, report.pipelines.get(key)):
                report.events.append(
                    PinEvent(
                        "lost", key, asset_id, old=old,
                        detail=(
                            f"{NOT_SYNCED_YET[0].lower()}{NOT_SYNCED_YET[1:]}. If it never comes, its owner makes a "
                            f"snapshot that holds that version again, and then `chartbook lock inputs --update {key}{there}`"
                        ),
                    )
                )
            elif old and (unsynced := _incomplete(store, record, report.pipelines.get(key))):
                report.events.append(PinEvent("unsynced", key, asset_id, old=old, new=old, detail=unsynced))
            elif old:
                report.events.append(PinEvent("stale" if moved else "kept", key, asset_id, old=old, new=old))
            else:
                report.events.append(
                    PinEvent("not_built", key, asset_id, detail=record.get("missing") or "the label was pinned without its bytes")
                )
        return {**had, **had_labels}, as_it_was()

    away = getattr(store, "not_reached", lambda: [])()
    if newest is None and away:
        # A store of the catalog is away, and none that can be reached has a snapshot of the pipeline at all: its
        # snapshots are most likely all in the one that is away. Not "moved", and nothing is lost
        of = (declared or {}).get("_store") or (was or {}).get("pinned_from") or report.pipelines.get(key)
        readable = (found if found is not None else (lambda: snapshot.readable_snapshots(store)[0]))()
        if isinstance(of, str) and of and not any(taken.pipeline == of for taken in readable):
            said = _none_where_a_store_is_away(key, of, away, store, is_pinned, report.lockfile)
            if not is_pinned:
                report.events.append(PinEvent("no_snapshot", key, detail=said))
                return {}, as_it_was()
            for record in [*pinned, *(record for record in had_labels.values() if record.get("content_hash"))]:
                # Pinned as it was. Whether its bytes can be read is for the store that is away to say
                report.events.append(PinEvent("kept", key, record["id"], old=record["content_hash"], new=record["content_hash"]))
            report.events.append(PinEvent("store_away", key, detail=said))
            return {**had, **had_labels}, as_it_was()

    if newest is None:
        # Nothing to pin from, or nothing to move to. What is pinned stays.
        for record in pinned:
            _report_kept(record, key, store, report)
        for asset_id, record in sorted(had_labels.items()):
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
            else:
                report.events.append(
                    PinEvent("not_built", key, asset_id, detail=record.get("missing") or "the label was pinned without its bytes")
                )
        had = {**had, **had_labels}
        if not why:
            why = (
                f"it has no snapshot at or before {code.commit[:7]}, the commit "
                f"its folder is on. In {folder_said(listed['location']['path'], directory)}: commit, "
                f"then run `chartbook snapshot`"
            )
        report.events.append(PinEvent("no_snapshot", key, detail=why))
        return dict(had), as_it_was()

    # An update never moves a pin back because a store is away. Where a store of the catalog cannot be reached (a
    # drive that is not mounted), the snapshot the pin names is in none of those that can, and the newest they
    # have is older than it, the pinned one is most likely in the store that is away, with what is newer still:
    # the pin stays, and the store is named. One that is newer than the pin is taken as any is
    away = getattr(store, "not_reached", lambda: [])()
    if (
        away and locked_commit and locked_made and not newest.same_moment(locked_commit, locked_made)
        and _made_before(newest, locked_made)
        and not has_named(was, (found if found is not None else (lambda: snapshot.readable_snapshots(store)[0]))(), directory)
    ):
        for record in [*pinned, *(record for record in had_labels.values() if record.get("content_hash"))]:
            # Pinned as it was. Whether its bytes can be read is for the store that is away to say
            report.events.append(PinEvent("kept", key, record["id"], old=record["content_hash"], new=record["content_hash"]))
        report.events.append(PinEvent("store_away", key, detail=_left_for_a_store_away(key, away, store, newest, locked_commit, locked_made, report.lockfile)))
        return {**had, **had_labels}, as_it_was()

    # A snapshot is taken whole or not at all (or its claims whole under mode = "results").
    # If the store has lost an object the snapshot names, nothing moves: the lockfile would
    # otherwise name this snapshot beside bytes from another.
    selected_assets = {
        name: rec for name, rec in newest.assets.items()
        if not results_only or in_results_mode(rec)
    }
    missing = [
        (snapshot.renamed(selected_assets[name], key)["id"], selected_assets[name]["content_hash"])
        for name in sorted(selected_assets)
        if selected_assets[name].get("content_hash")
        and not store.has(selected_assets[name]["content_hash"], newest.pipeline)
    ]
    # Or it has the object, and not all of its bytes yet: a store in a
    # synced folder can have a file before the whole of it
    unsynced = []
    for name in sorted(selected_assets):
        if selected_assets[name].get("content_hash") and store.has(selected_assets[name]["content_hash"], newest.pipeline):
            short = _incomplete(store, selected_assets[name], newest.pipeline)
            if short:
                unsynced.append((snapshot.renamed(selected_assets[name], key)["id"], selected_assets[name]["content_hash"], short))
    if missing or unsynced:
        # Said once each: what the snapshot names, and what else is pinned
        said = {content_hash for _, content_hash in missing} | {content_hash for _, content_hash, _ in unsynced}
        for record in pinned:
            if record.get("content_hash") not in said:
                _report_kept(record, key, store, report)
        had = {**had, **had_labels}
        # The snapshot pinned already, or one it would move to
        there = newest.same_moment(locked_commit, locked_made)
        if missing:
            names = _say.a_few((asset_id.split(":", 1)[-1] for asset_id, _ in missing), 10)
            without = f"is {where_said(store)} without {names}"
            said = [
                f"its snapshot at {newest.commit[:7]} {without}" if there
                else f"{'not moved' if is_pinned else 'cannot be pinned yet'}: its newest snapshot, at {newest.commit[:7]}, {without}",
                *wait_for_its_sync(len(missing) == 1, newest.commit),
            ]
            report.absent_said[key] = said
        for asset_id, content_hash in missing:
            report.events.append(PinEvent("lost", key, asset_id, old=content_hash if there else None, detail=under_its_line(said)))
        for asset_id, content_hash, why in unsynced:
            report.events.append(
                PinEvent(
                    "unsynced", key, asset_id,
                    old=content_hash if there else None,
                    new=content_hash if there else None,
                    detail=(
                        f"{why}" if there
                        else f"nothing was moved to the snapshot at {newest.commit[:7]}, which names it: {why}"
                    ),
                )
            )
        return dict(had), as_it_was()

    if is_pinned and not newest.same_moment(locked_commit, locked_made):
        used = _used_and_gone(key, directory, was, had, newest, found, declared, report)
        if used:
            # What this project cites or loads would be gone with the pin: the next build would fail, with no way back
            # but git's. The pin stays until those lines are changed
            for record in [*pinned, *(record for record in had_labels.values() if record.get("content_hash"))]:
                _report_kept(record, key, store, report)
            report.events.append(PinEvent("still_used", key, detail=_still_used_said(key, used, newest, bool((declared or {}).get("commit")), there)))
            return {**had, **had_labels}, as_it_was()

    if directory is not None and is_pinned and _behind(directory, newest, locked_commit, locked_made):
        # Moved as the folder is, and said: an update is expected to move forward
        report.events.append(PinEvent("behind", key, detail=_behind_said(newest, locked_commit, "moved back")))
    elif (
        directory is None and is_pinned and locked_commit and locked_made and not newest.same_moment(locked_commit, locked_made)
        and _made_before(newest, locked_made)
        and not has_named(was, (found if found is not None else (lambda: snapshot.readable_snapshots(store)[0]))(), directory)
    ):
        report.events.append(PinEvent("behind", key, detail=(
            f"moved back to an older snapshot: the store does not have the one pinned, made {locked_made[:16].replace('T', ' ')} UTC. "
            f"{NOT_SYNCED_YET}. To keep the pin until then, put {report.lockfile.name} back from git"
        )))
    elif (
        directory is None and is_pinned and locked_commit and not (declared or {}).get("commit")
        and (made_from := next((top for top in _noted_tops(store, newest) if os.path.isdir(top / newest.subdirectory)), None)) is not None
        and not _one_commit(newest.commit, locked_commit) and snapshot._is_before(made_from, newest.commit, locked_commit)
    ):
        # Named by its ID, it is given the snapshot made last, which may be of an old commit: one checked out and
        # built again for somebody's pin. Its date is new and its data old, so it is said, where git can tell
        from chartbook.identity import plain_line

        report.events.append(PinEvent("behind", key, detail=(
            f"moved back: the newest snapshot is of {newest.commit[:7]}, an earlier commit than the {locked_commit[:7]} pinned before, "
            f"made again {newest.made_at[:16].replace('T', ' ')} UTC. For the later one to be the newest, make a snapshot at "
            f"it (`chartbook run --snapshot` in {plain_line(str(made_from / newest.subdirectory), 300)}), and update again"
        )))

    records: dict[str, dict] = {}
    unlocked: set = set()
    # Of a snapshot from before 0.9.2: what it does not say, and a review of the asset is held to
    hashes = snapshot.hashes_to_review(newest, store, [name for name in selected_assets if in_lockfile(selected_assets[name])])
    for name in sorted(selected_assets):
        # `trained_on` is the owner's record, keyed in the owner's names,
        # and would read as asset IDs here that are not; it stays with the
        # snapshot. So does `keep`, the owner's intent about the owner's
        # store: a lockfile records what was got
        record = {k: v for k, v in snapshot.renamed(selected_assets[name], key).items() if k not in ("trained_on", "keep", *COMPANIONS)}
        if _structured_table(record) and record.get("content_hash"):
            record.update(_companions_as_locked(selected_assets[name]))
        record = snapshot.with_hashes_to_review(record, hashes.get(name))
        asset_id = record["id"]
        if not in_lockfile(record):
            # Not in the lockfile: read from this snapshot, and not pinned.
            # One that was not built is said so, as any asset is
            unlocked.add(asset_id)
            if record.get("content_hash"):
                report.events.append(PinEvent("unlocked", key, asset_id, detail=(record.get("ref") or {}).get("kind", "")))
            else:
                report.events.append(PinEvent("not_built", key, asset_id, detail=_where(record)))
            continue
        before = had.get(asset_id)
        old = (before or {}).get("content_hash")
        new = record.get("content_hash")
        declared_path = _where(record)
        if new is None:
            # Not built when the snapshot was made. A pin from an earlier
            # snapshot does not belong beside this one's commit.
            status = "let_go" if old else "not_built"
            report.events.append(PinEvent(status, key, asset_id, old=old, detail=declared_path))
        elif old is None:
            report.events.append(PinEvent("pinned", key, asset_id, new=new))
        elif old == new:
            report.events.append(PinEvent("kept", key, asset_id, old=old, new=new))
        else:
            report.events.append(PinEvent("moved", key, asset_id, old=old, new=new))
            if (record.get("ref") or {}).get("kind") == "dataframe":
                # Its rows beside the pin it had: new rows, or earlier rows changed
                from chartbook import standins

                # Said where it can be told without fetching a table; nothing of it stops an update
                told = standins.since(before, record, newest, store, read=standins.reads_here(store))
                if told:
                    report.rows_said[asset_id] = told
        records[asset_id] = record

    # What the lockfile has that this snapshot does not; one its owner no
    # longer marks `lock = true` is said already, as not pinned
    for asset_id in sorted(set(had) - set(records) - unlocked):
        old = had[asset_id].get("content_hash")
        if old:
            report.events.append(PinEvent("dropped", key, asset_id, old=old))
    # And what the snapshot it was pinned to had, outside the lockfile, that
    # this one does not: a chart its owner no longer declares
    if locked_commit and locked_made and not newest.same_moment(locked_commit, locked_made):
        earlier = _pinned_from(was, directory, newest, found)
        for name in sorted(set(earlier.assets) - set(newest.assets)) if earlier is not None else ():
            gone = snapshot.renamed(earlier.assets[name], key)
            if not in_lockfile(gone) and gone.get("content_hash") and gone["id"] not in had:
                report.events.append(PinEvent("dropped", key, gone["id"], old=gone["content_hash"]))
        # Which files of a folder changed, which the lockfile's one hash does not say
        for name in sorted(set(earlier.assets) & set(newest.assets)) if earlier is not None else ():
            asset_id = snapshot.renamed(newest.assets[name], key)["id"]
            pinned_at = (had.get(asset_id) or {}).get("content_hash")
            if asset_id in records and pinned_at and pinned_at == earlier.assets[name].get("content_hash"):
                told = files_changed_said(earlier.assets[name], newest.assets[name])
                if told:
                    report.files_said[asset_id] = told
        # And a column in another unit than before, which no hash says: the rows may be the same ones
        dataframes = {
            record["id"]: snapshot.renamed(record, key)["id"] for record in newest.assets.values() if (record.get("ref") or {}).get("kind") == "dataframe"
        }
        if earlier is not None and any(asset_id in records and asset_id in had for asset_id in dataframes.values()):
            from chartbook import standins

            if standins.reads_here(store):
                for own_id, told in snapshot.units_changed(earlier, newest, store).items():
                    if dataframes.get(own_id) in records:
                        report.units_said[dataframes[own_id]] = told

    # The labels the owner's manifest gave when the snapshot was made, each
    # pinned to the version it names (skipped in mode = "results")
    if results_only:
        labelled, unresolved = {}, []
    else:
        labelled, unresolved = snapshot.label_records(newest, key, store, found=found() if found and newest.labels else None)
    for asset_id, record in labelled.items():
        old = (had_labels.get(asset_id) or {}).get("content_hash")
        new = record["content_hash"]
        status = "pinned" if old is None else "kept" if old == new else "moved"
        report.events.append(PinEvent(status, key, asset_id, old=old, new=new))
        records[asset_id] = record
    for name, label, start, why in unresolved:
        ref = dataclasses.replace(AssetRef.from_dict(snapshot.renamed(newest.assets[name], key)["ref"]), rev=label)
        asset_id = str(ref)
        record = {k: v for k, v in snapshot.renamed(newest.assets[name], key).items() if k not in ("content_hash", "size_bytes", "files", "trained_on", "keep", *COMPANIONS)}
        missing = f"the label names version {start}, and {why}"
        records[asset_id] = {**record, "id": asset_id, "ref": ref.to_dict(), "label": label, "missing": missing}
        report.events.append(
            PinEvent(
                "not_built", key, asset_id,
                old=(had_labels.get(asset_id) or {}).get("content_hash"),
                detail=missing,
            )
        )
    for asset_id in sorted(set(had_labels) - set(records)):
        old = had_labels[asset_id].get("content_hash")
        if old:
            report.events.append(PinEvent("dropped", key, asset_id, old=old))

    report.snapshots[key] = newest
    if locked_commit and not newest.same_moment(locked_commit, locked_made):
        report.moved_on.add(key)
    location = {**listed["location"], "commit": newest.commit}
    if location.get("kind") == "store":
        # The repository it came from, which later pins and updates keep to
        location.pop("repository", None)
        for name in ("repository", "first_commit"):
            if identity.get(name):
                location[name] = identity[name]
    # The pipeline the snapshot is of, by its own ID, whatever the key: the
    # store keeps a snapshot by it
    listed = {**listed, "location": location, "snapshot": newest.made_at, "pinned_from": newest.pipeline}
    return records, listed


def _used_and_gone(
    key: str, directory: Optional[Path], was: Optional[dict], had: dict[str, dict], newest: "snapshot.Snapshot", found, declared: Optional[dict], report: PinReport,
) -> dict[str, list[str]]:
    """What an update would take from this project that it still uses: each asset the pin has and *newest* does not, with the lines that name it."""
    has = {snapshot.renamed(record, key)["id"] for record in newest.assets.values() if record.get("content_hash")}
    gone = {asset_id for asset_id, record in had.items() if record.get("content_hash")}
    earlier = _pinned_from(was, directory, newest, found)
    if earlier is not None:  # a chart or a note is in the snapshot alone, and not in the lockfile
        gone |= {snapshot.renamed(record, key)["id"] for record in earlier.assets.values() if record.get("content_hash")}
    gone -= has
    if not gone:
        return {}
    from chartbook.cited import lines_that_use

    project_dir = report.lockfile.parent
    project, dependencies = _read_pipeline(project_dir)
    return dict(sorted(lines_that_use(project_dir, project, gone, dependencies, {newest.pipeline: key}).items()))


def _still_used_said(key: str, used: dict[str, list[str]], newest: "snapshot.Snapshot", at_a_commit: bool, there: str) -> str:
    """Why an update left a pin where it is: what this project uses that the snapshot lacks, each with the lines that name it, and what to do."""
    one = len(used) == 1
    whose = "the snapshot" if at_a_commit else "its newest snapshot,"
    return "\n".join([
        f"{whose} at {newest.commit[:7]}{'' if at_a_commit else ','} no longer has what this project uses",
        *_say.first((f"{asset_id.split(':', 1)[-1]}: {_say.a_few(lines, 5)}" for asset_id, lines in used.items()), 10),
        f"Take {'it' if one else 'them'} out of these lines, or use something else there. Then:", f"  chartbook lock inputs --update {key}{there}",
    ])


def _pinned_from(was: Optional[dict], directory: Optional[Path], newest: "snapshot.Snapshot", found) -> Optional["snapshot.Snapshot"]:
    """The snapshot a dependency is pinned to, where the store has it still."""
    location = (was or {}).get("location", {})
    pipeline = pinned_pipeline(was, directory) or newest.pipeline
    try:
        return next(
            (taken for taken in (found() if found is not None else []) if taken.same_moment(location.get("commit"), (was or {}).get("snapshot")) and taken.pipeline == pipeline),
            None,
        )
    except (OSError, StoreError, snapshot.SnapshotError):
        return None  # a store that is away is said by the pin: this only names what else changed


def _posix_glob_match(path: str, pattern: str) -> bool:
    """Whether a POSIX relative *path* matches a glob *pattern*, as :func:`glob.glob` has it on disk: ``*`` and ``**`` pass over names that begin with a dot."""
    from chartbook.utils import _matches

    return _matches(path.split("/"), pattern.split("/"))


def _derive_pipeline_id_from_raw(raw: dict, entry: dict, project_dir: Path, fallback_key: str) -> Optional[str]:
    """Derive an upstream pipeline's canonical ID from its bare ``chartbook.toml`` without a checkout."""
    project = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    named = project.get("id")
    try:
        if isinstance(named, str) and named.strip():
            return validate_pipeline_id(named.strip())
        if entry.get("_from_id"):
            return validate_pipeline_id(entry["_from_id"])
        written = project.get("repo_url")
        for address in (written if isinstance(written, str) else "", entry.get("git") or ""):
            from_address = id_from_address(address) if address else None
            if from_address:
                return validate_pipeline_id(from_address)
        if entry.get("_resolved_path"):
            return derive_pipeline_id(project, Path(entry["_resolved_path"]))
        if entry.get("git"):
            url = local_url(entry["git"], project_dir)
            if url.startswith("file://"):
                from urllib.parse import urlparse
                from urllib.request import url2pathname

                url = url2pathname(urlparse(url).path)
            if url and "://" not in url and Path(url).is_dir():
                derived = derive_pipeline_id(project, Path(url))
                if derived.endswith(".git") and Path(url).name.endswith(".git") and len(derived) > 4:
                    derived = validate_pipeline_id(derived[:-4])
                return derived
        return validate_pipeline_id(fallback_key)
    except (OSError, ValueError):
        return None


def _read_claims_from_tree(
    entries: dict[str, tuple[str, str]],
    read_blobs: Callable[[Iterable[str]], dict[str, bytes]],
    origin: str,
) -> tuple[dict, dict[str, dict], dict[str, bytes], set[str]]:
    """Read ``chartbook.toml``, its ``[project] includes``, and the files its claims and tables name, directly from a git tree.

    Performs ZERO working-tree checkout. Rejects symlinks (mode ``120000``) and submodules
    (mode ``160000``) via *read_blobs*. Returns ``(raw_manifest, merged, file_blobs, outside)``:
    *merged* has each claim and each table a ``mode = "results"`` pin takes (:func:`in_results_mode`)
    by its local reference (``claim/x``, ``table/y``); *outside*, by the same, the field that reaches
    outside the repository.
    """
    if MANIFEST_NAME not in entries:
        raise ValueError(f"{origin} has no {MANIFEST_NAME}")
    manifest_blobs = read_blobs([MANIFEST_NAME])
    if MANIFEST_NAME not in manifest_blobs:
        raise ValueError(f"{origin} has no readable {MANIFEST_NAME}")
    raw = with_normal_paths(tomlfile.loads(tomlfile.text_of(manifest_blobs[MANIFEST_NAME], origin)))
    if not isinstance(raw, dict):
        raise ValueError(f"{origin}: {MANIFEST_NAME} did not parse to a table")

    merged: dict[str, dict] = {}
    claim_origin: dict[str, str] = {}
    for section, kind in (("claims", "claim"), ("tables", "table")):
        inline = raw.get(section)
        if inline is None:
            continue
        if not isinstance(inline, dict):
            raise ValueError(f"{origin}: [{section}] must be a table of tables")
        for name, c_entry in inline.items():
            if isinstance(c_entry, dict):
                merged[f"{kind}/{name}"] = dict(c_entry)
                claim_origin[f"{kind}/{name}"] = MANIFEST_NAME

    project = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    patterns = project.get("includes") if "includes" in project else project.get("claims")
    field_label = "includes" if "includes" in project else "claims"
    if isinstance(patterns, list) and patterns:
        from chartbook.manifest import ENTITY_SECTIONS

        matched_paths: list[str] = []
        seen_paths: set[str] = set()
        for pat in patterns:
            if not isinstance(pat, str) or not pat.strip():
                raise ValueError(f"{origin}: [project] {field_label} contains an empty or non-string pattern")
            if "\\" in pat:
                raise ValueError(f"{origin}: [project] {field_label} pattern {pat!r} contains backslashes")
            plain = snapshot.safe_relative(pat)
            if plain is None:
                raise ValueError(
                    f"{origin}: [project] {field_label} pattern {pat!r} is not a plain relative path inside the repository"
                )
            if any(ch in plain for ch in "*?["):
                for tree_path in sorted(entries):
                    if tree_path == MANIFEST_NAME:
                        continue
                    if _posix_glob_match(tree_path, plain) and tree_path not in seen_paths:
                        seen_paths.add(tree_path)
                        matched_paths.append(tree_path)
            else:
                if plain == MANIFEST_NAME:
                    raise ValueError(f"{origin}: [project] {field_label} cannot include {MANIFEST_NAME}")
                if plain not in entries:
                    raise ValueError(f"{origin}: [project] {field_label} entry {pat!r} was not found at this commit")
                if plain not in seen_paths:
                    seen_paths.add(plain)
                    matched_paths.append(plain)
        inc_blobs = read_blobs(matched_paths)
        for rel_path in matched_paths:
            blob = inc_blobs.get(rel_path)
            if blob is None:
                continue
            parsed = with_normal_paths(tomlfile.loads(tomlfile.text_of(blob, f"{origin}:{rel_path}")))
            bad_sections = sorted(k for k in parsed if k not in ENTITY_SECTIONS)
            if bad_sections:
                raise ValueError(
                    f"{origin}:{rel_path}: included manifest may only declare asset tables "
                    f"({', '.join(ENTITY_SECTIONS)}); found disallowed top-level {'table' if len(bad_sections) == 1 else 'tables'}: {', '.join(bad_sections)}"
                )
            for section, kind in (("claims", "claim"), ("tables", "table")):
                inc = parsed.get(section)
                if inc is None:
                    continue
                if not isinstance(inc, dict):
                    raise ValueError(f"{origin}:{rel_path}: [{section}] must be a table of tables")
                for name, c_entry in inc.items():
                    local = f"{kind}/{name}"
                    if local in merged:
                        raise ValueError(
                            f"{origin}:{rel_path}: duplicate {kind} ID {name!r} (already declared in {claim_origin[local]})"
                        )
                    if isinstance(c_entry, dict):
                        merged[local] = dict(c_entry)
                        claim_origin[local] = rel_path

    # Only what a results pin takes: a display-only table is drawn by a build, unless its owner locks it
    merged = {
        local: c_entry for local, c_entry in merged.items()
        if local.startswith("claim/") or hashing.table_is_structured(c_entry) or c_entry.get("lock") is True
    }

    # Gather all file paths referenced by claims and tables, enforcing safe_relative
    referenced: set[str] = set()
    outside_claims: dict[str, tuple[str, str]] = {}
    for local, c_entry in sorted(merged.items()):
        for field_name in _results_files(local, c_entry):
            val = c_entry.get(field_name)
            if isinstance(val, str) and val.strip():
                plain = snapshot.safe_relative(val)
                if plain is None:
                    outside_claims[local] = (field_name, val)
                    break
                referenced.add(plain)
        # A structured table's display file and preview where git tracks them: kept beside its bundle in the
        # snapshot the pin makes, never in its hash. One git ignores is not in the tree, and is not to hand
        if local.startswith("table/") and hashing.table_is_structured(c_entry) and local not in outside_claims:
            for field_name in ("path", "preview_path"):
                val = c_entry.get(field_name)
                plain = snapshot.safe_relative(val) if isinstance(val, str) and val.strip() else None
                if plain is not None and plain in entries and val != hashing.table_data_file(c_entry):
                    referenced.add(plain)

    file_blobs = read_blobs(sorted(referenced))
    # The code that each names, whose hash its record has: a review of its method is held to it
    whole = {**raw, "claims": {}, "tables": {}}
    for local, c_entry in merged.items():
        whole["claims" if local.startswith("claim/") else "tables"][local.partition("/")[2]] = c_entry
    code.give_the_hashes(whole, code.in_tree(whole, entries, read_blobs), merged)
    return raw, merged, file_blobs, outside_claims


def _results_files(local: str, entry: dict) -> tuple[str, ...]:
    """The fields of a claim's or a table's entry that name a file a ``mode = "results"`` pin reads from git."""
    if local.startswith("claim/"):
        return ("body_path", "data_path", "docs_path")
    if hashing.table_is_structured(entry):
        data_file = hashing.table_data_file(entry)
        field_name = "path" if data_file is not None and data_file == entry.get("path") else "data_path"
        return ((field_name,) if data_file is not None else ()) + ("docs_path",)
    return ("path", "docs_path")  # a display-only table its owner locks


def _with_lfs_files(blobs: dict[str, bytes], folder: Path) -> dict[str, bytes]:
    """Files read from the git of a folder, with each Git LFS pointer among them replaced by the file it stands for, where the folder has that very file."""
    for path, blob in blobs.items():
        if not blob.startswith(hashing.LFS_POINTER):
            continue
        with contextlib.suppress(OSError):
            here = (folder / path).read_bytes()
            if f"sha256:{hashlib.sha256(here).hexdigest()}" == _lfs_hash(blob):
                blobs[path] = here
    return blobs


def _lfs_pointer_of(kind: str, entry: dict, blobs: dict[str, bytes]) -> Optional[str]:
    """The file a claim or a table is made of that git keeps in Git LFS, so that only its pointer was read; None if there is none."""
    fields = ["body_path", "data_path", "table_path", "docs_path"]
    if kind == "table" and (not hashing.table_is_structured(entry) or hashing.table_data_file(entry) == entry.get("path")):
        fields.append("path")  # its data, or all there is of it; else a picture, which is not in its hash
    for declared in (entry.get(field_name) for field_name in fields):
        plain = snapshot.safe_relative(declared) if isinstance(declared, str) else None
        if plain is not None and blobs.get(plain, b"").startswith(hashing.LFS_POINTER):
            return plain
    return None


def _pin_claims_from_tree(
    key: str,
    merged: dict[str, dict],
    file_blobs: dict[str, bytes],
    outside_claims: dict[str, tuple[str, str]],
    had: dict[str, dict],
    may_move: bool,
    store: Store,
    report: PinReport,
    claim_staging: Path,
    commit_moved: bool = False,
    at_the_pin: bool = True,
) -> dict[str, dict]:
    """Pin the claims and tables read from a bare git tree into the store, each as its canonical bundle (a locked display-only table as its file).

    :param at_the_pin: Whether the tree is of the commit the records are
        pinned at, or are to be. One of another commit, read to say what has
        changed since, gives no display file: it may have been drawn again.
    """
    records: dict[str, dict] = {}
    of = report.pipelines.get(key)

    for local in sorted(merged):
        c_entry = merged[local]
        kind, name = local.split("/", 1)
        try:
            ref = AssetRef(kind=kind, name=name).in_pipeline(key)
        except ValueError:
            continue
        asset_id = str(ref)
        before = had.get(asset_id)
        old = (before or {}).get("content_hash")
        pointer = _lfs_pointer_of(kind, c_entry, file_blobs) if local not in outside_claims else None
        if pointer is not None:
            if old is not None and not commit_moved:
                _report_kept(before, key, store, report)
                records[asset_id] = before
                continue
            report.events.append(PinEvent("lfs", key, asset_id, old=old, detail=f"{pointer} {hashing.LFS_SAID}"))
            if kind == "claim":
                records[asset_id] = snapshot.claim_record(ref, key, c_entry, None, None)
            elif hashing.table_is_structured(c_entry):
                records[asset_id] = snapshot.table_record(ref, key, c_entry, None, None)
            else:
                records[asset_id] = snapshot.asset_record(ref, key, c_entry.get("path", ""), None, True)
            continue
        if kind == "table":
            record = _pin_table_from_tree(
                key, ref, name, c_entry, file_blobs, outside_claims.get(local), before, may_move, store, report,
                claim_staging, commit_moved, at_the_pin,
            )
            records[asset_id] = record
            continue

        if local in outside_claims:
            field_name, bad_val = outside_claims[local]
            report.events.append(
                PinEvent(
                    "outside",
                    key,
                    asset_id,
                    old=old,
                    detail=(
                        f"its {field_name} {bad_val!r} reaches outside the repository. "
                        f"Only a repository's own files are pinned"
                    ),
                )
            )
            records[asset_id] = snapshot.claim_record(ref, key, c_entry, None, None)
            continue

        # Resolve required blobs
        missing_parts: list[str] = []
        body_text: Optional[str] = None
        docs_text: Optional[str] = None
        payload_bytes: Optional[bytes] = None

        if isinstance(c_entry.get("body_path"), str) and c_entry["body_path"].strip():
            bp = snapshot.safe_relative(c_entry["body_path"])
            if bp not in file_blobs:
                missing_parts.append(f"body_path: {c_entry['body_path']}")
            else:
                body_text = tomlfile.text_of(file_blobs[bp], bp)

        fmt = hashing.claim_data_format(c_entry)
        if fmt == "toml" and isinstance(c_entry.get("data_path"), str) and c_entry["data_path"].strip():
            dp = snapshot.safe_relative(c_entry["data_path"])
            if dp not in file_blobs:
                missing_parts.append(f"data_path: {c_entry['data_path']}")
            else:
                payload_bytes = file_blobs[dp]
        elif fmt == "csv" and isinstance(c_entry.get("table_path"), str) and c_entry["table_path"].strip():
            tp = snapshot.safe_relative(c_entry["table_path"])
            if tp not in file_blobs:
                missing_parts.append(f"table_path: {c_entry['table_path']}")
            else:
                payload_bytes = file_blobs[tp]

        if isinstance(c_entry.get("docs_path"), str) and c_entry["docs_path"].strip():
            docp = snapshot.safe_relative(c_entry["docs_path"])
            if docp in file_blobs:
                docs_text = tomlfile.text_of(file_blobs[docp], docp)
            else:
                # Not in the commit (git ignores it, or it was never committed): the owner's snapshot hashes
                # the write-up its working tree has, so a hash made without it would be another claim's
                missing_parts.append(f"docs_path: {c_entry['docs_path']} {NOT_COMMITTED}")

        if missing_parts:
            detail = "; ".join(missing_parts)
            if old is not None and not commit_moved:
                _report_kept(before, key, store, report)
                records[asset_id] = before
            else:
                status = "let_go" if (old is not None and commit_moved) else "not_built"
                report.events.append(PinEvent(status, key, asset_id, old=old, detail=detail))
                records[asset_id] = snapshot.claim_record(ref, key, c_entry, None, None)
            continue

        _, current = hashing.hash_claim(
            c_entry,
            body_text=body_text,
            docs_text=docs_text,
            payload_bytes=payload_bytes,
            reviewed=False,
        )
        hashes = hashing.claim_hashes(hashing.claim_definition_bytes(c_entry, None, body_text=body_text, docs_text=docs_text), c_entry)

        def _stage_and_put() -> StoredObject:
            safe_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
            bundle_dir = claim_staging / safe_key / name  # noqa: B023 - called in this turn of the loop
            hashing.stage_claim_bundle(
                c_entry,  # noqa: B023 - called in this turn of the loop
                None,
                bundle_dir,
                body_text=body_text,  # noqa: B023 - called in this turn of the loop
                docs_text=docs_text,  # noqa: B023 - called in this turn of the loop
                payload_bytes=payload_bytes,  # noqa: B023 - called in this turn of the loop
            )
            return store.put(bundle_dir, links=PIN_LINKS, base=None, key=key, place=f"{snapshot.CLAIMS_DIR}/{name}")  # noqa: B023 - called in this turn of the loop

        if old is None or may_move:
            stored = _stage_and_put()
            if old is None:
                status = "pinned"
            elif current.content_hash == old:
                status = "kept"
            else:
                # At the same commit its files are the same: only how they are hashed changed (a newer ChartBook)
                status = "moved" if commit_moved else "rehashed"
            report.events.append(PinEvent(status, key, asset_id, old=old, new=stored.content_hash))
            records[asset_id] = snapshot.claim_record(ref, key, c_entry, hashes, stored)
            continue

        same = current.content_hash == old
        unsynced = _incomplete(store, before, of) if store.has(old, of) else None
        if unsynced:
            report.events.append(PinEvent("unsynced", key, asset_id, old=old, new=old, detail=unsynced))
        elif store.has(old, of):
            report.events.append(PinEvent("kept" if same else "stale", key, asset_id, old=old, new=old))
        elif same:
            _stage_and_put()
            report.events.append(PinEvent("restored", key, asset_id, old=old, new=old))
        else:
            report.events.append(
                PinEvent(
                    "lost", key, asset_id, old=old,
                    detail=GONE_FROM_BOTH,
                )
            )
        records[asset_id] = before

    for asset_id in sorted(set(had) - set(records)):
        old = had[asset_id].get("content_hash")
        if not old:
            continue
        if may_move:
            report.events.append(PinEvent("dropped", key, asset_id, old=old))
        else:
            records[asset_id] = had[asset_id]
            _report_kept(had[asset_id], key, store, report)
    return records


def _pin_table_from_tree(
    key: str,
    ref: AssetRef,
    name: str,
    entry: dict,
    file_blobs: dict[str, bytes],
    outside: Optional[tuple[str, str]],
    before: Optional[dict],
    may_move: bool,
    store: Store,
    report: PinReport,
    staging: Path,
    commit_moved: bool = False,
    at_the_pin: bool = True,
) -> dict:
    """Pin one table read from a bare git tree: a structured table as its bundle, the same bytes a snapshot holds; a display-only table its owner locks, as its file."""
    asset_id = str(ref)
    old = (before or {}).get("content_hash")
    of = report.pipelines.get(key)
    structured = hashing.table_is_structured(entry)

    def not_pinned() -> dict:
        if structured:
            return snapshot.table_record(ref, key, entry, None, None)
        return snapshot.asset_record(ref, key, entry.get("path", ""), None, True)

    if outside is not None:
        field_name, bad_val = outside
        report.events.append(
            PinEvent(
                "outside", key, asset_id, old=old,
                detail=f"its {field_name} {bad_val!r} reaches outside the repository. Only a repository's own files are pinned",
            )
        )
        return not_pinned()

    def blob_of(field_name: str) -> Optional[bytes]:
        declared = entry.get(field_name)
        plain = snapshot.safe_relative(declared) if isinstance(declared, str) else None
        return file_blobs.get(plain) if plain is not None else None

    docs_blob = blob_of("docs_path")
    docs_text = tomlfile.text_of(docs_blob, entry["docs_path"]) if docs_blob is not None else None
    payload: Optional[bytes] = None
    missing = ""
    if docs_blob is None and isinstance(entry.get("docs_path"), str) and entry["docs_path"].strip():
        # As a claim's: a write-up the commit lacks would give the table another hash than its owner's snapshot
        missing = f"docs_path: {entry['docs_path']} {NOT_COMMITTED}"
    elif structured:
        data_file = hashing.table_data_file(entry)
        if data_file is not None:
            field_name = "path" if data_file == entry.get("path") else "data_path"
            payload = blob_of(field_name)
            if payload is None:
                missing = f"{field_name}: {data_file}"
    else:
        payload = blob_of("path")
        if payload is None:
            missing = f"path: {entry.get('path')}"
    if missing:
        if old is not None and not commit_moved:
            _report_kept(before, key, store, report)
            return before
        status = "let_go" if (old is not None and commit_moved) else "not_built"
        report.events.append(PinEvent(status, key, asset_id, old=old, detail=missing))
        return not_pinned()

    safe_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    declared = snapshot.safe_relative(entry.get("path"))
    target = staging / safe_key / "tables" / name / Path(declared or name).name
    if structured:
        spec_hash, current = hashing.hash_table(entry, None, docs_text=docs_text, payload_bytes=payload)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        spec_hash, current = None, hashing.hash_file(target)

    def stage_and_put() -> StoredObject:
        if structured:
            bundle_dir = staging / safe_key / "table_bundles" / name
            hashing.stage_table_bundle(entry, None, bundle_dir, docs_text=docs_text, payload_bytes=payload)
            stored = store.put(bundle_dir, links=PIN_LINKS, base=None, key=key, place=f"{snapshot.TABLE_BUNDLES_DIR}/{name}")
            if at_the_pin:
                _with_companions(store, key, asset_id, _those_pinned(companions_from_tree(), before, may_move))
            return stored
        return store.put(target, links=PIN_LINKS, base=None, key=key, place=declared)

    def companions_from_tree() -> list[tuple[str, Path, str]]:
        """Its display file and preview as the tree has them, written out to be put: none git ignores."""
        found = []
        for which, field_name in (("display", "path"), ("preview", "preview_path")):
            rel = entry.get(field_name)
            if not isinstance(rel, str) or rel == hashing.table_data_file(entry):
                continue
            blob = blob_of(field_name)
            plain = snapshot.safe_relative(rel)
            if blob is None or plain is None or blob.startswith(hashing.LFS_POINTER):
                continue
            written = staging / safe_key / "table_companions" / name / which / Path(plain).name
            written.parent.mkdir(parents=True, exist_ok=True)
            written.write_bytes(blob)
            found.append((which, written, rel))
        return found

    def record_of(stored: StoredObject) -> dict:
        if structured:
            return snapshot.table_record(ref, key, entry, spec_hash, stored)
        record = snapshot.asset_record(ref, key, entry["path"], stored, True, locked=True)
        # What a review of its method is held to, as a pin of its whole project has it
        if entry.get("code_hash"):
            code._before_its_content(record, "code_hash", entry["code_hash"])
        code._before_its_content(record, "method_hash", hashing.method_hash("table", entry, docs_text=docs_text))
        return record

    if old is None or may_move:
        stored = stage_and_put()
        status = "pinned" if old is None else ("kept" if stored.content_hash == old else "moved" if commit_moved else "rehashed")
        report.events.append(PinEvent(status, key, asset_id, old=old, new=stored.content_hash))
        return record_of(stored)

    same = current.content_hash == old
    unsynced = _incomplete(store, before, of) if store.has(old, of) else None
    if unsynced:
        report.events.append(PinEvent("unsynced", key, asset_id, old=old, new=old, detail=unsynced))
    elif store.has(old, of):
        drawn = companions_from_tree() if same and structured else []
        # Drawn again since the commit pinned: an update takes it, as it takes changed data
        redrawn = [] if at_the_pin or not same or not structured else _drawn_otherwise(drawn, before)
        putting = _those_pinned(drawn, before, may_move) if at_the_pin else []
        status = "stale" if redrawn or not same else "restored" if _put_back(putting, before, store, of) else "kept"
        report.events.append(PinEvent(status, key, asset_id, old=old, new=old, detail=_redrawn_said(redrawn) if redrawn else ""))
        if putting:
            # Its display file and preview, where no snapshot of the commit pinned holds them any more (`store gc`
            # removed the owner's that did): put again, as a snapshot this pin makes. Nothing is written where one does
            stage_and_put()
    elif same:
        stage_and_put()
        report.events.append(PinEvent("restored", key, asset_id, old=old, new=old))
    else:
        report.events.append(
            PinEvent("lost", key, asset_id, old=old, detail=GONE_FROM_BOTH)
        )
    return before


def _sync_results_only_git(
    key: str,
    entry: dict,
    was: Optional[dict],
    listed: dict,
    had_assets: dict[str, dict],
    may_move: bool,
    project_dir: Path,
    git_cache: GitCache,
    store: Store,
    report: PinReport,
    claim_staging: Path,
    found: Optional[Callable[[], list]] = None,
) -> tuple[dict[str, dict], dict]:
    """Pin a ``git`` dependency declared with ``mode = "results"`` using zero-checkout bare-git blob reads.

    A pin that stays is told what a newer snapshot in the store changes, in
    the words of a pin from the store (:func:`_against_newer`). Its
    repository is not asked, since a pin that stays fetches nothing
    (:func:`_newer_in_store`): a commit that is in no store is not known of.

    :param found: What lists the snapshots of the store, for a pin in a
        project: with none, nothing is said of a newer snapshot (a check, or
        a fill of the store from git, pins nothing).
    """
    url = local_url(entry["git"], project_dir)
    shown = strip_url_credentials(entry["git"])
    rev = entry.get("rev")
    locked_commit = (was or {}).get("location", {}).get("commit")
    fetched_now = False
    failure: Optional[str] = None
    commit: Optional[str] = None

    try:
        if locked_commit and not may_move:
            if _declared_elsewhere(was, listed):
                report.events.append(PinEvent("relocated", key, detail=_described_now(was, listed)))
            was_loc = (was or {}).get("location") or {}
            if was_loc.get("kind") == "git" and was_loc.get("url"):
                url = local_url(was_loc["url"], project_dir)
                shown = strip_url_credentials(was_loc["url"])
            commit = locked_commit
            if not _has_commit(git_cache, url, commit):
                git_cache.fetch_commit(url, commit)
                report.events.append(PinEvent("fetched", key, detail=f"{shown} at {commit[:7]}"))
                fetched_now = True
            listed = {**was, "location": dict(was["location"])}
        else:
            commit = git_cache.resolve_bare(url, rev)
            named = f" ({rev})" if rev and rev != commit else ""
            report.events.append(PinEvent("fetched", key, detail=f"{shown} at {commit[:7]}{named}"))
            listed = {**listed, "location": {**listed["location"], "commit": commit}}
            fetched_now = True
    except (GitError, ValueError, OSError) as error:
        failure = f"could not fetch {shown}: {_said_of(strip_url_credentials(url), error)}"
        commit = None
        listed = was if was is not None else listed

    raw: Optional[dict] = None
    merged: dict[str, dict] = {}
    file_blobs: dict[str, bytes] = {}
    outside_claims: dict[str, tuple[str, str]] = {}

    if commit is not None:
        try:
            entries = git_cache.tree_entries(url, commit)
            raw, merged, file_blobs, outside_claims = _read_claims_from_tree(
                entries,
                lambda paths: git_cache.read_blobs(url, commit, paths, entries=entries),
                f"{shown}@{commit[:7]}",
            )
        except (GitError, ValueError, OSError) as error:
            failure = str(error)
            commit = None

    if commit is not None and entry.get("_from_id") and raw is not None:
        project = raw.get("project") if isinstance(raw.get("project"), dict) else {}
        named_id = project.get("id") if isinstance(project.get("id"), str) and project.get("id") else None
        first = _first_commit_of(git_cache, url, commit)
        pinned_at = (was or {}).get("location", {})
        same = pinned_at.get("pipeline") == entry["_from_id"] and not entry.get("_repository")
        recorded = pinned_at.get("first_commit") if same else None
        pinned_commit = pinned_at.get("commit") if same else None
        source = f"{shown} ({entry.get('_from', '[resolve] default_host')})"
        why = f"got from its repository, {source}"
        if named_id and named_id != entry["_from_id"]:
            failure = f"{why}, and that repository's chartbook.toml gives the ID {named_id}, not {entry['_from_id']}"
            commit = None
            listed = was if was is not None else _dependency_entry(key, entry)
        elif first and recorded and first != recorded:
            failure = (
                f"{why}, and that repository's history begins at {first[:7]}, not at {recorded[:7]} as the one it was pinned from"
            )
            commit = None
            listed = was if was is not None else _dependency_entry(key, entry)
        elif not recorded and pinned_commit and not _has_commit(git_cache, url, pinned_commit, fetch=True):
            failure = f"{why}, and that repository does not have {pinned_commit[:7]}, the commit it was pinned at"
            commit = None
            listed = was if was is not None else _dependency_entry(key, entry)
        elif first:
            listed = {**listed, "location": {**listed["location"], "first_commit": first}}

    if commit is None:
        pinned = any(record.get("content_hash") for record in had_assets.values())
        lost = any(
            record.get("content_hash") and not store.has(record["content_hash"], report.pipelines.get(key))
            for record in had_assets.values()
        )
        if failure and (may_move or not pinned or lost):
            report.events.append(PinEvent("unfetched", key, detail=failure))
        for record in had_assets.values():
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
        return dict(had_assets), listed

    commit_was = (was or {}).get("location", {}).get("commit")
    # Hashed anew ("rehashed") only at the same commit of the same repository: another is a move
    commit_moved = bool(commit_was and commit != commit_was) or _source_moved(was, listed)
    said_before = len(report.events)
    records = _pin_claims_from_tree(
        key, merged, file_blobs, outside_claims, had_assets, may_move, store, report, claim_staging, commit_moved
    )
    if found is not None and commit_was:
        newer, unpushed = _newer_in_store(key, was, url, rev, commit, git_cache, store, found, just_asked=may_move)
        taken = newer or unpushed
        theirs, drawn = (taken.content(), taken.companion_content()) if taken is not None else ({}, {})
        changed = {}
        for position, event in enumerate(report.events[said_before:], said_before):
            record = records.get(event.asset or "")
            # One that could not be pinned, or whose bytes are lost, has more pressing things said of it
            if taken is not None and record is not None and record.get("content_hash") and event.status in ("kept", "restored", "moved", "redrawn", "rehashed", "pinned"):
                status, why = _against_newer(record, theirs, drawn)
                if status == "stale":
                    changed[position] = why
        if newer is not None:
            for position, why in changed.items():
                if report.events[position].status == "kept":
                    report.events[position] = dataclasses.replace(report.events[position], status="stale", detail=why)
        elif unpushed is not None and changed:
            # No line that moves the pin: the repository was asked since, and an update would find nothing there
            report.events.append(PinEvent("behind", key, detail=(
                f"the store has a newer snapshot of it, at {unpushed.commit[:7]}, and its repository did not have that commit when it was "
                f"last asked. Once its owner pushes it, an update moves the pin"
            )))
    if raw is not None and (fetched_now or records != had_assets):
        of_clone = _derive_pipeline_id_from_raw(raw, entry, project_dir, key)
        listed = {k: v for k, v in listed.items() if k != "pinned_from"}
        if of_clone:
            listed["pinned_from"] = of_clone
    return records, listed


def _newer_in_store(
    key: str, was: Optional[dict], url: str, rev: Optional[str], commit: str, git_cache: GitCache, store: Store, found: Callable[[], list],
    just_asked: bool = False,
) -> tuple[Optional["snapshot.Snapshot"], Optional["snapshot.Snapshot"]]:
    """The newest snapshot the store holds of a ``mode = "results"`` dependency pinned from git that an update would move its pin to.

    Nothing is fetched. The store says which snapshots there are, and the
    repository's clone in the git cache says how their commits stand to
    *commit*, the one pinned. Each snapshot is asked about, the newest
    first, and passed over where it is no news to this pin:

    - one of another repository that gives itself the same ID
      (:func:`_newest_in_store`);
    - one of the commit pinned or of an earlier one, or one made before the
      pinned commit was;
    - one of a commit on another branch than the pin follows, as the clone
      has them: an update would not move to it.

    One of a commit the clone lacks is news until the repository is asked
    again. Where it was asked since the snapshot was made, and still lacks
    the commit, an update finds nothing: that snapshot is given apart, for
    the pin to say so.

    :param rev: The branch the pin follows, None for the default one. A tag
        or a commit is a version somebody chose, and nothing is newer than it.
    :param just_asked: Whether the repository was fetched for this very pin.
    :returns: The snapshot an update would move to, or would ask for; and
        the newest whose commit the repository did not have when last asked.
    """
    from chartbook.gitcache import _FULL_COMMIT, DEFAULT_REF

    nothing = None, None
    if not _FULL_COMMIT.match(commit):
        return nothing  # only a full commit hash reaches git
    environment = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARIABLES}
    clone = git_cache.repo_path(url)

    def ask(*arguments: str) -> Optional[str]:
        """What git says of the clone; None where it says no."""
        try:
            done = subprocess.run(
                [*_GIT, f"--git-dir={clone}", *arguments],
                capture_output=True, text=True, timeout=60, env={**environment, "GIT_OPTIONAL_LOCKS": "0"}, encoding="utf-8", errors="replace",
            )
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    repository = strip_url_credentials(url)
    location = (was or {}).get("location") or {}
    # Told by its address, which tells it from a fork; a repository on this disk has none, and is told by its first commit
    named = bool(repository_key(repository))
    tip = committed = first = None
    asked = 0.0
    unpushed = None
    passed: set = set()
    try:
        every = found()
        pipeline = (was or {}).get("pinned_from") or key
        while True:
            left = [one for one in every if one.commit not in passed]
            if not any(one.pipeline == pipeline for one in left):
                return None, unpushed
            if first is None:
                first = location.get("first_commit") or _first_commit_of(git_cache, url, commit)
            newest, _, _ = _newest_in_store(
                pipeline, None, store, repository, found=left, first_commit=None if named else first or None, named=named, quiet=True,
            )
            if newest is None:
                return None, unpushed
            passed.add(newest.commit)
            if not _FULL_COMMIT.match(newest.commit) or newest.commit == commit:
                continue
            if tip is None:
                follows = f"refs/heads/{rev}" if rev else DEFAULT_REF
                if rev and ask("rev-parse", "--verify", "--quiet", f"refs/tags/{rev}") is not None:
                    return nothing
                tip = ask("rev-parse", "--verify", "--quiet", f"{follows}^{{commit}}")
                dated = ask("show", "-s", "--format=%ct", commit)
                if not tip or not dated:
                    return nothing
                committed = int(dated)
                # git writes this file on each fetch, and leaves it empty where the fetch failed
                head = clone / "FETCH_HEAD"
                asked = head.stat().st_mtime if head.is_file() and head.stat().st_size else 0.0
            made = snapshot._made_at(newest).timestamp()
            if made <= committed:
                return None, unpushed
            if ask("cat-file", "-e", f"{newest.commit}^{{commit}}") is None:
                if not just_asked and made > asked:
                    return newest, None
                unpushed = unpushed or newest
            elif ask("merge-base", "--is-ancestor", newest.commit, commit) is None and ask("merge-base", "--is-ancestor", newest.commit, tip) is not None:
                return newest, None
    except StoreNotAvailableError:
        raise  # as for a pin from the store: what it has is not known, and that is said
    except (StoreError, snapshot.SnapshotError, OSError, ValueError, AttributeError, TypeError):
        return nothing


def _results_paths(parsed: object) -> tuple[set[str], bool]:
    """The files a ``mode = "results"`` pin reads that one manifest's entries name, and whether it declares anything such a pin takes.

    Its claims' files, and of its tables only those a results pin takes
    (:func:`_results_files`): a structured table's data file and write-up,
    a display-only table's file where its owner locks it. Never a display
    file the pin does not take, which a build redraws.
    """
    found: set[str] = set()
    declares = False
    if not isinstance(parsed, dict):
        return found, declares
    for section, kind in (("claims", "claim"), ("tables", "table")):
        entries = parsed.get(section)
        for c_entry in entries.values() if isinstance(entries, dict) else ():
            if not isinstance(c_entry, dict):
                continue
            if kind == "table" and not hashing.table_is_structured(c_entry) and c_entry.get("lock") is not True:
                continue
            declares = True
            for field_name in _results_files(f"{kind}/", c_entry):
                val = c_entry.get(field_name)
                plain = snapshot.safe_relative(val) if isinstance(val, str) and val.strip() else None
                if plain:
                    found.add(plain)
    return found, declares


def _dirty_claim_files(dep_dir: Path, code: snapshot.Code, head_entries: dict[str, tuple[str, str]]) -> list[str]:
    """Return pipeline-relative uncommitted paths in *dep_dir* that a ``mode = "results"`` pin would read.

    That is ``chartbook.toml``, each included manifest that declares a
    claim or a table such a pin takes, and the files those entries name
    (:func:`_results_paths`), as the working tree and ``HEAD`` each have
    them, so edits, additions and deletions are all caught. A display file
    the pin never takes may be dirty: a build redraws it.
    """
    changes = snapshot.uncommitted(dep_dir)
    if not changes:
        return []
    prefix = (code.subdirectory.strip("/") + "/") if code.subdirectory else ""
    changed_rel: list[str] = []
    for line in changes:
        raw_path = line[3:].split(" -> ")[-1].strip()
        if prefix and raw_path.startswith(prefix):
            raw_path = raw_path[len(prefix):]
        elif prefix:
            continue
        changed_rel.append(raw_path)

    claim_paths: set[str] = {MANIFEST_NAME}
    include_globs: list[str] = []
    for source_raw in (_safe_read_raw(dep_dir), _safe_read_head_raw(code)):
        if not isinstance(source_raw, dict):
            continue
        project = source_raw.get("project") if isinstance(source_raw.get("project"), dict) else {}
        patterns = project.get("includes") if "includes" in project else project.get("claims")
        if isinstance(patterns, list):
            for pat in patterns:
                if isinstance(pat, str) and pat.strip():
                    plain = snapshot.safe_relative(pat)
                    if plain:
                        include_globs.append(plain)
        claim_paths |= _results_paths(source_raw)[0]

    # The included manifests, as the working tree has them: each is read on its own
    base = dep_dir.resolve()
    unread: set[str] = set()
    read_here: set[str] = set()
    try:
        from chartbook.manifest import read_merged_manifest_with_files

        _, _, w_files, _ = read_merged_manifest_with_files(dep_dir)
    except (OSError, ValueError):
        w_files = []
    for wf in w_files:
        try:
            rel = wf.resolve().relative_to(base).as_posix()
        except ValueError:
            continue
        if rel == MANIFEST_NAME:
            continue
        read_here.add(rel)
        try:
            found, declares = _results_paths(with_normal_paths(tomlfile.read(wf)))
        except (OSError, ValueError):
            unread.add(rel)
            continue
        claim_paths |= found
        if declares:
            claim_paths.add(rel)

    # And as HEAD has them, so deleting or editing one, or a file it names, is caught
    if include_globs:
        from chartbook.gitcache import read_blobs_in_repo

        head_included = [
            p for p in sorted(head_entries)
            if p != MANIFEST_NAME and any(_posix_glob_match(p, g) for g in include_globs)
        ]
        if head_included:
            with contextlib.suppress(GitError, ValueError, OSError):
                head_blobs = read_blobs_in_repo(
                    code.top, code.commit, head_included, subdirectory=code.subdirectory, entries=head_entries
                )
                for rel_p, blob in head_blobs.items():
                    try:
                        found, declares = _results_paths(with_normal_paths(tomlfile.loads(tomlfile.text_of(blob, rel_p))))
                    except ValueError:
                        unread.add(rel_p)
                        continue
                    claim_paths |= found
                    if declares:
                        claim_paths.add(rel_p)

    dirty: list[str] = []
    for rel in changed_rel:
        if rel in claim_paths or rel in unread:
            dirty.append(rel)
        elif rel not in read_here and rel.endswith(".toml") and any(_posix_glob_match(rel, g) for g in include_globs):
            # An included manifest the merged read did not reach (it refused the manifest): read alone
            try:
                if _results_paths(with_normal_paths(tomlfile.read(dep_dir / rel)))[1]:
                    dirty.append(rel)
            except FileNotFoundError:
                continue  # deleted: what HEAD had of it is read above
            except (OSError, ValueError):
                dirty.append(rel)
    return sorted(set(dirty))


def _safe_read_raw(dep_dir: Path) -> Optional[dict]:
    try:
        return _read_manifest_file(dep_dir)
    except (OSError, ValueError):
        return None


def _safe_read_head_raw(code: snapshot.Code) -> Optional[dict]:
    from chartbook.gitcache import read_blobs_in_repo

    try:
        blobs = read_blobs_in_repo(code.top, code.commit, [MANIFEST_NAME], subdirectory=code.subdirectory)
        if MANIFEST_NAME not in blobs:
            return None
        return with_normal_paths(tomlfile.loads(tomlfile.text_of(blobs[MANIFEST_NAME], MANIFEST_NAME)))
    except (GitError, OSError, ValueError):
        return None


def _sync_results_only_path(
    key: str,
    dep_dir: Path,
    was: Optional[dict],
    listed: dict,
    had_assets: dict[str, dict],
    had_labels: dict[str, dict],
    may_move: bool,
    store: Store,
    report: PinReport,
    claim_staging: Path,
) -> tuple[dict[str, dict], dict]:
    """Pin a local ``path`` dependency declared with ``mode = "results"`` from its git ``HEAD`` tree."""
    from chartbook.gitcache import read_blobs_in_repo, tree_entries_in_repo
    from chartbook.run import in_its_folder

    had_all = {**had_assets, **had_labels}
    is_pinned = holds_a_pin(was, had_all)
    locked_commit = (was or {}).get("location", {}).get("commit")

    if is_pinned and not may_move:
        moved = None if was is None or _declared_elsewhere(was, listed) else _results_folder_moved(was, dep_dir)
        if was is not None and (moved or _declared_elsewhere(was, listed)):
            detail = _described_now(was, listed) + (f", now the folder {moved[1]} of its repository, not {moved[0]}" if moved else "")
            report.events.append(PinEvent("relocated", key, detail=detail))
            kept_entry = {**was, "location": dict(was["location"])}
            for record in had_all.values():
                if record.get("content_hash"):
                    _report_kept(record, key, store, report)
            return dict(had_all), kept_entry

        # Already pinned in mode = "results" at locked_commit: stay at locked_commit (never move)
        kept_entry = {**was, "location": dict(was["location"])}
        if locked_commit and dep_dir.is_dir():
            try:
                code = snapshot.code_of(dep_dir)
                head_entries = tree_entries_in_repo(code.top, code.commit, code.subdirectory)
                _, head_merged, head_blobs, head_outside = _read_claims_from_tree(
                    head_entries,
                    lambda paths: _with_lfs_files(read_blobs_in_repo(
                        code.top, code.commit, paths, subdirectory=code.subdirectory, entries=head_entries
                    ), dep_dir),
                    f"{dep_dir}@{code.commit[:7]}",
                )
                if locked_commit != code.commit:
                    # A claim or a table that is new there is not of the commit pinned: an update takes it
                    held = {(record.get("ref") or {}).get("kind", "") + "/" + (record.get("ref") or {}).get("name", "") for record in had_assets.values() if record.get("content_hash")}
                    new = sorted(set(head_merged) - held)
                    head_merged = {name: entry for name, entry in head_merged.items() if name in held}
                    if new:
                        shown = ", ".join(new[:5]) + (f" and {len(new) - 5} more" if len(new) > 5 else "")
                        report.events.append(PinEvent("passed_over", key, detail=f"New there since it was pinned: {shown}. `chartbook lock inputs --update {key}{in_its_folder(report.lockfile.parent)}` takes what is new"))
                # If store is missing bytes, try restoring from locked_commit in the same git repo
                of = report.pipelines.get(key)
                needs_restore = any(
                    r.get("content_hash") and not store.has(r["content_hash"], of) for r in had_assets.values()
                )
                if needs_restore and locked_commit != code.commit:
                    try:
                        pin_entries = tree_entries_in_repo(code.top, locked_commit, code.subdirectory)
                        _, pin_merged, pin_blobs, pin_outside = _read_claims_from_tree(
                            pin_entries,
                            lambda paths: _with_lfs_files(read_blobs_in_repo(
                                code.top, locked_commit, paths, subdirectory=code.subdirectory, entries=pin_entries
                            ), dep_dir),
                            f"{dep_dir}@{locked_commit[:7]}",
                        )
                        records = _pin_claims_from_tree(
                            key, pin_merged, pin_blobs, pin_outside, had_assets, False, store, report, claim_staging
                        )
                        return records, kept_entry
                    except (GitError, ValueError, OSError):
                        pass
                records = _pin_claims_from_tree(
                    key, head_merged, head_blobs, head_outside, had_assets, False, store, report, claim_staging,
                    at_the_pin=locked_commit == code.commit,
                )
                if locked_commit != code.commit and any(
                    _companions_not_named(r) or _lacks_bytes(store, r, of) for r in had_assets.values() if _structured_table(r)
                ):
                    # A display file or preview the lockfile does not name yet, or the store has lost: as the commit
                    # pinned has it, never as the folder's own commit has it now. What is said is said above
                    with contextlib.suppress(GitError, ValueError, OSError):
                        pin_entries = tree_entries_in_repo(code.top, locked_commit, code.subdirectory)
                        _, pin_merged, pin_blobs, pin_outside = _read_claims_from_tree(
                            pin_entries,
                            lambda paths: _with_lfs_files(read_blobs_in_repo(
                                code.top, locked_commit, paths, subdirectory=code.subdirectory, entries=pin_entries
                            ), dep_dir),
                            f"{dep_dir}@{locked_commit[:7]}",
                        )
                        quiet = PinReport(lockfile=report.lockfile, pipelines=report.pipelines)
                        _pin_claims_from_tree(
                            key, pin_merged, pin_blobs, pin_outside, had_assets, False, store, quiet, claim_staging / "at_the_pin"
                        )
                return records, kept_entry
            except (snapshot.SnapshotError, GitError, ValueError, OSError):
                pass
        for record in had_assets.values():
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
        return dict(had_assets), kept_entry

    # First pin or --update: read HEAD tree cleanly and refuse dirty claim files
    try:
        code = snapshot.code_of(dep_dir)
        head_entries = tree_entries_in_repo(code.top, code.commit, code.subdirectory)
    except (snapshot.SnapshotError, GitError, ValueError, OSError) as error:
        report.events.append(PinEvent("unreachable", key, detail=f"cannot read git HEAD of {dep_dir}: {error}"))
        for record in had_all.values():
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
        return dict(had_all), (was if was is not None else listed)

    try:
        dirty = _dirty_claim_files(dep_dir, code, head_entries)
    except (snapshot.SnapshotError, GitError, ValueError, OSError) as error:
        # A damaged index, or a filter of its own that git runs only in a folder you trust
        report.events.append(PinEvent(
            "unreachable", key, detail=f"git cannot say what is not committed in {dep_dir}: {str(error).rstrip('.')}",
        ))
        for record in had_all.values():
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
        return dict(had_all), (was if was is not None else listed)
    if dirty:
        shown = ", ".join(dirty[:8]) + (f" and {len(dirty) - 8} more" if len(dirty) > 8 else "")
        report.events.append(
            PinEvent(
                "unreachable",
                key,
                detail=(
                    f'{dep_dir} has uncommitted changes to claim or table files ({shown}). '
                    f'Commit them first before pinning with mode = "results".'
                ),
            )
        )
        for record in had_all.values():
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
        return dict(had_all), (was if was is not None else listed)

    try:
        raw, merged, file_blobs, outside_claims = _read_claims_from_tree(
            head_entries,
            lambda paths: _with_lfs_files(read_blobs_in_repo(
                code.top, code.commit, paths, subdirectory=code.subdirectory, entries=head_entries
            ), dep_dir),
            f"{dep_dir}@{code.commit[:7]}",
        )
    except (GitError, ValueError, OSError) as error:
        report.events.append(PinEvent("unreachable", key, detail=str(error)))
        for record in had_all.values():
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
        return dict(had_all), (was if was is not None else listed)

    of_pipeline = _derive_pipeline_id_from_raw(raw, {"_resolved_path": dep_dir}, dep_dir, key)
    pinned_before = (was or {}).get("pinned_from") or key
    if was is not None and of_pipeline and of_pipeline not in (pinned_before, key):
        # Its path names another pipeline now (the folder that cites it moved, say): taking that one under
        # this key would read another pipeline's results as this one's
        report.events.append(
            PinEvent(
                "unreachable",
                key,
                detail=(
                    f"{listed['location'].get('path')} is now {of_pipeline}, not {pinned_before}"
                    + (f" (the folder {code.subdirectory} of its repository)" if code.subdirectory else "")
                    + f". Point it at {pinned_before} in [dependencies], or rename the dependency to {of_pipeline}"
                ),
            )
        )
        for record in had_all.values():
            if record.get("content_hash"):
                _report_kept(record, key, store, report)
        return dict(had_all), was

    # Hashed anew ("rehashed") only at the same commit of the same folder: another folder of the repository is a move
    commit_moved = bool(locked_commit and locked_commit != code.commit) or _source_moved(
        was, {"location": {**listed.get("location", {}), "subdirectory": code.subdirectory}}
    )
    records = _pin_claims_from_tree(
        key, merged, file_blobs, outside_claims, had_assets, may_move, store, report, claim_staging, commit_moved
    )
    for asset_id, record in sorted(had_labels.items()):
        report.events.append(
            PinEvent(
                "dropped", key, asset_id, old=record.get("content_hash"),
                detail='mode = "results" pins only claims and tables, so model labels are dropped',
            )
        )
    location = {**listed["location"], "commit": code.commit}
    if code.subdirectory:
        location["subdirectory"] = code.subdirectory
    new_listed = {k: v for k, v in listed.items() if k not in ("snapshot", "pinned_from")}
    new_listed["location"] = location
    if of_pipeline:
        new_listed["pinned_from"] = of_pipeline
    return records, new_listed


def no_pipeline_at_its_top(checkout: Path) -> str:
    """What to say of a ``git`` dependency whose repository has no chartbook.toml at its top: which folders have one."""
    inside = sorted(found.parent.relative_to(checkout).as_posix() + "/" for found in checkout.glob("*/chartbook.toml"))
    said = "its repository has no chartbook.toml at its top, and a git dependency is a repository that has one there"
    if not inside:
        return said
    return (
        f"{said}. It has one in {', '.join(inside[:5])}{', ...' if len(inside) > 5 else ''}: such a pipeline is read from its "
        'snapshots, by its ID, "owner/name" = {}, or, inside the same repository, by its folder, { path = "../name" }'
    )


def _sync_dependency(
    key: str,
    directory: Optional[Path],
    had: dict[str, dict],
    may_move: bool,
    store: Store,
    cache: hashing.HashCache,
    report: PinReport,
    commit_moved: bool = False,
    within: Optional[Path] = None,
    claim_staging: Optional[Path] = None,
) -> dict[str, dict]:
    """Work out the records of one dependency's assets, pinning as needed.

    :param directory: Where the dependency's files are: the checkout of a
        ``git`` dependency. None if they could not be got.
    :param had: The records the lockfile has for it now, by asset ID.
    :param may_move: Whether its existing pins may move (an update).
    :param commit_moved: Whether this update moved a ``git`` dependency to
        another commit than the one it was pinned at.
    :param within: The checkout: a declared path that reaches a file
        outside it is not pinned, and is a problem.
    :returns: Its records as they should be, by asset ID.
    """
    try:
        if directory is None:
            raise OSError("it could not be fetched")
        declared = declared_files(directory)
    except (OSError, ValueError) as error:
        # What is pinned stays pinned. That is the point of pinning: the
        # other pipeline can go away and this one still has its data.
        pinned = [record for record in had.values() if record.get("content_hash")]
        if (not pinned or may_move) and directory is not None:
            report.events.append(
                PinEvent(
                    "unreachable",
                    key,
                    detail=f"no pipeline can be read at {directory} ({error})"
                    if (directory / "chartbook.toml").is_file()
                    else no_pipeline_at_its_top(directory),
                )
            )
        for record in pinned:
            _report_kept(record, key, store, report)
        return dict(had)

    from chartbook.config import reading_a_stored_version

    records: dict[str, dict] = {}
    # How the owner said to read each dataframe, which its record keeps;
    # and what it marks `lock = true`
    try:
        from chartbook.manifest import read_merged_manifest

        # As the ChartBook that its owner used reads it: a chart of a script with a `data` or a `y` of its own, which was no
        # key of ours before 0.9.3, is no chart written as text, and the hash of its method is the one that was reviewed
        with reading_a_stored_version():
            raw, _ = read_merged_manifest(Path(directory))
    except (OSError, ValueError):
        raw = {}
    not_there = _not_in_its_copy(directory, raw)
    entries = raw.get("dataframes")
    entries = entries if isinstance(entries, dict) else {}
    merged_tables = raw.get("tables") if isinstance(raw.get("tables"), dict) else {}
    structured_tables = {
        name for name, t_entry in merged_tables.items() if isinstance(t_entry, dict) and hashing.table_is_structured(t_entry)
    }
    # Every asset, of whatever kind, and with no mark of `lock = true`, which changes
    # nothing here: a repository's bytes are its commit's, the same for everyone,
    # and only the lockfile names them (in_lockfile). A structured table is its
    # bundle, below, never its display file
    for ref, declared_path, absolute in declared:
        if ref.kind == "table" and ref.name in structured_tables:
            continue
        qualified = ref.in_pipeline(key)
        records[str(qualified)] = _pin_asset(
            qualified,
            key,
            declared_path,
            absolute,
            had.get(str(qualified)),
            may_move,
            store,
            cache,
            report,
            commit_moved,
            within,
            reading=formats.declared(entries.get(ref.name)) if ref.kind == "dataframe" else None,
            not_there=not_there,
        )

    # A table or query in a source has no file in the checkout to take: a
    # pin of it comes from a snapshot, and stays as the lockfile has it.
    # One with no pin is listed without a hash, by every sync alike, and said
    # when it is first listed: no build of the repository changes that
    from chartbook.resolve import declared_in_source
    from chartbook.snapshot import source_record

    try:
        in_source = declared_in_source(directory)
    except (OSError, ValueError):
        in_source = []
    for ref, entry in in_source:
        asset_id = str(ref.in_pipeline(key))
        if had.get(asset_id, {}).get("content_hash"):
            continue  # kept below
        records[asset_id] = source_record(ref.in_pipeline(key), key, entry, None, None)
        if asset_id not in had:
            report.events.append(
                PinEvent("not_built", key, asset_id, detail="a table or query in a source is read from a snapshot, and not from a repository")
            )

    # First-class [claims.*] in a regular git dependency: stage canonical bundles too
    if claim_staging is not None and directory is not None:
        merged_claims = raw.get("claims") if isinstance(raw.get("claims"), dict) else {}
        of = report.pipelines.get(key)
        for name in sorted(merged_claims):
            c_entry = merged_claims[name]
            if not isinstance(c_entry, dict):
                continue
            try:
                ref = AssetRef(kind="claim", name=name).in_pipeline(key)
            except ValueError:
                continue
            asset_id = str(ref)
            before = had.get(asset_id)
            old = (before or {}).get("content_hash")
            escaped = None
            missing_parts = []
            for field_name in ("body_path", "data_path", "table_path", "docs_path"):
                rel = c_entry.get(field_name)
                if not isinstance(rel, str) or not rel.strip():
                    continue
                abs_p = Path(directory) / rel
                if within is not None:
                    reached = hashing.escapes(abs_p, within)
                    if reached is not None:
                        escaped = (field_name, rel, reached)
                        break
                if not abs_p.is_file():
                    # A write-up its files lack would give the claim another hash than its owner's snapshot,
                    # which hashes the one its working tree has
                    missing_parts.append(f"{field_name}: {rel} {NOT_IN_ITS_FILES}" if field_name == "docs_path" else f"{field_name}: {rel}")
            if escaped is not None:
                field_name, rel, reached = escaped
                report.events.append(
                    PinEvent(
                        "outside", key, asset_id, old=old,
                        detail=f"its {field_name} {rel!r} reaches {reached}, which is outside the repository.",
                    )
                )
                records[asset_id] = snapshot.claim_record(ref, key, c_entry, None, None)
                continue
            if missing_parts:
                detail = "; ".join(missing_parts)
                if old is not None and not commit_moved:
                    _report_kept(before, key, store, report, not_there)
                    records[asset_id] = before
                else:
                    status = "let_go" if (old is not None and commit_moved) else "not_built"
                    report.events.append(PinEvent(status, key, asset_id, old=old, detail=detail))
                    records[asset_id] = snapshot.claim_record(ref, key, c_entry, None, None)
                continue

            pointer = hashing.lfs_pointer(hashing.declared_among(Path(directory), c_entry, "body_path", "data_path", "table_path", "docs_path"))
            if pointer is not None:
                if old is not None and not commit_moved:
                    _report_kept(before, key, store, report)
                    records[asset_id] = before
                else:
                    report.events.append(PinEvent("lfs", key, asset_id, old=old, detail=f"{pointer.relative_to(directory).as_posix()} {hashing.LFS_SAID}"))
                    records[asset_id] = snapshot.claim_record(ref, key, c_entry, None, None)
                continue

            _, current = hashing.hash_claim(c_entry, Path(directory), reviewed=False)
            hashes = hashing.claim_hashes(hashing.claim_definition_bytes(c_entry, Path(directory)), c_entry)

            def _stage_dir_claim() -> StoredObject:
                safe_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
                bundle_dir = claim_staging / safe_key / name  # noqa: B023 - called in this turn of the loop
                hashing.stage_claim_bundle(c_entry, Path(directory), bundle_dir)  # noqa: B023 - called in this turn of the loop
                return store.put(
                    bundle_dir, links=PIN_LINKS, base=within, key=key, place=f"{snapshot.CLAIMS_DIR}/{name}"  # noqa: B023 - called in this turn of the loop
                )

            if old is None or may_move:
                stored = _stage_dir_claim()
                status = "pinned" if old is None else ("kept" if current.content_hash == old else "moved")
                report.events.append(PinEvent(status, key, asset_id, old=old, new=stored.content_hash))
                records[asset_id] = snapshot.claim_record(ref, key, c_entry, hashes, stored)
            else:
                same = current.content_hash == old
                unsynced = _incomplete(store, before, of) if store.has(old, of) else None
                if unsynced:
                    report.events.append(PinEvent("unsynced", key, asset_id, old=old, new=old, detail=unsynced))
                elif store.has(old, of):
                    report.events.append(PinEvent("kept" if same else "stale", key, asset_id, old=old, new=old))
                elif same:
                    _stage_dir_claim()
                    report.events.append(PinEvent("restored", key, asset_id, old=old, new=old))
                else:
                    report.events.append(
                        PinEvent("lost", key, asset_id, old=old, detail=OTHER_BYTES)
                    )
                records[asset_id] = before

    # A structured [tables.*] entry: its bundle, as a snapshot and a results pin stage it, one hash for all three
    if claim_staging is not None and directory is not None:
        for name in sorted(structured_tables):
            try:
                ref = AssetRef(kind="table", name=name).in_pipeline(key)
            except ValueError:
                continue
            records[str(ref)] = _pin_table_from_checkout(
                key, ref, name, merged_tables[name], Path(directory), had.get(str(ref)), may_move, store, report,
                claim_staging, commit_moved, within, not_there,
            )

    # A record made just now, and none that was kept, has the hash of the code its asset names
    made = {asset_id.partition(":")[2]: record for asset_id, record in records.items() if record is not had.get(asset_id)}
    with contextlib.suppress(OSError):
        with reading_a_stored_version():
            code.give_the_hashes(raw, code.in_folder(raw, directory), made, directory)
    # And a model's its scores, as a pin of a snapshot has them: a review of its numbers is of them too
    for local, record in made.items():
        entry = raw["models"].get(local.partition("/")[2]) if local.startswith("model/") and record.get("content_hash") and isinstance(raw.get("models"), dict) else None
        scores = snapshot._scores(Path(directory), entry)
        if scores is not None and (within is None or hashing.escapes(Path(directory) / entry["metrics_path"], within) is None):
            record["metrics"] = scores

    # What the lockfile has that the other pipeline no longer declares
    for asset_id in sorted(set(had) - set(records)):
        old = had[asset_id].get("content_hash")
        if not old:
            continue  # it was never pinned; there is nothing to let go of
        if had[asset_id].get("location", {}).get("kind") in ("table", "query"):
            # A table or query has no file in the checkout to take: its
            # pin is the snapshot's parquet, and stays until a snapshot moves it
            records[asset_id] = had[asset_id]
            _report_kept(had[asset_id], key, store, report)
        elif may_move:
            report.events.append(PinEvent("dropped", key, asset_id, old=old))
        else:
            records[asset_id] = had[asset_id]
            _report_kept(had[asset_id], key, store, report)
    return records


def _companions_of(entry: dict, folder: Path, within: Optional[Path]) -> list[tuple[str, Path, str]]:
    """A structured table's display file and preview in a checkout, where they are: ``(which, file, declared path)``.

    Kept beside its bundle in the snapshot a pin makes (snapshot/v3), named
    beside its hash in the lockfile, and outside that hash. One a build has not
    drawn, a glob, or one reaching outside the repository is left out.
    """
    from chartbook.utils import is_glob_pattern

    data_file = hashing.table_data_file(entry)
    found = []
    for which, field_name in (("display", "path"), ("preview", "preview_path")):
        rel = entry.get(field_name)
        if not isinstance(rel, str) or not rel.strip() or rel == data_file or is_glob_pattern(rel):
            continue
        if snapshot.safe_relative(rel) is None:
            continue
        absolute = folder / rel
        if within is not None and hashing.escapes(absolute, within) is not None:
            continue
        if absolute.is_file() and hashing.lfs_pointer([absolute]) is None:
            found.append((which, absolute, rel))
    return found


def _those_pinned(companions: list[tuple[str, Path, str]], before: Optional[dict], may_move: bool) -> list[tuple[str, Path, str]]:
    """Of a table's display file and preview as its files have them, those a pin may put: all of them where it may move; else those that are what the lockfile names, and those it does not name yet."""
    if may_move or not (before or {}).get("content_hash"):
        return companions
    named = {which: part["content_hash"] for which, part in record_companions(before)}
    return [
        (which, path, declared) for which, path, declared in companions
        if which not in named or hashing.hash_file(path).content_hash == named[which]
    ]


def _companions_from_git(
    project_dir: Path, key: str, entry: dict, records: dict[str, dict], store: Store, report: PinReport,
    folder: Optional[Union[str, Path]], staging: Path,
) -> None:
    """Hold for the store each display file and preview that the lockfile names of a pin from git, that the store has lost and that git holds at the commit pinned.

    By its bytes, as git has them there: ChartBook's own copy of the
    repository, or the folder, may have drawn it otherwise since. It is put
    beside the store's own copy of the table's bundle, in the snapshot the
    pin makes.
    """
    if not isinstance(store, _PutLater):
        return
    of = pinned_pipeline(entry)
    lost = {}
    # Tables whose data this pin puts back too: their bundles are held already
    put_back = {event.asset for event in report.events if event.dependency == key and event.status == "restored"}
    for asset_id, record in records.items():
        if not list(record_companions(record)):
            continue
        whole = store.has(record["content_hash"], of) and not _incomplete(store, record, of)
        if not whole and asset_id not in put_back:
            continue  # its data comes first, and is said
        if whole:
            put_back.discard(asset_id)
        put = {which for which, _, _ in store.companions.get((key, asset_id), ())}
        parts = {which: part for which, part in record_companions(record) if which not in put and _companion_away(store, record, which, part, of)}
        if parts:
            lost[asset_id] = (record, parts)
    blobs = _as_git_has_them(project_dir, entry, [part["path"] for _, parts in lost.values() for part in parts.values()], folder) if lost else None
    for number, (asset_id, (record, parts)) in enumerate(sorted(lost.items())):
        aside = staging / "from_git" / hashlib.sha256(key.encode("utf-8")).hexdigest()[:12] / str(number)
        found = []
        for which, part in parts.items():
            blob = (blobs or {}).get(part["path"])
            if blob is not None and f"sha256:{hashlib.sha256(blob).hexdigest()}" == part["content_hash"]:
                written = aside / which / Path(snapshot.safe_relative(part["path"])).name
                written.parent.mkdir(parents=True, exist_ok=True)
                written.write_bytes(blob)
                found.append((which, written, part["path"]))
        if not found:
            continue
        if (key, asset_id) not in store.companions and asset_id not in put_back:
            bundle = aside / "bundle"
            try:
                for file in snapshot.files_where_whole(store, record, of).files:
                    (bundle / file.relative).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(file.location, bundle / file.relative)
            except (StoreError, OSError, ValueError):
                continue
            store.put(bundle, links=PIN_LINKS, base=None, key=key, place=f"{snapshot.TABLE_BUNDLES_DIR}/{record['ref']['name']}")
        _with_companions(store, key, asset_id, [*store.companions.get((key, asset_id), ()), *found])
        report.events[:] = [
            dataclasses.replace(event, status="restored") if event.asset == asset_id and event.status == "kept" else event
            for event in report.events
        ]


def _put_back(putting: list[tuple[str, Path, str]], before: Optional[dict], store: Store, pipeline: Optional[str]) -> bool:
    """Whether one of the files to be put is a display file or preview the lockfile names and the store has lost."""
    named = dict(record_companions(before or {}))
    return any(which in named and _companion_away(store, before, which, named[which], pipeline) for which, _, _ in putting)


def _drawn_otherwise(companions: list[tuple[str, Path, str]], before: Optional[dict]) -> list[str]:
    """Which of the display file and preview a record names are other files, or none, in *companions*."""
    now = {which: hashing.hash_file(path).content_hash for which, path, _ in companions}
    return [which for which, part in record_companions(before or {}) if now.get(which) != part["content_hash"]]


def _with_companions(store: Store, key: str, asset_id: str, companions: list[tuple[str, Path, str]]) -> None:
    """Have the snapshot a pin makes of *key* keep these companions on the asset's record, where the store is one a pin holds its puts in."""
    if companions and isinstance(store, _PutLater):
        store.companions[(key, asset_id)] = list(companions)


def _pin_table_from_checkout(
    key: str,
    ref: AssetRef,
    name: str,
    entry: dict,
    directory: Path,
    before: Optional[dict],
    may_move: bool,
    store: Store,
    report: PinReport,
    staging: Path,
    commit_moved: bool = False,
    within: Optional[Path] = None,
    not_there: str = "",
) -> dict:
    """Pin one structured table of a ``git`` dependency's checkout as its bundle: the bytes, and hash, a snapshot and a results pin give it."""
    asset_id = str(ref)
    old = (before or {}).get("content_hash")
    of = report.pipelines.get(key)
    for field_name in ("path", "data_path", "docs_path", "preview_path"):
        rel = entry.get(field_name)
        if not isinstance(rel, str) or not rel.strip() or within is None:
            continue
        reached = hashing.escapes(directory / rel, within)
        if reached is not None:
            report.events.append(
                PinEvent(
                    "outside", key, asset_id, old=old,
                    detail=f"its {field_name} {rel!r} reaches {reached}, which is outside the repository.",
                )
            )
            return snapshot.table_record(ref, key, entry, None, None)
    data_file = hashing.table_data_file(entry)
    docs_path = entry.get("docs_path")
    docs_missing = isinstance(docs_path, str) and bool(docs_path.strip()) and not (directory / docs_path).is_file()
    if (data_file is not None and not (directory / data_file).is_file()) or docs_missing:
        detail = (
            f"{'path' if data_file == entry.get('path') else 'data_path'}: {data_file}"
            if data_file is not None and not (directory / data_file).is_file()
            else f"docs_path: {docs_path} {NOT_IN_ITS_FILES}"
        )
        if old is not None and not commit_moved:
            _report_kept(before, key, store, report, not_there)
            return before
        status = "let_go" if (old is not None and commit_moved) else "not_built"
        report.events.append(PinEvent(status, key, asset_id, old=old, detail=detail))
        return snapshot.table_record(ref, key, entry, None, None)

    data_file = hashing.table_data_file(entry)
    pointer = hashing.lfs_pointer([
        *([directory / data_file] if data_file is not None else []), *hashing.declared_among(directory, entry, "docs_path"),
    ])
    if pointer is not None:
        if old is not None and not commit_moved:
            _report_kept(before, key, store, report)  # not fetched here, and pinned where it was
            return before
        report.events.append(PinEvent("lfs", key, asset_id, old=old, detail=f"{pointer.relative_to(directory).as_posix()} {hashing.LFS_SAID}"))
        return snapshot.table_record(ref, key, entry, None, None)
    spec_hash, current = hashing.hash_table(entry, directory)

    def stage_and_put() -> StoredObject:
        safe_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
        bundle_dir = staging / safe_key / "table_bundles" / name
        hashing.stage_table_bundle(entry, directory, bundle_dir)
        stored = store.put(bundle_dir, links=PIN_LINKS, base=within, key=key, place=f"{snapshot.TABLE_BUNDLES_DIR}/{name}")
        _with_companions(store, key, asset_id, _those_pinned(_companions_of(entry, directory, within), before, may_move))
        return stored

    if old is None or may_move:
        stored = stage_and_put()
        status = "pinned" if old is None else ("kept" if current.content_hash == old else "moved")
        report.events.append(PinEvent(status, key, asset_id, old=old, new=stored.content_hash))
        return snapshot.table_record(ref, key, entry, spec_hash, stored)
    same = current.content_hash == old
    unsynced = _incomplete(store, before, of) if store.has(old, of) else None
    if unsynced:
        report.events.append(PinEvent("unsynced", key, asset_id, old=old, new=old, detail=unsynced))
    elif store.has(old, of):
        putting = _those_pinned(_companions_of(entry, directory, within), before, may_move) if same else []
        status = "stale" if not same else "restored" if _put_back(putting, before, store, of) else "kept"
        report.events.append(PinEvent(status, key, asset_id, old=old, new=old))
        if putting:
            # As a results pin's (_pin_table_from_tree): a display no snapshot of the commit pinned holds is put again
            stage_and_put()
    elif same:
        stage_and_put()
        report.events.append(PinEvent("restored", key, asset_id, old=old, new=old))
    else:
        report.events.append(
            PinEvent("lost", key, asset_id, old=old, detail=OTHER_BYTES)
        )
    return before


def _not_in_its_copy(directory: Path, raw: dict) -> str:
    """Why ChartBook's copy of a repository has no file where the manifest declares one."""
    from chartbook.gitcache import is_built
    from chartbook.manifest import BUILD_SCRIPT, read_scripts

    try:
        builds = BUILD_SCRIPT in read_scripts(raw)
    except ValueError:
        builds = True  # its own run says what is wrong with them
    if not builds:
        return "its repository does not hold it, and has no build script that would make it"
    return "its build on this computer did not make it" if is_built(directory) else NOT_BUILT_HERE


def to_have_it_again(report: PinReport, key: str) -> list[str]:
    """What puts back the pins of a ``git`` dependency that neither the store nor ChartBook's copy of its repository has: what it is for, and the command; empty where there is nothing to say."""
    from chartbook.missing import _quoted  # here: that module reads this one
    from chartbook.run import in_its_folder

    lost = {event.detail for event in report.events if event.dependency == key and event.status == "lost"}
    project_dir = report.lockfile.parent
    there = in_its_folder(project_dir)
    if NOT_BUILT_HERE in lost:
        if not _has_a_build(project_dir):
            return [f"`chartbook run{there}` builds it, once {MANIFEST_NAME} has a `build` script."]
        return ["To build it and put it back in the store:", f"  chartbook run{there}"]
    if OTHER_BYTES in lost:
        return ["To pin what it gives here instead:", f"  chartbook lock inputs --update {_quoted(key)}{there}"]
    return []


def _report_kept(record: dict, key: str, store: Store, report: PinReport, not_there: str = "") -> None:
    """Report a pin that stays as it is, and whether the store still has it.

    :param not_there: Why the copy of its repository cannot give it again,
        for a ``git`` dependency (:func:`_not_in_its_copy`).
    """
    pinned = record.get("content_hash")
    if not pinned:
        return
    of = report.pipelines.get(key)  # asked of that pipeline's own snapshots, as a read asks
    unsynced = _incomplete(store, record, of) if store.has(pinned, of) else None
    if unsynced:
        report.events.append(PinEvent("unsynced", key, record["id"], old=pinned, new=pinned, detail=unsynced))
    elif store.has(pinned, of):
        report.events.append(
            PinEvent("kept", key, record["id"], old=pinned, new=pinned)
        )
    else:
        report.events.append(
            PinEvent(
                "lost",
                key,
                record["id"],
                old=pinned,
                detail=not_there or "if the store is shared, wait for its sync",
            )
        )


def _pin_asset(
    ref: AssetRef,
    key: str,
    declared_path: str,
    absolute: Path,
    had: Optional[dict],
    may_move: bool,
    store: Store,
    cache: hashing.HashCache,
    report: PinReport,
    commit_moved: bool = False,
    within: Optional[Path] = None,
    reading: Optional[dict] = None,
    not_there: str = GONE_FROM_BOTH,
) -> dict:
    """Decide what one asset's record is, storing its bytes if they are needed.

    *not_there* is why the checkout has no file of it, where it has none.
    *reading* is a dataframe's ``format`` and ``read_options``, which a
    record of its bytes keeps (:func:`chartbook.snapshot.asset_record`).
    """
    asset_id = str(ref)
    old = (had or {}).get("content_hash")

    if within is not None:
        reached = hashing.escapes(absolute, within)
        if reached is not None:
            # Whatever the manifest says, a pipeline that is only read gives
            # up nothing but its own files. Nothing is stored, and a pin it
            # had is not kept either: it names bytes from outside.
            report.events.append(
                PinEvent(
                    "outside",
                    key,
                    asset_id,
                    old=old,
                    detail=(
                        f"its path {declared_path!r} reaches {reached}, which is "
                        f"outside the repository. Only a repository's own files "
                        f"are pinned"
                    ),
                )
            )
            return _asset_record(ref, key, declared_path, None, True)

    named = hashing.glob_named(declared_path, absolute)
    if named is not None:
        # Its files would be stored as named and read back as a pattern
        detail = f"its path {hashing.glob_named_said(declared_path, named)}"
        report.events.append(PinEvent("glob_name", key, asset_id, old=old, detail=detail))
        return _asset_record(ref, key, declared_path, None, True)

    found = hashing.find_files(absolute)
    pointer = hashing.lfs_pointer(found.files) if found is not None else None
    if pointer is not None:
        if old is not None and not commit_moved:
            _report_kept(had, key, store, report)  # not fetched here, and pinned where it was
            return had
        detail = f"{pointer.relative_to(within).as_posix() if within is not None and pointer.is_relative_to(within) else pointer} {hashing.LFS_SAID}"
        report.events.append(PinEvent("lfs", key, asset_id, old=old, detail=detail))
        return _asset_record(ref, key, declared_path, None, True)

    if old is None or may_move:
        if found is None or not found.files:
            if old is not None and not commit_moved:
                # An update with nothing to move to: the pin stays
                _report_kept(had, key, store, report)
                return had
            if old is not None:
                # The dependency is at another commit now. This was built
                # from the one before, and has not been built at this one.
                # Keeping the pin would have the lockfile name a commit
                # beside data that did not come from it, which nobody else
                # could get back. `chartbook run` builds it and pins it.
                report.events.append(
                    PinEvent("let_go", key, asset_id, old=old, detail=declared_path)
                )
            else:
                report.events.append(
                    PinEvent("not_built", key, asset_id, detail=declared_path)
                )
            return _asset_record(ref, key, declared_path, None, True)
        stored = store.put(absolute, links=PIN_LINKS, base=within, key=key)
        if old is None:
            status = "pinned"
        elif stored.content_hash == old:
            status = "kept"
        else:
            status = "moved"
        report.events.append(
            PinEvent(status, key, asset_id, old=old, new=stored.content_hash)
        )
        return _asset_record(ref, key, declared_path, stored, found.single, reading=reading)

    # It has a pin, and `pin` does not move one
    try:
        current = hashing.hash_path(absolute, cache)
    except OSError as error:
        warnings.warn(f"Could not read {absolute}: {error}", stacklevel=2)
        current = None
    same = current is not None and current.content_hash == old
    of = report.pipelines.get(key)  # asked of that pipeline's own snapshots, as a read asks
    unsynced = _incomplete(store, had, of) if store.has(old, of) else None
    names = snapshot.files_read(had) or {}
    # The bytes are one file, as its record and the checkout have them
    single = not isinstance(had.get("files"), list) and os.path.isfile(absolute)
    try:
        lacking = bool(unsynced and same and names) and store.lacks(old, names, single=single)
    except (OSError, StoreError):
        lacking = False  # a store that is away or cannot be asked now: said as before
    if lacking:
        # The store has these bytes under another name only: two assets with
        # the same bytes, put back one at a time, or pinned by another
        # pipeline. The file here is what was pinned, so it is put in again,
        # which adds the name. A file that is there and still arriving is
        # not this, and is still said to be
        try:
            stored = store.put(absolute, links=PIN_LINKS, base=within, key=key)
        except (OSError, StoreError):
            stored = None  # a store that is away or this user cannot write, or the file gone: said as before
        if stored is not None and isinstance(store, _PutLater):
            # Put once the lockfile may be written, and said restored then if that makes it whole
            store.recheck[stored.content_hash] = (asset_id, had, of)
        elif stored is not None:
            unsynced = _incomplete(store, had, of)
            if not unsynced:
                report.events.append(PinEvent("restored", key, asset_id, old=old, new=old))
                return had
    if unsynced:
        report.events.append(PinEvent("unsynced", key, asset_id, old=old, new=old, detail=unsynced))
    elif store.has(old, of):
        status = "kept" if same else "stale"
        report.events.append(PinEvent(status, key, asset_id, old=old, new=old))
    elif same:
        store.put(absolute, links=PIN_LINKS, base=within, key=key)
        report.events.append(PinEvent("restored", key, asset_id, old=old, new=old))
    else:
        report.events.append(
            PinEvent(
                "lost",
                key,
                asset_id,
                old=old,
                detail=not_there if current is None else OTHER_BYTES,
            )
        )
    return had


def pin(
    project_dir: Union[str, Path] = ".",
    store: Optional[Store] = None,
    git_cache: Optional[GitCache] = None,
    only: Optional[Iterable[str]] = None,
    clone_missing: bool = True,
    built_here: Iterable[str] = (),
    before_writing: Optional[Callable[[Lock], Optional[str]]] = None,
    raise_floor: bool = False,
    stops_for: Optional[Callable[[PinReport], object]] = None,
) -> PinReport:
    """Pin whatever a pipeline depends on that has no pin yet.

    A pin that already exists is left exactly where it is, whatever the
    other pipeline has done since: :func:`update` is what moves one.

    A ``path`` dependency is pinned from its newest **snapshot**: what its
    owner declared ready, at a commit (:mod:`chartbook.snapshot`). None of
    its data in its folder is read: its manifest and lockfile are, to see
    that the pin makes no cycle. One that has no snapshot cannot be pinned,
    and the report says what its owner has to do.

    A ``git`` dependency is fetched into the git cache and pinned from the
    checkout, at the commit the lockfile names if it names one. It has only
    what its repository commits, until ``chartbook run`` builds it; the
    rest of what it declares is not built.

    An asset that is declared and not built is recorded as not pinned; the
    rest of the dependency is pinned all the same.

    :param project_dir: The pipeline's directory.
    :param store: The store to pin into; this user's by default.
    :param git_cache: Where ``git`` dependencies are fetched to; this
        user's by default.
    :param only: The keys of the dependencies to pin; the rest keep what
        the lockfile has, and nothing of them is fetched. All by default.
        Where there is no lockfile yet, one is made only if something of
        them is recorded: the first read of a pipeline with no snapshot
        writes nothing.
    :param clone_missing: Whether a dependency named by its ID that the
        store has no snapshot of is cloned from the default host, and
        pinned from the clone (:func:`clone_instead`).
    :param built_here: The IDs of pipelines a run builds itself (a
        catalog's own), which are never cloned.
    :param raise_floor: Whether to raise the manifest's
        ``requires_chartbook`` where it admits a ChartBook that cannot
        read the lockfile (:func:`see_to_the_floor`), as ``chartbook lock inputs``
        does. A build and a read leave the manifest as it is, and the
        report's ``floor`` says what is wanted.
    :param before_writing: Called with the lockfile as it would be written;
        what it returns, if anything, is why nothing is written. It takes
        the place of the default guard, which refuses a lockfile that would
        make the pipeline's dependencies cyclic (``chartbook run`` gives its
        own, which walks the run's other pipelines too). The report's
        ``refused`` says why.
    :param stops_for: Asked with the report, before the lockfile is
        written, whether what could not be pinned stops the caller, as it
        stops ``chartbook run``. If it does, no lockfile is made and the
        one that is there is not touched. By default what could be pinned
        is written.
    :returns: What was done.
    :raises LockError: If *project_dir* is not a pipeline, or its lockfile
        cannot be read.
    :raises ValueError: If its ``[dependencies]`` table is malformed.
    """
    return _sync(
        project_dir, store, move=None, git_cache=git_cache,
        only=None if only is None else ({only} if isinstance(only, str) else set(only)),
        clone_missing=clone_missing,
        built_here=built_here,
        before_writing=before_writing,
        raise_floor=raise_floor,
        stops_for=stops_for,
    )


#: What a store does that writes, besides ``put``: refused by :class:`_PutLater`
_STORE_WRITES = ("add_root", "remove_root", "delete", "note_origin", "write_snapshot", "remove_snapshot")


class _PutLater:
    """A store read as it is, into which what a pin puts goes only once the lockfile may be written.

    ``put`` reads nothing and holds the path, under a stand-in for its hash;
    :meth:`put_held` puts each, once a pin's ``before_writing`` lets its
    lockfile through, and gives the records their hashes from what was put,
    so that each file is read once and a refused pin writes no object. With
    *hold* off (:func:`would_pin`), nothing is held: the records carry no
    hash, which is enough to see where a pin leads. Every other write is
    refused: none is reached before the lockfile is let through.
    """

    def __init__(self, store: Store, hold: bool = True):
        self._store = store
        self._hold = hold
        self.held: dict = {}
        #: Puts of bytes the store had under another name only, by stand-in:
        #: the asset and its record, said restored once put if that makes it whole
        self.recheck: dict = {}
        #: A structured table's display file and preview, by ``(dependency, asset ID)``: kept on its
        #: record in the snapshot the pin makes (snapshot/v3)
        self.companions: dict = {}
        #: What was put of them, by asset ID, as the lockfile's record names each: beside its content_hash, never in it
        self.drawn: dict = {}

    def __getattr__(self, name: str):
        if name in _STORE_WRITES:
            raise StoreError(f"nothing is written to the store before a lockfile is let through ({name})")
        return getattr(self._store, name)

    def __str__(self) -> str:
        return str(self._store)

    def __repr__(self) -> str:
        return repr(self._store)

    def put(
        self,
        path: Union[str, Path],
        links: Iterable[str] = STORE_LINKS,
        base: Optional[Path] = None,
        key: str = "",
        place: Optional[str] = None,
    ) -> StoredObject:
        """Hold a put of what *path* names, from the clone of the dependency *key* whose pipeline's folder is *base*."""
        if hashing.find_files(path) is None:
            raise FileNotFoundError(f"Nothing at {path}")
        stand_in = ""
        if self._hold:
            # No hash a lockfile could hold, however it was written
            stand_in = f"held:{uuid.uuid4().hex}"
            self.held[stand_in] = (path, tuple(links), base, key, place)
        return StoredObject(content_hash=stand_in, size_bytes=0, path=Path(path), files=(), created=False)

    def forget_held(self, report: "PinReport") -> None:
        """Let go of what was held, for a pin that was refused: the report names no stand-in."""
        if not self._hold:
            return
        held, self.held = self.held, {}
        self.recheck = {}
        self.companions = {}
        self.drawn = {}
        report.events[:] = [
            dataclasses.replace(
                event, old=None if event.old in held else event.old, new=None if event.new in held else event.new
            )
            for event in report.events
        ]

    def put_held(self, after: "Lock", report: "PinReport") -> None:
        """Put what was held, and give the lockfile and the report the hashes of what was put."""
        if not self._hold:
            raise StoreError("a pin that is only worked out is never put in the store")
        stored = {}
        by_key: dict = {}
        for stand_in, (path, links, base, key, place) in self.held.items():
            by_key.setdefault(key, []).append((stand_in, path, links, base, place))
        for key, held in by_key.items():
            stored.update(self._put_from_clone(key, held, after))
        self.held = {}
        self.companions = {}
        drawn, self.drawn = self.drawn, {}
        for asset_id, parts in drawn.items():
            if (after.assets.get(asset_id) or {}).get("content_hash"):
                # A record of its own: the one it was is still what the lockfile said before
                after.assets[asset_id] = {**after.assets[asset_id], **parts}
        rechecked, self.recheck = self.recheck, {}
        restored = {
            asset_id for stand_in, (asset_id, record, of) in rechecked.items()
            if stand_in in stored and not _incomplete(self._store, record, of)
        }
        if restored:
            report.events[:] = [
                dataclasses.replace(event, status="restored", detail="")
                if event.status == "unsynced" and event.asset in restored else event
                for event in report.events
            ]
        if not stored:
            return
        changed = set()
        entries = {entry["id"]: entry for entry in after.dependencies}
        for asset_id, record in list(after.assets.items()):
            put = stored.get(record.get("content_hash"))
            if put is None:
                continue
            record["content_hash"], record["size_bytes"] = put.content_hash, put.size_bytes
            if "files" in record or record.get("kind") == "Claim":
                record["files"] = [
                    {"path": entry.path, "size_bytes": entry.size_bytes, "content_hash": entry.content_hash}
                    for entry in put.entries
                ]
                after.assets[asset_id] = _as_the_store_lists_it(self._store, record, entries.get(record.get("pipeline")))
            changed.add(record.get("pipeline"))
        for entry in after.dependencies:
            if entry.get("id") in changed:
                entry.pop("pinned_hash", None)
                overall = pinned_hash(after.assets_of(entry["id"]).values())
                if overall is not None:
                    entry["pinned_hash"] = overall
        def as_put(event: PinEvent) -> PinEvent:
            old = stored[event.old].content_hash if event.old in stored else event.old
            if event.new not in stored:
                return dataclasses.replace(event, old=old)
            new = stored[event.new].content_hash
            # `update` put the same bytes again: what it took for a move is none
            status = "kept" if event.status in ("moved", "rehashed") and new == old else event.status
            return dataclasses.replace(event, status=status, old=old, new=new)

        report.events[:] = [as_put(event) for event in report.events]


    @staticmethod
    def _bundles_shown(companions: dict, after: "Lock", stored: dict) -> set:
        """The bundles of the tables whose display files are put: a display is read beside the bundle it was drawn from."""
        bundles = set()
        for asset_id in companions:
            content_hash = (after.assets.get(asset_id) or {}).get("content_hash")
            if isinstance(content_hash, str):
                put = stored.get(content_hash)
                bundles.add(put.content_hash if put is not None else content_hash)
        return bundles

    def _put_from_clone(self, key: str, held: list, after: "Lock") -> dict:
        """Put what was held from one dependency's clone, as a snapshot a pin made in its pipeline's folder; what was put, by stand-in.

        The files go where its owner's snapshots keep theirs, in its
        pipeline's folder (:class:`chartbook.store.PendingSnapshot`), and
        the snapshot is written only if it holds something the store did
        not: a pin of bytes its owner's snapshot already holds adds nothing.
        One that is written in a folder store is complete, as any snapshot
        there is. A pin by ID never takes such a snapshot for its owner's
        (``made_by``).
        """
        entry = next((e for e in after.dependencies if e.get("id") == key), {})
        location = entry.get("location") or {}
        commit = location.get("commit")
        base = next((base for _, _, _, base, _ in held if base is not None), None)
        # By the pipeline's own ID, as its clone names it, where a lockfile of 0.2 says nothing of it
        clone_entry = {
            "_from_id": location.get("pipeline"),
            "git": location.get("url"),
        }
        pipeline = entry.get("pinned_from") or (_pipeline_of_clone(Path(base), clone_entry, Path(base)) if base else None) or key
        try:
            validate_pipeline_id(pipeline)
            pending = self._store.begin(pipeline, commit, snapshot._now(), base=base, made_by="pin")
        except (ValueError, TypeError, StoreError):
            pending = None  # no pipeline or commit to file it under: an object no pipeline owns. With the store away, its put below says so
        stored = {}
        try:
            for stand_in, path, links, _, place in held:
                try:
                    if pending is not None:
                        stored[stand_in] = pending.put(path, place=place, links=links)
                    else:
                        stored[stand_in] = self._store.put(path, links=links)
                except (OSError, StoreError):
                    if stand_in in self.recheck:
                        continue  # only a name to add: it stays said as not whole
                    raise
            if pending is None:
                return stored
            # A structured table's display file and preview, at their paths in the pipeline's folder
            companions: dict[str, list] = {}
            for (of_key, asset_id), parts in self.companions.items():
                if of_key != key:
                    continue
                for which, path, declared in parts:
                    place_at = snapshot.safe_relative(declared)
                    if place_at is None:
                        continue
                    try:
                        put = pending.put(path, place=place_at, links=PIN_LINKS)
                    except (OSError, StoreError):
                        continue  # gone from the clone since: the table is its bundle, and that is put (and says so where the store is away)
                    companions.setdefault(asset_id, []).append((which, declared, put))
                    self.drawn.setdefault(asset_id, {})[which] = _companion_as_locked(declared, put.content_hash, put.size_bytes)
            wanted = {put.content_hash for put in stored.values() if put.stored}
            shown = {put.content_hash for parts in companions.values() for _, _, put in parts}
            # It adds nothing only where one recorded snapshot of the pipeline holds every asset put,
            # whole: not where each file is whole in some snapshot or other, which no read can use. With
            # a display file, one of this commit: a display is read from a snapshot of the commit pinned,
            # and one a pin made, though the owner's holds it too. `store gc` keeps the owner's snapshot
            # whole while it alone holds a display of a pinned commit; this small one, which names the
            # owner's files and copies none, lets it go. One a pin made already is enough: one a commit
            if not pending.placed and self._store.holds_whole(
                pipeline, wanted | shown, **({"commit": commit} if shown else {})
            ) and (not shown or self._store.holds_whole(pipeline, shown | self._bundles_shown(companions, after, stored), commit=commit, made_by="pin")):
                pending.discard()
                return stored
            records = []
            # A pin kept as it was, whose bytes were put back from the clone,
            # holds its own hash in the lockfile, not the stand-in it was put by
            by_hash = {}
            for put in stored.values():
                if put.stored:
                    by_hash.setdefault(put.content_hash, []).append(put)

            def put_of(record: dict):
                """Of the puts of the record's bytes, the one put from its own path: two assets may share bytes, not a name."""
                puts = by_hash.get(record.get("content_hash"), [])
                if record.get("kind") == "Claim" and isinstance((record.get("ref") or {}).get("name"), str):
                    own = f"{snapshot.CLAIMS_DIR}/{record['ref']['name']}"
                elif (record.get("location") or {}).get("kind") == "table_bundle" and isinstance((record.get("ref") or {}).get("name"), str):
                    own = f"{snapshot.TABLE_BUNDLES_DIR}/{record['ref']['name']}"
                else:
                    own = str((record.get("location") or {}).get("path") or "").removeprefix("./").rstrip("/")
                for put in puts:
                    paths = [file["path"] for file in put.stored.get("files", ())]
                    if own and any(path == own or path.startswith(own + "/") for path in paths):
                        return put
                return puts[0] if puts else None

            for record in after.assets.values():
                put = stored.get(record.get("content_hash"))
                if put is None and record.get("pipeline") == key:
                    put = put_of(record)
                if put is None or not put.stored:
                    continue
                kept = snapshot.renamed(record, pipeline)
                kept.update(content_hash=put.content_hash, size_bytes=put.size_bytes, stored=put.stored)
                kept.pop("files", None)
                kept.pop("file_count", None)  # the snapshot lists each file of a folder, whatever the lockfile holds
                for which in COMPANIONS:
                    kept.pop(which, None)  # a snapshot names those put with it, and where: below
                if put.entries and "files" in record:
                    kept["files"] = [
                        {"path": e.path, "size_bytes": e.size_bytes, "content_hash": e.content_hash} for e in put.entries
                    ]
                for which, declared, shown_put in companions.get(record.get("id"), ()):
                    part = {"path": declared, "content_hash": shown_put.content_hash, "size_bytes": shown_put.size_bytes}
                    if shown_put.stored:
                        part["stored"] = shown_put.stored
                    kept[which] = part
                records.append(kept)
            code = {"commit": commit}
            subdirectory = (entry.get("location") or {}).get("subdirectory")
            if subdirectory:
                code["subdirectory"] = subdirectory
            document = {
                "schema": snapshot.SCHEMA,
                "root": pipeline,
                "code": code,
                "made_at": pending.made_at,
                "made_by": "pin",
                "records": sorted(records, key=lambda record: record["id"]),
            }
            pending.write(document)
        except BaseException:
            if pending is not None:
                pending.discard()
            raise
        return stored


def _refuse_a_cycle(project_dir: Path, root: str, store: Store, git_cache: Optional[GitCache], read: list, before: "Lock"):
    """The guard a pin has unless its caller gives one: a lockfile whose new pins close a cycle, or lead into one, is not written.

    Dependencies between pipelines must form a directed acyclic graph
    (:func:`chartbook.lineage.cycle`), whichever command pins: ``chartbook
    lock inputs``, ``chartbook lock inputs --update`` and ``add``, and the first read of a dependency. The
    walk goes from the dependencies whose entry the pin makes, or whose
    location or snapshot it changes (all the walk reads of an entry),
    with the lockfile as it would be written: one that leads back to this
    pipeline, or into pipelines that depend on each other, is refused. A
    cycle reached only through pins made before is not this pin's doing:
    ``chartbook run`` and ``chartbook run --check`` say it, and the pin, a read of
    another dependency say, is not refused for it. A pin that changes no
    entry walks nothing.
    """

    def refuse(after: Lock) -> Optional[str]:
        from chartbook import lineage

        # Where each is pinned from, which is all the walk reads: a hash a pin
        # holds back until the lockfile is let through is no change
        def pinned_from(entry: Optional[dict]) -> tuple:
            entry = entry or {}
            return jsonfile.dumps(entry.get("location"), sort_keys=True, default=str), entry.get("snapshot"), entry.get("mode")

        filed = {entry.get("id"): entry for entry in before.dependencies}
        new = {entry.get("id") for entry in after.dependencies if pinned_from(filed.get(entry.get("id"))) != pinned_from(entry)}
        if not new:
            return None
        try:
            found = lineage.cycle(
                project_dir, store, git_cache=git_cache, lockfiles={project_dir: after},
                shared={"found": read[0]} if read else {}, through=new,
            )
        except snapshot.SnapshotError:
            return None  # no pipeline here: the pin itself said so
        if found is None:
            return None
        return (
            f"{root}: {lineage.cycle_lead(found)}, so there is no order to build in.\n"
            f"{lineage.explain_cycle(found)}\n"
            + ("The lockfile was left as it was." if (Path(project_dir) / LOCK_FILE).is_file() else "No lockfile was written.")
        )

    return refuse


def _has_a_pin(listed: object, records: dict, declared: dict) -> bool:
    """Whether a lockfile's entry for a dependency is a pin that `pin` keeps as it is.

    As ``pin`` decides it: a ``git`` dependency is pinned once its entry
    names a commit; one named by its ID and got from its repository, once
    something of it was pinned from that repository with its bytes
    (:func:`clone_instead`); any other once something of it was pinned with
    its bytes, or once its entry names the snapshot it was pinned from
    (:func:`names_a_snapshot`), which is all the lockfile has of one whose
    assets are all drawn anew by every build.
    """
    if not isinstance(listed, dict) or not isinstance(listed.get("location"), dict):
        return False
    location = listed["location"]
    if "git" in declared:
        return location.get("kind") == "git" and bool(location.get("commit")) and listed.get("mode") == declared.get("mode")
    if "path" in declared and declared.get("mode") == "results":
        return (
            location.get("kind") == "path"
            and listed.get("mode") == "results"
            and bool(location.get("commit"))
            and holds_a_pin(listed, records)
        )
    if names_a_snapshot(listed):
        return True  # all there is of one none of whose assets is in the lockfile
    if declared.get("_store") and location.get("kind") == "git":
        return (
            bool(location.get("commit"))
            and location.get("pipeline") == declared["_store"]
            and holds_a_pin(listed, records)
        )
    return any(
        isinstance(record, dict) and record.get("content_hash") and not (record.get("ref") or {}).get("rev")
        for record in records.values()
    )


def would_pin(
    project_dir: Union[str, Path] = ".",
    store: Optional[Store] = None,
    git_cache: Optional[GitCache] = None,
    built_here: Iterable[str] = (),
) -> Optional[Lock]:
    """The lockfile as :func:`pin` would write it now, worked out and not written; None if it would pin nothing new.

    Only the dependencies with no pin yet are worked out: one that has a
    pin keeps it, as ``pin`` keeps it. Nothing is written: not the
    lockfile, not the store's note of it, and no object. What a pin would
    put in the store is not even read, so its records carry no hash: the
    lockfile says where each dependency would be pinned from, which is
    what ``chartbook run`` walks to find a cycle a pin would close before
    anything is pinned or built. A ``git`` dependency may be fetched into
    the git cache, and one named by its ID cloned there, as ``pin`` would.

    :raises LockError: If *project_dir* is not a pipeline, or its lockfile
        cannot be read.
    :raises ValueError: If its ``[dependencies]`` table is malformed.
    """
    project_dir = Path(project_dir).resolve()
    _, dependencies = _read_pipeline(project_dir)
    locked = read_lock(project_dir / LOCK_FILE)
    listed = {entry["id"]: entry for entry in (locked.dependencies if locked is not None else [])}
    unpinned = {
        key for key in dependencies
        if not _has_a_pin(listed.get(key), locked.assets_of(key) if locked is not None else {}, dependencies[key])
    }
    if not unpinned:
        return None
    worked_out: list = []

    def keep(after: Lock) -> str:
        worked_out.append(after)
        return "only worked out"

    _sync(
        project_dir, _PutLater(store if store is not None else default_store(), hold=False), move=None,
        git_cache=git_cache, only=unpinned, built_here=built_here, before_writing=keep,
    )
    return worked_out[0] if worked_out else None


def update(
    project_dir: Union[str, Path] = ".",
    dependencies: Iterable[str] = (),
    store: Optional[Store] = None,
    git_cache: Optional[GitCache] = None,
    raise_floor: bool = False,
) -> PinReport:
    """Move a pipeline's pins forward to what its dependencies have now.

    A ``path`` dependency moves to its newest snapshot: the newest at the
    commit its folder is on or, if that commit has none, at the nearest
    one before it that has. A ``git`` dependency is fetched again, and its
    ``rev`` looked up again: a branch may have moved, a tag or a commit
    has not.

    :param project_dir: The pipeline's directory.
    :param dependencies: The dependencies to update, as named in
        ``[dependencies]`` (the scope may be left off when unambiguous).
        All of them by default.
    :param store: The store to pin into; this user's by default.
    :param raise_floor: Whether to raise the manifest's
        ``requires_chartbook`` where it admits a ChartBook that cannot
        read the lockfile (:func:`see_to_the_floor`), as ``chartbook lock inputs
        --update`` does.
    :returns: What was done. An asset whose pin changed has the status
        ``moved``.
    :raises LockError: If *project_dir* is not a pipeline, its lockfile
        cannot be read, or a name is not one of its dependencies.
    :raises ValueError: If its ``[dependencies]`` table is malformed.
    """
    return _sync(
        project_dir,
        store,
        move=list(dependencies),
        git_cache=git_cache,
        raise_floor=raise_floor,
    )


@dataclass
class GcPlan:
    """What clearing out a store would keep and what it would remove.

    Attributes:
        notes: Every note that counted (:class:`chartbook.store.Root`), each
            with the store it is in: this store's, and the *others*'.
        kept: How many objects are kept: some note or kept snapshot names
            them.
        snapshots_kept: Each snapshot that is kept, with why.
        snapshots_delete: Each snapshot that is to be removed, with why it
            may be.
        pinned_kept, pinned_delete: Likewise for the snapshots a pin made
            from a clone, where a ``git`` dependency's bytes are kept: not
            anyone's snapshots.
        pinned_recent: Of those, the ones left alone for being new.
        kept_versions: What ``keep = true`` keeps (:class:`chartbook.snapshot.KeptVersion`).
        recent: Objects that nothing names, stored too recently to remove.
        delete: Objects that nothing names, each with its size in bytes.
        files: For each object in *delete* that a snapshot holds, the names
            of its files that go with it.
        recent_files: The files of the objects in *recent*, which a real gc
            leaves where they are.
        unused: The files no snapshot uses, each with its size.
        copies: The removed snapshots' own copies of files that objects
            which stay have too, each with its size.
        file_sizes: The size of each file of *files* that would be freed.
        held_back: The pipelines none of whose snapshots is removed, as one
            that stays lacks a file of its own: each with that snapshot's
            record, the file, and how many it lacks. Empty for a plan that
            may not look at the store's files (:func:`plan_gc` with
            ``looks=False``), which may then count a snapshot that this
            would hold back.
        not_intact: The pipelines of *held_back* whose snapshot that stays
            has a file with other bytes than its record says, found by
            reading it (*hashed*); *held_back* then gives what is wrong.
        arriving: The pipelines none of whose snapshots is removed, as one
            has files and is not read yet
            (:meth:`chartbook.store.FolderStore.held_for`): each with that
            one. Empty, as *held_back* is, with ``looks=False``.
        others, leaves_out, recent_seconds, keep_days, keep_lineage, aggressive, hashed:
            What the plan was made with, so that it can be made again the
            same way when it is carried out.
    """

    notes: list = field(default_factory=list)
    kept: int = 0
    snapshots_kept: list = field(default_factory=list)
    snapshots_delete: list = field(default_factory=list)
    pinned_kept: list = field(default_factory=list)
    pinned_delete: list = field(default_factory=list)
    pinned_recent: list = field(default_factory=list)
    kept_versions: list = field(default_factory=list)
    recent: list[str] = field(default_factory=list)
    delete: list[tuple[str, int]] = field(default_factory=list)
    files: dict = field(default_factory=dict)
    recent_files: set = field(default_factory=set)
    unused: list = field(default_factory=list)
    copies: dict = field(default_factory=dict)
    file_sizes: dict = field(default_factory=dict)
    held_back: dict = field(default_factory=dict)
    not_intact: set = field(default_factory=set)
    arriving: dict = field(default_factory=dict)
    others: tuple = ()
    leaves_out: Optional[Callable] = None
    recent_seconds: float = RECENT_SECONDS
    keep_days: float = snapshot.KEEP_DAYS
    keep_lineage: bool = False
    aggressive: bool = False
    hashed: bool = False

    def users_of(self, taken: "snapshot.Snapshot") -> list:
        """The notes that name this snapshot by its commit and time."""
        moment = (taken.commit, taken.made_at)
        return [root for _, root in self.notes if any(item[-2:] == moment for item in root.snapshots or ())]

    def kept_by(self, taken: "snapshot.Snapshot") -> list:
        """The notes this snapshot may be kept for: those that name it; where none does, those that name its commit, or a labelled version it holds; and otherwise those that name bytes it holds."""
        named = self.users_of(taken)
        if named:
            return named
        hashes = taken.hashes()
        named = [
            root for _, root in self.notes
            if any(item[-2] == taken.commit for item in root.snapshots or ()) or (taken.pipeline, taken.commit) in root.commits
            or any(item[-1] in hashes for item in root.labelled or ())
        ]
        return named or [root for _, root in self.notes if hashes & set(root.hashes)]

    @property
    def size_bytes(self) -> int:
        """The total size of the objects that would be removed: those nothing names."""
        return sum(size for _, size in self.delete)

    @property
    def copies_bytes(self) -> int:
        """The total size of *copies*: the removed snapshots' own copies of files that objects which stay have too."""
        return sum(self.copies.values())

    @property
    def unused_bytes(self) -> int:
        """The total size of *unused*: what no snapshot uses, which the real ``store gc`` removes with :meth:`~chartbook.store.Store.tidy`."""
        return sum(size for _, size in self.unused)

    @property
    def freed_bytes(self) -> int:
        """What carrying out the plan would free: the objects nothing names, the removed snapshots' own copies of files that objects which stay have too, and what no snapshot uses.

        What ``store gc`` says before it asks; after, it says what was freed (:class:`GcDone`).
        """
        return self.size_bytes + self.copies_bytes + self.unused_bytes


def plan_gc(
    store: Optional[Store] = None,
    others: Iterable[Store] = (),
    recent_seconds: float = RECENT_SECONDS,
    keep_days: float = snapshot.KEEP_DAYS,
    keep_lineage: bool = False,
    aggressive: bool = False,
    hashed: bool = False,
    looks: bool = True,
    pipeline: Optional[str] = None,
    leaves_out: Optional[Callable] = None,
) -> GcPlan:
    """Work out what a store can let go of. Nothing is removed.

    It goes by the notes alone (:class:`chartbook.store.Root`): what each
    project that uses a store last said it uses. No lockfile is opened, on
    this computer or another, and a note never says that its project has
    gone.

    First the snapshots: one is kept if a project uses it, if a project
    pins a model version by its label and it is the newest holding that
    version (a label resolves to a version an older snapshot may hold, which
    the pinned moment alone would not keep), if it is the newest of its
    pipeline, if a label points at a model version in it, or if it was made
    in the last *keep_days* days; and with *keep_lineage*, if
    a snapshot kept for any of these was made from it (or from a label
    pointing into it), as far up as that goes
    (:func:`chartbook.snapshot.plan_removals`). Then the objects: one is
    kept if a note names it, or a kept snapshot does.

    :param store: The store; this user's by default.
    :param others: The catalog's other stores. Their notes count as this
        store's own do, and only add to what is kept: that another store
        has a snapshot too is never a reason to remove it here.
    :param recent_seconds: An unnamed object newer than this is left alone.
    :param hashed: For a plan that can lead to removal (``chartbook store
        gc``, its dry run too): where a snapshot that goes holds an asset a
        project uses, the copy of it in the snapshot of its pipeline that
        stays, which a read is handed afterwards, is read and hashed, and
        if it is not what its record says nothing of that pipeline goes.
        Off by default: the line a snapshot ends with reads nothing.
    :param looks: Whether the plan may look at the files of the store's
        snapshots. False for the line a snapshot ends with, which removes
        nothing: the plan then asks nothing of the disk about them and
        goes by the records alone. It walks no pipeline's folder for what
        no snapshot uses (:attr:`GcPlan.unused` is empty), and it does
        not ask whether each snapshot that stays holds its files
        (:attr:`GcPlan.held_back` is empty), each of which asks about
        every file of many snapshots; *hashed* reads nothing either. So
        such a plan may count a snapshot that ``store gc`` would hold
        back because a snapshot of its pipeline that stays has lost a
        file; ``store gc`` and its dry run look, and are exact. What a
        sweep refuses before it looks at anything is still refused
        (:meth:`chartbook.store.Store.check_tidy`).
    :param keep_days: How long an unpinned snapshot that is not the newest
        of its pipeline is kept.
    :param pipeline: When set, the plan is narrowed to that pipeline's
        snapshots only: for the line after ``chartbook snapshot``, which
        says what ``store gc`` could remove of this pipeline and removes
        nothing. Whole-store ``store gc`` leaves it unset.
    :param leaves_out: Asked of each note, with the store it is in: whether
        the plan is to be made as if the note were not there. For saying
        what forgetting it would let go.
    :returns: The plan, for :func:`run_gc`.
    :raises StoreError: If a note cannot be read, here or in one of the
        *others*. Nothing is removed from a store when what it must keep
        is in doubt.
    :raises LockError: If a snapshot's record cannot be read, likewise.
    """
    store = store if store is not None else default_store()
    # Asked many times over: the records are read once for the whole plan, and git once a folder
    with store.reading(), snapshot.code_remembered():
        plan = GcPlan(
            others=tuple(others), leaves_out=leaves_out, recent_seconds=recent_seconds, keep_days=keep_days,
            keep_lineage=keep_lineage, aggressive=aggressive, hashed=hashed and looks,
        )
        _plan_gc(store, plan, looks)
        if pipeline is not None:
            _narrow_to_pipeline(plan, pipeline, store)
    return plan


def _narrow_to_pipeline(plan: GcPlan, pipeline: str, store: Optional[Store] = None) -> None:
    """Leave only what of *pipeline* the plan would clear or keep: for the line after a snapshot of that pipeline.

    Objects nothing names, and unused files, are of no one pipeline: the
    reminder of one says nothing of them. Objects and copies that would go
    are only those in this pipeline's snapshot folders.
    """
    from chartbook.store import pipeline_folder

    plan.snapshots_delete = [(taken, why) for taken, why in plan.snapshots_delete if taken.pipeline == pipeline]
    plan.pinned_delete = [(taken, why) for taken, why in plan.pinned_delete if taken.pipeline == pipeline]
    plan.snapshots_kept = [(taken, why) for taken, why in plan.snapshots_kept if taken.pipeline == pipeline]
    plan.pinned_kept = [(taken, why) for taken, why in plan.pinned_kept if taken.pipeline == pipeline]
    plan.pinned_recent = [(taken, why) for taken, why in plan.pinned_recent if taken.pipeline == pipeline]
    plan.kept_versions = [kept for kept in plan.kept_versions if kept.pipeline == pipeline]
    plan.held_back = {key: value for key, value in plan.held_back.items() if key == pipeline}
    plan.not_intact = plan.not_intact & {pipeline}
    plan.arriving = {key: value for key, value in plan.arriving.items() if key == pipeline}
    plan.recent = []
    plan.unused = []
    plan.recent_files = set()
    folder = pipeline_folder(pipeline)
    markers = (f"snapshots/{folder}/", f"increments/{folder}/", f"pipelines/{folder}/")

    def of_this(name: str) -> bool:
        normalized = name.replace("\\", "/")
        return any(normalized.startswith(marker) or f"/{marker}" in normalized for marker in markers)

    plan.copies = {name: size for name, size in plan.copies.items() if of_this(name)}
    if not plan.snapshots_delete and not plan.pinned_delete:
        plan.delete = []
        plan.files = {}
        return
    kept_delete = []
    kept_files = {}
    counted = set(plan.copies)
    for content_hash, _ in plan.delete:
        names = [name for name in plan.files.get(content_hash, ()) if of_this(name)]
        if not names:
            continue
        sizes = dict(store.files_of(content_hash)) if store is not None else {}
        freed = {name: sizes.get(name, 0) for name in names if name not in counted}
        counted |= set(freed)
        kept_files[content_hash] = names
        kept_delete.append((content_hash, sum(freed.values())))
    plan.delete = kept_delete
    plan.files = kept_files


def _plan_gc(store: Store, plan: GcPlan, looks: bool) -> None:
    """The rest of :func:`plan_gc`, within one reading of the store's records."""
    recent_seconds = plan.recent_seconds
    for one in (store, *plan.others):
        plan.notes += [(one, root) for root in one.roots() if plan.leaves_out is None or not plan.leaves_out(one, root)]
    keep: set[str] = set()
    pinned: set[tuple[str, str]] = set()
    #: Each dependency a project pins at a commit and no snapshot (a `git` one), as (its pipeline, the commit)
    pinned_commits: set[tuple[str, str]] = set()
    hashes_noted: set[str] = set()
    labelled: set[tuple[str, str, str, str]] = set()
    hashes_in_doubt: set[str] = set()
    for _, root in plan.notes:
        keep.update(root.hashes)
        pinned.update((item[-2], item[-1]) for item in root.snapshots or ())
        pinned_commits.update(root.commits)
        labelled.update(root.labelled or ())
        # No list, or a list a partial read merged into such a note: the newest snapshot holding each object
        if root.keeps_newest():
            hashes_noted.update(root.hashes)
        if root.old:
            hashes_in_doubt.update(root.hashes)
    if hashes_in_doubt:
        # An old note does not say which commits its project pins from a repository, whose display files are read by
        # commit: any commit a pin's snapshot holds bytes of it at may be one
        with contextlib.suppress(snapshot.SnapshotError):  # one that cannot be read stops the plan below
            for path in store.pinned_snapshot_files():
                taken = snapshot.read(path)
                if taken.asset_hashes() & hashes_in_doubt:
                    pinned_commits.add((taken.pipeline, taken.commit))
    try:
        snapshots = snapshot.plan_removals(
            store, pinned, hashes_noted, keep_days=plan.keep_days, keep_lineage=plan.keep_lineage,
            aggressive=plan.aggressive, labelled=labelled,
            elsewhere=[taken for one in plan.others for taken in snapshot.all_snapshots(one)] if plan.keep_lineage else (),
            held_elsewhere=lambda moments: moments & {
                (record.commit, record.made_at) for one in plan.others for record in getattr(one, "records", list)()
            },
            others=plan.others,
        )
    except snapshot.SnapshotError as error:
        raise LockError(str(error)) from None
    plan.snapshots_kept = snapshots.keep
    plan.snapshots_delete = snapshots.remove
    plan.kept_versions = snapshots.kept_versions
    _keep_what_only_they_hold(store, plan, keep)
    _plan_pinned(store, plan, keep, recent_seconds, pinned_commits)
    _keep_a_display_of_each_pinned_commit(plan, keep, pinned_commits)
    _keep_what_an_increment_builds_on(store, plan)
    if looks:
        # Asks whether each file of each snapshot that stays is there, for every pipeline something goes from:
        # what keeps a real gc from removing a snapshot while one that stays lacks a file. A plan that removes
        # nothing and may not look goes by the records, and may count a snapshot that this would hold back
        _hold_back_where_one_may_be_arriving(store, plan)
        _hold_back_where_one_that_stays_has_a_hole(store, plan, keep)
    named_by_snapshots = set().union(*(taken.hashes() for taken, _ in plan.snapshots_kept + plan.pinned_kept))
    keep |= named_by_snapshots

    # Where each asset's files would be once the snapshots to be removed are gone. A store whose snapshots
    # are each complete says so (FolderStore.files_left): a removed snapshot's folder goes whole, with its
    # own copy of every file, whatever a snapshot that stays holds of the same bytes. Any other store (a
    # bucket, which keeps each file once; several read as one) is asked as before: every file stays where
    # a record names it
    going = [taken.path for taken, _ in plan.snapshots_delete + plan.pinned_delete]
    says_what_is_left = getattr(type(store), "files_left", Store.files_left) is not Store.files_left
    if not looks and says_what_is_left:
        _plan_by_folders(store, plan, keep, going, recent_seconds)
        return

    def files_left(content_hash: str) -> list:
        return store.files_left(content_hash, going) if says_what_is_left else store.files_of(content_hash)

    # A file another kept asset uses is not freed, and one two assets share is counted once
    kept_files = {name for content_hash in keep for name, _ in files_left(content_hash)}
    plan.files = {}
    counted: set = set()
    recent_files: set = set()
    stay: list = []
    for content_hash in store.hashes():
        if content_hash in keep:
            plan.kept += 1
            stay.append(content_hash)
            continue
        try:
            age = store.age_of(content_hash)
        except ObjectNotFoundError:
            continue  # gone since it was listed: another gc, or a put replacing it
        files = store.files_of(content_hash)
        left = store.files_left(content_hash, going) if files and says_what_is_left else files
        if age < recent_seconds and (left or not files):
            # Spared for being new, where something of it stays: an object no pipeline owns, or one a
            # snapshot that stays holds. One only removed snapshots hold goes with their folders
            plan.recent.append(content_hash)
            recent_files |= {name for name, _ in left}
            stay.append(content_hash)
            continue
        if files:
            freed = {name: size for name, size in files if name not in kept_files and name not in counted}
            counted |= set(freed)
            plan.file_sizes.update(freed)
            plan.files[content_hash] = sorted(name for name, _ in files if name not in kept_files)
            plan.delete.append((content_hash, sum(freed.values())))
        else:
            plan.delete.append((content_hash, store.size_of(content_hash)))
    plan.recent_files = recent_files
    if says_what_is_left and going:
        for content_hash in stay:
            staying = {name for name, _ in files_left(content_hash)}
            for name, size in store.files_of(content_hash):
                if name not in staying and name not in kept_files and name not in counted:
                    counted.add(name)
                    plan.copies[name] = size
    # And the one line an increment that goes has for a person, which is ChartBook's own and goes with its folder
    root = getattr(store, "root", None)
    for path in going if isinstance(root, Path) and getattr(type(store), "builds_on", None) is not None else []:
        note = Path(path).parent / "INCREMENT.txt"
        on = store.builds_on(Path(path))
        if on is None:
            continue
        if not looks:
            # Its size by what the record says it builds on: the line is ChartBook's own (store.increment_note)
            said = increment_note(on.parent.parent.parent.name, on.parent.parent.name)
            plan.copies[note.relative_to(root).as_posix()] = len(said.encode("utf-8"))
        elif note.is_file():
            plan.copies[note.relative_to(root).as_posix()] = note.stat().st_size
    if not looks:
        # The line a snapshot ends with says nothing of what a sweep would find, and a sweep asks the disk about
        # every file of every snapshot in the store. What one refuses before it looks at anything is refused still
        store.check_tidy()
        return
    # What no snapshot uses beside that: a snapshot never written, a sync service's copies
    named = {name for names in plan.files.values() for name in names}
    plan.unused = [(name, size) for name, size in store.tidy(dry_run=True, keep=recent_files) if name not in named]


def _plan_by_folders(store: Store, plan: "GcPlan", keep: set, going: list, recent_seconds: float) -> None:
    """What a plan that looks at no file frees, in a store whose snapshots each keep their own copy of every file: by whole folders.

    Each removed snapshot's folder goes with every file in it, and no file
    in it is one a snapshot that stays names: an increment's files are in
    its own folder or in the complete snapshot it builds on, which stays
    while it does (:func:`_keep_what_an_increment_builds_on`). So what goes
    is each removed snapshot's own bytes (:attr:`KeptRecord.own_bytes`),
    the same sum the plan of each file makes, told without reading where
    each of a million files is. Each is under its folder in
    :attr:`GcPlan.copies`; :attr:`GcPlan.files` is left empty.
    """
    from chartbook.store import read_kept_record

    plan.files = {}
    plan.recent_files = set()
    root = store.root
    for path in going:
        record = read_kept_record(Path(path))
        folder = Path(path).parent.parent
        plan.copies[folder.relative_to(root).as_posix() + "/"] = record.own_bytes
        if record.increment:
            # The one line an increment that goes has for a person, which is ChartBook's own and goes with its folder
            on = store.builds_on(Path(path))
            if on is not None:
                said = increment_note(on.parent.parent.parent.name, on.parent.parent.name)
                plan.copies[(Path(path).parent / "INCREMENT.txt").relative_to(root).as_posix()] = len(said.encode("utf-8"))
    # And the objects no pipeline owns, kept by their own folders in the store. One of the same hash as an asset a
    # record holds is that asset's, as the plan of every file takes it: counted with the snapshots, and not again
    named = set().union(*(record.named for record in store.records() if record.readable))
    for content_hash in store.unowned_hashes():
        if content_hash in named:
            continue
        if content_hash in keep:
            plan.kept += 1
            continue
        try:
            age = store.age_of(content_hash)
        except ObjectNotFoundError:
            continue
        if age < recent_seconds:
            plan.recent.append(content_hash)
            continue
        plan.delete.append((content_hash, store.size_of(content_hash)))
    store.check_tidy()


def _keep_what_only_they_hold(store: Store, plan: "GcPlan", keep: set) -> None:
    """Keep a snapshot that holds bytes a project uses and no kept snapshot of its pipeline holds: a snapshot's record is what says where its files are.

    The newest such first, so that of two holding the same bytes the newer
    is kept: the one a read is handed. Only its own pipeline's snapshots
    count as holding them (:func:`_held_by_pipeline`), since a read never
    takes another pipeline's copy.
    """
    held = _held_by_pipeline(plan.snapshots_kept)
    shown = _shown_by_pins(store, keep)
    for taken, why in sorted(plan.snapshots_delete, key=lambda pair: pair[0].made_at, reverse=True):
        # A display file that a pin's own small snapshot holds is kept there (_plan_pinned)
        if (taken.hashes() & keep) - held.setdefault(taken.pipeline, set()) - (shown.get(taken.pipeline, set()) - taken.asset_hashes()):
            plan.snapshots_delete.remove((taken, why))
            plan.snapshots_kept.append((taken, f"{snapshot.USED_AS} bytes it alone holds"))
            held[taken.pipeline] |= taken.hashes()


def _shown_by_pins(store: Store, keep: set) -> dict:
    """Of the hashes to keep, those of display files and previews that the snapshots a pin made hold whole, by their pipeline's ID.

    A pin from git keeps those of its commit in a small snapshot of its
    own, so that gc need not keep an owner's whole snapshot for them.
    """
    shown: dict = {}
    for path in store.pinned_snapshot_files():
        with contextlib.suppress(snapshot.SnapshotError):  # one that cannot be read stops the plan (_plan_pinned)
            taken = snapshot.read(path)
            drawn = set(taken.companion_content().values()) & keep
            shown.setdefault(taken.pipeline, set()).update(
                content_hash for content_hash in drawn
                if store.holds_whole(taken.pipeline, {content_hash}, commit=taken.commit, made_by="pin")
            )
    return shown


#: Why ``store gc`` keeps a complete snapshot that nothing else keeps: an increment's files are in two folders, its own and this one
BUILT_ON = "an increment that stays builds on it"


def _keep_what_an_increment_builds_on(store: Store, plan: "GcPlan") -> None:
    """Keep a complete snapshot while an increment that stays builds on it (:meth:`chartbook.store.Store.builds_on`).

    An increment that goes, goes whole, and takes nothing of the one it
    builds on. An increment never builds on another, so one pass is enough.
    """
    asked = getattr(type(store), "builds_on", None)
    if asked is None:
        return  # several stores read as one are planned as before
    going = {str(taken.path) for taken, _ in plan.snapshots_delete}
    needed = set()
    for taken, _ in plan.snapshots_kept + plan.snapshots_delete:
        if str(taken.path) not in going:
            complete = asked(store, taken.path)
            if complete is not None:
                needed.add(str(complete))
    # Any complete snapshot, one a pin made too
    for delete, keeping in ((plan.snapshots_delete, plan.snapshots_kept), (plan.pinned_delete, plan.pinned_kept)):
        for taken, why in list(delete):
            if str(taken.path) in needed:
                delete.remove((taken, why))
                keeping.append((taken, BUILT_ON))


def _held_by_pipeline(kept: list) -> dict:
    """What the kept snapshots of each pipeline hold, by the pipeline's ID: the holders gc counts for that pipeline's assets."""
    held: dict = {}
    for taken, _ in kept:
        held.setdefault(taken.pipeline, set()).update(taken.hashes())
    return held


#: Why ``store gc`` removes no snapshot of a pipeline one of whose snapshots that stay has lost a file of its own
HELD_BACK = "a snapshot of its pipeline that stays has lost a file"
#: And where that snapshot has the file, with other bytes than its record says (:attr:`GcPlan.not_intact`)
HELD_BACK_OTHER_BYTES = "a snapshot of its pipeline that stays has a file with other bytes than its record says"


#: Why ``store gc`` removes no snapshot of a pipeline that has one with files that is not read, which a sync may still be bringing
ARRIVING = "a snapshot of its pipeline may still be on its way"


def _hold_back_where_one_may_be_arriving(store: Store, plan: "GcPlan") -> None:
    """Remove no snapshot of a pipeline while one of it that is not read may still be arriving, or has its files under a sync's second name (:attr:`GcPlan.arriving`).

    Only its record says which complete snapshot it builds on: one whose
    record came after that was cleared would lack most of its files.
    """
    from chartbook.store import pipeline_folder

    asked = getattr(type(store), "held_for", None)
    if asked is None:
        return
    # Said too where no snapshot would go: a leftover beside it, which is left for it, stops a person who waits for gc
    held = asked(store)
    for pipeline in sorted({taken.pipeline for taken, _ in plan.snapshots_delete + plan.pinned_delete + plan.snapshots_kept + plan.pinned_kept}) if held else ():
        if pipeline_folder(pipeline) in held:
            plan.arriving[pipeline] = held[pipeline_folder(pipeline)]
    for delete, keeping in ((plan.snapshots_delete, plan.snapshots_kept), (plan.pinned_delete, plan.pinned_kept)):
        for taken, why in list(delete):
            if taken.pipeline in plan.arriving:
                delete.remove((taken, why))
                keeping.append((taken, ARRIVING))


def _hold_back_where_one_that_stays_has_a_hole(store: Store, plan: "GcPlan", keep: frozenset = frozenset()) -> None:
    """Remove no snapshot of a pipeline one of whose snapshots that stay lacks a file of its own (:attr:`GcPlan.held_back`).

    Where each snapshot holds its own copy of every file, one folder can
    lose a file that another still has (a sync that has not brought it, a
    file removed by hand), and a read of the one with the hole is handed
    another's copy. So while a snapshot that stays has a hole, every
    snapshot of its pipeline stays, and the command says which snapshot and
    which file. Bytes in another pipeline never count, and a snapshot that
    is itself to go holds nothing back, whatever it has lost.
    """
    going = [taken.path for taken, _ in plan.snapshots_delete + plan.pinned_delete]
    # Asked of one store, as what is left is (files_left): several read as one are planned as before
    asked = getattr(type(store), "holes_left", None)
    plan.held_back = asked(store, going) if asked is not None and going else {}
    if plan.hashed:
        # A plan that can lead to removal reads the copy a read is handed once the other has gone
        other_bytes = _holders_with_other_bytes(store, plan, keep)
        plan.not_intact = set(other_bytes)
        plan.held_back.update(other_bytes)
    for delete, keeping in ((plan.snapshots_delete, plan.snapshots_kept), (plan.pinned_delete, plan.pinned_kept)):
        for taken, why in list(delete):
            if taken.pipeline in plan.held_back:
                delete.remove((taken, why))
                keeping.append((taken, HELD_BACK_OTHER_BYTES if taken.pipeline in plan.not_intact else HELD_BACK))


def _holders_with_other_bytes(store: Store, plan: "GcPlan", keep: frozenset) -> dict:
    """Each pipeline one of whose snapshots that stay holds, with other bytes than its record says, an asset a project uses that a snapshot which goes holds too: as :attr:`GcPlan.held_back` has it.

    A snapshot that holds a pinned asset goes only when a snapshot of its
    pipeline that stays holds that asset intact, read and hashed. The one
    read is the copy a read is handed once the other has gone: the newest
    that stays of that pipeline, and the newest that stays of the going
    one's own commit, which an entry that names a commit and no time is
    read from. Each asset of each snapshot is read once, and only where a
    copy of it would go; a pipeline already held back is not asked.
    """
    check = getattr(type(store), "verify_snapshot", None)
    if check is None or getattr(type(store), "holes_of", Store.holes_of) is Store.holes_of:
        return {}  # several stores read as one; or one that keeps each file once, where nothing that goes takes a file that stays
    staying: dict = {}
    builds_on = getattr(store, "builds_on", lambda _: None)
    for taken, _ in sorted(
        plan.snapshots_kept + plan.pinned_kept,
        key=lambda pair: (builds_on(pair[0].path) is None, pair[0].made_at),
        reverse=True,
    ):
        staying.setdefault(taken.pipeline, []).append(taken)
    found: dict = {}
    read: dict = {}
    files_read: dict = {}  # each file's hash as read, by where it is: two increments may name one file of the snapshot they build on
    for going, _ in plan.snapshots_delete + plan.pinned_delete:
        if going.pipeline in plan.held_back or going.pipeline in found:
            continue
        for content_hash in sorted(going.hashes() & keep):
            # Every snapshot of the pipeline that stays and names it: a read by its name, by its commit or
            # by neither is handed one of them, and which is not for a plan to guess. Each file is read once
            for holder in (taken for taken in staying.get(going.pipeline, []) if content_hash in taken.hashes()):
                asked = (str(holder.path), content_hash)
                if asked not in read:
                    read[asked] = check(store, holder.path, [content_hash], only=True, read=files_read)
                if read[asked] and going.pipeline not in found:
                    found[going.pipeline] = (holder.path, read[asked][0].message, len(read[asked]))
    return found


def _plan_pinned(
    store: Store, plan: "GcPlan", keep: set, recent_seconds: float, pinned_commits: frozenset = frozenset()
) -> None:
    """Which snapshots a pin made from a clone are kept, and which go.

    They are where a ``git`` dependency's pinned bytes are kept, not
    anyone's snapshots: newest first, one is kept while it holds bytes a
    project uses that nothing kept holds, and one stored in the last
    *recent_seconds* is left alone (what it alone names is recent, as an
    object is). And the newest of each ``(pipeline, commit)`` a project
    pins (*pinned_commits*) that holds bytes it pins beside a table's
    display file is kept, whatever else holds those bytes: the display is
    of that commit, read from such a snapshot alone
    (:func:`chartbook.resolve.pinned_companion`), and a bundle that did not
    change across commits is no reason to let a redrawn display go.
    """

    def age(taken) -> float:
        ages = []
        for content_hash in taken.asset_hashes():
            try:
                ages.append(store.age_of(content_hash))
            except ObjectNotFoundError:
                continue
        return min(ages, default=float("inf"))

    pinned = []
    for path in store.pinned_snapshot_files():
        try:
            pinned.append(snapshot.read(path))
        except snapshot.SnapshotError as error:
            raise LockError(and_also(error, "Nothing is removed from a store when what it must keep is in doubt.")) from None
    held = _held_by_pipeline(plan.snapshots_kept)  # by the pipeline's own snapshots alone, as a read finds them
    newest_of_commit: set = set()
    for taken in sorted(pinned, key=lambda taken: taken.made_at, reverse=True):
        moment = (taken.pipeline, taken.commit)
        shows = any(
            isinstance(record.get("display"), dict) or isinstance(record.get("preview"), dict) for record in taken.assets.values()
        )
        if shows and moment in pinned_commits and moment not in newest_of_commit and taken.asset_hashes() & keep:
            newest_of_commit.add(moment)
            plan.pinned_kept.append((taken, f"{snapshot.USED_AS} its commit, whose display files it holds"))
            held.setdefault(taken.pipeline, set()).update(taken.hashes())
        elif (taken.hashes() & keep) - held.setdefault(taken.pipeline, set()):
            plan.pinned_kept.append((taken, f"{snapshot.USED_AS} what it holds"))
            held[taken.pipeline] |= taken.hashes()
        elif age(taken) >= recent_seconds:
            plan.pinned_delete.append((taken, "no project uses what it alone holds"))
        else:
            plan.pinned_recent.append((taken, "it was made in the last hour"))


#: Why ``store gc`` keeps a snapshot, its owner's or a pin's, of a commit a ``git`` dependency is pinned at
DISPLAY_OF_PINNED_COMMIT = f"{snapshot.USED_AS} its commit, and it alone of the snapshots that stay holds a display file of that commit"


def _keep_a_display_of_each_pinned_commit(plan: "GcPlan", keep: set, pinned_commits: frozenset) -> None:
    """Keep, for each ``(pipeline, commit)`` a project pins (a ``git`` dependency), a snapshot holding each display file and preview of that commit.

    A pinned table's display is read from a snapshot of the commit pinned,
    its owner's or one a pin made (:func:`chartbook.resolve.pinned_companion`).
    A pin writes a small snapshot of its own holding each display of its
    commit (:meth:`_PutLater._put_from_clone`), so a pin's snapshot is
    taken first: the owner's whole snapshot is kept only where no pin's
    holds the display (a lockfile pinned before 0.7.0 wrote one). Then
    newest first, each while it holds a display of a pinned bundle that no
    snapshot that stays holds at that commit.
    """
    if not pinned_commits:
        return

    def shown(taken) -> set:
        return {
            (name, record.get("content_hash"), which)
            for name, record in taken.assets.items()
            if record.get("content_hash") in keep
            for which, part in record_companions(record)
            if isinstance(part.get("content_hash"), str)
        }

    covered: dict = {}
    for taken, _ in plan.snapshots_kept + plan.pinned_kept:
        moment = (taken.pipeline, taken.commit)
        if moment in pinned_commits:
            covered.setdefault(moment, set()).update(shown(taken))
    going = [(taken, why, plan.snapshots_delete, plan.snapshots_kept) for taken, why in plan.snapshots_delete]
    going += [(taken, why, plan.pinned_delete, plan.pinned_kept) for taken, why in plan.pinned_delete]
    # A pin's snapshot before an owner's: it names the display and its bundle, not every file of the pipeline
    going.sort(key=lambda item: item[0].made_at, reverse=True)
    going.sort(key=lambda item: item[2] is not plan.pinned_delete)
    for taken, why, delete, keeping in going:
        moment = (taken.pipeline, taken.commit)
        if moment not in pinned_commits:
            continue
        new = shown(taken) - covered.get(moment, set())
        if new:
            delete.remove((taken, why))
            keeping.append((taken, DISPLAY_OF_PINNED_COMMIT))
            covered.setdefault(moment, set()).update(new)


class GcError(LockError):
    """Raised by :func:`run_gc` when something the plan said to remove could not be: it removed the rest.

    In a store users share, an object or a record another user put there
    may be in a folder of theirs this user cannot write. Everything else in
    the plan is removed first, and the objects a record that stayed names
    stay with it.

    Attributes:
        removed_snapshots: How many snapshots were removed.
        removed: How many objects were removed.
        size_bytes: The size of what was removed, as the plan had it: the
            objects, and the removed snapshots' own copies of files that
            objects which stay have too (:attr:`GcPlan.copies`).
        failures: Each thing that could not be removed, as ``(what, why)``:
            what it is, and the store's words on why and what to do.
    """

    def __init__(self, removed_snapshots: int, removed: int, size_bytes: int, failures: list[tuple[str, str]], pinned: int = 0):
        #: How many snapshots a pin made from a repository were removed
        self.pinned = pinned
        self.removed_snapshots = removed_snapshots
        self.removed = removed
        self.size_bytes = size_bytes
        self.failures = failures
        said = "\n".join(f"  {what}: {why}" for what, why in failures)
        super().__init__(
            f"{_say.count(len(failures), 'thing')} could not be removed. Removed: {_say.count(removed_snapshots, 'snapshot')}"
            + (f", {_say.count(pinned, 'snapshot')} a pin made from a repository" if pinned else "")
            + f" and {_say.count(removed, 'object')}. Not removed:\n{said}"
        )


@dataclass
class GcDone:
    """What carrying out a plan removed, and what it kept after all (:func:`carry_out_gc`).

    Attributes:
        snapshots: How many snapshots were removed.
        objects: How many objects were removed.
        freed_bytes: The size of what was removed, as the plan had it: the
            objects, and the removed snapshots' own copies of files that
            objects which stay have too (:attr:`GcPlan.copies`).
        kept_after_all: Each snapshot the plan said to remove that the plan
            made again keeps, with why it keeps it.
        objects_kept: How many objects the plan said to remove that stay:
            a lockfile or a snapshot names or uses them now.
        held_back: :attr:`GcPlan.held_back` of the plan made again.
    """

    snapshots: int = 0
    objects: int = 0
    freed_bytes: int = 0
    kept_after_all: list = field(default_factory=list)
    objects_kept: int = 0
    held_back: dict = field(default_factory=dict)
    #: Each snapshot the plan made again keeps, with why: what says why one that lacks a file stays
    kept: list = field(default_factory=list)
    #: :attr:`GcPlan.not_intact` of the plan made again
    not_intact: set = field(default_factory=set)
    #: How many snapshots a pin made from a repository were removed
    pinned: int = 0


def run_gc(plan: GcPlan, store: Optional[Store] = None) -> tuple[int, int]:
    """Carry out a plan from :func:`plan_gc`; how many snapshots and how many objects were removed (:func:`carry_out_gc`, which says more)."""
    done = carry_out_gc(plan, store)
    return done.snapshots, done.objects


def carry_out_gc(plan: GcPlan, store: Optional[Store] = None) -> GcDone:
    """Carry out a plan from :func:`plan_gc`: remove what it says to remove.

    The plan was made before anyone said yes, and a pin may have landed in
    between and taken something it names, or a snapshot that stays lost a
    file. So the plan is made again now, and only what both say may go is
    removed.

    :returns: What was removed, and what was kept after all.
    :raises GcError: If something could not be removed (another user's, in
        a store users share), once everything else has been; it says what
        was removed and what was not, and what to do about each.
    :raises StoreError: If the store cannot be read to make the plan again;
        nothing is then removed.
    :raises LockError: If a note cannot be read, likewise.

    What it removes goes to the store's trash, one run's folder of it
    (:meth:`chartbook.store.FolderStore.trashing`), for ``chartbook store gc
    --undo`` to put back; a caller that has opened a run already, as the
    command does, adds to that one.
    """
    store = store if store is not None else default_store()
    trashing = getattr(type(store), "trashing", None)  # a store in a folder; several read as one remove nothing
    with trashing(store) if trashing is not None else contextlib.nullcontext():
        return _carry_out_gc(plan, store)


def _carry_out_gc(plan: GcPlan, store: Store) -> GcDone:
    """:func:`carry_out_gc`, with the trash open."""
    now = plan_gc(
        store,
        others=plan.others,
        recent_seconds=plan.recent_seconds,
        keep_days=plan.keep_days,
        keep_lineage=plan.keep_lineage,
        aggressive=plan.aggressive,
        hashed=True,  # whatever plan it is handed: nothing is removed on what was not read
        leaves_out=plan.leaves_out,
    )
    from chartbook import versions

    failures: list[tuple[str, str]] = []
    still_removable = {taken.path for taken, _ in now.snapshots_delete}
    removed_snapshots = 0
    kept_back: set[str] = set()  # what a record that could not be removed still names
    kept_bases: set[str] = set()  # complete base snapshots that an unremoved increment still builds on
    builds_on = getattr(store, "builds_on", lambda record: None)
    # Increments first: what one builds on is there for as long as it is
    for taken, _ in sorted(plan.snapshots_delete, key=lambda pair: builds_on(pair[0].path) is None):
        if taken.path not in still_removable:
            continue
        if str(taken.path) in kept_bases:
            kept_back |= taken.hashes()
            continue
        try:
            gone = snapshot.remove(store, taken)
        except (StoreError, OSError) as error:
            failures.append((f"the snapshot of {taken.pipeline} at {taken.commit[:7]}, made {taken.made_at}", str(error)))
            kept_back |= taken.hashes()
            base = builds_on(taken.path)
            if base is not None:
                kept_bases.add(str(base))
            continue
        if gone:
            removed_snapshots += 1
            versions.forget(taken)  # its site, kept for catalogs on this machine
    still_unnamed = {content_hash for content_hash, _ in now.delete}
    removed = 0
    size_bytes = 0
    # Where a git dependency's bytes were kept, which only a pin made
    still_pinned = {taken.path for taken, _ in now.pinned_delete}
    removed_pinned = 0
    for taken, _ in plan.pinned_delete:
        if taken.path not in still_pinned:
            continue
        if str(taken.path) in kept_bases:
            kept_back |= taken.hashes()
            continue
        try:
            removed_pinned += 1 if snapshot.remove(store, taken) else 0
        except (StoreError, OSError) as error:
            failures.append((f"where a pin kept {taken.pipeline} at {taken.commit[:7]}", str(error)))
            kept_back |= taken.hashes()
    # What the cleared snapshots held goes now, file by file, but what a
    # snapshot that stays uses
    stuck: dict = {}
    tidied: dict = {}  # each file that went, with its size
    try:
        # Never what either plan spared for being new
        tidied = dict(store.tidy(keep=plan.recent_files | now.recent_files))
    except TidyError as error:
        stuck = dict(error.failed)
        tidied = dict(error.removed)
        if not any(name in stuck for names in plan.files.values() for name in names):
            failures.append(("what no snapshot uses", str(error)))
    except (StoreError, OSError) as error:
        failures.append(("what no snapshot uses", str(error)))
    # What a snapshot still holds stays: only an object no pipeline owns is removed by its hash
    held = store.held_hashes()
    objects_kept = 0
    for content_hash, size in plan.delete:
        if content_hash not in still_unnamed or content_hash in kept_back or content_hash in held:
            objects_kept += 1
            continue
        left = [name for name in plan.files.get(content_hash, ()) if name in stuck]
        if left:
            failures.append((
                f"the object {content_hash}",
                f"Cannot remove the object {content_hash} at {store.shown(left[0])}: {stuck[left[0]]}",
            ))
            continue
        files = plan.files.get(content_hash)
        try:
            if files is None:
                gone = store.delete_unowned(content_hash)
            else:
                # Its files went with its snapshots, or were not there to go; one still there was taken
                # up by a snapshot being made meanwhile
                left = set(files) - set(tidied)
                if left and isinstance(getattr(store, "root", None), Path):
                    left = {name for name in left if os.path.lexists(store.root / name)}
                gone = not left
        except (StoreError, OSError) as error:
            failures.append((f"the object {content_hash}", str(error)))
            continue
        if gone:
            removed += 1
            size_bytes += size if files is None else 0  # an object no pipeline owns; a file is counted below
        elif files is not None:
            objects_kept += 1  # a snapshot being made took one of its files up
    # Every file that went with a folder, as the disk had it: the removed snapshots' own, a pin-made one's among them
    size_bytes += sum(tidied.values())
    if failures:
        raise GcError(removed_snapshots, removed, size_bytes, failures, pinned=removed_pinned)
    why_now = {taken.path: why for taken, why in now.snapshots_kept + now.pinned_kept}
    kept_after_all = [(taken, why_now[taken.path]) for taken, _ in plan.snapshots_delete + plan.pinned_delete if taken.path in why_now]
    return GcDone(
        removed_snapshots, removed, size_bytes, kept_after_all, objects_kept, now.held_back, now.snapshots_kept + now.pinned_kept,
        not_intact=now.not_intact, pinned=removed_pinned,
    )


# --- Output locks (zero-store) -------------------------------------------------

OutputCheck = standins.OutputCheck


@dataclass
class OutputEvent:
    """One thing ``lock_outputs`` or ``clear_outputs`` did or found for a local output."""

    kind: str
    name: str
    status: str  # locked | unchanged | updated | removed | skipped_unbuilt | skipped_lfs | skipped_source | skipped_unreadable
    old: Optional[dict] = None
    new: Optional[dict] = None
    detail: str = ""
    tips: list[str] = field(default_factory=list)


@dataclass
class OutputLockReport:
    """Result of :func:`lock_outputs` or :func:`clear_outputs`."""

    lockfile: Path
    events: list[OutputEvent] = field(default_factory=list)
    written: bool = False
    deleted: bool = False
    refused: str = ""
    prompt_needed: bool = False
    pending_changes: list[OutputEvent] = field(default_factory=list)
    floor: Optional[Floor] = None
    tips: list[str] = field(default_factory=list)
    skipped_sources: list[str] = field(default_factory=list)
    up_to_date: bool = False
    #: Whether the manifest declares no output that is locked, and none is
    nothing_to_lock: bool = False


@dataclass
class OutputVerifyReport:
    """Result of :func:`verify_outputs` (zero-store local output verification)."""

    lockfile: Path
    checks: list[standins.OutputCheck] = field(default_factory=list)
    orphans: list[tuple[str, str]] = field(default_factory=list)
    unlocked: list[tuple[str, str]] = field(default_factory=list)
    optional_unlocked: list[tuple[str, str]] = field(default_factory=list)
    skipped_sources: list[str] = field(default_factory=list)
    date_col_drift: list[tuple[str, str, Optional[str], Optional[str]]] = field(default_factory=list)
    #: Of the dataframes in ``date_col_drift``, those whose entry has a key that is a slip of ``date_col``, with that key: no change to lock
    misspelled: dict[str, str] = field(default_factory=dict)
    require_outputs: bool = False

    @property
    def built_checks(self) -> list[standins.OutputCheck]:
        return [c for c in self.checks if c.status != "UNBUILT"]

    @property
    def unbuilt_checks(self) -> list[standins.OutputCheck]:
        return [c for c in self.checks if c.status == "UNBUILT"]

    @property
    def mismatches(self) -> list[standins.OutputCheck]:
        return [c for c in self.checks if c.status == "MISMATCH"]

    @property
    def unverifiable(self) -> list[standins.OutputCheck]:
        return [c for c in self.checks if c.status == "UNVERIFIABLE"]

    @property
    def appended(self) -> list[standins.OutputCheck]:
        return [c for c in self.checks if c.status == "APPENDED"]

    @property
    def ok(self) -> bool:
        return (
            not self.mismatches
            and not self.unverifiable
            and not self.orphans
            and not self.date_col_drift
            and not (self.require_outputs and bool(self.unlocked))
        )


_OUTPUT_TABLE_TO_KIND = (
    ("dataframes", "dataframe"),
    ("models", "model"),
    ("charts", "chart"),
    ("notebooks", "notebook"),
    ("notes", "note"),
    ("files", "file"),
)


def _output_manifest(project_dir: Path, manifest: Optional[dict] = None) -> tuple[str, dict]:
    """Load pipeline manifest and ID for output-lock operations without touching any store."""
    from chartbook.manifest import load_manifest, resolve_project_type

    if manifest is None:
        source = project_dir / MANIFEST_NAME
        try:
            raw = _read_manifest_file(project_dir)
            project_type = resolve_project_type(raw, source=str(source))
        except FileNotFoundError:
            from chartbook.errors import no_manifest_said

            raise LockError(no_manifest_said(project_dir)) from None
        if project_type != "pipeline":
            raise LockError(
                f"{source} is a catalog. A catalog has no output dataframes to lock; "
                f"run this in a pipeline directory."
            )
        manifest = load_manifest(project_dir, raw)
    root = manifest.get("project", {}).get("id") or derive_pipeline_id(manifest.get("project", {}), project_dir)
    return root, manifest


def _effective_require_outputs(manifest: dict, require_outputs: Optional[bool], project_dir: Optional[Path] = None) -> bool:
    """Whether every output has to be locked (``[policy.locks] require_outputs``).

    :param project_dir: The pipeline's folder, for one whose manifest may have no policy of its own: the
        machine's catalog then gives it, as for ``chartbook run --check``. Not for a clone ChartBook made of a
        ``git`` dependency: its outputs are for its owner to lock.
    """
    if require_outputs is not None:
        return bool(require_outputs)
    policy = manifest.get("policy") or {}
    if project_dir is not None and not manifest.get("_policy_declared", "policy" in manifest) and not _is_a_clone(project_dir):
        from chartbook.check import read_policy
        from chartbook.config import get_default_catalog_path

        # One that is not there or cannot be read stops no build and no snapshot: `run --check` says what is wrong with it
        with contextlib.suppress(OSError, ValueError):
            catalog = get_default_catalog_path()
            if catalog is not None:
                policy = read_policy(catalog)[0]
    locks = policy.get("locks") if isinstance(policy, dict) else None
    return bool(locks.get("require_outputs", False)) if isinstance(locks, dict) else False


def _is_a_clone(project_dir: Path) -> bool:
    """Whether a folder is in one of the copies ChartBook makes of ``git`` dependencies."""
    from chartbook.config import get_git_cache_path
    from chartbook.gitcache import CHECKOUTS_DIR, WORK_DIR

    try:
        folder, cache = Path(project_dir).resolve(), get_git_cache_path().resolve()
    except (OSError, ValueError):
        return False
    return any(folder.is_relative_to(cache / copies) for copies in (CHECKOUTS_DIR, WORK_DIR))


def _lost_its_path(name: str, directory: Path) -> bool:
    """Whether a dataframe is declared and says nothing of where its data is, as one with ``pth = ...`` does."""
    from chartbook.manifest import read_merged_manifest

    try:
        frames = read_merged_manifest(directory)[0].get("dataframes")
    except (OSError, ValueError):
        return False
    entry = frames.get(name) if isinstance(frames, dict) else None
    return isinstance(entry, dict) and not any(entry.get(key) for key in ("path", "source", "table", "query"))


def orphan_remedy(kind: str, name: str, directory: Path) -> str:
    """What to do about an output that is locked and that ``chartbook.toml`` does not lock, to follow what says so.

    The command names the one output: without a name, it would take every other changed output with it.
    """
    from chartbook.missing import _quoted
    from chartbook.run import in_its_folder

    if kind == "dataframe" and _lost_its_path(name, directory):
        # Taken out of the lock, its fingerprint is gone, and the mistake in the manifest is not said again
        return "Its entry in chartbook.toml has no `path`: write it (a misspelled one is not read), and leave the lock as it is."
    said = f"`chartbook lock outputs {_quoted(f'{kind}/{name}')} --update --as-is{in_its_folder(directory)}` takes it out of the lock."
    return said if kind == "dataframe" else f"{said} `lock_output = true` in its entry keeps it."


def _eligible_outputs(
    manifest: dict,
    *,
    require_outputs: bool = False,
    auto: bool = False,
) -> tuple[dict[tuple[str, str], tuple[str, dict, Union[bool, str]]], list[str]]:
    """Return eligible file-backed outputs keyed by ``(kind, name)``, plus skipped DuckDB sources."""
    from chartbook.manifest import effective_lock_output

    project = manifest.get("project") or {}
    eligible: dict[tuple[str, str], tuple[str, dict, Union[bool, str]]] = {}
    skipped_sources: list[str] = []
    for table, kind in _OUTPUT_TABLE_TO_KIND:
        entries = manifest.get(table) or {}
        if not isinstance(entries, dict):
            continue
        for name, entry in sorted(entries.items()):
            if not isinstance(entry, dict):
                continue
            if table == "dataframes" and (entry.get("table") or entry.get("query")) and not entry.get("path"):
                skipped_sources.append(name)
                continue
            mode = effective_lock_output(project, table, entry, require_outputs=require_outputs, auto=auto)
            if mode and entry.get("path"):
                eligible[(kind, name)] = (table, entry, mode)
    return eligible, sorted(skipped_sources)


def _read_as(entry: dict) -> object:
    """How a dataframe's file is read, all told: the format its ending or its entry gives, and its options, a tab for a ``.tsv`` among them. What the entry gives, where that cannot be read."""
    path = str(entry.get("path") or "")
    try:
        read = formats.reading(path, entry.get("format"), entry.get("read_options"))
    except (ValueError, TypeError):
        return formats.declared(entry)
    options = dict(read.options)
    if read.format == "csv" and "separator" not in options:
        options["separator"] = "\t" if formats._tab_separated(path) else ","
    return read.format, options


def _why_not_locked(manifest: dict, raw: str, asked: str) -> str:
    """Why an output asked for by name is not one that is locked: it is not declared, or is of a kind that is not, or has to say so."""
    kind, _, name = asked.rpartition("/")
    declared = {**{table: of for table, of in _OUTPUT_TABLE_TO_KIND}, "claims": "claim", "tables": "table"}
    for table, of in declared.items():
        entry = (manifest.get(table) or {}).get(name.strip()) if isinstance(manifest.get(table), dict) else None
        if not isinstance(entry, dict) or kind.strip() not in ("", of):
            continue
        if table in ("claims", "tables"):
            return f"{raw!r} is a {of}, which is text in git, so {LOCK_FILE} does not lock it."
        if table == "dataframes" and not entry.get("path"):
            return f"{raw!r} is read from a database, so it has no file to lock."
        return f"{raw!r} is not locked, as its entry in {MANIFEST_NAME} does not ask for it. To lock it, add: lock_output = true"
    return f"Unknown output {raw!r}."


def _match_output_names(
    requested: Iterable[str],
    known_keys: Iterable[tuple[str, str]],
    manifest: Optional[dict] = None,
) -> set[tuple[str, str]]:
    """Match user-supplied output names (bare ``name`` or ``kind/name``) to ``(kind, name)`` keys."""
    keys = list(known_keys)
    by_pair = set(keys)
    selected: set[tuple[str, str]] = set()
    for raw in requested:
        text = str(raw).strip()
        if "/" in text:
            k, _, n = text.partition("/")
            pair = (k.strip(), n.strip())
            if pair not in by_pair:
                raise LockError(_why_not_locked(manifest or {}, raw, text))
            selected.add(pair)
            continue
        matches = [pair for pair in keys if pair[1] == text]
        if not matches:
            raise LockError(_why_not_locked(manifest or {}, raw, text))
        if len(matches) > 1:
            choices = ", ".join(f"{k}/{n}" for k, n in sorted(matches))
            raise LockError(f"Output name {raw!r} is ambiguous; specify one of: {choices}.")
        selected.add(matches[0])
    return selected


def _local_target_path(project_dir: Path, declared_path: str) -> Path:
    path = Path(declared_path)
    return path if path.is_absolute() else project_dir / path


class OutputNotFetched(LockError):
    """An output that is a Git LFS pointer on this disk: that one is not locked or checked, and the rest are."""


def _hashed(target: Path, kind: str, entry: dict, cache: hashing.HashCache) -> tuple:
    """An output's hash (None where it is not built), and for a dataframe its table, which knows whether its files are still the ones hashed."""
    from chartbook import rowhash

    def as_now():
        found = hashing.find_files(target)
        return None if found is None else snapshot._as_they_are(found.files)

    before = as_now()
    found = hashing.find_files(target)
    if found is not None and hashing.lfs_pointer(found.files) is not None:
        raise OutputNotFetched(
            f"{entry['path']} is a Git LFS pointer, and not the file itself, so it is not locked or checked: "
            f"`git lfs pull` fetches it"
        )
    content = hashing.hash_path(target, cache)
    if content is None or kind != "dataframe":
        return content, None

    def still() -> None:
        if before is None or as_now() != before:
            raise rowhash.NotNow("its file changed while it was read; try again once nothing writes it")

    return content, rowhash.Table(target, entry.get("format"), entry.get("read_options"), still=still)


def _build_output_record(
    project_dir: Path,
    root: str,
    kind: str,
    name: str,
    entry: dict,
    cache: hashing.HashCache,
    lock_output: Union[bool, str],
) -> tuple[Optional[dict], list[str], Optional["rowhash.Table"]]:
    """Compute a v4 ``outputs`` record (no ``files`` array) without touching any store."""
    from chartbook import rowhash

    declared_path = str(entry["path"])
    target = _local_target_path(project_dir, declared_path)
    content, table = _hashed(target, kind, entry, cache)
    if content is None:
        return None, [], None
    ref = AssetRef(kind=kind, name=name).in_pipeline(root)
    reading = formats.declared(entry) if kind == "dataframe" else {}
    record: dict = {
        "kind": snapshot.record_kind(kind),
        "version": RECORD_VERSION,
        "id": str(ref),
        "ref": ref.to_dict(),
        "pipeline": root,
        "location": {"kind": "file", "path": declared_path, **reading},
        "content_hash": content.content_hash,
        "size_bytes": content.size_bytes,
    }
    tips: list[str] = []
    if table is not None:
        if lock_output != "bytes":
            date_col = entry.get("date_col")
            try:
                row_fields = rowhash.fields_of(
                    table, date_col, content_hash=content.content_hash, location=record["location"]
                )
            except (rowhash.NotNow, OSError, MemoryError, RuntimeError) as error:
                raise LockError(f"{name}: could not hash rows ({error})") from None
            record.update(row_fields)
            try:
                col_kinds = rowhash.kinds_of(table.schema())
            except (rowhash.NotHashed, OSError, RuntimeError, ValueError):
                col_kinds = None
            except BaseException as error:  # noqa: BLE001 - polars panic
                if type(error).__name__ != "PanicException":
                    raise
                col_kinds = None
            if col_kinds is not None:
                record["column_kinds"] = col_kinds
            if "not_hashed" in row_fields:
                tips.append(
                    f"{name}: rows not hashed ({row_fields['not_hashed']}); "
                    f"cross-machine checks fall back to exact bytes only."
                )
            elif not date_col:
                inferred = rowhash.infer_date_columns(table)
                if inferred:
                    tips.append(
                        f"{name}: has date {'column' if len(inferred) == 1 else 'columns'} {', '.join(repr(c) for c in inferred)} — "
                        f"adding date_col = {inferred[0]!r} lets newer appended dates pass verification."
                    )
            idx_cols = rowhash.index_columns_of(table)
            if idx_cols:
                tips.append(f"{name}: {rowhash.index_column_said(idx_cols)}")
        try:
            table.still()
        except rowhash.NotNow as error:
            raise LockError(f"{name}: could not be locked ({error})") from None
    return record, tips, table


def _output_unchanged(
    old_record: dict,
    new_record: dict,
    table: Optional["rowhash.Table"],
    lock_output: Union[bool, str],
    *,
    strict_bytes: bool = False,
) -> tuple[bool, Optional[standins.OutputCheck]]:
    """Return ``(unchanged, check)``, applying cross-OS no-churn with metadata-change bypass."""
    # Metadata-change escape hatches (always rewrite when these change)
    if old_record.get("date_col") != new_record.get("date_col"):
        return False, None
    if old_record.get("location") != new_record.get("location"):
        return False, None
    if ("not_hashed" in old_record) != ("not_hashed" in new_record):
        return False, None

    actual_hash = new_record.get("content_hash")
    kind = (new_record.get("ref") or {}).get("kind", "dataframe")
    if lock_output == "bytes":
        if any(k in old_record for k in ("rows", "column_kinds", "not_hashed")):
            return False, None
        return old_record.get("content_hash") == actual_hash, None
    if strict_bytes:
        return old_record.get("content_hash") == actual_hash, None
    if kind == "dataframe" and "rows" not in old_record and "not_hashed" not in old_record and "rows" in new_record:
        return False, None
    if old_record.get("content_hash") == actual_hash:
        # The same bytes have the same rows: a record that says others was edited by hand, or badly merged
        return all(old_record.get(said) == new_record.get(said) for said in ("rows", "as_of", "row_count")), None
    if kind != "dataframe" or "rows" not in old_record or "rows" not in new_record or table is None:
        return False, None
    check = standins.compare_local_table(
        old_record, table, actual_hash,
        strict_bytes=strict_bytes, lock_output=lock_output,
        name=(new_record.get("ref") or {}).get("name", ""),
        kind=kind, actual_size_bytes=new_record.get("size_bytes"),
    )
    if check.status == "MATCH":
        return True, check
    return False, check


def _summarize_output_change(
    old_record: dict,
    new_record: dict,
    check: Optional[standins.OutputCheck],
    table: Optional["rowhash.Table"] = None,
    lock_output: Union[bool, str] = True,
) -> str:
    """Short human-readable diff line for ``chartbook lock outputs``.

    Where how it is locked or read has changed, the data may have changed
    too: that is said beside it, held against what was locked before.
    """
    how = _how_it_is_locked_changed(old_record, new_record, lock_output)
    if how is not None:
        if table is None:
            return how
        beside = standins.compare_local_table(old_record, table, new_record.get("content_hash"), kind="dataframe")
        return how if beside.status in ("EXACT", "MATCH") else f"{how}; and its data changed: {_data_change_said(old_record, new_record, beside)}"
    return _data_change_said(old_record, new_record, check)


def _data_change_said(old_record: dict, new_record: dict, check: Optional[standins.OutputCheck]) -> str:
    """How an output's data differs from what was locked, in a few words."""
    if check is not None:
        if check.status == "APPENDED":
            through = f", through {check.at(check.actual_as_of)}" if check.actual_as_of else ""
            one = check.newer == 1
            return f"{check.newer:,} new row{'' if one else 's'}{through}; earlier rows unchanged"
        if check.status in ("MISMATCH", "UNVERIFIABLE"):
            return check.detail
    old_rows, new_rows = old_record.get("row_count"), new_record.get("row_count")
    if type(old_rows) is int and type(new_rows) is int and old_rows != new_rows:
        return f"rows changed ({old_rows:,} before, {new_rows:,} now)"
    return "file bytes changed"


def _how_it_is_locked_changed(old_record: dict, new_record: dict, lock_output: Union[bool, str]) -> Optional[str]:
    """What changed in how an output is locked or read, in a few words; None where nothing did."""
    if ("rows" in old_record or "not_hashed" in old_record) and "rows" not in new_record and "not_hashed" not in new_record:
        if lock_output != "bytes":
            return "it cannot be read as a table now, so only its exact bytes would be locked"
        return 'switched to exact-bytes mode (lock_output = "bytes")'
    if "rows" not in old_record and "not_hashed" not in old_record and "rows" in new_record:
        return "switched from exact-bytes mode to row-hash mode"
    if old_record.get("date_col") != new_record.get("date_col"):
        old_dc, new_dc = old_record.get("date_col"), new_record.get("date_col")
        if not old_dc and new_dc:
            return f"date_col {new_dc!r} added (upgrading from whole-table hash to period hashes)"
        if old_dc and not new_dc:
            return f"date_col {old_dc!r} removed"
        return f"date_col changed from {old_dc!r} to {new_dc!r}"
    if old_record.get("location") != new_record.get("location"):
        return "location/read settings changed"
    if ("not_hashed" in old_record) != ("not_hashed" in new_record):
        return "rows are now hashed" if "rows" in new_record else f"rows no longer hashed ({new_record.get('not_hashed')})"
    return None


def _local_dep_keys(entry: dict) -> list[tuple[str, str]]:
    """Extract local ``(kind, name)`` references from an entry's ``depends_on`` list."""
    from chartbook.refs import parse_asset_ref

    result: list[tuple[str, str]] = []
    for raw in entry.get("depends_on") or []:
        if not isinstance(raw, str) or ":" in raw:
            continue
        try:
            ref = parse_asset_ref(raw.strip(), require_kind=True)
        except ValueError:
            continue
        if ref.pipeline is None:
            result.append((ref.kind, ref.name))
    return result


def _annotate_sample_drift(checks: list[standins.OutputCheck], manifest: dict) -> None:
    """Label undated MISMATCH outputs whose transitive local ``depends_on`` ancestor is APPENDED."""
    by_key = {(c.kind, c.name): c for c in checks}
    deps_of: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for table, kind in _OUTPUT_TABLE_TO_KIND:
        for name, entry in (manifest.get(table) or {}).items():
            if isinstance(entry, dict):
                deps_of[(kind, name)] = _local_dep_keys(entry)
    for check in checks:
        if check.status != "MISMATCH":
            continue
        rows = check.expected.get("rows")
        if not (isinstance(rows, dict) and "all" in rows):
            continue
        # Cycle-safe BFS over local depends_on ancestors
        queue = list(deps_of.get((check.kind, check.name), ()))
        seen = {(check.kind, check.name)}
        while queue:
            anc = queue.pop(0)
            if anc in seen:
                continue
            seen.add(anc)
            anc_check = by_key.get(anc)
            if anc_check is not None and anc_check.status == "APPENDED":
                check.drift_source = anc[1]
                check.drift_newer = anc_check.newer
                check.drift_as_of = anc_check.at(anc_check.actual_as_of or anc_check.as_of)
                break
            queue.extend(deps_of.get(anc, ()))


def differing(report: "OutputVerifyReport") -> set[str]:
    """The outputs a check found to be another version than their lock, or not to be read, each by its reference within the pipeline."""
    return {check.name if check.kind == "dataframe" else f"{check.kind}/{check.name}" for check in (*report.mismatches, *report.unverifiable)}


def format_output_check(check: standins.OutputCheck) -> str:
    """Format one ``OutputCheck`` for terminal display."""
    if check.drift_source:
        one = check.drift_newer == 1
        since_as_of = f" after {check.drift_as_of}" if check.drift_as_of else ""
        return (
            f"! {check.name}: rows differ, as {check.drift_source}, which it reads, "
            f"gained {check.drift_newer:,} newer row{'' if one else 's'}{since_as_of}"
        )
    if check.status in ("EXACT", "MATCH", "APPENDED"):
        return f"✓ {check.name}" + (f": {check.detail}" if check.detail != "exact match" else "")
    if check.status == "UNBUILT":
        return f"- {check.name}: not built yet"
    if check.status == "UNVERIFIABLE":
        return f"? {check.name}: {check.detail}"
    return f"✗ {check.name}: {check.detail}"


def locked_said(events: Sequence, where: str, word: str = "Locked") -> list[str]:
    """What was locked, or updated: ``Locked 1 output in chartbook.lock: few (1 row)``, and a line for each where there are several: the lockfile has them all, and of many the first are said."""

    head = f"{word} {_say.count(len(events), 'output')} in {where}:"
    if len(events) == 1:
        return [f"{head} {events[0].name} ({events[0].detail})"]
    return [head, *_say.first(f"  {one.name}: {one.detail}" for one in events)]


def tips_said(tips: Sequence[str]) -> list[str]:
    """The tips to print: each, but for the one about `date_col`, which every dataframe with a date may have, the first three of it and how many more."""
    of_dates = [tip for tip in tips if "adding date_col = " in tip]
    left_out = set(of_dates[3:])
    more = [f"{_say.count(len(of_dates) - 3, 'more dataframe')} {'has' if len(of_dates) == 4 else 'have'} a date column and no date_col."] if left_out else []
    return [f"Tip: {tip}" for tip in (*(tip for tip in tips if tip not in left_out), *more)]


def date_col_said(now: Optional[str], then: Optional[str]) -> str:
    """That a dataframe has another ``date_col`` than the lockfile."""
    said = ["not set" if one is None else repr(one) for one in (now, then)]
    return f"date_col is {said[0]} in chartbook.toml but {said[1]} in {LOCK_FILE}"


def slips_said(report: "OutputVerifyReport") -> str:
    """What to write where a key is a slip of ``date_col``: locked again, the outputs would have no dates."""
    return "; ".join(f"{slip!r} in [dataframes.{name}] is not read: write `date_col`" for name, slip in report.misspelled.items())


def outputs_said(report: "OutputVerifyReport", checks: Sequence, unlocked: Sequence = ()) -> list[str]:
    """How a pipeline's outputs stand beside its lockfile, for a run and for ``chartbook lock --check``: how many match, then a line for each there is more to say of.

    ``3 outputs match chartbook.lock.``, or ``1 of 3 outputs does not match
    chartbook.lock:`` with those that do not. One that is exactly what was
    locked is only counted.

    :param checks: The checks to say: a run leaves out what it has just locked.
    :param unlocked: What has to be locked and is not, as ``(kind, name)``.
    """

    where = report.lockfile.name
    drifted = {(kind, name) for kind, name, _, _ in report.date_col_drift}  # the same rows under another date_col are no match
    matching = [one for one in checks if one.status in ("EXACT", "MATCH", "APPENDED") and not one.drift_source]
    fine = [one for one in matching if (one.kind, one.name) not in drifted]
    waiting = [one for one in checks if one.status == "UNBUILT"]
    said = {id(one) for one in (*matching, *waiting)}
    differ = [one for one in checks if id(one) not in said]
    wrong = [f"  {format_output_check(one)}" for one in differ]
    wrong += [
        f"  ✗ {name} ({kind}): locked, and no longer declared in chartbook.toml. {orphan_remedy(kind, name, report.lockfile.parent)}"
        for kind, name in report.orphans
    ]
    wrong += [
        f"  ✗ {name} ({kind}): {date_col_said(now, then)}"
        for kind, name, then, now in report.date_col_drift
    ]
    wrong += [f"  ✗ {name} ({kind}): not locked, and [policy.locks] asks for it" for kind, name in unlocked]
    news = [f"  {format_output_check(one)}" for one in fine if one.detail != "exact match"]
    news += [f"  {format_output_check(one)}" for one in waiting if fine or wrong]
    if wrong:
        number = len(wrong) - sum((one.kind, one.name) in drifted for one in differ)  # one output may be wrong in two ways
        total = len(fine) + number
        head = f"{number} of {_say.count(total, 'output')} {'does' if number == 1 else 'do'} not match {where}:" if total > 1 else f"The output does not match {where}:"
        lines = [head, *_say.first(wrong), *_say.first(news)]
    elif fine:
        lines = [f"{_say.count(len(fine), 'output')} {'matches' if len(fine) == 1 else 'match'} {where}{':' if news else '.'}", *_say.first(news)]
    else:
        lines = [f"{_say.count(len(waiting), 'locked output')} not built yet."] if waiting else []
    if any(one.drift_source for one in checks):
        lines.append("    To keep to one sample, end it at a date in the code.")
    return lines


def rows_of_unlocked(project_dir: Union[str, Path], report: OutputVerifyReport) -> list:
    """What each dataframe holds that ``chartbook.lock`` does not lock, as :func:`verify_outputs` says it of one that it does.

    For a run that ends in a snapshot, which locks nothing and hashes the
    same rows a moment later: they are kept, and hashed once. One whose rows
    could not be hashed just now is left out.
    """
    from chartbook import rowhash

    project_dir = Path(project_dir).resolve()
    root, manifest = _output_manifest(project_dir)
    eligible, _ = _eligible_outputs(manifest, require_outputs=report.require_outputs, auto=False)
    cache, found = hashing.HashCache(), []
    for kind, name in (*report.unlocked, *report.optional_unlocked):
        if kind != "dataframe" or (kind, name) not in eligible:
            continue
        try:
            record, _, _ = _build_output_record(project_dir, root, kind, name, eligible[kind, name][1], cache, True)
        except (LockError, OutputNotFetched, OSError, ValueError, RuntimeError):
            continue
        if record is not None:
            why = rowhash.not_read(record)
            found.append(standins.OutputCheck(
                name=name, kind=kind, status="EXACT", expected=record, actual_content_hash=record["content_hash"],
                actual_size_bytes=record["size_bytes"], detail=f"{standins.UNREAD} ({why})" if why else "",
            ))
    return found


def verify_outputs(
    project_dir: Union[str, Path] = ".",
    *,
    manifest: Optional[dict] = None,
    names: Optional[Iterable[str]] = None,
    strict_dates: bool = False,
    strict_bytes: bool = False,
    require_outputs: Optional[bool] = None,
) -> OutputVerifyReport:
    """Verify locked ``outputs`` in ``chartbook.lock`` against disk without touching any store."""
    from chartbook import rowhash
    from chartbook.manifest import misspelled

    project_dir = Path(project_dir).resolve()
    lock_path = project_dir / LOCK_FILE
    _, manifest = _output_manifest(project_dir, manifest)
    req_outputs = _effective_require_outputs(manifest, require_outputs, project_dir)
    eligible, skipped_sources = _eligible_outputs(manifest, require_outputs=req_outputs, auto=False)
    required_eligible, _ = _eligible_outputs(manifest, require_outputs=req_outputs, auto=True)
    locked = read_lock(lock_path)
    outputs = locked.outputs if locked is not None else {}

    selected: Optional[set[tuple[str, str]]] = None
    if names is not None:
        raw_names = list(names)
        if raw_names:
            selected = _match_output_names(raw_names, set(eligible) | set(outputs), manifest)

    report = OutputVerifyReport(lockfile=lock_path, skipped_sources=skipped_sources)
    report.orphans = sorted(
        key for key in outputs if key not in eligible and (selected is None or key in selected)
    )
    report.unlocked = sorted(
        key for key in required_eligible if key not in outputs and (selected is None or key in selected)
    )
    report.optional_unlocked = sorted(
        key for key in eligible
        if key not in outputs and key not in required_eligible and (selected is None or key in selected)
    )

    report.require_outputs = req_outputs
    cache = hashing.HashCache()
    for key in sorted(outputs):
        if selected is not None and key not in selected:
            continue
        if key not in eligible:
            continue  # orphan reported separately
        kind, name = key
        _, entry, lock_output = eligible[key]
        expected = outputs[key]
        target = _local_target_path(project_dir, str(entry["path"]))
        try:
            content, table = _hashed(target, kind, entry, cache)
        except OutputNotFetched as error:
            report.checks.append(standins.OutputCheck(
                name=name, kind=kind, status="UNVERIFIABLE", expected=dict(expected), as_of=expected.get("as_of"), detail=str(error),
            ))
            continue
        if kind == "dataframe" and lock_output != "bytes" and "rows" in expected:
            man_dc = entry.get("date_col")
            lock_dc = expected.get("date_col")
            if man_dc != lock_dc and (man_dc or lock_dc):
                if table is None:
                    if lock_dc:
                        report.date_col_drift.append((kind, name, lock_dc, man_dc))
                else:
                    effective_man_dc = man_dc
                    if man_dc:
                        try:
                            effective_man_dc = rowhash.dated_by(table, man_dc)
                        except (rowhash.NotHashed, OSError, RuntimeError, ValueError):
                            effective_man_dc = man_dc
                        except BaseException as error:  # noqa: BLE001 - polars panic
                            if type(error).__name__ != "PanicException":
                                raise
                            effective_man_dc = man_dc
                    if effective_man_dc != lock_dc and (effective_man_dc or lock_dc):
                        report.date_col_drift.append((kind, name, lock_dc, man_dc))
                slip = misspelled(entry, "date_col")
                if slip is not None and report.date_col_drift[-1:] == [(kind, name, lock_dc, man_dc)]:
                    report.misspelled[name] = slip
        if content is not None and kind == "dataframe" and lock_output != "bytes" and _read_as(entry) != _read_as(expected.get("location") or {}):
            # The same bytes read another way are another table
            report.checks.append(standins.OutputCheck(
                name=name, kind=kind, status="MISMATCH", expected=dict(expected),
                actual_content_hash=content.content_hash, actual_size_bytes=content.size_bytes, as_of=expected.get("as_of"),
                detail=f"its format or read_options in chartbook.toml changed since it was locked (`chartbook lock outputs {name} --update` locks it as it is read now)",
            ))
            continue
        if content is None:
            report.checks.append(
                standins.compare_local_table(
                    expected, None, None,
                    strict_dates=strict_dates, strict_bytes=strict_bytes,
                    lock_output=lock_output, name=name, kind=kind,
                )
            )
            continue
        report.checks.append(
            standins.compare_local_table(
                expected, table, content.content_hash,
                strict_dates=strict_dates, strict_bytes=strict_bytes,
                lock_output=lock_output, name=name, kind=kind,
                actual_size_bytes=content.size_bytes,
            )
        )
    _annotate_sample_drift(report.checks, manifest)
    # Fill exact ancestor as__of in drift messages if needed
    by_key = {(c.kind, c.name): c for c in report.checks}
    for check in report.checks:
        if check.drift_source:
            anc = by_key.get(("dataframe", check.drift_source))
            if anc is not None and anc.as_of:
                check.drift_as_of = anc.at(anc.as_of)
    return report


def to_lock_outputs(project_dir: Union[str, Path], names: Iterable[str] = (), *, update: bool = False, as_is: Optional[bool] = None) -> str:
    """The line that locks outputs as they are now, with the flags that it takes: without one of the two that it needs, it is refused with a line that has the other.

    :param update: Whether some of them are locked already, and are others now.
    :param as_is: Whether it is to have ``--as-is``; by default where the files are not those of a finished ``chartbook run``, for which it is refused without.
    """
    from chartbook.missing import _quoted
    from chartbook.run import in_its_folder

    if as_is is None:
        as_is = _check_outputs_build_guard(Path(project_dir), _output_manifest(Path(project_dir))[0], as_is=False) is not None
    flags = [*(["--as-is"] if as_is else []), *(["--update"] if update else [])]
    return " ".join(["chartbook", "lock", "outputs", *flags, *(_quoted(name) for name in names)]) + in_its_folder(Path(project_dir))


def _check_outputs_build_guard(project_dir: Path, root: str, *, as_is: bool, update: bool = False, names: Iterable[str] = ()) -> Optional[str]:
    """Enforce ``built.py`` link and staleness rules for ``chartbook lock outputs``, asked with *update* and *names*."""
    from chartbook import built, links
    from chartbook.manifest import BUILD_SCRIPT, read_scripts

    # 1. Hard-refuse active or inherited dependency links (no --as-is override)
    if os.path.lexists(project_dir / "chartbook.links.toml"):
        return (
            "Refusing to lock outputs: chartbook.links.toml exists in this folder. "
            "Remove chartbook.links.toml and run `chartbook run` first."
        )
    try:
        active_links = links.followed(project_dir)
    except Exception as error:  # noqa: BLE001 - malformed chartbook.links.toml
        return f"Cannot lock outputs while chartbook.links.toml is invalid: {error}"
    if active_links:
        joined = ", ".join(sorted(active_links))
        return (
            f"Refusing to lock outputs: chartbook.links.toml links {joined}. "
            f"Remove chartbook.links.toml and run `chartbook run` first."
        )
    note = built.read(project_dir)
    if note is not None:
        held = built.linked(note)
        if held is not None:
            return (
                f"Refusing to lock outputs: these files were built from a linked folder ({held.detail}). "
                f"Remove chartbook.links.toml and rebuild cleanly with `chartbook run`."
            )

    # 2. Skip staleness check outside git repos or without [scripts] build
    try:
        snapshot.code_of(project_dir)
    except snapshot.NotInARepository:
        return None
    except snapshot.SnapshotError:
        return None
    try:
        raw = _read_manifest_file(project_dir)
        scripts = read_scripts(raw)
    except (OSError, ValueError):
        return None
    if BUILD_SCRIPT not in scripts:
        return None
    if as_is:
        return None
    try:
        built.check(project_dir, root)
    except built.NotHeld as error:
        from chartbook.run import in_its_folder

        there = in_its_folder(project_dir)
        first = f"\nBuild it first:\n  chartbook run{there}\nOr lock the files as they are now:\n  {to_lock_outputs(project_dir, names, update=update, as_is=True)}"
        if error.why in ("links", "linked"):
            return (
                f"The outputs were built from a linked folder, and are not locked ({error.detail}).\n"
                f"Delete chartbook.links.toml, and build again:\n  chartbook run{there}"
            )
        if error.why == "began":
            return (
                "The last `chartbook run` did not finish cleanly." + first
            )
        if error.why == "checked":
            return (
                "The check after the last `chartbook run` found something wrong." + first.replace("Build it first:", "Once that is right:")
            )
        if error.why == "none":
            return (
                "No `chartbook run` of this folder is recorded." + first
            )
        if error.why == "differ":
            what = ", ".join((*error.source, *error.outputs)[:5])
            suffix = f" ({what})" if what else ""
            return (
                f"Files changed since the last `chartbook run`{suffix}." + first
            )
        if error.why == "another":
            return (
                "The last `chartbook run` here was of another pipeline, or on another machine." + first
            )
    return None


def lock_outputs(
    project_dir: Union[str, Path] = ".",
    *,
    names: Optional[Iterable[str]] = None,
    update: bool = False,
    as_is: bool = False,
    strict_dates: bool = False,
    strict_bytes: bool = False,
    auto: bool = False,
    raise_floor: bool = False,
    on_confirm: Optional[Callable[[list[OutputEvent]], bool]] = None,
) -> OutputLockReport:
    """Lock or update this pipeline's own outputs in ``chartbook.lock`` without touching any store.

    When *auto* is True (post-build in ``chartbook run``), only newly unlocked
    eligible outputs present on disk are added; existing locks are never moved
    or deleted, and ``[project] lock_outputs = false`` skips auto-locking unless
    overridden by per-asset ``lock_output = true``/``"bytes"``, ``[policy.locks]
    require_outputs = true``.
    """
    project_dir = Path(project_dir).resolve()
    lock_path = project_dir / LOCK_FILE
    with _one_at_a_time(lock_path):
        root, manifest = _output_manifest(project_dir)
        req_outputs = _effective_require_outputs(manifest, None, project_dir)
        eligible, skipped_sources = _eligible_outputs(
            manifest, require_outputs=req_outputs, auto=auto
        )
        if auto and not eligible:
            return OutputLockReport(lockfile=lock_path, skipped_sources=skipped_sources)
        report = OutputLockReport(lockfile=lock_path, skipped_sources=skipped_sources)

        before = read_lock(lock_path) or Lock(root=root)  # first: one that cannot be read is what is wrong, not the build
        if not auto:
            refused = _check_outputs_build_guard(project_dir, root, as_is=as_is, update=update, names=names or ())
            if refused:
                report.refused = refused
                return report

        if before.read_as == EVERY_ASSET_SCHEMA and before.earlier:
            if auto:
                return report
            report.refused = (
                f"{LOCK_FILE} is in legacy {EVERY_ASSET_SCHEMA} format with {_say.count(len(before.earlier), 'input')} that {'is' if len(before.earlier) == 1 else 'are'} no data. "
                f"Run `chartbook lock inputs` first to migrate inputs against the store before locking outputs."
            )
            return report
        selected: Optional[set[tuple[str, str]]] = None
        if names is not None:
            raw_names = list(names)
            if raw_names:
                selected = _match_output_names(raw_names, set(eligible) | set(before.outputs), manifest)

        report.nothing_to_lock = not eligible and not before.outputs
        new_outputs = dict(before.outputs)
        new_additions: dict[tuple[str, str], dict] = {}
        pending: list[OutputEvent] = []
        cache = hashing.HashCache()

        # Check orphaned locked outputs (deleted/opted-out in chartbook.toml)
        if not auto:
            for key in sorted(before.outputs):
                if selected is not None and key not in selected:
                    continue
                if key not in eligible:
                    kind, name = key
                    pending.append(
                        OutputEvent(
                            kind=kind, name=name, status="removed",
                            old=before.outputs[key], new=None,
                            detail="removed or opted out in chartbook.toml",
                        )
                    )

        # Check eligible outputs
        for key in sorted(eligible):
            if selected is not None and key not in selected:
                continue
            kind, name = key
            _, entry, lock_output = eligible[key]
            existing = before.outputs.get(key)
            if auto and existing is not None:
                continue  # auto-lock never moves or overwrites an existing output lock
            try:
                record, tips, table = _build_output_record(
                    project_dir, root, kind, name, entry, cache, lock_output
                )
            except OutputNotFetched as error:
                report.events.append(OutputEvent(kind=kind, name=name, status="skipped_lfs", old=existing, detail=str(error)))
                continue
            if record is None:
                report.events.append(
                    OutputEvent(
                        kind=kind, name=name, status="skipped_unbuilt",
                        old=existing, detail="not built yet; existing lock preserved" if existing else "not built yet",
                    )
                )
                continue
            from chartbook import rowhash

            if auto and (why := rowhash.not_read(record)) is not None:
                # Of a build that just ended: nothing of it is to be compared with this
                report.events.append(OutputEvent(kind=kind, name=name, status="skipped_unreadable", detail=why))
                continue
            if existing is None:
                new_additions[key] = record
                report.events.append(
                    OutputEvent(
                        kind=kind, name=name, status="locked",
                        new=record, detail=_describe_new_output(record, table), tips=tips,
                    )
                )
                report.tips.extend(tips)
                continue
            unchanged, check = _output_unchanged(
                existing, record, table, lock_output, strict_bytes=strict_bytes
            )
            if unchanged:
                report.events.append(
                    OutputEvent(kind=kind, name=name, status="unchanged", old=existing, new=existing)
                )
                continue
            if strict_dates and check is not None and check.status == "APPENDED":
                detail = f"{check.newer:,} new row{'' if check.newer == 1 else 's'} after {check.at(check.as_of)}"
            else:
                detail = _summarize_output_change(existing, record, check, table, lock_output)
            pending.append(
                OutputEvent(
                    kind=kind, name=name, status="updated",
                    old=existing, new=record, detail=detail, tips=tips,
                )
            )

        moved = {str(AssetRef(kind=event.kind, name=event.name)) for event in pending if event.status == "updated"}
        same = {str(AssetRef(kind=event.kind, name=event.name)) for event in report.events if event.status == "unchanged"}
        for kept, sources in snapshot.kept_from_what_moved(manifest, moved) if moved else ():
            if kept in same:
                report.tips.append(f"{kept}: {snapshot.kept_said(sources)}.")

        if any(event.status == "skipped_unreadable" for event in report.events):
            # The build has failed, and what a failed build left is locked by nobody: not the rest of it either
            new_additions.clear()
            report.events = [event for event in report.events if event.status != "locked"]
            report.tips = []

        # Apply newly unlocked outputs unconditionally (never requires prompt)
        new_outputs.update(new_additions)

        # Apply changes/removals to existing locks only on update=True or confirmation
        apply_pending = False
        if pending:
            if update:
                apply_pending = True
            elif on_confirm is not None:
                apply_pending = bool(on_confirm(pending))
            else:
                report.prompt_needed = True
            if apply_pending:
                for ev in pending:
                    pair = (ev.kind, ev.name)
                    if ev.status == "removed":
                        new_outputs.pop(pair, None)
                    elif ev.new is not None:
                        new_outputs[pair] = ev.new
                    report.events.append(ev)
                    report.tips.extend(ev.tips)
            else:
                report.pending_changes = list(pending)
        elif not new_additions and not auto:
            report.up_to_date = True

        after = Lock(
            root=root,
            dependencies=list(before.dependencies),
            assets=dict(before.assets),
            outputs=new_outputs,
            earlier=dict(before.earlier),
        )
        changed = bool(new_additions) or (apply_pending and bool(pending)) or (
            lock_path.exists() and before.read_as != SCHEMA and after.has_outputs
        )
        if changed:
            if after.has_inputs or after.has_outputs:
                report.written = write_lock(after, lock_path)
            elif lock_path.exists():
                from chartbook.replacing import unlink_when_let

                unlink_when_let(lock_path, missing_ok=True)
                report.deleted = True
        if lock_path.exists() and (report.written or before.read_as == SCHEMA):
            report.floor = see_to_the_floor(project_dir, write=raise_floor)
        return report


def _describe_new_output(record: dict, table: Optional["rowhash.Table"] = None) -> str:
    row_count = record.get("row_count")
    as_of = record.get("as_of")
    if isinstance(record.get("not_hashed"), str):
        return f"exact bytes only ({record['not_hashed']})"
    if type(row_count) is int:
        parts = [f"{row_count:,} row{'' if row_count == 1 else 's'}"]
        if as_of:
            from chartbook import rowhash

            parts.append(f"through {rowhash.stamp_said(as_of, table.schema().get(record.get('date_col')) if table is not None and 'T' in as_of else None)}")
        return ", ".join(parts)
    size = record.get("size_bytes")
    if type(size) is int:
        return f"{size:,} bytes"
    return "locked"


def clear_outputs(
    project_dir: Union[str, Path] = ".",
    *,
    names: Optional[Iterable[str]] = None,
) -> OutputLockReport:
    """Remove all (or named) entries from ``outputs`` in ``chartbook.lock`` (bypasses ``built.py`` and store)."""
    project_dir = Path(project_dir).resolve()
    lock_path = project_dir / LOCK_FILE
    with _one_at_a_time(lock_path):
        report = OutputLockReport(lockfile=lock_path)
        _, manifest = _output_manifest(project_dir)
        before = read_lock(lock_path)
        outputs = before.outputs if before is not None else {}
        raw_names = list(names or ())
        declared = {*outputs, *_eligible_outputs(manifest)[0]}
        locked_names = {name for _, name in outputs}
        targets = set() if raw_names else set(outputs)
        for name in raw_names:  # a bare name is of what is locked, where something of that name is
            targets |= _match_output_names([name], outputs if str(name).strip() in locked_names else declared, manifest)
        if not outputs:
            report.up_to_date = True
            return report
        new_outputs = dict(outputs)
        for key in sorted(targets):
            removed = new_outputs.pop(key, None)
            if removed is not None:
                report.events.append(
                    OutputEvent(kind=key[0], name=key[1], status="removed", old=removed, detail="cleared")
                )
        if not report.events:
            report.up_to_date = True
            return report
        after = Lock(
            root=before.root,
            dependencies=list(before.dependencies),
            assets=dict(before.assets),
            outputs=new_outputs,
            earlier=dict(before.earlier),
        )
        if after.has_inputs or after.has_outputs:
            report.written = write_lock(after, lock_path)
        else:
            from chartbook.replacing import unlink_when_let

            unlink_when_let(lock_path, missing_ok=True)
            report.deleted = True
        return report
