"""Snapshots: what one commit of a pipeline built, kept in the store.

A pipeline is worked on while other pipelines depend on it. So the others
never read its folder. They read a **snapshot**: every asset the pipeline
declares, as it was built at one commit, copied into the store and
labelled with that commit.

A snapshot is made on purpose, by whoever works on the pipeline, when its
build is ready for others::

    $ chartbook snapshot
    ftsfr/fed_yield_curve at 4f2a91c: 3 asset(s) in the store
    Snapshot made: 6 files, 23.0 MB.
    A pipeline that depends on this one gets it with `chartbook lock inputs --update`.

Three rules, decided by the maintainer on 2026-10-13
(``docs_src/design/overview.md``, "The snapshot model"):

- **Everything in the pipeline's folder must be committed first.** The
  label says "this is what that commit built", and with uncommitted
  changes it would not be true.
- **It is not made by every build.** Declaring a build ready is a
  decision, and the store changes slowly and on purpose.
- **Nothing else reads the folder.** :mod:`chartbook.lock` pins from a
  snapshot, and a pipeline's working directory can be in any state.

The same commit can have several snapshots. A pipeline that pulls data
from outside gives other bytes on another day, with no file changed, so a
snapshot has the time it was made, and the newest is the one a pin moves
to. A snapshot that would be the same as the one before it is not made.

Where they are kept::

    ~/.chartbook/store/
      snapshots/
        ftsfr+fed_yield_curve/                 the pipeline
          2026-10-13T182205Z_4f2a91c0e1b2/     when it was made _ its commit
            _data/treasury_rates.parquet       every file of it, in its place
            _chartbook/snapshot.json           the record

A record is JSON in the index's format, like a lockfile: an envelope and
one record for each asset, each with its content hash, and, for each of
its files, where the store keeps it (``stored``): in a folder store, the
snapshot's own folder, which holds every file of a complete snapshot; in a
bucket, and in a store ChartBook 0.5 laid out, each file once in the
pipeline's folder, usually in the first snapshot that had it
(:class:`chartbook.store.PendingSnapshot`). A snapshot keeps what it names
from being cleared (:func:`chartbook.lock.plan_gc`).

**Complete, or an increment.** A folder store keeps a later snapshot where
little changed in less room, under ``increments/``: its folder holds the
files that one complete snapshot of the pipeline does not have, and its
record says of each file which of the two folders keeps it. Which kind a
snapshot is, each store decides as the snapshot is made, by the rule of
adding up (:func:`to_be_kept`); ``chartbook snapshot --complete`` asks for
a complete one. To whatever reads or pins, it is a snapshot either way
(``docs_src/design/snapshots-and-increments.md``).

**Clearing old ones.** Every snapshot is kept until ``chartbook store gc``
is run, and then one is kept if a project uses it, if it is the newest of
its pipeline, if a label in that pipeline's manifest points at a model
version in it, or if it was made in the last :data:`KEEP_DAYS` days
(:func:`plan_removals`). The rest may be removed, and the command asks
first. Beside each pipeline's records the store notes the folder they were
made from (``origins``), which is how it finds that manifest.

A snapshot is found by commit, and a commit is the same in every clone of
a repository. So one made in a folder is found by a pipeline that depends
on that folder, and by one that depends on the same repository by URL.

Made by ``chartbook snapshot``, a snapshot takes its owner's word that what
is on disk was built by that commit. ``chartbook run --snapshot`` builds
and then makes one in the same command, and the record says so
(``built_with.run``).

**What a snapshot says, and what it does not.** Which data it is: the hash
of every file, which is complete. Which code made it: the commit. And a
short note of the conditions it was made under (``built_with``, and
``inputs``: what the pipeline itself was pinned to), which is there to
explain a difference between two snapshots, not to make a build
repeatable. Nothing of a pipeline's ``.env`` is ever copied: it holds
secrets, and a store is something to share.
"""

from __future__ import annotations

import collections
import hashlib
import contextlib
import dataclasses
import functools
import json
import uuid
import os
import posixpath
import platform
import re
import sys
import subprocess
import unicodedata
import warnings
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Mapping, NamedTuple, Optional, Union

from chartbook import _say, formats, hashing, jsonfile, looking, reviewed
from chartbook import code as code_of_assets
from chartbook.identity import (
    _git_environment,
    derive_pipeline_id,
    get_git_remote_url,
    git_environment_for,
    previous_derived_pipeline_id,
    remote_to_web_url,
    repository_key,
    validate_pipeline_id,
    web_link,
)
from chartbook.index import RECORD_VERSION, SCHEMAS_DIR, record_kind
from chartbook.manifest import (
    VERSION_PATTERN,
    _read_manifest_file,
    later_form_said,
    tags_as_written,
    read_merged_manifest,
    read_merged_manifest_with_files,
    resolve_project_type,
    with_normal_paths,
)
from chartbook.refs import KIND_TABLES, KINDS, AssetRef, parse_asset_ref
from chartbook.resolve import MANIFEST_NAME, RESOLVABLE_KINDS, declared_files
from chartbook.store import (
    COMPANIONS, OWN_DIR, TABLES_DIR, PendingSnapshot, Store, StoreError, StoreNotAvailableError, StoreUnreachableError, declared_name, default_store,
    pipeline_folder, record_companions,
)
from chartbook.utils import is_glob_pattern

#: The version of a snapshot record's envelope.
SCHEMA = "chartbook/snapshot/v3"

#: Where staged canonical claim bundles are kept in a snapshot's folder.
CLAIMS_DIR = f"{OWN_DIR}/claims"
#: Where a structured table's bundle (``definition.json`` and ``data.*``) is staged: never ``_chartbook/tables/``,
#: which holds the parquet a DuckDB table or query is written out as (spec §3.2).
TABLE_BUNDLES_DIR = f"{OWN_DIR}/table_bundles"

#: The versions of a record this version reads: v1 is a store of ChartBook
#: 0.2's, as ``store migrate`` finds it, and lists no file but a folder's;
#: v2 is 0.3 to 0.6's; v3 (0.7) adds a structured table's companions
#: (:data:`chartbook.store.COMPANIONS`).
READS = ("chartbook/snapshot/v1", "chartbook/snapshot/v2", SCHEMA)


#: The folder, under a commit's, for a pipeline at the top of its repository.
TOP = "_top"

#: How long a snapshot that nothing pins, that is not the newest of its
#: pipeline and that no label points into is kept, in days. Long enough to
#: come back from a holiday to; short enough that a nightly build does not
#: fill a disk that has no copy-on-write clones.
KEEP_DAYS = 7

#: How long what ``store gc`` removed stays in the store's trash, in days,
#: for ``chartbook store gc --undo`` to put back: a gc run moves what it
#: removes into ``_chartbook/trash/`` by rename, and each later gc run first
#: empties for good the runs older than this (:meth:`chartbook.store.FolderStore.empty_trash`).
#: Long enough to notice that a pin was dropped, on a machine one comes back
#: to after a month; the space is freed only then.
TRASH_DAYS = 30

#: The kinds of link a snapshot's files are stored with: a copy-on-write
#: clone, or a copy. Never a hard link or a symlink, which are the
#: pipeline's own file and change when it is rewritten.
LINKS = ("reflink", "copy")



class SnapshotError(Exception):
    """Raised when a snapshot cannot be made, or a pipeline has none to find."""


class NotInARepository(SnapshotError):
    """A pipeline's folder is in no git repository (:func:`code_of`): a class of its own, as :class:`RepositoryNotTrusted` is, so that what has shorter words for it need not read the sentence."""


class NoCommitYet(SnapshotError):
    """A pipeline's folder is in a git repository with nothing committed (:func:`code_of`): a class of its own, for what then has the commands to type."""


class NotRead(str):
    """Why a table or a query was not written out, where its DuckDB file is there and the engine could not read it.

    Text, as every such reason is, and told from the others by what it is
    and not by what it says: a table or a source may be named anything, and
    its name is in every reason.
    """


class SourceNotRead(SnapshotError):
    """A table or a query the pipeline declares is in a DuckDB file that is there, and the engine could not read it.

    No snapshot is made. A snapshot holds a table or a query's rows as a
    file; made without one, it would declare ready a build in which that
    dataframe is missing, and say so only in a line of what is not built.
    The maintainer met two such snapshots on 2026-11-28, made in an
    environment whose DuckDB could not open a file a newer one had written,
    and asked for this. A source whose file is not there at all is another
    matter: not built yet, as a file that is not there is.

    Attributes:
        unread: Each such dataframe's ID, with why, as
            :attr:`SnapshotReport.not_built` has them.
    """

    def __init__(self, message: str, unread: Optional[list] = None):
        super().__init__(message)
        self.unread = list(unread or [])


class NothingToSnapshot(SnapshotError):
    """A pipeline with nothing to take a snapshot of: it declares nothing with a path, or has built none of what it declares.

    Not a fault of anything: a pipeline just begun. ``chartbook snapshot``
    says so and lists what is not built; ``chartbook run --snapshot``,
    which was asked to end with one, fails with it. A plain ``chartbook
    run`` makes no snapshot, and never meets it.

    Attributes:
        not_built: What it declares and has not built, each with its path
            or with why, as :attr:`SnapshotReport.not_built` has them.
    """

    def __init__(self, message: str, not_built: Optional[list] = None):
        super().__init__(message)
        self.not_built = list(not_built or [])


class NotInEveryStore(SnapshotError):
    """A snapshot that was written to the first of the stores it goes to, and whose copy to another failed: making it again finishes the copies."""


class RepositoryNotTrusted(SnapshotError):
    """A pipeline's folder is in a repository that git will not read, because another user owns it or it is on a network share (:func:`code_of`).

    The folder is in git, and git says nothing of it until it is told to
    trust the repository: the message has the command that does that. A
    class of its own so that what asks where a folder is in git can tell
    this from a folder in no repository without reading the sentence.

    Attributes:
        command: The command that makes git trust the repository, as this
            system's shells take it (``git config --global --add
            safe.directory …``), for what has to give it apart from the
            sentence; empty where no command of ChartBook's can name the
            folder, and the sentence points to git's own.
    """

    def __init__(self, message: str, command: str = ""):
        super().__init__(message)
        self.command = command


class StoreNotReadyError(SnapshotError):
    """Raised when the store does not have all of a snapshot's objects yet, or not all of their bytes.

    In a store a sync service keeps, the sync may not have finished: trying
    again later may succeed, so what fails for this is not kept as failed.
    """


def schema_path() -> Path:
    """The JSON Schema file for a snapshot record's envelope."""
    return SCHEMAS_DIR / "snapshot" / "v3.json"


@dataclass(frozen=True)
class Code:
    """Where a pipeline's code is in git.

    Attributes:
        top: The top directory of the repository it is in.
        commit: The commit that repository is at, in full.
        subdirectory: The pipeline's folder within the repository, with
            ``/`` between its parts; empty at the top.
    """

    top: Path
    commit: str
    subdirectory: str


@dataclass(frozen=True)
class Snapshot:
    """What one commit of a pipeline built.

    Attributes:
        pipeline: The pipeline's own ID when the snapshot was made.
        commit: The commit it was built from.
        subdirectory: The pipeline's folder in its repository; empty at the top.
        made_at: When it was made, in UTC, to the microsecond:
            ``2026-10-13T18:22:05.123456Z``. With the commit, it is what
            names the snapshot.
        assets: A record for each asset the pipeline declared, by the
            asset's reference within the pipeline (``treasury_rates``,
            ``chart/curve_today``). One with a ``content_hash`` was built.
        path: The record's file, if it has been written.
        built_with: A note of the conditions it was made under: whether the
            build ran in the same command (``run``), how its lineage was
            checked (``lineage``: ``pins`` or ``deep``), and the versions of
            ChartBook and Python and the platform; and, of one made with
            ``--as-is`` where a snapshot would have been refused, why
            (``let_through``). It explains a difference; no hash covers it.
        inputs: What the pipeline itself was pinned to when the snapshot
            was made: the dependencies of its own lockfile, each with its
            commit and its ``pinned_hash``. Empty if it has no lockfile.
        repository: The repository it was made in, as the web address of
            its ``origin`` remote (no credentials); empty when it has none.
            A dependency named by its ID alone keeps to the repository it
            was first pinned from.
        first_commit: The first commit of the repository it was made in,
            from its current commit back by first parents: the same in
            every full clone, with a remote or none, under any URL. Empty
            for a shallow clone, which does not have it. With
            ``repository``, it is how a dependency named by its ID alone
            tells one repository from another.
        tags: The git tags on its commit when it was made: the names of
            that version, as ``git tag`` gave them. A tag made later is not
            in it. For people and pages; ``store gc`` asks git for tags.
        labels: The labels the pipeline's manifest gave its models' versions
            when the snapshot was made, by the model's reference: ``{"model/x":
            {"champion": "7f3a9c2e41b0"}}``. Labels travel with snapshots so
            that a machine that cannot read the folder they were made from,
            a store a team shares, still knows which versions to keep; and
            so that a pipeline that depends on this one can pin
            ``this:model/x@champion`` without reading its folder.
        index: The pipeline's own index at this commit, in the published
            form, as an object in the store: ``{"content_hash": …,
            "size_bytes": …}``, the object holding one ``index.json``. It
            is what a docs build of the folder would have written just
            before the snapshot was made, so the data dictionary of this
            version is kept with its data. None for a snapshot made before
            snapshots carried it.
        documents: The files a writer needs that are not assets, as one
            object in the store: the manifest, the lockfile, the README,
            the write-ups, the pipeline's own site pages, its logo and
            favicon, each under its path in the pipeline's folder, and only
            those git tracks. ``{"content_hash": …, "size_bytes": …,
            "files": [...]}``. With the assets, they are enough to lay the
            version out as a folder and build its site
            (:func:`materialize`). None for a snapshot made before.
        stored: Where the store keeps the files of what it holds, as its
            record says: ``{"records": {name: …}, "index": …, "documents":
            …}``, each as :attr:`chartbook.store.StoredObject.stored` has
            it. Kept apart from the records, which a lockfile copies.
    """

    pipeline: str
    commit: str
    subdirectory: str
    made_at: str
    assets: dict[str, dict] = field(default_factory=dict)
    path: Optional[Path] = None
    built_with: dict = field(default_factory=dict, compare=False)
    inputs: list = field(default_factory=list, compare=False)
    labels: dict = field(default_factory=dict, compare=False)
    tags: list = field(default_factory=list, compare=False)
    repository: str = field(default="", compare=False)
    first_commit: str = field(default="", compare=False)
    index: Optional[dict] = field(default=None, compare=False)
    documents: Optional[dict] = field(default=None, compare=False)
    stored: dict = field(default_factory=dict, compare=False)

    @property
    def built_by_run(self) -> bool:
        """Whether ChartBook ran the build in the command that made this."""
        return bool(self.built_with.get("run"))

    @property
    def let_through(self) -> list[str]:
        """Why this snapshot would have been refused, had it not been made with ``--as-is``: a sentence or two, as the refusal had them.

        Empty where nothing was let through, and for a snapshot made before
        that was recorded, which says nothing. Whoever can write to the
        store wrote them, so each is one line of text, cut short.
        """
        from chartbook.identity import plain_line

        said = self.built_with.get("let_through") if isinstance(self.built_with, dict) else None
        return [line for one in (said[:4] if isinstance(said, list) else []) if (line := plain_line(one, 600))]

    def asset_hashes(self) -> set[str]:
        """The content hash of every asset it holds: what a lockfile pinning it names."""
        return {
            record["content_hash"]
            for record in self.assets.values()
            if record.get("content_hash")
        }

    def hashes(self) -> set[str]:
        """Every object it names, its assets, their companions, its index and its documents: what the store must keep."""
        named = self.asset_hashes() | set(self.companion_content().values())
        for kept in (self.index, self.documents):
            if kept and kept.get("content_hash"):
                named.add(kept["content_hash"])
        return named

    def companion_content(self) -> dict[str, str]:
        """Each companion's content hash (a structured table's display file and preview), by ``<reference>#<companion>``."""
        return {
            f"{name}#{which}": part["content_hash"]
            for name, record in self.assets.items()
            for which, part in record_companions(record)
            if isinstance(part.get("content_hash"), str)
        }

    def content(self) -> dict[str, Optional[str]]:
        """Each asset's content hash, by its reference; None if not built."""
        return {name: record.get("content_hash") for name, record in self.assets.items()}

    def same_moment(self, commit: Optional[str], made_at: Optional[str]) -> bool:
        """Whether this is the snapshot a lockfile names."""
        return self.commit == commit and self.made_at == made_at

    def to_document(self) -> dict:
        """The snapshot as it is written: an envelope and a list of records."""
        code = {"commit": self.commit}
        if self.subdirectory:
            code["subdirectory"] = self.subdirectory
        document = {
            "schema": SCHEMA,
            "root": self.pipeline,
            "code": code,
            "made_at": self.made_at,
        }
        if self.built_with:
            document["built_with"] = self.built_with
        if self.inputs:
            document["inputs"] = self.inputs
        if self.tags:
            document["tags"] = list(self.tags)
        if self.repository:
            document["repository"] = self.repository
        if self.first_commit:
            document["first_commit"] = self.first_commit
        if self.labels:
            document["labels"] = {
                name: dict(sorted(self.labels[name].items())) for name in sorted(self.labels)
            }
        held = self.stored.get("records") or {}

        def with_stored(part: dict, stored: Optional[dict]) -> dict:
            return {**part, "stored": stored} if stored else part

        if self.index:
            document["index"] = with_stored(self.index, self.stored.get("index"))
        if self.documents:
            document["documents"] = with_stored(self.documents, self.stored.get("documents"))
        by_companion = self.stored.get("companions") or {}

        def record_of(name: str) -> dict:
            record = with_stored(self.assets[name], held.get(name))
            for which, part in record_companions(record):
                record = {**record, which: with_stored(part, (by_companion.get(name) or {}).get(which))}
            return record

        document["records"] = [record_of(name) for name in sorted(self.assets)]
        return document


@dataclass
class SnapshotReport:
    """What making a snapshot did.

    Attributes:
        snapshot: The snapshot: the one just made, or the one already there
            when nothing had changed.
        made: Whether a new one was written.
        not_built: The assets the pipeline declares and has not built, each
            with its declared path.
        new_versions: The models whose bytes no earlier snapshot of this
            pipeline had, each with the name of the version this makes
            (:func:`version_name`). A snapshot is what makes a version.
        skipped_labels: Labels of the manifest the snapshot did not record,
            by model: a name a reference cannot carry, or one that reads as
            a version, or one whose value is not a version. ``chartbook run
            --check`` refuses the same ones.
        index_skipped: Why the version's index could not be built and is
            not in the snapshot, in one line; None when it is (or when no
            new snapshot was made).
        documents_skipped: The documents the manifest names that were not
            kept, each with why: not a plain path inside the folder, a
            link, not a file.
        stores: Where it was written: the names of the catalog's stores,
            or the one store it was given.
        new_store: The folder of a store that was not there and was made
            for this snapshot; empty for one that was.
        passed_over: The read-only stores that the catalog lists before the
            one it was written to, where nobody chose that one: neither
            ``--store``, nor a store's ``pipelines``, nor an answer.
        shared_in: Those of them that hold this pipeline too, where this
            is its first snapshot in the store written to: the project is
            in two stores from now on, which is said this once.
        several: Whether the catalog has more than one store, so that
            saying which it went to tells something.
        not_hashed: The dataframes whose rows have no hash, each with why
            (:class:`chartbook.rowhash.NotHashed`): a pin of one is met by
            the same file and by nothing else.
        not_hashed_now: The dataframes whose rows could not be hashed this
            time, for no fault of theirs, each with why
            (:class:`chartbook.rowhash.NotNow`): the record says nothing
            of their rows, and the next snapshot of the same bytes hashes
            them.
        rows_said: For a snapshot that was made: each dataframe whose file
            is not the one the snapshot before it had, with what its rows
            are beside that one's, new rows or earlier rows changed
            (:func:`chartbook.standins.since`).
        rows_beside: The snapshot before it, which those are told beside.
        index_columns: The dataframes whose file has the column pandas
            makes of an index with no name
            (:data:`chartbook.rowhash.INDEX_COLUMN`), or of a level with
            none of an index of several.
        index_column_names: And which columns those are, by the
            dataframe's ID.
        rows_first_said: For a snapshot that was made of the same files as
            one already at this commit: that one, where it says nothing of
            a dataframe's rows that this one records. A snapshot made by a
            ChartBook from before rows were recorded is why this one was
            made at all, and the command says so.
        rows_first_count: And how many dataframes' rows this one is the
            first to record. One whose rows are not hashed is not counted:
            the command says why it has none.
        reviews_first: For a snapshot that was made of the same files as
            one already at this commit: the assets of which that one does
            not say what a review in another project is held to, nor holds
            what it is made from (:func:`hashes_to_review`).
        not_whole: For a snapshot that was made of the same files, commit
            and pins as one already in the store, because that one lacks a
            file of its own (:meth:`chartbook.store.Store.holes_of`): that
            one, the files it lacks, and the store it lacks them in where
            that is another store this run sends the snapshot to (None
            where it is the one the snapshot is made in). It is left as it is.
        kept: How the store it was written to keeps the snapshot, as its
            record there says (:class:`Kept`): complete, or as an
            increment, with the counts and sizes a person is told. Of the
            one already there, where no new one was made.
        asked_complete: Whether a complete snapshot was asked for
            (``--complete``), and so where its folder is, is said.
        newer: Where the same files were already in a snapshot of this
            commit, and the pipeline's newest snapshot is another: that
            newest one. Made on a side branch, or of an older commit, it
            is what whoever depends on this pipeline is given, so a new
            snapshot of these files was made, to be the newest again.
            For a snapshot of new files: the newest until now, where this
            one does not come after it (:func:`_newest_of_elsewhere`).
        newer_why: Why that alone was no reason to make a new one, as
            :func:`_newer_than` says it; empty where it was.
        repositories: For a snapshot that was made: every repository
            that snapshots of this pipeline's ID were made in, this one's
            among them, in the store it was written to
            (:func:`repositories_under`). More than one is what
            ``chartbook ls`` and a catalog stop on.
        kept_otherwise: For a snapshot that was made and sent to several
            stores: each other store that keeps it the other way (complete
            there and an increment here, or the reverse), by its name,
            with how it keeps it. Each store decides for itself.
        without_displays: The display files its lockfile names that the
            store could not give, each a :class:`chartbook.lock.FrozenProblem`:
            said, and no reason to make no snapshot.
    """

    snapshot: Snapshot
    made: bool

    @property
    def is_a_first(self) -> bool:
        """Whether it was made with none of its pipeline before it in the store."""
        return bool(self.made) and sum(one["count"] for one in self.repositories) == 1

    not_built: list[tuple[str, str]] = field(default_factory=list)
    new_versions: list[tuple[str, str]] = field(default_factory=list)
    skipped_labels: list[tuple[str, str]] = field(default_factory=list)
    index_skipped: Optional[str] = None
    documents_skipped: list[tuple[str, str]] = field(default_factory=list)
    stores: list[str] = field(default_factory=list)
    passed_over: list[str] = field(default_factory=list)
    shared_in: list[str] = field(default_factory=list)
    several: bool = False
    new_store: str = ""
    not_hashed: list[tuple[str, str]] = field(default_factory=list)
    not_hashed_now: list[tuple[str, str]] = field(default_factory=list)
    rows_said: list[tuple[str, str]] = field(default_factory=list)
    without_displays: list = field(default_factory=list)
    rows_beside: Optional[Snapshot] = None
    newer: Optional[Snapshot] = None
    newer_why: str = ""
    index_columns: list[str] = field(default_factory=list)
    index_column_names: dict = field(default_factory=dict)
    rows_first_said: Optional[Snapshot] = None
    rows_first_count: int = 0
    reviews_first: list[str] = field(default_factory=list)
    not_whole: Optional[tuple] = None
    kept: Optional["Kept"] = None
    asked_complete: bool = False
    kept_otherwise: list[tuple[str, "Kept"]] = field(default_factory=list)
    repositories: list = field(default_factory=list)


@dataclass(frozen=True)
class Kept:
    """How one store keeps one snapshot: complete, or as an increment on a complete one.

    Attributes:
        files: How many files its record lists.
        size_bytes: Their bytes: the size of the snapshot, kept complete.
        builds_on: For an increment, the folder name of the complete
            snapshot of its pipeline that keeps the rest of its files;
            empty for a complete one.
        rest_made_at: For an increment, when that snapshot was made.
        own_files: How many of its files its own folder holds: all of them
            for a complete one; for an increment, those the snapshot it
            builds on does not have.
        own_bytes: Their bytes: what keeping it copied.
        increments_bytes: For an increment, what its record carries beside
            what it builds on: the bytes of the increments made on that
            snapshot up to and with this one.
        added_up: For a complete one that :func:`to_be_kept` decided:
            whether it is complete because the increments since the last
            complete one, with this one, had added up to its size. Not so
            for one that alone is the whole of it, every file differing.
        folder: Its folder in the store, once it is written.
    """

    files: int
    size_bytes: int
    builds_on: str = ""
    rest_made_at: str = ""
    own_files: int = 0
    own_bytes: int = 0
    increments_bytes: int = 0
    added_up: bool = False
    folder: Optional[Path] = None

    @property
    def increment(self) -> bool:
        """Whether it is kept as an increment."""
        return bool(self.builds_on)


def asset_record(
    ref: AssetRef,
    pipeline: str,
    declared_path: str,
    content,
    single: bool,
    keep: bool = False,
    reading: Optional[dict] = None,
    locked: bool = False,
) -> dict:
    """An asset as a snapshot and a lockfile record it; with its hash if stored.

    This is the one place that shape is written. A lockfile then empties a
    directory's ``files`` and counts them (:func:`chartbook.lock.locked_form`).

    :param ref: The asset's reference, qualified with the pipeline's name.
    :param pipeline: That name.
    :param declared_path: The asset's ``path`` as its manifest gives it.
    :param content: What was stored: its hash, its size and its files; or
        None for an asset that is declared and not built.
    :param single: Whether the asset's ``path`` named one file. A directory
        has its files listed, as the index lists a directory model's:
        ``files`` is what tells a directory from a file.
    :param keep: Whether the manifest marks the asset ``keep = true``: every
        version of it is kept in the store (``docs_src/design/keep.md``).
        Written only when it does.
    :param reading: A dataframe's ``format`` and ``read_options``, as its
        manifest gives them (:func:`chartbook.formats.declared`), kept in
        its ``location`` so that a pipeline that reads the pin reads the
        bytes as their owner said to. Written only when given.
    :param locked: Whether the manifest marks the asset ``lock = true``: a
        pipeline that depends on this one pins it in its lockfile, whatever
        its kind (:func:`chartbook.lock.in_lockfile`). Written only when
        it does.
    """
    record = {
        "kind": record_kind(ref.kind),
        "version": RECORD_VERSION,
        "id": str(ref),
        "ref": ref.to_dict(),
        "pipeline": pipeline,
        "location": {"kind": "file", "path": declared_path, **(reading or {})},
    }
    if keep:
        record["keep"] = True
    if locked:
        record["lock"] = True
    if content is not None:
        record["content_hash"] = content.content_hash
        record["size_bytes"] = content.size_bytes
        if not single and not is_glob_pattern(declared_path):
            record["files"] = [
                {
                    "path": file.path,
                    "size_bytes": file.size_bytes,
                    "content_hash": file.content_hash,
                }
                for file in content.entries
            ]
    return record


def source_record(
    ref: AssetRef, pipeline: str, entry: dict, source: Optional[dict], content, keep: bool = False,
    locked: bool = False,
) -> dict:
    """A dataframe that is a table or a query in a source, as a snapshot records it.

    Its ``location`` is the source's, as the index writes it: the kind, the
    source's name and backend, the manifest's public url, and the table's
    name or the query's text. With *content*, the hash of the parquet file
    the table was written out to, which is what a pin copies. *keep* and
    *locked* are as :func:`asset_record` has them.
    """
    location: dict = {
        "kind": "table" if entry.get("table") else "query",
        "source": entry.get("source"),
        "backend": (source or {}).get("backend"),
    }
    if source is not None:
        location["url"] = source.get("url")
    if entry.get("table"):
        location["identifier"] = entry["table"]
    else:
        location["sql"] = entry["query"]
    record = {
        "kind": record_kind(ref.kind),
        "version": RECORD_VERSION,
        "id": str(ref),
        "ref": ref.to_dict(),
        "pipeline": pipeline,
        "location": location,
    }
    if keep:
        record["keep"] = True
    if locked:
        record["lock"] = True
    if content is not None:
        record["content_hash"] = content.content_hash
        record["size_bytes"] = content.size_bytes
    return record


def claim_record(
    ref: AssetRef,
    pipeline: str,
    entry: dict,
    hashes: Optional[Mapping[str, str]],
    content,
    keep: bool = False,
    locked: bool = False,
) -> dict:
    """A claim asset as a snapshot and a lockfile record it; with its canonical bundle hash if stored, and the *hashes* that a review of it names (:func:`chartbook.hashing.claim_hashes`)."""
    fmt = hashing.claim_data_format(entry)
    location: dict = {"kind": "claim", "data_format": fmt}
    if fmt == "toml" and isinstance(entry.get("data_path"), str) and entry["data_path"].strip():
        location["path"] = entry["data_path"]
    elif fmt == "csv" and isinstance(entry.get("table_path"), str) and entry["table_path"].strip():
        location["path"] = entry["table_path"]
    if isinstance(entry.get("body_path"), str) and entry["body_path"].strip():
        location["body_path"] = entry["body_path"]

    record: dict = {
        "kind": record_kind(ref.kind),
        "version": RECORD_VERSION,
        "id": str(ref),
        "ref": ref.to_dict(),
        "pipeline": pipeline,
        "location": location,
    }
    record.update(hashes or {})
    if entry.get("code_hash"):
        record["code_hash"] = entry["code_hash"]
    if keep:
        record["keep"] = True
    if locked:
        record["lock"] = True
    if content is not None:
        record["content_hash"] = content.content_hash
        record["size_bytes"] = content.size_bytes
        entries = content.entries if hasattr(content, "entries") else content.files
        record["files"] = [
            {
                "path": file.path,
                "size_bytes": file.size_bytes,
                "content_hash": file.content_hash,
            }
            for file in entries
        ]
    return record


def materialize_claims(
    directory: Path,
    pipeline: str,
    raw: dict,
    store: Union[Store, "PendingSnapshot"],
    staging: Optional[Path] = None,
) -> list[tuple[AssetRef, dict, Optional[str]]]:
    """Stage each declared ``[claims.*]`` canonical bundle into the store at ``_chartbook/claims/<name>/``.

    Uses :func:`chartbook.manifest.read_merged_manifest` so inline claims and
    ``[project] includes`` TOML files are discovered identically.
    Returns ``(local_ref, record, missing_reason_or_None)`` in sorted claim-name order.
    """
    try:
        merged_manifest, _ = read_merged_manifest(directory)
    except ValueError as error:
        raise SnapshotError(f"{pipeline}: {error}") from None
    except OSError:
        merged_manifest = raw
    merged = merged_manifest.get("claims") if isinstance(merged_manifest.get("claims"), dict) else {}
    if not merged:
        return []

    found: list[tuple[AssetRef, dict, Optional[str]]] = []
    for name in sorted(merged):
        entry = merged[name]
        if not isinstance(entry, dict):
            continue
        try:
            local = AssetRef(kind="claim", name=name)
        except ValueError:
            continue
        ref = local.in_pipeline(pipeline)
        keep = entry.get("keep") is True
        locked = entry.get("lock") is True

        # Check all declared claim file paths stay inside the pipeline directory
        missing_parts: list[str] = []
        for field_name in ("body_path", "data_path", "table_path"):
            rel = entry.get(field_name)
            if isinstance(rel, str) and rel.strip():
                abs_p = directory / rel
                reached = hashing.escapes(abs_p, directory)
                if reached is not None:
                    raise SnapshotError(
                        f"{pipeline} declares {str(ref)!r} with {field_name} = {rel!r}, which reaches "
                        f"{reached}, outside the pipeline's folder. A snapshot is what the pipeline built, "
                        f"so everything in it must be under {directory}."
                    )
                if not abs_p.is_file():
                    missing_parts.append(f"{field_name}: {rel}")
        docs_rel = entry.get("docs_path")
        if isinstance(docs_rel, str) and docs_rel.strip():
            reached = hashing.escapes(directory / docs_rel, directory)
            if reached is not None:
                raise SnapshotError(
                    f"{pipeline} declares {str(ref)!r} with docs_path = {docs_rel!r}, which reaches "
                    f"{reached}, outside the pipeline's folder."
                )

        if missing_parts:
            record = claim_record(ref, pipeline, entry, None, None, keep=keep, locked=locked)
            found.append((local, record, "; ".join(missing_parts)))
            continue
        _refuse_a_pointer(hashing.declared_among(directory, entry, "body_path", "data_path", "table_path", "docs_path"), directory)

        with _staged(staging, f"claims/{name}", store, prefix=f"chartbook-claim-{name}-") as scratch:
            bundle_dir = Path(scratch)
            hashing.stage_claim_bundle(entry, directory, bundle_dir)
            hashes = hashing.claim_hashes(hashing.claim_definition_bytes(entry, directory), entry)
            if isinstance(store, PendingSnapshot):
                stored = store.put(bundle_dir, place=f"{CLAIMS_DIR}/{name}", links=LINKS)
            else:
                stored = store.put(bundle_dir, links=LINKS)
            record = claim_record(ref, pipeline, entry, hashes, stored, keep=keep, locked=locked)
            if stored.stored:
                record["stored"] = stored.stored
        found.append((local, record, None))
    return found


def table_record(
    ref: AssetRef,
    pipeline: str,
    entry: dict,
    spec_hash: Optional[str],
    content,
    keep: bool = False,
    locked: bool = False,
) -> dict:
    """A structured ``[tables.*]`` asset (Tier 2 or 3) as a snapshot records it: ``location.kind = "table_bundle"``.

    Its ``content_hash`` is its bundle's alone (``definition.json`` and
    ``data.*``): the same in a snapshot, a full pin and a bare-git
    ``mode = "results"`` pin, whatever its display file's bytes.
    """
    fmt = hashing.table_data_format(entry)
    location: dict = {"kind": "table_bundle", "data_format": fmt}
    data_file = hashing.table_data_file(entry)
    if data_file is not None:
        location["data_path"] = data_file
    for field_name in ("path", "preview_path"):
        declared = entry.get(field_name)
        if isinstance(declared, str) and declared.strip() and declared != data_file:
            location["display_path" if field_name == "path" else "preview_path"] = declared
    key_cols = entry.get("key_cols") or ([entry["key_col"]] if isinstance(entry.get("key_col"), str) else None)
    if key_cols:
        if not isinstance(key_cols, (list, tuple)) or not all(isinstance(column, str) for column in key_cols):
            raise SnapshotError(f"{ref}: key_cols must be a list of column names, e.g. key_cols = [\"date\", \"id\"].")
        location["key_cols"] = list(key_cols)
    record: dict = {
        "kind": record_kind(ref.kind),
        "version": RECORD_VERSION,
        "id": str(ref),
        "ref": ref.to_dict(),
        "pipeline": pipeline,
        "location": location,
    }
    # What only presents it, beside the bundle and never in it: its definition.json, and so its
    # hashes, leave these out (spec §3.2), and a pin from another pipeline still names and describes it
    record.update(table_presentation(entry))
    if spec_hash:
        record["spec_hash"] = spec_hash
        record["method_hash"] = hashing.method_of_a_table(spec_hash, entry)
    if entry.get("code_hash"):
        record["code_hash"] = entry["code_hash"]
    if keep:
        record["keep"] = True
    if locked:
        record["lock"] = True
    if content is not None:
        record["content_hash"] = content.content_hash
        record["size_bytes"] = content.size_bytes
        entries = content.entries if hasattr(content, "entries") else content.files
        record["files"] = [{"path": file.path, "size_bytes": file.size_bytes, "content_hash": file.content_hash} for file in entries]
    return record


def table_presentation(entry: Mapping) -> dict:
    """A table's ``name``, ``description`` and ``tags``, where it gives them.

    Carried in its record, beside its bundle: never in ``definition.json``,
    so a retitled table keeps its hashes. Anything else under these keys,
    which anyone who can write to a store may have written, is left out.
    """
    shown: dict = {}
    for key in ("name", "description"):
        if isinstance(entry.get(key), str) and entry[key]:
            shown[key] = entry[key]
    tags = entry.get("tags")
    if isinstance(tags, (list, tuple)) and tags and all(isinstance(tag, str) for tag in tags):
        shown["tags"] = tags_as_written(list(tags))
    return shown


def materialize_tables(
    directory: Path,
    pipeline: str,
    raw: dict,
    store: Union[Store, "PendingSnapshot"],
    staging: Optional[Path] = None,
) -> list[tuple[AssetRef, dict, Optional[str]]]:
    """Stage each structured ``[tables.*]`` bundle at ``_chartbook/table_bundles/<name>/``.

    Tier 1 tables (a display file alone) are not here: they are kept as the
    file they are, by the loop over :func:`declared_files`. Returns
    ``(local_ref, record, missing_reason_or_None)`` in name order.
    """
    tables = raw.get("tables") if isinstance(raw.get("tables"), dict) else {}
    found: list[tuple[AssetRef, dict, Optional[str]]] = []
    for name in sorted(tables):
        entry = tables[name]
        if not isinstance(entry, dict) or not hashing.table_is_structured(entry):
            continue
        try:
            local = AssetRef(kind="table", name=name)
        except ValueError:
            continue
        ref = local.in_pipeline(pipeline)
        keep, locked = entry.get("keep") is True, entry.get("lock") is True
        missing = []
        for field_name in ("path", "data_path", "docs_path", "preview_path"):
            rel = entry.get(field_name)
            if not isinstance(rel, str) or not rel.strip():
                continue
            reached = hashing.escapes(directory / rel, directory)
            if reached is not None:
                raise SnapshotError(
                    f"{pipeline} declares {str(ref)!r} with {field_name} = {rel!r}, which reaches {reached}, outside the "
                    f"pipeline's folder. A snapshot is what the pipeline built, so everything in it must be under {directory}."
                )
        data_file = hashing.table_data_file(entry)
        if data_file is not None and not (directory / data_file).is_file():
            missing.append(f"{'path' if data_file == entry.get('path') else 'data_path'}: {data_file}")
        if missing:
            found.append((local, table_record(ref, pipeline, entry, None, None, keep=keep, locked=locked), "; ".join(missing)))
            continue
        _refuse_a_pointer([*([directory / data_file] if data_file is not None else []), *hashing.declared_among(directory, entry, "docs_path")], directory)
        with _staged(staging, f"table_bundles/{name}", store, prefix=f"chartbook-table-{name}-") as scratch:
            spec_hash, _ = hashing.stage_table_bundle(entry, directory, Path(scratch))
            if isinstance(store, PendingSnapshot):
                stored = store.put(Path(scratch), place=f"{TABLE_BUNDLES_DIR}/{name}", links=LINKS)
            else:
                stored = store.put(Path(scratch), links=LINKS)
            record = table_record(ref, pipeline, entry, spec_hash, stored, keep=keep, locked=locked)
            if stored.stored:
                record["stored"] = stored.stored
        # Its display file and preview, where drawn: kept beside the bundle (snapshot/v3), outside its hash
        for which, field_name in (("display", "path"), ("preview", "preview_path")):
            rel = entry.get(field_name)
            if not isinstance(rel, str) or not rel.strip() or rel == data_file or is_glob_pattern(rel):
                continue
            absolute = directory / rel
            if not absolute.is_file():
                continue  # not drawn yet: the table is its data, and that is kept
            _refuse_a_pointer([absolute], directory)
            put = store.put(absolute, links=LINKS)
            part = {"path": rel, "content_hash": put.content_hash, "size_bytes": put.size_bytes}
            if put.stored:
                part["stored"] = put.stored
            record[which] = part
        found.append((local, record, None))
    return found


def _has_order_by(connection, sql: str) -> Optional[bool]:
    """Whether a query's outermost statement has its own ORDER BY.

    Asked of the engine's parser. None for a query the parser refuses: it
    is then run as the author wrote it, so that the engine's error names
    the author's text and not a wrapper around it.
    """

    try:
        # Fetched whole: from DuckDB 2.0 a result read in part keeps the connection busy
        ((serialized,),) = connection.execute("select json_serialize_sql(?)", [sql]).fetchall()
        statements = jsonfile.loads(serialized).get("statements") or []
    except Exception:  # noqa: BLE001 - not SQL the engine can parse; the scan says so
        return None
    if not statements:
        return None
    modifiers = (statements[0].get("node") or {}).get("modifiers") or []
    return any(modifier.get("type") == "ORDER_MODIFIER" for modifier in modifiers)


def materialized_name(record: dict) -> str:
    """The file a table or query is written out as, inside its store object: ``<name>.parquet``."""
    return f"{record['ref']['name']}.parquet"


def files_read(record: dict) -> Optional[dict]:
    """The files a reader opens of an asset's object, by their path in it, each with its size, as the record gives them.

    One file for an asset that is a file (under the name of its declared
    path, or ``<name>.parquet`` for a table or query written out), each
    file for a directory. None for a glob, whose record lists no files, for
    a directory as a lockfile has it, or for a record with no sizes. The
    store then goes by its own snapshot's record, which has each file's size;
    an object no snapshot names has its files summed
    (:meth:`chartbook.store.Store.incomplete`).
    """
    size = record.get("size_bytes")
    location = record.get("location") or {}
    try:
        if location.get("kind") in ("table", "query"):
            return {materialized_name(record): size} if isinstance(size, int) else None
    except (KeyError, TypeError):
        return None
    listed = record.get("files")
    if isinstance(listed, list):
        found = {
            entry["path"]: entry["size_bytes"]
            for entry in listed
            if isinstance(entry, dict) and isinstance(entry.get("path"), str) and isinstance(entry.get("size_bytes"), int)
        }
        return found or None
    declared = location.get("path")
    if not isinstance(declared, str) or not isinstance(size, int) or is_glob_pattern(declared):
        return None
    name = declared_name(declared)
    return {name: size} if name else None


def misshapen(record: dict, *, is_output: bool = False, strict_v4: bool = False) -> Optional[str]:
    """What in an asset's record is not of the kind ChartBook writes there, as a sentence without its subject; None where nothing is.

    One check for a snapshot's record and for a lockfile's, which is
    written from it: a pin of a snapshot this passes can be read again.
    """
    def text(value) -> bool:
        return isinstance(value, str)

    name = record.get("id")
    if not text(name) or not name:
        return f"it has a {record.get('kind') or 'record'} without an id that is a name"
    for field_name in ("kind", "version", "content_hash", "spec_hash", "as_of", "date_col", "pipeline", "label", "missing"):
        if field_name in record and record[field_name] is not None and not text(record[field_name]):
            return f"its record of {name!r} has a {field_name} that is not text"
    size = record.get("size_bytes")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size < 0):
        return f"its record of {name!r} has a size_bytes that is not a whole number"
    count = record.get("file_count")
    if count is not None and (isinstance(count, bool) or not isinstance(count, int) or count < 1):
        return f"its record of {name!r} has a file_count that is not a whole number above zero"
    if "rows" in record:
        rows_val = record["rows"]
        if not isinstance(rows_val, dict) or not all(text(k) and text(v) for k, v in rows_val.items()):
            return f"its record of {name!r} has a rows field that is not a table of text hashes"
        if "all" in rows_val and len(rows_val) > 1:
            return f"its record of {name!r} cannot mix 'all' with period keys in rows"
    for which in COMPANIONS:
        if which not in record:
            continue
        part = record[which]
        if not isinstance(part, dict) or not all(text(part.get(field_name)) and part[field_name] for field_name in ("path", "content_hash")):
            return f"its record of {name!r} has a {which} that is not an object with a path and a content_hash"
        size = part.get("size_bytes")
        if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size < 0):
            return f"its record of {name!r} has a {which} whose size_bytes is not a whole number"
    if "row_count" in record:
        rc = record["row_count"]
        if isinstance(rc, bool) or not isinstance(rc, int) or rc < 0:
            return f"its record of {name!r} has a row_count that is not a non-negative whole number"
    if "not_hashed" in record:
        nh = record["not_hashed"]
        if not text(nh) or not nh:
            return f"its record of {name!r} has a not_hashed that is not text"
    if "rows" in record and "not_hashed" in record:
        return f"its record of {name!r} cannot have both rows and not_hashed"
    if strict_v4 and ("rows" in record) != ("row_count" in record):
        return f"its record of {name!r} must have both rows and row_count together"
    if strict_v4 and "as_of" in record and ("rows" not in record or "date_col" not in record):
        return f"its record of {name!r} has as_of without rows and date_col"
    ref = record.get("ref")
    if isinstance(ref, dict) and not (text(ref.get("kind")) and text(ref.get("name"))):
        return f"its record of {name!r} has a ref without a kind and a name"
    location = record.get("location")
    if isinstance(location, dict):
        for field_name in ("commit", "path", "kind", "data_format", "body_path", "provenance_path", "format"):
            if field_name in location and location[field_name] is not None and not text(location[field_name]):
                return f"its record of {name!r} has a location.{field_name} that is not text"
    if is_output:
        for req_field in ("kind", "version"):
            if not text(record.get(req_field)) or not record.get(req_field):
                return f"its output record of {name!r} has no {req_field} that is text"
        if "files" in record:
            return f"its output record of {name!r} must not include a files array"
        if "file_count" in record:
            return f"its output record of {name!r} must not include a file_count"
        ref = record.get("ref")
        if not isinstance(ref, dict) or not text(ref.get("kind")) or not ref.get("kind") or not text(ref.get("name")) or not ref.get("name"):
            return f"its output record of {name!r} has no ref.kind and ref.name"
        col_kinds = record.get("column_kinds")
        if col_kinds is not None:
            if not isinstance(col_kinds, dict) or not all(text(k) and text(v) for k, v in col_kinds.items()):
                return f"its output record of {name!r} has a column_kinds that is not a table of text kinds"
    return None


def improper_path(record: dict) -> Optional[str]:
    """Why a reader of this record would reach outside its object, or None.

    A reader lays a glob's tail after its fixed prefix, and a directory's
    listed files, onto the object the store holds
    (``chartbook.resolve._held``). A record may come from anyone who can
    write to a store, so each must be a plain relative path: no ``..``, no
    absolute part (:func:`chartbook.store.plain_parts`). A file's record is
    read by its name alone, and a table's or a query's by the asset's name,
    so neither can reach outside.
    """
    for which, part in record_companions(record):
        if safe_relative(part.get("path")) is None:
            return f"has a {which} file at {part.get('path')!r}, which is not a plain path inside the pipeline's folder"
    location = record.get("location") or {}
    if not isinstance(location, dict) or location.get("kind") in ("table", "query"):
        return None
    declared = location.get("path")
    if isinstance(declared, str) and is_glob_pattern(declared):
        tail = Path(declared).relative_to(hashing.glob_root(declared))
        if not _plain_everywhere(tail.as_posix()):
            return f"has the path {declared!r}, which is not plain after its wildcard"
    listed = record.get("files")
    if isinstance(listed, list):
        for entry in listed:
            name = entry.get("path") if isinstance(entry, dict) else None
            if isinstance(name, str) and not _plain_everywhere(name):
                return f"lists the file {name!r}, which is not a plain path in its object"
    return None


def _plain_everywhere(relative: str) -> bool:
    """Whether a path inside an object stays inside it on every system.

    Parts joined by ``/`` or ``\\``, none empty, ``.`` or ``..``, and no
    NUL. What one system reads otherwise (a colon or a backslash in a name,
    on Windows) is that system's reader's concern, for that asset alone
    (:func:`chartbook.store.plain_parts`), not a reason to refuse the whole
    snapshot everywhere.
    """
    if not isinstance(relative, str) or not relative or "\0" in relative:
        return False
    return all(part not in ("", ".", "..") for part in re.split(r"[\\/]", relative))


def not_whole(store: Store, record: dict, pipeline: Optional[str] = None) -> Optional[str]:
    """Why the store's object of a record with a hash is not whole as the record has it; None if it is, or that cannot be told.

    By the names and sizes of the files a reader opens (:func:`files_read`),
    and, for a directory, that it holds no file its record does not list.
    Nothing is read (:meth:`chartbook.store.Store.incomplete`), except of a
    folder that a lockfile pins by its hash alone and no snapshot in the
    store names, which only its bytes can tell. With *pipeline*, the
    pipeline it is of, whole means that one of that pipeline's own snapshots holds it whole.
    """
    if not record.get("content_hash"):
        return None
    for which, part in record_companions(record):
        companion = companion_record(record, which, part)
        if companion is not None:
            why = not_whole(store, companion, pipeline)
            if why:
                return f"its {which} file {why}" if not why.startswith("its ") else why
    return _own_not_whole(store, record, pipeline)


def _own_not_whole(store: Store, record: dict, pipeline: Optional[str], hashed: bool = False) -> Optional[str]:
    """:func:`not_whole` of a record's own object, and not of its display file or preview, which are objects of their own.

    :param hashed: Hash an object that neither the store nor the record lists the files of.
    """
    files = files_read(record)
    every = isinstance(record.get("files"), list) and (files is not None or "file_count" in record)
    every = every or (hashed and files is None)
    if pipeline is None:
        return store.incomplete(record["content_hash"], record.get("size_bytes"), files, every)
    return store.incomplete(record["content_hash"], record.get("size_bytes"), files, every, pipeline=pipeline)


def files_where_whole(
    store: Store, record: dict, pipeline: Optional[str], name: Optional[str] = None,
    snapshot: Optional[tuple[Optional[str], Optional[str]]] = None, hashed: bool = False,
):
    """A record's files (:meth:`chartbook.store.Store.files`), of several stores from one that has them whole.

    Of several, :func:`not_whole` says that some store has the object whole.
    The one that is read is asked for itself.

    :param hashed: Of several stores, read an asset that is one small file,
        and take it from one where it has the bytes the record names.
    """
    from chartbook.hashing import hash_file

    def wrong(one: Store, no_list: bool) -> Optional[str]:
        why = _own_not_whole(one, record, pipeline, no_list)
        if why is None and hashed:
            file = one.files(record["content_hash"], pipeline, name=name, snapshot=snapshot).one.location
            if hash_file(file).content_hash != record["content_hash"]:
                why = f"its file in the store at {one}, {file}, has other bytes than were pinned"
        return why

    if not hasattr(store, "in_order"):
        return store.files(record["content_hash"], pipeline, name=name, snapshot=snapshot)
    return store.files(
        record["content_hash"], pipeline, name=name, snapshot=snapshot, wrong=wrong,
    )


def companion_record(record: dict, which: str, part: dict) -> Optional[dict]:
    """A companion (a structured table's display file or preview) as the record of the one file it is: what lays it out, and asks if the store holds it whole."""
    if not isinstance(part, dict) or not isinstance(part.get("content_hash"), str) or not isinstance(part.get("path"), str):
        return None
    companion = {
        "kind": record.get("kind"),
        "id": f"{record.get('id')}#{which}",
        "ref": record.get("ref"),
        "pipeline": record.get("pipeline"),
        "location": {"kind": "file", "path": part["path"]},
        "content_hash": part["content_hash"],
    }
    if isinstance(part.get("size_bytes"), int):
        companion["size_bytes"] = part["size_bytes"]
    return companion


@contextlib.contextmanager
def _staged(staging: Optional[Path], name: str, pending=None, prefix: str = "chartbook-"):
    """A folder to stage files for a snapshot in, as its path.

    The folder *name* under *staging*, which whoever made *staging* removes
    once the snapshot is written or let go (:func:`_make_in`). On the way
    out of the block, every file in it goes but those the snapshot being
    made still wants at hand
    (:meth:`chartbook.store.PendingSnapshot.at_hand`): one it has written
    into its own folder is kept no longer, and one whose copy waits for the
    record stays, as where the bytes are taken from if the earlier
    snapshot's copy has gone or is damaged by then. With no *staging*, a
    folder of its own, removed on the way out.
    """
    import tempfile

    if staging is None:
        with tempfile.TemporaryDirectory(prefix=prefix) as scratch:
            yield scratch
        return
    folder = Path(staging) / name
    folder.mkdir(parents=True, exist_ok=True)
    yield str(folder)
    wanted = pending.at_hand() if isinstance(pending, PendingSnapshot) else set()
    for directory, _, files in os.walk(folder):
        for file in files:
            if os.path.realpath(os.path.join(directory, file)) not in wanted:
                try:
                    os.remove(os.path.join(directory, file))
                except OSError:
                    pass  # it goes with the folder, once the snapshot is written or let go


def materialize_in_source(
    directory: Path, pipeline: str, raw: dict, store: Union[Store, "PendingSnapshot"], rows=None,
    staging: Optional[Path] = None,
) -> list[tuple[AssetRef, dict, Optional[str]]]:
    """Write each table or query dataframe out as parquet, into the store: a snapshot being made, at ``_chartbook/tables/<name>.parquet``.

    A table in a DuckDB file is what the pipeline made, as much as a parquet
    file is; a snapshot holds files, so the table is written out as one.
    The record's location stays the source's, and its ``content_hash`` is
    the parquet's. A table in ``:memory:``, one in a warehouse, or one whose
    DuckDB file is not there, is recorded without a hash, with the reason,
    as an asset that is not built is. So is one the engine cannot read, or
    with a column Polars cannot import, with a reason that is a
    :class:`NotRead`: a snapshot being made stops on that
    (:class:`SourceNotRead`), and this goes on to the next. The file is read on
    one thread, and a query that has no ORDER BY of its own is written
    sorted on every column, so that the same rows give the same bytes
    whatever order the engine found them in; a query the author ordered
    keeps that order.

    :param rows: What says a record's rows, given the record and the
        parquet file written out (:func:`_rows_of`); nothing by default.
    :param staging: A folder to write the parquet files out in, which the
        caller removes once the snapshot is written or let go
        (:func:`_staged`); by default each is removed as soon as it is put.
    :returns: For each such dataframe, in name order: its local reference,
        its record, and why it was not written out, or None.
    """
    import polars as pl

    from chartbook.backends import MEMORY_URL, DuckDBBackend, duckdb_connection, duckdb_path, subselect
    from chartbook.manifest import validate_sources
    from chartbook.resolve import QueryLocation, TableLocation

    entries = raw.get("dataframes") or {}
    in_source = {
        name: entry
        for name, entry in entries.items()
        if isinstance(entry, dict) and (entry.get("table") or entry.get("query"))
    }
    if not in_source:
        return []
    try:
        sources = validate_sources(raw.get("sources"), directory)
    except ValueError as error:
        raise SnapshotError(f"{pipeline}: {error}") from None
    found = []
    for name in sorted(in_source):
        entry = in_source[name]
        try:
            local = AssetRef(kind="dataframe", name=name)
        except ValueError:
            continue  # a key that is not an address has no reference
        ref = local.in_pipeline(pipeline)
        keep = entry.get("keep") is True
        locked = entry.get("lock") is True
        source = sources.get(entry.get("source"))
        what = f"table {entry['table']}" if entry.get("table") else "query"
        where = f"{what} in source {entry.get('source')!r}"
        if source is None:
            found.append((local, source_record(ref, pipeline, entry, None, None, keep=keep, locked=locked), f"{where}: no such source"))
            continue
        if source.get("backend") != "duckdb":
            # A warehouse's table is read where it is, by whoever reads it
            found.append((local, source_record(ref, pipeline, entry, source, None, keep=keep, locked=locked),
                          f"{where}: a {source.get('backend')} source is read where it is, and a snapshot "
                          f"does not pin it yet"))
            continue
        url = source["_resolved_url"]
        if url == MEMORY_URL:
            found.append((local, source_record(ref, pipeline, entry, source, None, keep=keep, locked=locked),
                          f"{where}: only a table in a DuckDB file is written out as parquet"))
            continue
        if not Path(duckdb_path(url, directory)).is_file():
            found.append((local, source_record(ref, pipeline, entry, source, None, keep=keep, locked=locked),
                          f"{where}: the DuckDB file is not there"))
            continue
        with _staged(staging, "tables", store, prefix="chartbook-tables-") as scratch:
            out = Path(scratch) / f"{name}.parquet"
            try:
                # The file is read on one thread: a parallel aggregate of
                # floats is not bit-stable from run to run, and a hash that is
                # to say "unchanged" must be
                connection = duckdb_connection(duckdb_path(url, directory), read_only=True)
                connection.sql("set threads = 1")
                backend = DuckDBBackend(url, connection=connection)
                if entry.get("table"):
                    # A scan of a table comes out in insertion order, every time
                    typed = TableLocation(entry["source"], "duckdb", url, entry["table"])
                elif _has_order_by(connection, entry["query"]) in (True, None):
                    # The author chose the order, and it is the pinned copy's
                    # too; or the parser refused the text, and the scan is to
                    # say so about the author's own SQL
                    typed = QueryLocation(entry["source"], "duckdb", url, entry["query"])
                else:
                    # An unordered query's rows come out in whatever order the
                    # engine found them, and the file's hash must not depend on
                    # that: sorted on every column, the same rows give the same bytes
                    typed = QueryLocation(entry["source"], "duckdb", url, f"select * from {subselect(entry['query'])} as q order by all")
                # A table streams; a query the engine must sort is sorted there first
                backend.scan(typed).sink_parquet(out)
            except (Exception, pl.exceptions.PanicException) as error:  # noqa: BLE001
                # The engine's own error, whatever it is; and Polars panics,
                # which are not Exceptions, for a type it cannot import
                # (an INTERVAL column). It is said, with the engine's words, and never a crash: a snapshot
                # being made stops on it (SourceNotRead), since the file is there and its rows are not had
                found.append((local, source_record(ref, pipeline, entry, source, None, keep=keep, locked=locked),
                              NotRead(f"{where}: could not be read: {error}")))
                continue
            finally:
                try:
                    connection.close()
                except Exception:  # noqa: BLE001 - never opened, or closed already
                    pass
            # A copy, never a link: the file is about to be deleted with its folder
            if isinstance(store, PendingSnapshot):
                stored = store.put(out, place=f"{TABLES_DIR}/{name}.parquet", links=("reflink", "copy"))
            else:
                stored = store.put(out, links=("reflink", "copy"))
            record = source_record(ref, pipeline, entry, source, stored, keep=keep, locked=locked)
            if rows is not None:
                # While the file is still there: its rows, as any dataframe's
                record.update(rows(str(local), record, out, entry, None))
        if stored.stored:
            record["stored"] = stored.stored  # where it is kept, which make() takes off the record
        found.append((local, record, None))
    return found


def _said_unread(pipeline: str, unread: list) -> str:
    """What a snapshot that stops on a source it could not read says: each dataframe and the engine's words, then what to do."""
    import duckdb

    one = len(unread) == 1
    lines = [
        f"{pipeline} cannot have a snapshot: {'a dataframe' if one else f'{len(unread)} dataframes'} it declares "
        f"{'is' if one else 'are'} in a DuckDB file that is there, and could not be read from it."
    ]
    for asset_id, reason in unread[:10]:
        # An engine's message may run to several lines: one line of it here
        lines.append(f"  {asset_id}: {' '.join(str(reason).split())[:600]}")
    if len(unread) > 10:
        lines.append(f"  and {len(unread) - 10} more")
    lines.append(
        f"A snapshot holds a table or a query's rows as a file, and would have none for {'it' if one else 'them'}: "
        f"a pipeline that pins {'it' if one else 'one'} would find nothing to read. Nothing was put in the store."
    )
    from chartbook._installs import install_line

    newer = f"upgrade ChartBook's (`{install_line(upgrade=True)}`)"
    if sys.version_info < (3, 11) and "uv tool" in newer:
        newer = "give ChartBook a newer Python, since DuckDB 2 needs 3.11 (`uv tool upgrade --python 3.13 chartbook-cli`)"
    lines.append(
        f"The engine's words say why. Where another program has the file open, close it and snapshot again. Where a "
        f"newer DuckDB than ChartBook's ({duckdb.__version__}) wrote the file, {newer}, or have the build "
        f"write the table as parquet too and declare that. Where the table or the query is at fault, put it right, or "
        f"take the dataframe out of chartbook.toml; then build, commit, and snapshot again."
    )
    return "\n".join(lines)


def renamed(record: dict, pipeline: str) -> dict:
    """An asset's record under another name for its pipeline.

    A snapshot names a pipeline as the pipeline names itself. A lockfile
    names it by its key in ``[dependencies]``, which may differ.
    """
    local = AssetRef.from_dict(
        {key: record["ref"][key] for key in ("kind", "name") if key in record["ref"]}
    )
    ref = local.in_pipeline(pipeline)
    return {**record, "id": str(ref), "ref": ref.to_dict(), "pipeline": pipeline}


def local_name(record: dict) -> str:
    """An asset's reference within its pipeline: ``x``, or ``chart/y``."""
    return str(AssetRef(kind=record["ref"]["kind"], name=record["ref"]["name"]))


#: How :func:`_git` begins what it says where git itself could not be run (not installed, not on the PATH): nothing
#: is known of the folder then, and what asked says that, not what git's silence would mean
_GIT_NOT_RUN = "git could not be run"


def _git(directory: Path, *arguments: str, stdin: str = "") -> str:
    """Run git in a directory and return what it printed.

    It takes no lock it does not need, so that looking at a repository
    never gets in the way of whoever is working in it.
    """
    environment = git_environment_for(directory)
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            env=environment,
            input=stdin,
        )
    except OSError as error:
        raise SnapshotError(f"{_GIT_NOT_RUN}: {error}") from None
    if result.returncode != 0:
        said = result.stderr.strip() or f"git {arguments[0]} failed"
        raise SnapshotError(said)
    return result.stdout


def _git_objects(directory: Path, names: list[str]) -> list[Optional[bytes]]:
    """What each of these git objects holds, asked for in one go; None for one git does not have by that name.

    :raises SnapshotError: If git cannot be run there, or answers otherwise than it should.
    """
    environment = git_environment_for(directory)
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), "cat-file", "--batch"], capture_output=True, env=environment,
            input="".join(f"{name}\n" for name in names).encode("utf-8", "surrogateescape"),
        )
    except OSError as error:
        raise SnapshotError(f"{_GIT_NOT_RUN}: {error}") from None
    if result.returncode != 0:
        raise SnapshotError(result.stderr.decode("utf-8", "replace").strip() or "git cat-file failed")
    printed, at, found = result.stdout, 0, []
    for _ in names:
        end = printed.find(b"\n", at)
        header = printed[at:end].rsplit(b" ", 2) if end >= 0 else []
        if len(header) >= 2 and header[-1] in (b"missing", b"ambiguous"):
            found.append(None)
            at = end + 1
            continue
        if len(header) != 3 or not header[2].isdigit() or end + 1 + int(header[2]) > len(printed):
            raise SnapshotError("git cat-file gave an answer that cannot be read")
        size = int(header[2])
        found.append(printed[end + 1:end + 1 + size])
        at = end + 1 + size + 1
    return found


def _its_line(printed: str) -> str:
    """The one line git printed, without its line end and with every other character of it: a folder's name may end in a space."""
    return printed[:-1] if printed.endswith("\n") else printed


def _name_on_disk(parent: Path, name: str, listings: dict) -> str:
    """The name the disk has for the entry of a folder that *name* opens.

    The name itself where the folder lists it. Where it does not, the
    disk took another spelling for one of its entries (another letter
    case, the other of Unicode's forms, a short name of Windows): the
    entry that is the same file is the one, and its name is the disk's.
    Nothing but the folder's listing is looked at, and its entries only
    for a name the listing does not have. A folder that cannot be listed,
    or lists no such entry, leaves the name as it came.
    """
    key = str(parent)
    if key not in listings:
        try:
            listings[key] = os.listdir(parent)
        except OSError:
            listings[key] = None
    listed = listings[key]
    if listed is None or name in listed:
        return name
    wanted = parent / name

    def folded(text: str) -> str:
        return unicodedata.normalize("NFC", text).casefold()

    # The likeliest first: the same name in another letter case, or the other of Unicode's forms
    alike = folded(name)
    for entry in sorted(listed, key=lambda entry: folded(entry) != alike):
        try:
            if os.path.samefile(parent / entry, wanted):
                return entry
        except OSError:
            continue
    return name


def _as_the_disk_names_it(path: Path, listings: dict) -> Path:
    """An absolute path with each of its parts under the name the disk has for it (:func:`_name_on_disk`).

    A disk that does not tell letter cases apart, or Unicode's two forms,
    opens ``../RATES`` for a folder it names ``rates``, and
    ``Path.resolve`` keeps the spelling that was typed (on macOS; Windows
    gives the disk's). Two spellings of one folder are then two paths,
    and one is not found under the other.

    :param listings: The folders listed so far, by their path: two paths
        that share their first parts list those once.
    """
    named = Path(path.anchor)
    for part in path.parts[1:]:
        named = named / _name_on_disk(named, part, listings)
    return named


def _not_trusted_by_git(directory: Path, said: str) -> Optional[RepositoryNotTrusted]:
    """What to raise where git refuses to read a repository that is there, because it does not trust it: the sentence, and the command in it; None for any other failure.

    Git reads no repository whose folder is another user's unless it is
    told to (``safe.directory``), and on Windows a folder on a network
    share, or on a drive letter mapped to one, is such a folder whoever
    made it. Git's own words say so: ``fatal: detected dubious ownership
    in repository at '//server/share/…'``, then the ``git config`` line
    that adds the exception. That is no folder outside any repository,
    and the person has one command to run: git's own, with the folder as
    git writes it there (``%(prefix)///server/share/…`` for a share),
    quoted for this system's shell. Without that line, the repository git
    names; without that either, the folder asked of.

    A failure is this one only by git's own sentence, or by its ``git
    config --global --add safe.directory`` line (which git writes the
    same in every language, and wrote before it had the sentence). One
    that merely has ``safe.directory`` in it, as the path of a folder of
    that name, is another failure. And the repository is named whole: git
    writes it between apostrophes, and a path may have one of its own, so
    it is taken from the command line, where git quotes it for a shell.

    :param said: What git said as it failed.
    """
    command = re.search(r"git config --global --add safe\.directory[ \t]+(\S.*)", said)
    if "detected dubious ownership" not in said and not command:
        return None
    import shlex

    from chartbook.missing import NOT_TEXT, _quoted  # which imports this module

    folder = None
    if command:
        try:
            (folder,) = shlex.split(command.group(1).strip())  # as git quotes it, for a POSIX shell
        except ValueError:
            folder = None
    found = re.search(r"detected dubious ownership in repository at '(.+)'[ \t]*$", said, re.MULTILINE)
    if folder is not None:
        # A share's is written for git's own reading there: `%(prefix)/` and then the path
        repository = folder[len("%(prefix)/"):] if folder.startswith("%(prefix)/") else folder
    else:
        repository = found.group(1) if found else str(directory)
        folder = repository
    # The word is handed to git, which is a program and no batch file: the `%` git begins a share's with is
    # text in every shell there, and the command in double quotes makes git trust the folder, by its server
    # and through a connected letter (typed on Windows 11, 2026-11-20, in cmd.exe, Windows PowerShell and Git
    # Bash; git's own line, in single quotes, is two words in cmd.exe). Where the folder's own name holds what
    # a shell would read (a `%NAME%`, a backtick), no command of ours is given: git prints its own in that
    # folder, which PowerShell and Git Bash take as it is
    if _quoted(folder, batch=False) == NOT_TEXT:
        command = ""
        to_run = (
            "run the `git config --global --add safe.directory` command that `git status` prints in that folder "
            "(in PowerShell or Git Bash: `cmd.exe` does not read its quotes)"
        )
    else:
        command = f"git config --global --add safe.directory {_quoted(folder, batch=False)}"
        to_run = f"run `{command}`"
    return RepositoryNotTrusted(
        f"git does not trust the repository that {directory} is in ({repository}): another user owns it, or it "
        f"is on a network share, and git reads no such repository until it is told to. To have git trust it, "
        f"{to_run}, and then this again",
        command,
    )


#: While :func:`code_remembered` is open: what :func:`code_of` said of each folder, an answer or an error
_remembered_code: Optional[dict] = None


@contextlib.contextmanager
def code_remembered():
    """While open, :func:`code_of` asks git of each folder once and gives the same answer after.

    For a command that only reads, such as a gc plan, where many lockfiles
    that are gone lead to the one folder above them. Nested, the outermost
    one holds what is remembered.
    """
    global _remembered_code
    if _remembered_code is not None:
        yield
        return
    _remembered_code = {}
    try:
        yield
    finally:
        _remembered_code = None


def code_of(directory: Union[str, Path]) -> Code:
    """Say where a pipeline's folder is in git, and at which commit (:func:`_code_of`); once a folder while :func:`code_remembered` is open."""
    remembered = _remembered_code
    if remembered is None:
        return _code_of(directory)
    key = Path(directory).resolve()
    if key not in remembered:
        try:
            remembered[key] = _code_of(key)
        except SnapshotError as error:
            remembered[key] = error
    answer = remembered[key]
    if isinstance(answer, SnapshotError):
        raise answer.with_traceback(None)
    return answer


def _code_of(directory: Union[str, Path]) -> Code:
    """Say where a pipeline's folder is in git, and at which commit.

    The folder is placed in its repository by the name the disk has for
    each part of its path, and so is the top git gives
    (:func:`_as_the_disk_names_it`): however the folder was spelled to get
    here, it is one place in its repository, the one a reader of the
    folder under its own name finds. Git's own word for the place
    (``--show-prefix``) is not asked: it writes a name in Unicode's
    composed form whichever the disk has.

    Each message says what is known, and no more. Git that could not be
    run says nothing of the folder. A folder that is not under the top git
    gives is said to be so; that the repository's ``core.worktree`` names
    another folder is said only where git says it is set, since a folder
    typed in another letter case under a parent that may not be listed
    ends there too.

    :raises RepositoryNotTrusted: If git does not trust the repository the
        folder is in (another user's, or on a network share): the message
        has the command that makes git trust it. A ``SnapshotError``
        with a class of its own.
    :raises NotInARepository: If the folder is not in a git repository.
        A ``SnapshotError`` with a class of its own too.
    :raises SnapshotError: If there is no such folder, git could not be
        run, the repository has no commit yet, or git gives a top the
        folder is not under.
    """
    directory = Path(directory).resolve()
    if not directory.is_dir():
        raise SnapshotError(f"there is no folder at {directory}")
    try:
        top = Path(_its_line(_git(directory, "rev-parse", "--show-toplevel"))).resolve()
    except SnapshotError as error:
        if str(error).startswith(_GIT_NOT_RUN):
            raise  # not installed, or not on the PATH: that is what is known, and it is said
        not_trusted = _not_trusted_by_git(directory, str(error))
        if not_trusted is not None:
            raise not_trusted from None
        raise NotInARepository(
            f"{directory} is not in a git repository. A snapshot is labelled "
            f"with the commit it was built from, so only a pipeline that is in "
            f"git has any"
        ) from None
    try:
        commit = _git(directory, "rev-parse", "--verify", "--quiet", "HEAD^{commit}").strip()
    except SnapshotError:
        raise NoCommitYet(f"the repository at {top} has no commit yet") from None
    listings: dict = {}
    top = _as_the_disk_names_it(top, listings)
    directory = _as_the_disk_names_it(directory, listings)
    try:
        subdirectory = directory.relative_to(top).as_posix()
    except ValueError:
        try:
            elsewhere = _its_line(_git(directory, "config", "--get", "core.worktree"))
        except SnapshotError:
            elsewhere = ""  # not set: git ends 1, and says nothing
        if elsewhere:
            raise SnapshotError(
                f"{directory} is not under {top}, which is where git says the files of its repository are: the "
                f"repository's core.worktree names another folder than its own. A snapshot records where a "
                f"pipeline is in its repository, so it is made of a folder under that one"
            ) from None
        raise SnapshotError(
            f"{directory} is not under {top}, which is the top of its repository as git gives it, so where the "
            f"folder is in its repository cannot be told"
        ) from None
    subdirectory = "" if subdirectory == "." else subdirectory
    return Code(top, commit, _as_git_names_it(top, subdirectory, commit))


def _ignores_case(top: Path) -> bool:
    """Whether git takes names that differ in letter case only for one in a repository (``core.ignorecase``), as it sets it on a disk that does."""
    try:
        return _git(top, "config", "--type=bool", "--get", "core.ignorecase").strip() == "true"
    except SnapshotError:
        return os.name == "nt"  # not set, as in a repository made on Linux: git leaves it to the disk's way


@functools.lru_cache(maxsize=256)
def _as_git_names_it(top: Path, subdirectory: str, commit: str = "HEAD") -> str:
    """A pipeline's folder in its repository as the commit's tree spells it, where the disk spells it in Unicode's other form or, where git ignores letter case, in another case.

    A disk may keep ``café`` decomposed (NFD) where the tree has it composed
    (NFC), or the other way: the one commit was two pipelines in the store,
    and the disk's spelling named no folder to git where git does not
    compose names (Linux, Windows). Each part is the tree's name that is
    the same in the other form, read with ``core.precomposeunicode`` off,
    as git on macOS otherwise gives every name composed whatever the tree
    holds; the disk's where the tree has none.

    A folder whose name changed in letter case only keeps its old name on
    such a disk, where a pull brings the change and something git ignores is
    in it, or has the new one with ``git status`` clean, where a person
    renamed it. Its snapshots were not found under the disk's name, and a
    costly output was made again. Git is asked once for a folder and a
    commit, and not at all where the disk tells letter case apart.
    """
    import unicodedata

    if not subdirectory:
        return subdirectory
    if subdirectory.isascii():
        if not os.path.exists(top / subdirectory.swapcase()):
            return subdirectory  # a disk that tells letter case apart, or a name with no letters
        with contextlib.suppress(SnapshotError):
            _git(top, "rev-parse", "--verify", "--quiet", f"{commit}:{subdirectory}")
            return subdirectory
    ignores_case = _ignores_case(top)
    spelled: list = []
    for part in subdirectory.split("/"):
        try:
            names = _git(
                top, "-c", "core.precomposeunicode=false", "ls-tree", "-z", "--name-only", f"{commit}:" + "/".join(spelled)
            ).split("\0")
        except SnapshotError:
            names = []  # not in the tree yet: the disk's, from here on
        wanted = unicodedata.normalize("NFC", part)
        found = [name for name in names if name == part] or [
            name for name in names if unicodedata.normalize("NFC", name) == wanted
        ] or [
            name for name in names if ignores_case and unicodedata.normalize("NFC", name).casefold() == wanted.casefold()
        ]
        if len(found) != 1:
            # The parts the tree has, as it spells them; the rest as the disk does
            return "/".join(spelled + subdirectory.split("/")[len(spelled):])
        spelled.append(found[0])
    return "/".join(spelled)


def uncommitted(directory: Union[str, Path], ignoring: tuple = (), only: str = ".") -> list[str]:
    """What in a pipeline's folder is not committed, as ``git status`` lists it.

    A changed file, a staged one, and a new file that git does not ignore
    all count. What git ignores does not, which is how built data stays
    out of it. Only the pipeline's own folder is looked at, so other work
    in the same repository does not hold a snapshot up. What ``chartbook
    restore`` is still writing, or left when it was killed, is no change,
    whatever ``.gitignore`` says of it (:func:`chartbook.hashing.is_arriving`):
    a ``.gitignore`` that names files (``*.bin``) and not their folder
    does not name it. Nor is what a killed write of the lockfile left
    beside it (:func:`chartbook.lock.left_by_a_write`). Nor is a file that
    git would commit as it is committed already (:func:`_differing`).

    :param ignoring: File names that do not count, wherever they are. The
        lockfile that ``chartbook run`` writes before a build is one.
    :param only: A path in the pipeline's folder to ask of alone, as git
        takes one; the whole folder by default. Git finds the file however
        the folder was spelled to get here (another letter case, another
        of Unicode's forms), and its lines are spelled as the whole
        folder's are.
    :returns: One line for each, as ``git status --porcelain`` prints it,
        with paths from the top of the repository.
    """
    from chartbook.lock import left_by_a_write

    # -z: one record per NUL, and paths as they are, not quoted and escaped
    # as they would be for a terminal. A rename or copy has the old path in
    # a record of its own, which follows.
    listing = _git(
        Path(directory).resolve(),
        "status", "--porcelain", "-z", "--untracked-files=all", "--", only,
    )
    records = listing.split("\0")
    found = []
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if len(record) < 3:
            continue
        status, path = record[:2], record[3:]
        if status[0] in "RC" and index < len(records):
            path = f"{records[index]} -> {path}"
            index += 1
        if os.path.basename(path.split(" -> ")[-1]) in ignoring:
            continue
        if status == "??" and (hashing.under_arriving(path) or left_by_a_write(path)):
            continue
        found.append(f"{status} {path}")
    if any(line[:2] == " M" for line in found):
        differing = _differing(directory, only)
        found = [line for line in found if line[:2] != " M" or differing is None or line[3:] in differing]
    return found


def _differing(directory: Union[str, Path], only: str) -> Optional[set]:
    """The files whose content git would commit otherwise than it has it, by their paths from the top of the repository; None where git does not say.

    ``git status`` lists more: a file whose size is not the one it was
    checked out with. With ``core.autocrlf``, as git is set up on Windows,
    a table is checked out with CRLF; the build writes it with LF, and
    git has it with LF, so there is nothing to commit and ``git diff``
    shows nothing, but ``git status`` lists it until it is added again.

    Asked as lines added and deleted: ``--name-only`` lists such a file
    too, unless git may refresh its index, which takes the lock that
    somebody's ``git commit`` there may need at that moment.
    """
    try:
        listing = _git(
            Path(directory).resolve(), "-c", "diff.autoRefreshIndex=false", "-c", "diff.relative=false",
            # A submodule with a file of its own that is not committed differs, as `git status` has it
            "diff", "--numstat", "-z", "--no-ext-diff", "--no-textconv", "--no-renames", "--ignore-submodules=none", "--", only,
        )
    except SnapshotError:
        return None
    return {record.split("\t", 2)[2] for record in listing.split("\0") if record.count("\t") >= 2}


def ignored_by_git(path: Union[str, Path]) -> Optional[bool]:
    """Whether git ignores a file: True for one in a repository whose rules leave it out, and that it does not track; False for one it tracks, or would.

    None where that cannot be told: no repository there, no git, or a git
    that does not answer in a moment. A caller that acts on either answer
    asks for it by name (``is True``, ``is False``).
    """
    path = Path(path)
    try:
        result = subprocess.run(
            ["git", "-C", str(path.parent), "check-ignore", "--quiet", "--", path.name],
            capture_output=True,
            env={**_git_environment(), "GIT_OPTIONAL_LOCKS": "0"},
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    # 0: ignored. 1: not ignored. Anything else is git saying it cannot tell (128: no repository)
    return {0: True, 1: False}.get(result.returncode)


def _origins_can_be_read(store, code) -> None:
    """Stop before a snapshot's record is written where the store's note of the folders this commit was taken from cannot be read.

    The note is added to once the record is there. With a folder in the
    note's place, the snapshot was made, and the command then ended on the
    system's own error for the note, as if none had been.

    :raises SnapshotError: Naming the note, with nothing written.
    """
    try:
        store.origins(code.commit, record_name(code.subdirectory))
    except OSError as error:
        raise SnapshotError(
            f"No snapshot was made: {error.filename or 'a note of the store'}, the store's note of the folders that snapshots of this "
            f"commit were made from, cannot be read ({error.strerror or error}). Move it away, and snapshot again."
        ) from None


def record_name(subdirectory: str) -> str:
    """The name a pipeline's records are kept under in a store, from its folder in its repository.

    The folder names it, with ``--`` for ``/``. A folder whose own name
    holds ``--``, has a ``-`` beside a ``/`` (``a-/b`` and ``a/-b``), or is
    ``_top``, would then be mistaken for another; such a one gets a short
    hash of itself as well, so that two pipelines never share a name here.
    """
    clean = subdirectory.strip("/")
    name = clean.replace("/", "--") or TOP
    if clean and ("--" in clean or "---" in name or name == TOP):
        name += "~" + hashlib.sha256(clean.encode("utf-8")).hexdigest()[:8]
    return name


#: How many files the snapshots remembered may list in all. A snapshot read holds an entry for every file its
#: record lists, and records differ by four orders of magnitude (one real record lists 127,676 files and
#: another 9), so what a process holds goes by the files listed and not by the number of records: about 140
#: megabytes at this bound, by a measure of 188 MB for 400,000. A process that reads every record of a store
#: (a catalog built, a ``store gc`` planned) holds no more than that until it ends, and a pipeline's whole
#: history stays remembered through one command, where it comes to less. Two records of the largest table
#: known (127,676 files each) are remembered together: the one before and the one being made are the two a
#: snapshot reads again and again.
READ_KEPT_FILES = 300_000

#: The snapshots read and remembered, the least recently read first, each by its record's file with the time
#: and size the file had then and the number of files it lists: a record is never rewritten, so one read is
#: enough while it is remembered. Together they list :data:`READ_KEPT_FILES` at most, but for one that lists
#: more alone. A record that is removed is forgotten (:func:`forget`).
_read_snapshots: collections.OrderedDict = collections.OrderedDict()


def read(path: Union[str, Path]) -> Snapshot:
    """Read one snapshot record; one that is remembered is not read again while its file is unchanged.

    A record lists every file of its snapshot, and one command asks for
    the same record many times over (each snapshot of the pipeline's
    history, each time the history is asked for): it is opened and parsed
    the first time, and the snapshot read then is handed out again for as
    long as the file has the time and the size it had. A record that
    cannot be read is not remembered: a sync may yet bring the rest of it.

    **What is remembered is bounded by what the records hold,** not by
    how many there are: the snapshots remembered list
    :data:`READ_KEPT_FILES` files at most in all (:func:`_how_many_listed`),
    and the least recently read goes first. One record that lists more
    than that is remembered alone, since it is the one being read again
    and again; the next record read puts it out.

    What is handed out is the one snapshot, to every caller: its records
    are not to be changed in place.

    :raises SnapshotError: If the file is not a record this version reads.
    """
    from chartbook.store import _record_stamp

    path = Path(path)
    key = str(path)
    stamp = _record_stamp(path)  # taken before the file is opened: one that changes meanwhile is read again next time
    known = _read_snapshots.get(key)
    if known is not None and stamp is not None and known[0] == stamp:
        _read_snapshots.move_to_end(key)
        return known[1]
    _read_snapshots.pop(key, None)  # gone, or no longer the file that was read
    from chartbook.store import record_summary

    summary = record_summary(path, stamp, snapshot=True)
    taken = _from_summary(path, summary["snapshot"], stamp) if summary is not None and isinstance(summary.get("snapshot"), dict) else None
    if taken is None:
        taken = _read(path, stamp=stamp)
    if stamp is not None:
        _read_snapshots[key] = (stamp, taken, _how_many_listed(taken))
        # Counted afresh each time one is read from the disk, which costs far more: nothing else keeps the sum
        listed = sum(files for _, _, files in _read_snapshots.values())
        while listed > READ_KEPT_FILES and len(_read_snapshots) > 1:
            listed -= _read_snapshots.popitem(last=False)[1][2]
    return taken


def _how_many_listed(taken: Snapshot) -> int:
    """How many files a snapshot's record says the store keeps for it: those of each asset, of its index and of its documents; one, for a record that lists none.

    What a snapshot read holds in memory goes by this: an entry for each
    file, with its path, its hash, its size and where it is kept.
    """
    if isinstance(taken, _SummarizedSnapshot) and taken.__dict__.get("_stored_held") is None:
        return taken.__dict__.get("_listed", 1)  # as its summary counted them, without reading them
    held = stored_parts(taken.stored if isinstance(taken.stored, dict) else {})
    return max(1, sum(len(one["files"]) for one in held if isinstance(one.get("files"), list)))


def stored_parts(stored: dict) -> list[dict]:
    """Where the store keeps each part of a snapshot read (:attr:`Snapshot.stored`): its assets', their companions', its index's and its documents'."""
    records = stored.get("records") if isinstance(stored.get("records"), dict) else {}
    companions = stored.get("companions") if isinstance(stored.get("companions"), dict) else {}
    found = [*records.values()]
    for by in companions.values():
        if isinstance(by, dict):
            found.extend(by.values())
    found += [stored.get("index"), stored.get("documents")]
    return [part for part in found if isinstance(part, dict)]


def forget(path: Union[str, Path]) -> None:
    """Forget what was read of one record (:func:`read`): its store has removed it."""
    _read_snapshots.pop(str(Path(path)), None)


#: What is said of a record that is no JSON, after its file and what is wrong with it
_OF_ONE_UNREAD = (
    "A sync that has not finished is the likeliest cause (a file there before its bytes): run this again once it has finished. "
    "If it stays unreadable, remove the file; it is the record of one snapshot. `chartbook store verify` then says what to do with its folder"
)


#: Said of a record in a folder that is not its pipeline's: mostly one that a sync gave a second name (``acme+rates (1)``)
IN_ANOTHERS_FOLDER = "and is in the folder of another"


def unread_said(unreadable: Iterable[tuple[Path, str]]) -> tuple[list[str], str]:
    """Records that cannot be read (:func:`readable_snapshots`), each on a line with why; and what to do about them, said once: empty where each line says it for itself."""
    lines, advise = [], False
    for path, why in unreadable:
        lead, end = f"Cannot read the snapshot {path}: ", f". {_OF_ONE_UNREAD}"
        if why.startswith(lead) and why.endswith(end):
            why, advise = f"{_say.near(path)}: {why[len(lead):-len(end)]}", True
        lines.append(why)
    advice = "Most likely a sync has not finished: run this again once it has. If one stays unreadable, remove its file; `chartbook store verify` then says what to do with its folder."
    return lines, advice if advise else ""


def _read(path: Path, stamp: Optional[tuple] = None) -> Snapshot:
    """Open one snapshot record and read it (:func:`read`)."""
    from chartbook.store import _PARSED_RECORD_MAX_BYTES, RECORD_KEYS, _any_length, _take_parsed_record, summarize_record, unreadable_detail

    document = _take_parsed_record(path, stamp)
    if document is None:
        try:
            # In the form Windows takes whatever its length: a record another machine wrote may be past this one's limit
            with open(_any_length(path), encoding="utf-8", opener=jsonfile.small) as f:
                document = jsonfile.record(f.read(), RECORD_KEYS)
        except (OSError, ValueError) as error:
            # Not JSON, or not readable: in a store a sync service keeps, a file
            # there before its bytes, most likely
            raise SnapshotError(f"Cannot read the snapshot {path}: {unreadable_detail(path, error)}. {_OF_ONE_UNREAD}") from None
    taken = _from_document(path, document)
    if stamp is not None and stamp[1] > _PARSED_RECORD_MAX_BYTES:
        summarize_record(path, stamp, document)  # the next read of a large record reads its summary
    return taken


def _from_document(path: Path, document: object) -> Snapshot:
    """The snapshot a record's parsed document says (:func:`_read`).

    :raises SnapshotError: If it is not a record this version reads.
    """
    try:
        if document.get("schema") not in READS:
            from chartbook.store import is_snapshot_folder

            kept = path.parent.parent  # where a store has it, that says which one it is, and the whole path is long
            which = f"Snapshot {kept.name} of {kept.parent.name.replace('+', '/')}" if is_snapshot_folder(kept.name) else f"The snapshot {path}"
            later = later_form_said(which, document.get("schema"), SCHEMA)
            if later:
                raise SnapshotError(later)
            raise ValueError(f"its schema is {document.get('schema')!r}, and this version of ChartBook reads {SCHEMA!r}")
        code = document["code"]
        # A record may come from a store anyone on a team writes; what names
        # folders and pages must be what it claims to be
        if not isinstance(code.get("commit"), str) or not _COMMIT.match(code["commit"]):
            raise ValueError("its commit is not a full commit hash")
        if not isinstance(document.get("made_at"), str) or not _MADE_AT.match(document["made_at"]):
            raise ValueError(f"its made_at, {document.get('made_at')!r}, is not a time as a snapshot writes one")
        validate_pipeline_id(document.get("root"))
        if path.name == "snapshot.json":
            # Where a store keeps it says whose it is and at what commit, and must agree
            from chartbook.store import pipeline_folder

            folder = path.parent.parent
            if folder.parent.name != pipeline_folder(document["root"]):
                raise ValueError(f"it names the pipeline {document['root']}, {IN_ANOTHERS_FOLDER}, {folder.parent.name}")
            if not folder.name.endswith("_" + code["commit"][:12]):
                raise ValueError(f"its commit, {code['commit'][:7]}, is not the one its folder, {folder.name}, is named by")
        subdirectory = code.get("subdirectory", "")
        if subdirectory and safe_relative(subdirectory) != subdirectory:
            raise ValueError(f"its subdirectory, {subdirectory!r}, is not a plain path")
        for record in document["records"]:
            why = improper_path(record)
            if why:
                raise ValueError(f"its record for {record.get('id')!r} {why}")
            why = misshapen(record) or next(
                (f"its record of {record['id']!r} has a {name} that is not an object"
                 for name in ("ref", "location") if not isinstance(record.get(name), (dict, type(None)))), None
            )
            if why:
                raise ValueError(why)
        for name in ("index", "documents"):
            if document.get(name) and not isinstance(document[name].get("content_hash"), (str, type(None))):
                raise ValueError(f"its {name} has a content_hash that is not text")
        # Where the files are is the store's to read; the records are kept as a lockfile has them
        assets, held, by_companion = {}, {}, {}
        for record in document["records"]:
            record = dict(record)
            stored = record.pop("stored", None)
            for which, part in record_companions(record):
                part = dict(part)
                if isinstance(part.get("stored"), dict):
                    by_companion.setdefault(local_name(record), {})[which] = part.pop("stored")
                else:
                    part.pop("stored", None)
                record[which] = part
            assets[local_name(record)] = record
            if isinstance(stored, dict):
                held[local_name(record)] = stored
        stored = {"records": held} if held else {}
        if by_companion:
            stored["companions"] = by_companion
        kept = {}
        for name in ("index", "documents"):
            if document.get(name):
                kept[name] = dict(document[name])
                if isinstance(kept[name].get("stored"), dict):
                    stored[name] = kept[name].pop("stored")
                else:
                    kept[name].pop("stored", None)
        return Snapshot(
            pipeline=document["root"],
            commit=code["commit"],
            subdirectory=code.get("subdirectory", ""),
            made_at=document["made_at"],
            assets=assets,
            path=path,
            built_with=dict(document.get("built_with") or {}),
            inputs=list(document.get("inputs") or []),
            labels={k: dict(v) for k, v in (document.get("labels") or {}).items()},
            tags=_tag_names(document.get("tags")),
            repository=web_link(document.get("repository")),
            first_commit=_first_commit_in(document.get("first_commit")),
            index=kept.get("index"),
            documents=kept.get("documents"),
            stored=stored,
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise SnapshotError(f"Cannot read the snapshot {path}: {error}") from None


class _SummarizedSnapshot(Snapshot):
    """A snapshot read from its record's summary in the cache (:func:`chartbook.store.record_summary`).

    Everything but where the store keeps its files is in the summary: that
    (:attr:`Snapshot.stored`, thousands of entries in a large record) is
    read from the record itself the first time it is asked.
    """

    @property
    def stored(self) -> dict:
        held = self.__dict__.get("_stored_held")
        if held is None:
            from chartbook.store import _record_stamp

            if _record_stamp(self.path) != self.__dict__.get("_stamp"):
                # What it says it holds and where those files are must come from one record
                raise SnapshotError(
                    f"The snapshot record {self.path} changed or went after it was read: read it again"
                )
            held = _read(self.path).stored
            object.__setattr__(self, "_stored_held", held)
        return held

    @stored.setter
    def stored(self, value) -> None:
        self.__dict__["_stored_held"] = value

    def __eq__(self, other: object) -> bool:
        # Equal to the snapshot read from the record itself, as two snapshots are: by the fields they are compared by
        if not isinstance(other, Snapshot):
            return NotImplemented
        return all(getattr(self, f.name) == getattr(other, f.name) for f in dataclasses.fields(Snapshot) if f.compare)

    __hash__ = None


#: What a record's summary keeps of the snapshot it is (:func:`summary_of`): every field but its path and ``stored``
_SUMMARIZED_FIELDS = (
    "pipeline", "commit", "subdirectory", "made_at", "assets", "built_with", "inputs", "labels", "tags",
    "repository", "first_commit", "index", "documents",
)


def summary_of(path: Union[str, Path], document: object) -> Optional[dict]:
    """What the summary of a large record keeps of the snapshot it is, as plain data; None for one this version does not read."""
    try:
        taken = _from_document(Path(path), document)
    except SnapshotError:
        return None
    summary = {name: getattr(taken, name) for name in _SUMMARIZED_FIELDS}
    summary["listed"] = _how_many_listed(taken)
    return summary


def _from_summary(path: Path, summary: dict, stamp: Optional[tuple] = None) -> Optional[Snapshot]:
    """The snapshot a record's summary says (:func:`summary_of`), whose ``stored`` is read when asked; None for a summary that says none."""
    try:
        taken = _SummarizedSnapshot(path=path, stored=None, **{name: summary[name] for name in _SUMMARIZED_FIELDS})
    except (KeyError, TypeError):
        return None
    object.__setattr__(taken, "_listed", summary.get("listed") if isinstance(summary.get("listed"), int) else 1)
    object.__setattr__(taken, "_stamp", stamp)
    return taken


def _first_commit_in(value: object) -> str:
    """A record's first commit, if it is a full commit hash; else an empty string."""
    return value if isinstance(value, str) and _COMMIT.match(value) else ""


def _first_commit(top: Path) -> str:
    """The first commit of a repository, back from where it is by first parents; empty in a shallow clone."""
    try:
        if _git(top, "rev-parse", "--is-shallow-repository").strip() == "true":
            return ""
        roots = _git(top, "rev-list", "--max-parents=0", "--first-parent", "HEAD").split()
    except SnapshotError:
        return ""
    return _first_commit_in(roots[-1]) if roots else ""


def identity_keys(taken: "Snapshot") -> set:
    """What names the repository a snapshot was made in: its address and its first commit, those it records."""
    keys = set()
    if repository_key(taken.repository):
        keys.add(("address", repository_key(taken.repository)))
    if taken.first_commit:
        keys.add(("first", taken.first_commit))
    return keys


def repository_groups(snapshots: list) -> tuple[list[list], list]:
    """Snapshots of one pipeline ID, grouped by the repository each was made in.

    Two snapshots are of one repository when they name one address or one
    first commit, and so on through the rest: a repository whose remote
    changed keeps its first commit, one whose history was rewritten keeps
    its address, and a clone whose remote is a path on disk keeps its
    first commit. A fork has its original's first commit and is taken as
    one repository with it, as another branch would be.

    :returns: The groups, each in the order given, and the snapshots that
        name neither (made before snapshots recorded their repository).
    """
    parent: dict = {}

    def root(key):
        while parent.setdefault(key, key) != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for taken in snapshots:
        keys = sorted(identity_keys(taken))
        for key in keys[1:]:
            parent[root(key)] = root(keys[0])
        if keys:
            root(keys[0])
    groups: dict = {}
    unnamed = []
    for taken in snapshots:
        keys = sorted(identity_keys(taken))
        if keys:
            groups.setdefault(root(keys[0]), []).append(taken)
        else:
            unnamed.append(taken)
    return list(groups.values()), unnamed


def by_repository(snapshots: list) -> list[list]:
    """Snapshots of one pipeline, a list for each repository; those that name none go with the one repository there is, if one.

    For what keeps and resolves within a repository: ``store gc``'s newest
    and labels, and the versions a label is looked up among. A snapshot
    that names no repository was made before snapshots recorded one, and
    is taken as the named repository's when there is only one.
    """
    groups, unnamed = repository_groups(snapshots)
    if len(groups) == 1:
        merged = set(map(id, groups[0] + unnamed))
        return [[taken for taken in snapshots if id(taken) in merged]]
    return groups + ([unnamed] if unnamed else [])


def claiming(snapshots: list) -> list[dict]:
    """Each repository that snapshots of one pipeline ID were made in, with the line that says which it is.

    For a message that asks which of them an ID means: a catalog's
    ``[pipelines."<id>"]`` table and a ``[dependencies]`` entry take the
    same line. A repository with an address is named by it
    (``repository = "https://…"``). One with no remote has only its first
    commit to tell it from another, so it is named by that
    (``first_commit = "<the commit, in full>"``): an amended first commit,
    a new ``git init``, or two unrelated folders of one name each make
    such a second repository.

    :returns: By newest snapshot, newest first, each
        ``{"line", "repository", "first_commit", "count", "newest"}``;
        snapshots that name no repository are in none.
    """
    listed = []
    for group in repository_groups(snapshots)[0]:
        newest = max(group, key=lambda taken: taken.made_at)
        with_address = sorted((t for t in group if repository_key(t.repository)), key=lambda t: t.made_at)
        address = with_address[-1].repository if with_address else ""
        first = newest.first_commit or next((t.first_commit for t in group if t.first_commit), "")
        listed.append({
            "line": f'repository = "{address}"' if address else f'first_commit = "{first}"',
            "repository": address, "first_commit": first, "count": len(group), "newest": newest,
            # Every address and first commit its snapshots name: what a catalog's line is held against
            "keys": set().union(*(identity_keys(taken) for taken in group)),
        })
    return sorted(listed, key=lambda one: one["newest"].made_at, reverse=True)


def repositories_under(taken: "Snapshot", store: Store, records: Optional[list] = None) -> list[dict]:
    """The repositories a pipeline's snapshots in a store were made in, with the one just made: :func:`claiming` of them.

    For ``chartbook snapshot`` to say when a second repository begins
    under an ID. A store may be a folder a sync service keeps, where each
    question to the disk is slow, and a snapshot is made to ask little of
    it. So nothing is read again: *records* are what the store read of
    this pipeline's records as the snapshot was made (:func:`to_be_kept`
    lists them to decide how it is kept), each of which says which
    repository it is of (:attr:`chartbook.store.KeptRecord.repository`).
    Where none were listed (``--complete``), the store is asked for this
    one pipeline's records, and no other's. A store of another kind than
    a folder is not asked.

    Of the one store the snapshot is written to, where the second
    repository begins: another store of the catalog is not asked, here or
    of this. ``chartbook ls`` and a catalog's build read them all, and say
    the same of an ID that two repositories claim in any of them.
    """
    from types import SimpleNamespace

    from chartbook.store import pipeline_folder

    if records is None:
        listed, folder = getattr(store, "records_in", None), getattr(store, "pipelines_path", None)
        try:
            records = listed(folder() / pipeline_folder(taken.pipeline)) if listed is not None and folder is not None else []
        except (StoreError, OSError, ValueError):
            records = []
    seen = {(taken.commit, taken.made_at): taken}
    for record in records:
        if record.readable and record.pipeline == taken.pipeline and record.made_by == "snapshot":
            seen.setdefault((record.commit, record.made_at), SimpleNamespace(
                pipeline=record.pipeline, commit=record.commit, made_at=record.made_at,
                repository=web_link(record.repository), first_commit=_first_commit_in(record.first_commit),
            ))
    return claiming(list(seen.values()))


def said_of_claiming(one: dict) -> str:
    """One repository of :func:`claiming` in a few words: how many snapshots, the newest, with its time."""
    newest = one["newest"]
    count = "1 snapshot," if one["count"] == 1 else f"{one['count']} snapshots, newest"
    return f"{count} {newest.commit[:7]}, {newest.made_at[:10]} {newest.made_at[11:16]} UTC"


def find(store: Store, commit: str, subdirectory: str = "", top: Optional[Path] = None) -> list[Snapshot]:
    """The snapshots of one pipeline at one commit, newest first.

    :param store: The store they are kept in.
    :param commit: The commit, in full.
    :param subdirectory: The pipeline's folder in its repository.
    :param top: The repository, to find those recorded with the folder in
        another letter case too, where git ignores that: a folder renamed
        in letter case only is the one it was.
    :raises SnapshotError: If one of them cannot be read.
    """
    if top is None or not subdirectory:
        found = [read(file) for file in store.snapshot_files(commit, record_name(subdirectory))]
    else:
        found = [read(file) for file in store.snapshot_files_in_any_case(commit, record_name(subdirectory))]
        if any(taken.subdirectory != subdirectory for taken in found):
            ignores_case, here = _ignores_case(top), _as_git_names_it(top, subdirectory, commit)
            found = [
                taken for taken in found if taken.subdirectory == subdirectory or (
                    ignores_case and taken.subdirectory.casefold() == subdirectory.casefold()
                    and _as_git_names_it(top, taken.subdirectory, commit) == here
                )
            ]
    return sorted(found, key=lambda s: (s.made_at, _count(s.path, s.made_at)), reverse=True)


def newest_for(
    directory: Union[str, Path], store: Optional[Store] = None
) -> tuple[Optional[Snapshot], Code]:
    """Find the newest snapshot of the pipeline in a folder.

    That is the newest snapshot at the commit the folder is on or, if that
    commit has none, at the nearest commit before it that has one. So the
    folder's owner can be several commits past the last build they
    declared ready, and a pipeline that depends on the folder still gets
    that build. A snapshot made on another branch is not found.

    Nothing in the folder is read but where it is in git.

    :param directory: The pipeline's folder.
    :param store: The store; this user's by default.
    :returns: The snapshot, or None if there is none, and where the folder
        is in git now.
    :raises SnapshotError: If the folder is not in a git repository.
    """
    store = store if store is not None else default_store()
    from chartbook.multi_store import refuse_a_missing_catalog

    refuse_a_missing_catalog(store)
    code = code_of(directory)
    commits = store.snapshot_commits()
    # A record that cannot be read is said to be, not passed over: its folder names its commit
    prefixes = store.snapshot_commit_prefixes() - {commit[:12] for commit in commits}
    if not commits and not prefixes:
        return None, code
    # Newest first, and the commit the folder is on comes first of all
    for commit in _git(code.top, "rev-list", "HEAD").split():
        if commit in commits or commit[:12] in prefixes:
            found = [t for t in find(store, commit, code.subdirectory, code.top) if not made_in_the_future(t)]
            if found:
                return found[0], code
    return None, code


def history(directory: Union[str, Path], store: Optional[Store] = None) -> list[Snapshot]:
    """Every snapshot of the pipeline in a folder, oldest first.

    At any commit the repository still has, on any branch or on none: a
    snapshot made on a branch that was never merged, or at a commit that
    was then amended away, is still something that was built. Only a
    commit git has pruned is gone, and so are its snapshots to this
    repository.

    :raises SnapshotError: If the folder is not in a git repository.
    """
    store = store if store is not None else default_store()
    code = code_of(directory)
    commits = store.snapshot_commits()
    if not commits:
        return []
    # A store holds snapshots of many repositories; these are this one's.
    # Asked of the object store, not of the branches, so a commit that was
    # amended away still counts while git keeps it.
    answers = _git(
        code.top, "cat-file", "--batch-check=%(objectname) %(objecttype)",
        stdin="".join(f"{commit}\n" for commit in sorted(commits)),
    )
    ours = {
        line.split()[0] for line in answers.splitlines() if line.endswith(" commit")
    }
    found = [taken for commit in ours for taken in find(store, commit, code.subdirectory, code.top)]
    return sorted(found, key=lambda taken: (taken.made_at, _count(taken.path, taken.made_at)))


class CannotTell(str):
    """Why the newest version of an asset cannot be told: a snapshot newer than any that can be read is in the store, and its record cannot be read; or none is found, and a store is away.

    With what a person may type about it, which `chartbook run` and
    `chartbook restore` print below it in the same words, each command on a
    line of its own.
    """

    #: Lines to type, each with the words that say what it is for: the line that makes a store's folder, say
    ways: tuple = ()
    #: The words before `chartbook run --remake`, where "which makes it again" would not be so; empty for those
    remake: str = ""

    def __new__(cls, said: str = "", ways: Optional[Iterable] = None, remake: Optional[str] = None) -> "CannotTell":
        made = super().__new__(cls, said)
        made.ways = tuple(getattr(said, "ways", ()) if ways is None else ways)
        made.remake = getattr(said, "remake", "") if remake is None else remake
        return made


#: The words before `chartbook run --remake` where a kept output is not on disk and the store cannot say whether it has it
WITHOUT_THE_STORES_ANSWER = "To build without the store's answer:"
#: The same, where a snapshot that may hold it has no record
TO_MAKE_IT_AGAIN = "To make it again, which the build does:"


def unreadable_newer(
    store: Store, pipeline_id: str, newest: Optional[Snapshot] = None, at: str = "", commits: Optional[set] = None, holding: bool = False,
    passes: bool = False, so: str = "an older one is not read in its place", quiet: bool = False, last: bool = False,
) -> str:
    """Why the newest snapshot of a pipeline that can be read may not be the newest there is; empty where it is.

    A record that is there and cannot be read (cut short, while a sync is
    still bringing it) is of a snapshot whose folder's name says when it
    was made. An older one taken in its place would be taken for the
    newest, with nothing said. Only the pipeline's own folders are looked
    in, in each store in a folder.

    So does a snapshot that has files and no record, or whose folder's name
    a sync changed (:class:`chartbook.store.WaitingSnapshot`): a sync
    brings files in any order.

    :param newest: The newest that can be read, if any can.
    :param at: The start of a commit, where only its snapshots are asked about.
    :param commits: The first 12 digits of commits, where only theirs are.
    :param holding: Asked of a snapshot that may hold an asset no readable
        one does, whichever is the newest: said in those words.
    :param passes: For a new pin and a first read, which ``lock inputs
        --update`` moves on: one that is being made now is no snapshot yet,
        and is passed over.
    :param so: What is done where the newest is not read, for the message.
    :param quiet: Do not warn of a leftover: for what moves nothing.
    :param last: No snapshot that can be read holds what is asked for, and
        nothing else is left to ask: a leftover is then not passed over.

    One in which nothing has changed for a day is a leftover, which the
    person may have no right to clear: it is passed over, and a warning
    names it. Not where *holding* is asked of one that has its record, under
    a sync's name: it is whole, and would be made again at its full cost.
    Nor where it is all there may be of the asset (*last*): its record may
    come late (a sync that waits, a maker's laptop that slept before it
    wrote it), and a costly output passed over is made again. That stops
    until the record comes, the store's owner clears the folder, or the
    person says to make it again.
    """
    from chartbook.store import OWN_DIR, RECORD_FILE, FolderStore, _is_there, snapshot_folders

    def stamp(made_at: str) -> str:
        return made_at[:10] + "T" + made_at[11:19].replace(":", "")

    after = stamp(newest.made_at) if newest is not None else ""
    # A folder's name says when to the second, and a quick machine makes two snapshots in one: another folder of the
    # newest's own second may be the later of the two, so it is asked about too. Only the newest's own is not
    own_folder = newest.path.parent.parent.name if newest is not None and newest.path is not None else ""
    # One dated after now is never the newest, read or not
    until = stamp((datetime.now(timezone.utc) + timedelta(seconds=FUTURE_SLACK_SECONDS)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    store = vars(store).get("_store", store)  # what a pin wraps the store in, until its lockfile is written

    def wanted(name: str) -> bool:
        commit = name.rpartition("_")[2]
        return after <= name[:17] <= until and name != own_folder and commit.startswith(at[:12]) and (commits is None or commit in commits)

    folder = pipeline_folder(pipeline_id)
    stores = [one for one in (store.in_order() if hasattr(store, "in_order") else [store]) if isinstance(one, FolderStore)]
    which, so = ("a", "may hold it") if holding else ("the newest", so)
    left = []
    for one in stores:
        try:
            folders = snapshot_folders(Path(one.root), [tree.name for tree in one._trees()], folder, wanted)
        except (StoreError, OSError, ValueError):
            continue  # one that is away, or of no layout this reads, is said by what reads its records
        others = []
        for found, own in folders:
            record = found / OWN_DIR / RECORD_FILE
            if found != own or not _is_there(record):
                others.append((found, own))
                continue
            try:
                read(record)
            except (SnapshotError, OSError, ValueError) as error:
                if "\nUpgrade: " in str(error):  # of a later ChartBook: whole as it is, and what to type is alone on its line
                    from chartbook.utils import and_also

                    return and_also(error, "It may be the one asked for" if holding else so[:1].upper() + so[1:])
                return (
                    f"{which} snapshot of {pipeline_id} in the store, {own.name}, cannot be read "
                    f"({' '.join(str(error).split()).rstrip('.')}), and {so}. If a sync is still bringing it, "
                    f"wait for it to finish; if it is damaged, `chartbook store verify` says more"
                )
        for waiting in one.waiting_among(others) if others else ():
            if _recorded_in(stores, waiting) or (passes and waiting.made_now):
                continue
            if waiting.made_now or not waiting.left or (holding and waiting.recorded) or last:
                said = f"{which} snapshot of {pipeline_id} in the store {waiting.why}, and {so}: {waiting.folder}. {one.until_it_is_read(waiting)}"
                return CannotTell(said, remake=TO_MAKE_IT_AGAIN) if last else said
            left.append(f"a snapshot of {pipeline_id} in the store {waiting.why}, and is passed over: {waiting.folder}. {one.until_it_is_read(waiting)}.")
    for said in left if not quiet else ():
        import warnings

        warnings.warn(said, stacklevel=1)  # from one line, so that it is said once however often it is asked
    return ""


def _recorded_in(stores: Iterable[Store], waiting) -> bool:
    """Whether one of several stores can read a snapshot that another has with no record (a :class:`chartbook.store.WaitingSnapshot`)."""
    from chartbook.store import INCREMENTS_DIR, OWN_DIR, RECORD_FILE, SNAPSHOTS_DIR, _is_there

    below = Path(waiting.own.parent.name, waiting.own.name, OWN_DIR, RECORD_FILE)
    return any(_is_there(Path(one.root) / top / below) for one in stores for top in (SNAPSHOTS_DIR, INCREMENTS_DIR))


def not_read_yet(store: Store) -> list[tuple[Path, str]]:
    """The snapshots that have files in a store and are not read (:class:`chartbook.store.WaitingSnapshot`), as :func:`readable_snapshots` gives the records that cannot be read: where the record would be, and why.

    Asked after it: they are told by what it passed over.
    """
    from chartbook.multi_store import why_not_looked_at
    from chartbook.store import OWN_DIR, RECORD_FILE, FolderStore

    several = hasattr(store, "in_order")
    stores = [one for one in (store.in_order() if several else [store]) if isinstance(one, FolderStore)]
    found = []
    for one in stores:
        try:
            found += [
                (waiting.own / OWN_DIR / RECORD_FILE, f"{waiting.folder} {waiting.why}. {one.until_it_is_read(waiting)}.")
                for waiting in one.awaiting() if not _recorded_in(stores, waiting)
            ]
        except (StoreError, OSError):
            if not several or not why_not_looked_at(one):
                raise
            # One of several that is away: said by what read the records, and the others are listed
    return found


def versions_of(
    directory: Union[str, Path], name: str, store: Optional[Store] = None
) -> list[tuple[str, Snapshot]]:
    """The versions of one asset: each content it has had in a snapshot.

    A version is made by the first snapshot that holds those bytes. Making
    a snapshot again with the same bytes makes no new version.

    :param directory: The pipeline's folder.
    :param name: The asset's reference within the pipeline, ``model/x``.
    :returns: Each content hash with the first snapshot that held it,
        oldest first.
    """
    seen: dict[str, Snapshot] = {}
    for taken in history(directory, store):
        content_hash = (taken.assets.get(name) or {}).get("content_hash")
        if content_hash and content_hash not in seen:
            seen[content_hash] = taken
    return list(seen.items())


#: How many digits of a content hash name a version, unless more are needed.
#: Twelve, as Docker shows an image and the Linux kernel asks for a commit:
#: a label in a committed file should go on naming one version for years.
#: Among 10,000 versions of one model, two share twelve digits about once in
#: five million; with git's seven it would be nearer one in six.
VERSION_DIGITS = 12


def version_name(content_hash: str, among: Optional[list[str]] = None) -> str:
    """The name of a version: the start of its content hash, as git names a commit.

    ``sha256:7f3a9c2e41b0…`` is ``7f3a9c2e41b0``. It is the same on every machine and
    every branch, since it is worked out from the bytes and nothing else.

    :param among: The other versions of the same asset. If two would share
        a name, both get as many more digits as tells them apart.
    """
    digits = content_hash.split(":", 1)[-1]
    others = [h.split(":", 1)[-1] for h in (among or []) if h != content_hash]
    length = VERSION_DIGITS
    while length < len(digits) and any(o.startswith(digits[:length]) for o in others):
        length += 1
    return digits[:length]


#: A full commit hash, as a record must name one.
_COMMIT = re.compile(r"^[0-9a-f]{40}\Z")
#: When a snapshot was made, as :func:`_now` writes it (a test may leave out the fraction).
_MADE_AT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?Z\Z")  # \Z, not $, which lets a last newline through


def all_snapshots(store: Store) -> list[Snapshot]:
    """Every snapshot in a store, oldest first.

    :raises SnapshotError: If a record cannot be read. Nothing should be
        removed from a store that cannot say what it is keeping.
    """
    found = [read(file) for file in store.all_snapshot_files()]
    return sorted(found, key=lambda taken: (taken.made_at, _count(taken.path, taken.made_at)))


def is_at(path: Union[str, Path], commit: str) -> bool:
    """Whether a record's file is of a snapshot at *commit*, by where it is: in a folder named ``<time>_<first 12 of the commit>``.

    For a record that cannot be read, which says nothing of itself.
    """
    path = Path(path)
    if path.name == "snapshot.json":
        return path.parent.parent.name.endswith("_" + commit[:12])
    return commit in str(path)  # a store of ChartBook 0.2: under the full commit


def readable_snapshots(store: Store) -> tuple[list[Snapshot], list[tuple[Path, str]]]:
    """Every snapshot in a store that can be read, oldest first, and each record that cannot, with why.

    For what only shows the store, a catalog's versions: one record a newer
    ChartBook wrote, or one written to mislead, leaves the rest shown.
    What removes anything uses :func:`all_snapshots`, which refuses instead.
    """
    found, unreadable = [], []
    for file in store.all_snapshot_files():
        try:
            found.append(read(file))
        except SnapshotError as error:
            unreadable.append((Path(file), str(error)))
    found.sort(key=lambda taken: (taken.made_at, _count(taken.path, taken.made_at)))
    return found, unreadable


def newest_unreadable(found: Iterable[Snapshot], unreadable: Iterable[tuple[Path, str]]) -> list[tuple[Path, str]]:
    """Of the records that cannot be read, those newer than every one of the pipeline's that can: what a list of the newest leaves out.

    Told by their folders, ``<pipeline>/<time>_<commit>/_chartbook/snapshot.json``, whose names sort by time. A pipeline
    may have snapshots in several stores.
    """
    newest: dict = {}
    for taken in found:
        made, pipeline = Path(taken.path).parts[-3:-2], Path(taken.path).parts[-4:-3]
        newest[pipeline] = max(newest.get(pipeline, ()), made)
    return [(path, why) for path, why in unreadable if path.parts[-3:-2] >= newest.get(path.parts[-4:-3], ())]


def all_hashes(store: Store) -> set[str]:
    """Every object any snapshot in a store names."""
    kept: set[str] = set()
    for taken in all_snapshots(store):
        kept |= taken.hashes()
    return kept


def origins(store: Store, taken: Snapshot) -> list[Path]:
    """The repository folders a pipeline's snapshots were made from."""
    noted = store.origins(taken.commit, record_name(taken.subdirectory))
    # Only an absolute folder is a place to look; anything else noted says nothing
    return [Path(line) for line in noted if os.path.isabs(line)]


def _first_holding(directory: Path, name: str, content_hash: str, store: Store) -> Optional[dict]:
    """The record of an asset in the first snapshot of this pipeline that held these bytes."""
    try:
        for held, taken in versions_of(directory, name, store):
            if held == content_hash:
                return taken.assets.get(name)
    except SnapshotError:
        return None
    return None


def training_inputs(directory: Path, raw: dict, assets: dict) -> dict[str, dict[str, str]]:
    """For each model with ``depends_on`` (or legacy ``trained_on``), the content hash of each input now.

    A local input's hash is the one this snapshot records for it (of any asset kind);
    another pipeline's is the one the folder's lockfile pins, under the ID the
    lockfile uses (the dependency's key). An input that is not built, not
    pinned, or not a reference that parses is left out; ``chartbook run --check``
    reports those.

    :returns: By the model's reference, ``{input_id: content_hash}``.
    """
    from chartbook.lock import LOCK_FILE, LockError, read_lock
    from chartbook.manifest import validate_dependencies
    from chartbook.resolve import locate_pipeline, parse_declared_ref

    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    if not models:
        return {}
    try:
        dependencies = validate_dependencies(raw.get("dependencies") or {}, directory)
    except ValueError:
        dependencies = {}
    try:
        locked = read_lock(directory / LOCK_FILE)
    except LockError:
        locked = None
    found: dict[str, dict[str, str]] = {}
    for name, entry in models.items():
        if not isinstance(entry, dict):
            continue
        references = entry.get("depends_on") if isinstance(entry.get("depends_on"), list) else entry.get("trained_on")
        if not isinstance(references, list):
            continue
        from_legacy = not isinstance(entry.get("depends_on"), list)
        inputs: dict[str, str] = {}
        for text in references:
            try:
                ref = parse_declared_ref(
                    text,
                    kind="dataframe" if from_legacy else None,
                    require_kind=False,
                )
            except ValueError:
                continue
            if ref.is_local:
                key = str(ref)
                content_hash = (assets.get(key) or {}).get("content_hash")
            else:
                try:
                    location = locate_pipeline(ref.pipeline_id, dependencies=dependencies)
                except (KeyError, ValueError):
                    continue
                resolved_ref = ref.in_pipeline(location.id)
                key = str(resolved_ref)
                locked_assets = locked.assets if locked else {}
                rec = locked_assets.get(key) or locked_assets.get(resolved_ref.explicit_str()) or {}
                content_hash = rec.get("content_hash")
            if content_hash:
                inputs[key] = content_hash
        if inputs:
            found[f"model/{name}"] = inputs
    return found


def labels_of(raw: dict) -> dict[str, dict[str, str]]:
    """The labels a manifest's ``[models.x.aliases]`` give, and what they name.

    :returns: For each model's reference, each label and the start of the
        hash it names. Only what a label may say counts: twelve or more hex
        digits; anything shorter would keep every snapshot for ever.
    """
    pointed: dict[str, dict[str, str]] = {}
    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    for name, entry in models.items():
        aliases = entry.get("aliases") if isinstance(entry, dict) else None
        if not isinstance(aliases, dict):
            continue
        for label, version in aliases.items():
            # Only a label a reference can carry, and one that does not read
            # as a version; `chartbook run --check` refuses the rest, and a snapshot
            # must not hand a dependant a name its lockfile cannot hold
            if not LABEL_PATTERN.match(label) or _HEX_START.match(label):
                continue
            if isinstance(version, str) and VERSION_PATTERN.match(version):
                pointed.setdefault(f"model/{name}", {})[label] = version.split(":", 1)[-1]
    return pointed


def keeps_of(raw: dict) -> set[str]:
    """The assets a manifest marks ``keep = true``, by their reference within the pipeline.

    Every version of such an asset is kept in the store
    (``docs_src/design/keep.md``): ``store gc`` keeps, for each distinct
    version of its bytes, the newest snapshot holding it. Only ``true``
    counts; the manifest loader refuses any other value.

    :returns: ``{"embeddings", "model/forecaster"}``.
    """
    return _marked(raw, "keep")


def kept_from_what_moved(raw: dict, moved: set) -> list[tuple[str, list[str]]]:
    """The kept assets that did not change while something they are made from did: ``[("bootstrap", ["monthly"])]``.

    A build tool does not make a kept output again while its file is
    there, whatever became of its inputs. It may be right as it is, and
    only a person can say, so it is said and refused by nothing.

    :param moved: What changed, by reference within the pipeline (``{"monthly", "model/m"}``).
    """
    found = []
    for name in sorted(keeps_of(raw) - moved):
        ref = parse_asset_ref(name)
        entry = (raw.get(KIND_TABLES[ref.kind]) or {}).get(ref.name) or {}
        made_from = set()
        for written in entry.get("depends_on") if isinstance(entry.get("depends_on"), list) else ():
            try:
                source = parse_asset_ref(str(written).strip())
            except ValueError:
                continue
            if source.is_local:
                made_from.add(str(AssetRef(kind=source.kind, name=source.name)))
        if made_from & moved:
            found.append((name, sorted(made_from & moved)))
    return found


def kept_said(sources: list) -> str:
    """What is said of a kept asset beside what it is made from, which changed (:func:`kept_from_what_moved`)."""
    return (
        f"kept as it was, while {' and '.join(sources)}, which it is made from, changed. "
        f"If it is to change too, delete its file and run `chartbook run --remake`"
    )


def locks_of(raw: dict) -> set[str]:
    """The assets a manifest marks ``lock = true``, by their reference within the pipeline.

    A pipeline that depends on this one pins such an asset in its lockfile
    whatever its kind (:func:`chartbook.lock.in_lockfile`): a chart, a
    notebook, a note or a plain file is otherwise left out, since every
    build draws it anew (``docs_src/design/pins-and-rebuilds.md``). Only
    ``true`` counts; the manifest loader refuses any other value.

    :returns: ``{"file/parameters"}``.
    """
    return _marked(raw, "lock")


def _marked(raw: dict, key: str) -> set[str]:
    """The assets whose entry in a manifest says ``<key> = true``, by their reference within the pipeline."""
    marked: set[str] = set()
    for kind in RESOLVABLE_KINDS:
        entries = raw.get(KIND_TABLES[kind])
        if not isinstance(entries, dict):
            continue
        for name, entry in entries.items():
            if isinstance(entry, dict) and entry.get(key) is True:
                try:
                    marked.add(str(AssetRef(kind=kind, name=name)))
                except ValueError:
                    continue  # a key that is not an address has no reference
    return marked


#: What a label may be called: what a reference carries after ``@``, and
#: not something that reads as the start of a version's hash.
LABEL_PATTERN = re.compile(r"^[A-Za-z0-9._-]+\Z")
_HEX_START = re.compile(r"^[0-9a-f]{4,64}\Z")  # as `validate_aliases` reads "looks like a version"


def labels_skipped(raw: dict) -> list[tuple[str, str]]:
    """The labels of a manifest that :func:`labels_of` leaves out, for the owner to hear of."""
    recorded = labels_of(raw)
    skipped = []
    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    for name, entry in sorted(models.items()):
        aliases = entry.get("aliases") if isinstance(entry, dict) else None
        if not isinstance(aliases, dict):
            continue
        for label in sorted(aliases):
            if label not in recorded.get(f"model/{name}", {}):
                skipped.append((f"model/{name}", label))
    return skipped


def versions_of_pipeline(
    store: Store, pipeline: str, subdirectory: str, name: str, found: Optional[list] = None
) -> list[tuple[str, "Snapshot"]]:
    """The versions of one asset of a pipeline, from the store alone.

    What :func:`versions_of` answers from a folder's repository, this
    answers from the snapshots a store holds of the pipeline, by the name
    the pipeline gives itself. For a pipeline that depends on another: it
    never reads the other's folder.

    :param found: The store's snapshots, read already; read from the
        store when not given.
    :returns: Each content hash with the first snapshot that held it,
        oldest first.
    """
    seen: dict[str, Snapshot] = {}
    for taken in found if found is not None else all_snapshots(store):
        if taken.pipeline != pipeline or taken.subdirectory != subdirectory:
            continue
        content_hash = (taken.assets.get(name) or {}).get("content_hash")
        if content_hash and content_hash not in seen:
            seen[content_hash] = taken
    return list(seen.items())


def label_records(
    newest: "Snapshot", key: str, store: Store, found: Optional[list] = None
) -> tuple[dict[str, dict], list[tuple[str, str, str]]]:
    """The lockfile records for the labels a snapshot carries, resolved to bytes.

    Each label of each model becomes a record of its own, ``key:model/x@champion``,
    with the content hash of the version the label names, so that a
    pipeline that depends on this one gets the labelled version through
    its lockfile and the store, as it gets anything else, and a build
    stays repeatable until ``chartbook lock inputs --update`` moves the label.

    :param newest: The snapshot being pinned from, whose ``labels`` say
        what the owner's manifest said when it was made.
    :param key: The dependency's key in ``[dependencies]``.
    :param found: The store's snapshots, read already (see
        :func:`versions_of_pipeline`).
    :returns: The records, by ID; and the labels that could not be
        resolved, as ``(model, label, start, why)``: no snapshot of the
        pipeline in the store names such a version, two versions share
        the start, or the version is named and its bytes are not there.
    """
    records: dict[str, dict] = {}
    unresolved: list[tuple[str, str, str, str]] = []
    where = f"{newest.pipeline!r}" + (f" at {newest.subdirectory}" if newest.subdirectory else "")
    if newest.labels:
        # The versions of the repository it was made in: another that gives
        # itself the same ID cannot make one of its labels ambiguous. A
        # record that cannot be read is no version of it.
        if found is None:
            found, _ = readable_snapshots(store)
        of_it = [taken for taken in found if taken.pipeline == newest.pipeline and taken.subdirectory == newest.subdirectory]
        named, unnamed = repository_groups(of_it + [newest])
        if identity_keys(newest):
            found = next(group for group in named if any(t is newest for t in group)) + unnamed
        else:
            found = (named[0] if len(named) == 1 else []) + unnamed
    for name, labels in sorted(newest.labels.items()):
        versions = None
        for label, start in sorted(labels.items()):
            if versions is None:
                versions = versions_of_pipeline(store, newest.pipeline, newest.subdirectory, name, found)
            named = [
                (content_hash, taken)
                for content_hash, taken in versions
                if content_hash.split(":", 1)[-1].startswith(start)
            ]
            if not named:
                why = f"no snapshot of {where} in the store names such a version"
            elif len(named) > 1:
                why = f"{len(named)} versions share that start"
            elif not store.has(named[0][0], newest.pipeline):
                why = "a snapshot names it, and its bytes are not in the store"
            else:
                why = ""
            if why:
                unresolved.append((name, label, start, why))
                continue
            content_hash, taken = named[0]
            # What the version was trained on is the owner's record, keyed in
            # the owner's names; a dependant's lockfile does not carry it
            record = {k: v for k, v in renamed(taken.assets[name], key).items() if k not in ("trained_on", "keep")}
            ref = AssetRef.from_dict(record["ref"])
            ref = dataclasses.replace(ref, rev=label)
            records[str(ref)] = {**record, "id": str(ref), "ref": ref.to_dict(), "label": label}
    return records, unresolved


def _labels_in(store: Store, group: list[Snapshot], newest: Optional[Snapshot]) -> dict[str, set[str]]:
    """The labels of each model of one pipeline: as its manifest has them
    now, and as its snapshots recorded them.

    The manifest is read from each folder the pipeline's snapshots were
    made from. A folder that is gone, or whose manifest cannot be read,
    says nothing; and that is the case for every snapshot made on another
    machine, in a store a team shares, and for one made in a checkout that
    was thrown away. So the newest snapshot's own record of the labels its
    manifest had when it was made counts too: the newest only, so that a
    label the owner has since taken away releases its version once a
    snapshot follows. A label given after the newest snapshot is known
    only where the folder is.

    :returns: For each model's reference, the starts of the hashes its
        labels point at.
    """
    pointed: dict[str, set[str]] = {}
    seen: set[Path] = set()
    for name, labels in (newest.labels if newest is not None else {}).items():
        pointed.setdefault(name, set()).update(labels.values())
    for taken in group:
        for top in origins(store, taken):
            directory = top / taken.subdirectory if taken.subdirectory else top
            if directory in seen:
                continue
            seen.add(directory)
            try:
                raw, _ = read_merged_manifest(directory)
            except (OSError, ValueError):
                continue
            for name, labels in labels_of(raw).items():
                pointed.setdefault(name, set()).update(labels.values())
    return pointed


class _Mark(str):
    """The branch whose mark keeps an asset's versions; empty where the manifest in the folder says it, or the snapshot that speaks for the asset."""

    #: The commits whose snapshots it keeps the versions of; None for every version there is
    commits: Optional[frozenset] = None

    @classmethod
    def of(cls, branch: str, commits: Iterable[str]) -> "_Mark":
        mark = cls(branch)
        mark.commits = frozenset(commits)
        return mark


def _marks_joined(one: Mapping, other: Mapping) -> dict:
    """Two tables of marks as one: a mark that keeps every version before one that keeps those of some commits, and two of those as one for the commits of both."""
    joined = dict(one)
    for name, mark in other.items():
        held = joined.get(name)
        if held is None:
            joined[name] = mark
        elif getattr(held, "commits", None) is not None:
            theirs = getattr(mark, "commits", None)
            joined[name] = mark if theirs is None else _Mark.of(held, held.commits | theirs)
    return joined


def _keeps_in(store: Store, group: list[Snapshot], newest: Optional[Snapshot]) -> dict[str, str]:
    """The assets of one pipeline marked ``keep = true``: in its manifest now, and as its newest snapshot recorded.

    Read as :func:`_labels_in` reads labels: from each folder the snapshots
    were made from, and from the snapshots' records, so that a mark
    given on another machine counts here, and a mark the owner has taken
    out releases its versions once a snapshot follows.

    Of an asset the newest snapshot does not have, the last that has it
    speaks. It was renamed (its capitals, even) or taken out of the
    manifest, and neither says that its versions, which cost something to
    make, may go: with the newest alone asked, a rename let every one go.
    The entry put back without the mark, and a snapshot of it, says so.

    Nor does the newest snapshot speak for a branch that gave the mark and
    is not merged into its own: ``main`` took nothing out, and the versions a
    branch paid for went as soon as ``main`` had a newer snapshot
    (:func:`_marked_on_a_branch`).

    Nor for a branch that its own history has: an experiment that comes
    after ``main`` takes the mark out and makes the newest snapshot, and
    ``main`` still has the mark. The versions that such a branch's snapshots
    made stay while the branch is there (:func:`_marked_at_an_end`).

    :returns: The assets' references within the pipeline, each with the branch whose snapshot has the mark, where only that
        says it (a :class:`_Mark` where it keeps the versions of some commits only).
    """
    marked: dict[str, str] = {}
    ever: set = set()
    if newest is not None:
        last: dict[str, bool] = {}
        for taken in group:
            if taken is newest or (taken.made_at <= newest.made_at and not made_in_the_future(taken)):
                last.update((local_name(record), record.get("keep") is True) for record in taken.assets.values())
        last.update((local_name(record), record.get("keep") is True) for record in newest.assets.values())
        marked.update((name, "") for name, kept in last.items() if kept)
        ever = {local_name(record) for taken in group for record in taken.assets.values() if record.get("keep") is True}
        if ever - set(marked):
            marked.update(_marked_on_a_branch(store, group, newest, ever - set(marked)))
    seen: set[Path] = set()
    for taken in group:
        for top in origins(store, taken):
            directory = top / taken.subdirectory if taken.subdirectory else top
            if directory in seen:
                continue
            seen.add(directory)
            try:
                raw, _ = read_merged_manifest(directory)
            except (OSError, ValueError):
                continue
            marked.update((name, "") for name in keeps_of(raw))
    if ever - set(marked):
        marked.update(_marked_at_an_end(store, group, ever - set(marked)))
    return marked


def _marked_at_an_end(store: Store, group: list[Snapshot], names: set[str]) -> dict[str, _Mark]:
    """Of assets that a snapshot of a pipeline marked ``keep = true`` and that nothing else marks now, those that the ``chartbook.toml`` at the end of a branch marks, each with that branch and the commits it has.

    A branch says what its versions cost in its own manifest, while it is
    there: here or on a remote, merged into the newest snapshot's commit or
    not. So a branch that comes after it, takes the mark out and makes the
    newest snapshot lets go its own versions and not that branch's. Only the
    versions of the snapshots made at that branch's commits stay: a branch
    that was merged long ago and left behind does not keep what was built
    since the mark was taken out. Asked of the repositories the snapshots
    were made from, with three questions each however many branches there are.
    """
    found: dict[str, _Mark] = {}
    for top in sorted({top for taken in group for top in origins(store, taken)}):
        try:
            refs = _git(top, "for-each-ref", "--format=%(objectname) %(refname:lstrip=2)", "refs/heads", "refs/remotes").splitlines()
            tips = dict(reversed([one.split(" ", 1) for one in refs if not one.endswith("/HEAD")]))  # of two at one commit, the one that is here
            marking = _marks_at_ends(top, group, tips)
            ends = sorted({commit for name in names for commit, _ in marking.get(name, ())})
            reached = [line.split() for line in _git(top, "rev-list", "--parents", *ends, "--").splitlines()] if ends else []
        except SnapshotError:
            continue
        parents = {commit: before for commit, *before in reached}
        for name in names:
            has: set = set()
            todo = [commit for commit, _ in marking.get(name, ())]
            while todo:
                commit = todo.pop()
                if commit not in has:
                    has.add(commit)
                    todo += parents.get(commit, [])
            if has:
                found[name] = _Mark.of(marking[name][0][1], has | getattr(found.get(name), "commits", frozenset()))
    return found


def _marked_on_a_branch(store: Store, group: list[Snapshot], newest: Snapshot, names: set[str]) -> dict[str, str]:
    """Of assets that the newest snapshot of a pipeline does not mark ``keep = true``, those that a branch it is not on does, each with that branch.

    A snapshot with the mark counts where a branch has its commit and the
    newest snapshot's history does not: a merged one was taken out since. No
    later snapshot on the way to the end of that branch may be without the
    mark. Where git does not have the newest snapshot's commit (it is not
    fetched yet), every marked one on a branch counts: a version kept too
    long costs less than one let go. Asked of the repositories the snapshots
    were made from, as :func:`_pinnable` asks, with the same few questions
    however many branches there are.
    """
    marks: dict[str, dict[str, bool]] = {name: {} for name in names}
    for taken in group:
        for record in taken.assets.values():
            if local_name(record) in names:
                marks[local_name(record)][taken.commit] = record.get("keep") is True
    before: dict[Path, set] = {}
    for top in {top for taken in group for top in origins(store, taken)}:
        try:
            before[top] = set(_git(top, "rev-list", newest.commit, "--").split())
        except SnapshotError:
            before[top] = set()
    merged = set().union(*before.values())
    found: dict[str, str] = {}
    for top, known in before.items():
        starts = {name: [commit for commit, kept in marks[name].items() if kept and commit not in merged] for name in names - set(found)}
        if not any(starts.values()):
            break
        try:
            refs = _git(top, "for-each-ref", "--format=%(objectname) %(refname:lstrip=2)", "refs/heads", "refs/remotes").splitlines()
            listed = _git(top, "rev-list", "--parents", "--branches", "--remotes", *([f"^{newest.commit}"] if known else []), "--").splitlines()
        except SnapshotError:
            continue
        tips = dict(reversed([one.split(" ", 1) for one in refs if not one.endswith("/HEAD")]))  # of two at one commit, the one that is here
        after: dict[str, list] = {}  # by commit, those that come next; and of those listed alone
        unmerged = set()
        for commit, *parents in map(str.split, listed):
            after.setdefault(commit, [])
            unmerged.add(commit)
            for parent in parents:
                after.setdefault(parent, []).append(commit)
        for name, commits in starts.items():
            todo = [commit for commit in commits if commit in after]
            seen = set(todo)
            while todo:
                commit = todo.pop()
                if commit in tips:
                    found[name] = tips[commit]
                    break
                further = [one for one in after[commit] if one not in seen and marks[name].get(one) is not False]
                seen.update(further)
                todo += further
        # A branch that was rebased, or whose commit was amended, has the commit of its snapshot no more, and still says
        # what its versions cost: in its own chartbook.toml, which went with it
        lost = {name for name, commits in starts.items() if name not in found and any(commit not in after for commit in commits)}
        for name, branch in (_marked_at_a_tip(top, group, tips, unmerged, lost) if lost else {}).items():
            found.setdefault(name, branch)
    return found


def _marked_at_a_tip(top: Path, group: list[Snapshot], tips: dict, unmerged: set, names: set[str]) -> dict[str, str]:
    """Of these assets, those that the ``chartbook.toml`` at the end of a branch marks ``keep = true``, each with that branch: of the branches that the newest snapshot's history does not have (*unmerged*, their commits)."""
    try:
        marking = _marks_at_ends(top, group, {commit: branch for commit, branch in tips.items() if commit in unmerged})
    except SnapshotError:
        return {}
    return {name: ends[0][1] for name, ends in marking.items() if name in names}


def _marks_at_ends(top: Path, group: list[Snapshot], tips: dict) -> dict[str, list]:
    """The assets that the ``chartbook.toml`` at the end of a branch marks ``keep = true``, each with those ends, a commit and its branch: of *tips*, the branches by their last commit.

    :raises SnapshotError: If git cannot say.
    """
    from chartbook import tomlfile

    subdirectories = list(dict.fromkeys(taken.subdirectory for taken in reversed(group)))
    asked = [(commit, branch, subdirectory) for commit, branch in tips.items() for subdirectory in subdirectories]
    texts = _git_objects(top, [f"{commit}:{f'{subdirectory}/' if subdirectory else ''}{MANIFEST_NAME}" for commit, _, subdirectory in asked]) if asked else []
    found: dict[str, list] = {}
    for (commit, branch, _), text in zip(asked, texts):
        try:
            raw = tomlfile.loads(text.decode("utf-8")) if text is not None else {}
        except (ValueError, UnicodeDecodeError):
            continue
        for name in keeps_of(raw) if isinstance(raw, dict) else ():
            found.setdefault(name, []).append((commit, branch))
    return found


def _pinnable(store: Store, group: list[Snapshot], now: Optional[datetime] = None) -> set[Path]:
    """The snapshots of one pipeline that a branch or a tag can pin from.

    ``pin`` takes the newest snapshot at the nearest commit, at or before
    the one a folder is on, that has one. So for each branch and tag of
    each repository the snapshots were made from, the first of its
    commits, walking back, that has a snapshot is pinnable, and the newest
    snapshot there is the one. A repository that is gone says nothing: of
    a commit whose every such folder is gone, the git tags its snapshots
    recorded are taken as they were.

    :param now: The time the plan is made at.
    :returns: The records' paths.
    """
    at_commit: dict[str, list[Snapshot]] = {}
    for taken in group:
        # As pin finds the newest: never one dated after now
        if not made_in_the_future(taken, now):
            at_commit.setdefault(taken.commit, []).append(taken)
    keep: set[Path] = set()
    seen: dict[Path, bool] = {}  # each folder asked, and whether it is a repository still
    for taken in group:
        made_from = origins(store, taken)
        for top in made_from:
            if top in seen:
                continue
            try:
                tips = _git(top, "for-each-ref", "--format=%(objectname)", "refs/heads", "refs/tags")
            except SnapshotError:
                seen[top] = False
                continue
            seen[top] = True
            for tip in set(tips.split()):
                try:
                    walk = _git(top, "rev-list", tip)
                except SnapshotError:
                    continue
                for commit in walk.split():
                    if commit in at_commit:
                        keep.add(at_commit[commit][-1].path)
                        break
    for commit, there in at_commit.items():
        # Moved, or cloned again elsewhere: no folder noted can say which tags there are, and a snapshot says those its
        # commit had, so the one of the draft that was sent out is not let go because a folder has another name
        if any(taken.tags for taken in there) and not any(seen.get(top) for taken in there for top in origins(store, taken)):
            keep.add(there[-1].path)
    return keep


def not_pushed(folder: Union[str, Path], commit: str) -> bool:
    """Whether a commit is on no branch of a remote, as the last push or fetch left them; False where there is no remote, or git cannot tell."""
    try:
        if _git(folder, "for-each-ref", "--count=1", "--contains", commit, "refs/remotes").strip():
            return False
        return bool(_git(folder, "remote").strip())
    except SnapshotError:
        return False


def push_words(folder: Union[str, Path]) -> list:
    """What follows ``git push`` for the branch checked out: nothing where it has a place to go, and where to for a branch never pushed, which git refuses without."""
    try:
        branch = _git(folder, "symbolic-ref", "--short", "HEAD").strip()
        if _git(folder, "for-each-ref", "--format=%(upstream)", f"refs/heads/{branch}").strip():
            return []
        remotes = _git(folder, "remote").split()
    except SnapshotError:  # on no branch: git says what there is to do
        return []
    to = "origin" if "origin" in remotes else remotes[0] if len(remotes) == 1 else None
    return ["-u", to, branch] if to else []


def _made_at(taken: Snapshot) -> datetime:
    return datetime.fromisoformat(taken.made_at.rstrip("Z")).replace(tzinfo=timezone.utc)


#: How far ahead of this machine's clock a snapshot's time may be and still
#: count as made: two machines' clocks differ a little, and no more
FUTURE_SLACK_SECONDS = 600


def builds_at(found: list, pipeline: Optional[str], commit: str, named: Optional[str] = None, now: Optional[datetime] = None) -> list:
    """The snapshots that hold a dependency as it was pinned at one commit, for what its lockfile does not: the one its entry names first, then the others of that pipeline at that commit, newest first.

    One definition, for a read of an asset the lockfile does not hold, for
    the checks that say whether such a read will work, and for ``store
    gc``, which keeps them.

    :param found: The store's snapshots that owners made
        (:func:`readable_snapshots`): one a pin made from a clone is no
        build of the pipeline's owner.
    :param pipeline: The pipeline the pins came from, by its own ID. With
        none, nothing is taken: another pipeline's snapshot of the same
        commit (a repository of several) is not this one's.
    :param named: When the snapshot the entry names was made. That one is
        the pin itself, and is taken whatever its date; any other dated
        after now is not, so that a record written to win is never the
        newest.
    """
    if not isinstance(pipeline, str) or not pipeline or not isinstance(commit, str) or not commit:
        return []
    at = [taken for taken in found if taken.commit == commit and taken.pipeline == pipeline]
    exact = [taken for taken in at if isinstance(named, str) and taken.same_moment(commit, named)]
    others = [taken for taken in at if not any(taken is one for one in exact) and not made_in_the_future(taken, now)]
    return exact + sorted(others, key=lambda taken: (taken.made_at, _count(taken.path, taken.made_at)), reverse=True)


def made_in_the_future(taken: Snapshot, now: Optional[datetime] = None) -> bool:
    """Whether a snapshot says it was made later than now: a clock far ahead, or a record written to win.

    Such a snapshot is never taken as the newest, which would let it stay
    the newest, and so be pinned and kept, for as long as its date says.
    """
    now = now if now is not None else datetime.now(timezone.utc)
    try:
        return (_made_at(taken) - now).total_seconds() > FUTURE_SLACK_SECONDS
    except ValueError:
        return True


def _ahead(taken: Snapshot, now: datetime) -> float:
    """How many seconds after *now* a snapshot is dated; endless for a date that is no date."""
    try:
        return (_made_at(taken) - now).total_seconds()
    except ValueError:
        return float("inf")


@dataclass(frozen=True)
class KeptVersion:
    """One version of an asset marked ``keep = true``, and the snapshot that keeps it.

    Attributes:
        pipeline: The pipeline's ID.
        name: The asset's reference within it (``embeddings``, ``model/x``).
        content_hash: The version: the hash of its bytes.
        size_bytes: Its size, as the record has it; 0 if the record does not say.
        snapshot: The newest snapshot of the pipeline holding it, which is kept.
        gone: Whether the pipeline's newest snapshot has no asset of this
            name: it was renamed, or taken out of the manifest.
    """

    pipeline: str
    name: str
    content_hash: str
    size_bytes: int
    snapshot: Snapshot
    gone: bool = False


#: Why ``store gc`` keeps a snapshot that a project uses: every such reason begins with :data:`USED_AS`
USED_AS = "a project uses"
USED = f"{USED_AS} it"


@dataclass
class SnapshotPlan:
    """Which snapshots a store keeps and which it may let go of.

    Attributes:
        keep: Each snapshot that is kept, with why.
        remove: Each snapshot that may be removed, with why it may.
        kept_versions: Each version of an asset marked ``keep = true``
            (:class:`KeptVersion`), for the bill: what the marks keep.
    """

    keep: list[tuple[Snapshot, str]] = field(default_factory=list)
    remove: list[tuple[Snapshot, str]] = field(default_factory=list)
    kept_versions: list[KeptVersion] = field(default_factory=list)

    def kept_hashes(self) -> set[str]:
        """The objects the kept snapshots name."""
        hashes: set[str] = set()
        for taken, _ in self.keep:
            hashes |= taken.hashes()
        return hashes


def plan_removals(
    store: Store,
    pinned: set[tuple[str, str]],
    hashes_noted: set[str] = frozenset(),
    keep_days: float = KEEP_DAYS,
    now: Optional[datetime] = None,
    keep_lineage: bool = False,
    aggressive: bool = False,
    labelled: Iterable[tuple[str, str, str, str]] = (),
    elsewhere: Iterable[Snapshot] = (),
    held_elsewhere: Optional[Callable[[set], set]] = None,
    others: Iterable[Store] = (),
) -> SnapshotPlan:
    """Say which snapshots may be removed. Nothing is removed.

    A snapshot is kept if, in this order:

    1. a project uses it: a note names it by its commit and time;
    2. a project uses a model version by its label
       (``rates:model/m@champion``), and this is the newest snapshot of that
       pipeline holding the version (*labelled*): a label resolves to a
       version an older snapshot holds, which the pinned moment alone
       would not keep, and a dependant's next snapshot needs it;
    2b. a project uses a snapshot of its commit that this store does not
       have, and this one stands in (where another of the catalog's
       stores has it, only the newest of that commit does); or a note from before notes named
       their snapshots names an object it is the newest to hold;
    3. it is the newest snapshot of its pipeline, or the newest that a
       branch or a tag of the repository it came from can pin from;
    4. a label points at a model version it holds: in the pipeline's
       manifest, read from the folder the snapshots were made from, or as
       recorded in the newest snapshot of the pipeline (:func:`labels_of`),
       here and in each of the catalog's other stores (*others*);
    4b. it is the newest snapshot holding a version of an asset the manifest
       marks ``keep = true`` (:func:`keeps_of`, read as labels are: from the
       folder, or from the newest snapshot's records, in *others* too): every version of such
       an asset is kept, with *aggressive* or without, since the mark is a
       cost and not a name (``docs_src/design/keep.md``); each is in
       :attr:`SnapshotPlan.kept_versions`;
    5. it was made in the last *keep_days* days, or is dated after now,
       whatever *keep_days* is and however far after: the clock that made
       it is ahead, or this computer's is behind, and then the real newest
       is dated after now too;
    6. with *keep_lineage*: a snapshot kept for any of these reasons was
       made from it, or from a label pointing into it, and so on up, so
       that a kept snapshot's lineage stays whole (:func:`_keep_lineage`).
       Without it, which is the default, a store keeps what work needs now
       and lets old lineage go; ``chartbook lineage`` then says a snapshot
       upstream is not in the store.

    With *aggressive*, names keep nothing: 3 is only the newest of the
    pipeline, never the newest a branch or tag can pin from, and 4 is not
    asked at all, so a tagged version, or a labelled model version, goes
    once nothing else keeps it.

    Otherwise it may be removed. What it names and nothing else names is
    then removed with it, by :func:`chartbook.lock.plan_gc`.

    :param pinned: The ``(commit, made_at)`` pairs that notes name.
    :param hashes_noted: The objects named by notes that name no snapshots.
    :param labelled: The model versions projects pin by label, each
        ``(commit, made_at, name, content_hash)`` as
        :meth:`chartbook.lock.Lock.labelled` gives them. The version is
        looked for among the snapshots of the pipeline the moment names;
        among every pipeline's where the moment names none the store has.
    :param elsewhere: With *keep_lineage*, the snapshots of the catalog's
        other stores, whose lineage is kept too.
    :param held_elsewhere: Asked, of ``(commit, made_at)`` pairs this store
        does not have, which the catalog's other stores do.
    :param others: The catalog's other stores: a pipeline whose newest
        snapshot is in one of them has its labels and marks there.
    :raises SnapshotError: If a record cannot be read.
    """
    now = now if now is not None else datetime.now(timezone.utc)
    plan = SnapshotPlan()
    groups: dict[tuple[str, str], list[Snapshot]] = {}
    for taken in all_snapshots(store):
        groups.setdefault((taken.pipeline, taken.subdirectory), []).append(taken)
    planned = []
    in_others: dict[tuple[str, str], list[tuple[Store, list[Snapshot]]]] = {}
    for other in others:
        of_other: dict[tuple[str, str], list[Snapshot]] = {}
        for taken in _readable_of(other, {pipeline for pipeline, _ in groups}):
            if (taken.pipeline, taken.subdirectory) in groups and not made_in_the_future(taken, now):
                of_other.setdefault((taken.pipeline, taken.subdirectory), []).append(taken)
        for key, theirs in of_other.items():
            in_others.setdefault(key, []).append((other, theirs))
    for key, whole in groups.items():
        # Within one repository: another that gives itself the same ID takes
        # nothing from this one's keep. A snapshot that names no repository,
        # with more than one repository claiming the ID, may be any one's:
        # what any of their labels points at in it is kept.
        named, unnamed = repository_groups(whole)
        parts = by_repository(whole) if len(named) <= 1 else named + ([unnamed] if unnamed else [])
        of_whole = []
        for part in parts:
            # Not one dated after now: it would stay "the newest" while the
            # real newest went unkept
            present = [taken for taken in part if not made_in_the_future(taken, now)]
            newest = present[-1] if present else None
            labels = {} if aggressive else _labels_in(store, part, newest)
            marks = _keeps_in(store, part, newest)
            for other, theirs in in_others.get(key, ()):
                for group in _of_the_same_repository(part, theirs):
                    if newest is not None and group[-1].made_at <= newest.made_at:
                        continue  # a mark or a label taken out since is not one
                    # Added to those here, not in their place: the newer may be of a fork, which has none of them
                    marks = _marks_joined(marks, _keeps_in(other, group, group[-1]))
                    for name, starts in ({} if aggressive else _labels_in(other, group, group[-1])).items():
                        labels.setdefault(name, set()).update(starts)
            of_whole.append([part, newest, labels, set() if aggressive else _pinnable(store, part, now), marks])
        if len(named) > 1 and unnamed:
            for _, _, labels, _, marks in of_whole[:-1]:
                for name, starts in labels.items():
                    of_whole[-1][2].setdefault(name, set()).update(starts)
                of_whole[-1][4] = _marks_joined(of_whole[-1][4], marks)
        planned.extend(of_whole)
    # A note that names no snapshots (from before notes recorded them) keeps,
    # of the snapshots holding each object it names, the newest: an object
    # that never changes would otherwise keep every snapshot there is
    every = sorted((taken for group, _, _, _, _ in planned for taken in group), key=lambda t: (t.made_at, _count(t.path, t.made_at)))

    def newest_holding(hashes: set) -> set:
        # In each pipeline: a note names bytes and not whose they are, and a read of a pipeline's asset
        # is handed that pipeline's own newest holder, never another pipeline's copy of the same bytes
        holder: dict = {}
        for taken in every:
            for content_hash in taken.hashes() & hashes:
                holder[(taken.pipeline, content_hash)] = taken
        return {id(taken) for taken in holder.values()}

    by_noted = newest_holding(set(hashes_noted))
    # A project may pin a snapshot this store does not have: its author's,
    # where each person builds the other pipeline themselves. What is read
    # of it is then read from the snapshots here of that commit: the newest
    # that holds what is asked for, which need not be the newest of them
    # (builds_at). They stand in, each of them, and are kept as the named one would be
    here = {(taken.commit, taken.made_at) for taken in every}
    absent = {moment for moment in set(pinned) if moment not in here}
    nowhere = absent - (held_elsewhere(absent) if absent and held_elsewhere is not None else set())
    standing = [taken for taken in every if taken.commit in {commit for commit, _ in absent} and not made_in_the_future(taken, now)]
    by_standing = {id(taken) for taken in standing if taken.commit in {commit for commit, _ in nowhere}}
    # Where another store has the one that is named, a read has no need of these. One stays, should that store let it go
    by_standing |= {id(taken) for taken in {(taken.pipeline, taken.subdirectory, taken.commit): taken for taken in standing}.values()}
    by_label = _holding_labelled(every, labelled)
    # An asset marked `keep = true` keeps every version of its bytes: for
    # each, the newest snapshot of the pipeline holding it, as a label keeps
    # the version it points at. Whatever else keeps that snapshot, the
    # version is on the bill
    by_keep: dict[int, str] = {}
    for group, newest, _, _, marks in planned:
        if not marks:
            continue
        there = {local_name(record) for record in newest.assets.values()} if newest is not None else set()
        holders: dict[tuple[str, str], Snapshot] = {}
        # Not one dated after now where another holds the version: a record
        # written to win would otherwise be the holder for ever, and the
        # genuine holder let go. One dated a little ahead (a clock ahead,
        # within KEEP_DAYS) that alone holds a version is its holder, and on
        # the bill; one further ahead is taken as made by no one
        ordered = sorted(group, key=lambda t: (t.made_at, _count(t.path, t.made_at)))
        ahead = [t for t in ordered if made_in_the_future(t, now) and _ahead(t, now) <= KEEP_DAYS * 86400]
        for taken in ahead + [t for t in ordered if not made_in_the_future(t, now)]:
            for name, mark in marks.items():
                content_hash = (taken.assets.get(name) or {}).get("content_hash")
                of_some = getattr(mark, "commits", None)  # a branch's mark alone: the versions its own snapshots made
                if content_hash and (of_some is None or taken.commit in of_some):
                    holders[(name, content_hash)] = taken
        for (name, content_hash), taken in sorted(holders.items(), key=lambda item: (item[0][0], item[1].made_at, item[0][1])):
            why = f"it holds a version of {name}, which is kept (`keep = true` in its chartbook.toml)"
            if marks[name]:
                why = f"it holds a version of {name}, which is kept (`keep = true` in its chartbook.toml on the branch {marks[name]})"
            by_keep.setdefault(id(taken), why)
            record = taken.assets.get(name) or {}
            size = record.get("size_bytes")
            plan.kept_versions.append(KeptVersion(taken.pipeline, name, content_hash, size if isinstance(size, int) else 0, taken, gone=name not in there))
            # A structured table's display file and preview are kept as drawn from each version of its data: the
            # newest drawing, in the snapshot that holds that version. A display redrawn over the same data (a PDF's
            # creation date, an HTML file's random ids) is not a version of its own, or every build would be kept
            for which, part in record_companions(record):
                if isinstance(part.get("content_hash"), str):
                    part_size = part.get("size_bytes")
                    plan.kept_versions.append(
                        KeptVersion(taken.pipeline, f"{name}#{which}", part["content_hash"], part_size if isinstance(part_size, int) else 0, taken, gone=name not in there)
                    )
    for group, newest, labels, pinnable, _ in planned:
        for taken in group:
            if (taken.commit, taken.made_at) in pinned:
                why = USED
            elif id(taken) in by_label:
                why = f"{USED_AS} a labelled version in it"
            elif id(taken) in by_standing:
                why = f"{USED_AS} a snapshot of its commit that this store does not have, and it stands in"
            elif id(taken) in by_noted:
                why = f"{USED_AS} what it holds"
            elif taken is newest:
                why = "it is the newest of its pipeline"
            elif id(taken) in by_keep:
                why = by_keep[id(taken)]
            elif taken.path in pinnable:
                why = "it is the newest a branch or tag can pin from"
            elif any(
                (record.get("content_hash") or "").split(":", 1)[-1].startswith(start)
                for name, starts in labels.items()
                for record in [taken.assets.get(name) or {}]
                for start in starts
            ):
                why = "a label points at a version in it"
            elif made_in_the_future(taken, now) and _ahead(taken, now) > KEEP_DAYS * 86400:
                why = f"it is dated more than {KEEP_DAYS:g} days after now, so a clock is wrong: this computer's, or the one that made it"
            elif made_in_the_future(taken, now):
                # A clock behind the one that made it: kept as a new snapshot is, for a window of its own, since a
                # --keep-days shorter than two clocks differ would remove what was made a moment ago
                why = f"it is dated after now, by less than {KEEP_DAYS:g} days"
            elif (now - _made_at(taken)).total_seconds() < keep_days * 86400:
                why = f"it was made in the last {keep_days:g} days"
            else:
                plan.remove.append(
                    (taken, f"no project uses it, it is not the newest, and it is older than {keep_days:g} days")
                )
                continue
            plan.keep.append((taken, why))
    # What keeps a repository's snapshots one, and with --keep-lineage what
    # those were made from, until neither keeps more
    while True:
        kept = len(plan.keep)
        if keep_lineage:
            _keep_lineage(plan, groups, elsewhere)
        _keep_repositories_whole(plan, groups, now)
        if len(plan.keep) == kept:
            return plan


def _readable_of(store: Store, pipelines: set) -> list[Snapshot]:
    """A store's snapshots of some pipelines, oldest first, but for any that cannot be read: another person's store with one stops nothing in yours."""
    if hasattr(store, "records"):
        paths = [record.path for record in store.records() if record.readable and record.made_by == "snapshot" and record.pipeline in pipelines]
    else:
        paths = store.all_snapshot_files()
    found = []
    for path in paths:
        with contextlib.suppress(SnapshotError, OSError):
            found.append(read(path))
    return sorted(found, key=lambda taken: (taken.made_at, _count(taken.path, taken.made_at)))


def _of_the_same_repository(part: list, theirs: list) -> list[list]:
    """Of another store's snapshots of a pipeline ID, those of the repository *part* was made in, a list for each group; and where either names no repository, those too, since they may be."""
    keys = set().union(*(identity_keys(taken) for taken in part))
    return [
        group for group in by_repository(theirs)
        for of_group in [set().union(*(identity_keys(taken) for taken in group))]
        if not keys or not of_group or keys & of_group
    ]


def _holding_labelled(every: list, labelled: Iterable[tuple]) -> set[int]:
    """The snapshots that keep the versions projects pin by label: for each, the newest holding it.

    *every* is every snapshot in the store, oldest first. A version is
    looked for among the snapshots of the pipeline (and folder in its
    repository) that the pinned moment names, as a dependant's lineage check
    does (:func:`lineage_gaps`); where the store has no snapshot at that
    moment, or the pin names none, among them all. The newest holding it is
    kept, as the newest holding an old note's object is: one is enough, and
    an object that never changes would otherwise keep every snapshot.
    """
    kept: set[int] = set()
    if not labelled:
        return kept
    at_moment: dict[tuple[str, str], set] = {}
    for taken in every:
        at_moment.setdefault((taken.commit, taken.made_at), set()).add((taken.pipeline, taken.subdirectory))
    for commit, made_at, name, content_hash in sorted(labelled):
        of_pipeline = at_moment.get((commit, made_at))
        # The newest holder in each pipeline it may be of: a read is handed that pipeline's own, never another's
        holders: dict = {}
        for taken in every:
            if of_pipeline and (taken.pipeline, taken.subdirectory) not in of_pipeline:
                continue
            if taken.content().get(name) == content_hash:
                holders[(taken.pipeline, taken.subdirectory)] = taken
        for holder in holders.values():
            kept.add(id(holder))
    return kept


def _keep_repositories_whole(plan: SnapshotPlan, groups: dict, now: datetime) -> None:
    """Keep, of what the plan would remove, what tells which repository the kept snapshots are of.

    Snapshots of an ID are one repository by a shared address or first
    commit (:func:`repository_groups`), and only a snapshot that names both
    says that an address and a first commit go together. So, for each
    repository, of the snapshots that name both (the newest of each address
    and first commit, one dated a little ahead only where no other names
    them):

    - all of them, where removing them would leave the kept snapshots
      looking like two repositories;
    - for each first commit a kept snapshot names with no address (a clone
      whose remote is a path), those that name it with an address, so that
      a dependency that names any of those addresses still takes that
      snapshot;
    - all of them, where a snapshot kept of the one repository there is
      names no repository (made by a ChartBook from before), since its pin
      may know only one of the repository's keys; or, if none names both
      and nothing else of the repository is kept, the newest that names it.

    An address or first commit that no kept snapshot needs keeps nothing.
    """
    kept = {taken.path for taken, _ in plan.keep}
    removable = {taken.path: taken for taken, _ in plan.remove}
    rescued: dict = {}

    def keep(taken, why: str) -> None:
        if taken.path in removable and taken.path not in rescued:
            rescued[taken.path] = (taken, why)

    for whole in groups.values():
        named, unnamed = repository_groups(whole)
        for group in named:
            held = [taken for taken in group if taken.path in kept]
            holders: dict = {}
            for taken in group:
                if taken.repository and taken.first_commit:
                    pair = (repository_key(taken.repository), taken.first_commit)
                    if not made_in_the_future(taken, now) or pair not in holders:
                        holders[pair] = taken
            if len(repository_groups(held)[0]) > 1:
                for taken in holders.values():
                    keep(taken, "it names its repository's address and first commit together, which joins its snapshots")
            # Every address a kept clone's first commit goes with: a
            # dependency may name any one of them (a fork, a moved repository)
            for first in {taken.first_commit for taken in held if not taken.repository and taken.first_commit}:
                for (_, commit), taken in holders.items():
                    if commit == first:
                        keep(taken, "it names the address of a kept snapshot's first commit")
            if len(named) == 1 and any(taken.path in kept for taken in unnamed):
                # A kept snapshot that names no repository may have been
                # pinned when only one of its keys was known: keep them all
                for taken in holders.values():
                    keep(taken, "it is the newest that names its repository")
                if not held and not holders:
                    present = [taken for taken in group if not made_in_the_future(taken, now)] or group
                    keep(present[-1], "it is the newest that names its repository")
    if rescued:
        plan.remove = [(taken, why) for taken, why in plan.remove if taken.path not in rescued]
        plan.keep.extend(rescued.values())


def _keep_lineage(plan: SnapshotPlan, groups: dict, elsewhere: Iterable[Snapshot] = ()) -> None:
    """Keep what a kept snapshot's lineage needs, as far up as it goes.

    A snapshot records the snapshots it was made from (``inputs``), and
    ``chartbook lineage`` walks to them and checks them by hash. So each of
    those is kept too, and what it was made from, and so on. What a kept
    snapshot was made from includes the versions the labels of each of its
    inputs named, since a pin of a snapshot pins its labels: the snapshots
    holding those versions are kept as well. A label on a snapshot no kept
    snapshot was made from keeps nothing beyond the newest snapshot's, as
    before, so taking a label away still releases its version.

    :param elsewhere: The snapshots of the catalog's other stores: what one
        of them was made from is kept too.
    """
    removable = {id(taken): (taken, why) for taken, why in plan.remove}
    by_moment: dict[tuple[str, str], list] = {}
    for group in groups.values():
        for taken in group:
            by_moment.setdefault((taken.commit, taken.made_at), []).append(taken)
    def holding_labelled(upstream) -> list:
        """The snapshots of its pipeline holding the versions a snapshot's labels name."""
        found = []
        labels = upstream.labels if isinstance(upstream.labels, dict) else {}
        for name, named in labels.items():
            for start in (named.values() if isinstance(named, dict) else []):
                start = str(start).split(":", 1)[-1]
                if len(start) < 12:
                    continue
                for other in groups.get((upstream.pipeline, upstream.subdirectory), []):
                    held = (other.assets.get(name) or {}).get("content_hash")
                    if isinstance(held, str) and held.split(":", 1)[-1].startswith(start):
                        found.append(other)
        return found

    queue = [taken for taken, _ in plan.keep] + list(elsewhere)
    while queue and removable:
        taken = queue.pop()
        rescued = []
        for entry in taken.inputs if isinstance(taken.inputs, list) else []:
            location = entry.get("location") if isinstance(entry, dict) else None
            if isinstance(location, dict) and isinstance(location.get("commit"), str) and isinstance(entry.get("snapshot"), str):
                # The snapshot its pin named, and the build of yours that stood in for it where that was not here
                stood = entry.get("stood_in") if isinstance(entry.get("stood_in"), str) else None
                for upstream in by_moment.get((location["commit"], entry["snapshot"]), []) + by_moment.get((location["commit"], stood), []):
                    rescued.append((upstream, "a snapshot that is kept was made from it"))
                    # What was pinned from it held its labels' versions too
                    for holder in holding_labelled(upstream):
                        rescued.append((holder, "a snapshot that is kept was made from a label pointing at a version in it"))
        for upstream, why in rescued:
            if id(upstream) in removable:
                del removable[id(upstream)]
                plan.keep.append((upstream, why))
                queue.append(upstream)
    plan.remove = [(taken, why) for taken, why in plan.remove if id(taken) in removable]


def remove(store: Store, taken: Snapshot) -> bool:
    """Remove one snapshot's record. Its objects are the store's to clear.

    :returns: True if the record was there.
    """
    if taken.path is None:
        return False
    return store.remove_snapshot(taken.path)


def _count(path: Path, made_at: Optional[str] = None) -> int:
    """Which of the snapshots made at one instant a file is: 1, unless numbered.

    A store names a snapshot's folder by the second, and gives a second
    snapshot of the same second the next one's name: its folder's name
    orders them.

    :param made_at: When the snapshot was made, as its record says, where
        whoever asks has the snapshot in hand: the record is then not
        opened for it. It lists every file of the snapshot, and this is
        asked of each snapshot each time some are put in order.
    """
    if path.name == "snapshot.json":
        from chartbook.store import is_snapshot_folder

        folder = path.parent.parent.name
        try:
            made = made_at if made_at is not None else jsonfile.loads(jsonfile.read_text(path)).get("made_at", "")
            later = datetime.strptime(folder[:18], "%Y-%m-%dT%H%M%SZ") - datetime.strptime(made[:19], "%Y-%m-%dT%H:%M:%S")
        except (OSError, ValueError, AttributeError, TypeError):
            return 1
        return 1 + int(later.total_seconds()) if is_snapshot_folder(folder) else 1
    _, _, number = path.stem.partition("-")
    return int(number) if number.isdigit() else 1


def _now() -> str:
    """The time, in UTC, to the microsecond.

    It is that fine because the time is part of what names a snapshot: a lockfile
    says which one it pinned by its commit and its time, and two made at
    one commit must not look like the same one.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _write(snapshot: Snapshot, store: Store) -> Path:
    """Write a snapshot's record, whole or not at all, and return its file."""
    stamp = snapshot.made_at.replace("-", "").replace(":", "")
    return store.write_snapshot(
        snapshot.commit, record_name(snapshot.subdirectory), stamp, snapshot.to_document()
    )


def gaps_said(gaps: list, directory: Union[str, Path]) -> str:
    """The gaps between a pipeline's pins and its full lineage, a line each, and the command that says what to do about them."""
    from chartbook.run import in_its_folder

    wide = _say.columns(err=True)
    shown = "\n".join(_say.first("  " + _say.folded(gap, wide and wide - 4).replace("\n", "\n    ") for gap in gaps))
    return f"{shown}\nTo see what to do about {'it' if len(gaps) == 1 else 'them'}:\n  chartbook lock inputs --check{in_its_folder(directory)}"


def lineage_gaps(directory: Union[str, Path], store: Optional[Store] = None, displays: Optional[list] = None) -> list[str]:
    """What stands between a pipeline's pins and its full lineage, one line each with what to run; empty if nothing.

    A snapshot records what its pipeline was pinned to (``inputs``: each
    dependency's commit and the hash over its pins), and the assets it holds
    were made from those bytes. So first the check ``chartbook lock inputs --check``
    makes (:func:`chartbook.lock.verify`): a lockfile, every dependency in
    it, pinned from where the manifest says, its bytes in the store. Then,
    for a ``path`` dependency something was pinned from: that its pin names
    a snapshot, by its commit and time, that the store has that snapshot
    and it holds each asset pinned from it under its name at its hash, and
    that each label pinned names a version some snapshot of the pipeline
    holds; so that a lockfile changed by hand, or brought from another
    store, is caught. (A ``git`` dependency is pinned from its clone, not a
    snapshot, and its hashes are checked only to be in the store.) Where
    the store does not have the snapshot a pin names, one of yours of that
    commit that holds every pin of it stands in, by the same bytes or by
    the same rows (:mod:`chartbook.standins`): what was read was read from it.

    Nothing that could not have been read is a gap: an asset the other
    pipeline had not built when it was pinned, and a dependency of which
    nothing is pinned (it declares nothing, or has no snapshot yet). Reads
    that do not go through the lockfile (a load through a catalog, a model
    version named by its hash) are not seen here.

    Where the store has the snapshot a pin names, what the lockfile
    records of each dataframe's rows must be what that snapshot records:
    a build of someone else's is told to hold the pinned rows by them, so
    a lockfile whose rows were changed by hand, or merged from two, would
    pass here and fail for everyone who builds the other pipeline.

    Nor is a pinned table's display file that the store cannot give, while
    it has the table's data: only a read of that file needs it.

    :param displays: A list to add those display files to, each a
        :class:`chartbook.lock.FrozenProblem`: what is said, and stops no
        snapshot (:attr:`chartbook.lock.FrozenReport.without_displays`).
    :raises LockError: If the lockfile is there and cannot be read.
    :raises ValueError: If the manifest's ``[dependencies]`` is malformed.
    """
    return _lineage_of_pins(directory, store, displays)[0]


def _lineage_of_pins(directory: Union[str, Path], store: Optional[Store] = None, displays: Optional[list] = None) -> tuple[list[str], dict]:
    """The gaps in a pipeline's lineage (:func:`lineage_gaps`); and, for each dependency whose pinned snapshot the store does not have, the snapshot of yours that stands in for it, by the dependency's key."""
    from chartbook import rowhash, standins
    from chartbook.lock import LOCK_FILE, _read_pipeline, names_a_snapshot, pinned_pipeline, read_lock, verify
    from chartbook.store import where_said

    directory = Path(directory)
    store = store if store is not None else default_store()
    checked = verify(directory, store, after_a_merge=False)  # what is only said of a merge is no gap
    locked = read_lock(directory / LOCK_FILE)
    gaps, said, stood_in = [], set(), {}
    if displays is not None:
        displays += checked.without_displays
    for problem in checked.stops:
        if problem.kind in ("not_built", "nothing_pinned"):
            continue
        once = checked.not_in_store.get(problem.dependency) if problem.kind == "not_in_store" else None
        if once:
            # Pins the store does not have, with no build of yours to stand in: one gap for the dependency
            if problem.dependency not in said:
                said.add(problem.dependency)
                gaps.append(f"{problem.dependency}: {once[0]}.")
            continue
        if problem.kind == "differs":
            said.add(problem.dependency)  # a build of yours that does not match the pin: said here, whole
        gaps.append(
            f"{problem.asset or problem.dependency or LOCK_FILE}: "
            + "; ".join(line.strip() for line in problem.message.splitlines())
        )
    if locked is None:
        return gaps, stood_in
    # The folder of each dependency named by its path, which says whose snapshots its pins came from
    folders = {key: declared.get("_resolved_path") for key, declared in _read_pipeline(directory.resolve())[1].items()}
    found = unreadable = None
    for entry in locked.dependencies:
        key = entry.get("id")
        location = entry.get("location") or {}
        hashed = {
            asset_id: record for asset_id, record in locked.assets_of(key).items() if record.get("content_hash")
        }
        if location.get("kind") not in ("path", "store") or entry.get("mode") == "results":
            continue
        if not hashed:
            if names_a_snapshot(entry):
                # Pinned by its entry alone: where the store does not have the snapshot
                # it names, what is read of it is read from your newest build of that commit
                if found is None:
                    found, unreadable = readable_snapshots(store)
                yours = standins.candidates(entry, found, folders.get(key))
                if yours:
                    stood_in[key] = yours[0]
            continue
        commit, made_at = location.get("commit"), entry.get("snapshot")
        if not (commit and made_at):
            gaps.append(
                f"{key}: its pin names no snapshot, so nothing says which commit its bytes "
                f"came from. `chartbook lock inputs --update {key}` pins its newest snapshot "
                f"(its owner makes one with `chartbook snapshot`)."
            )
            continue
        if found is None:
            found, unreadable = readable_snapshots(store)
        plain = {a: r for a, r in hashed.items() if not (r.get("ref") or {}).get("rev")}
        labels = {a: r for a, r in hashed.items() if (r.get("ref") or {}).get("rev")}
        # The snapshot the lockfile names: at that moment, and holding each
        # asset pinned from it under its own name at its own hash
        dep_pipeline = pinned_pipeline(entry, folders.get(key))
        at_moment = [
            t for t in found
            if t.same_moment(commit, made_at) and (dep_pipeline is None or t.pipeline == dep_pipeline)
        ]
        held = [t for t in at_moment if all(t.content().get(local_name(r)) == r["content_hash"] for r in plain.values())]
        if not at_moment:
            # A snapshot of yours of that commit that meets every pin of it, by
            # the same file or by the same rows, stands in for the one named: the
            # same question `chartbook lock inputs --check` asks, with the same answer
            stood = standins.find(entry, locked.assets_of(key), store, found, folders.get(key))
            if stood.stands_in:
                stood_in[key] = stood.snapshot
                continue
            why = next((reason for path, reason in unreadable if is_at(path, commit)), None)
            if key in said and not why:
                continue  # its pins are not in the store, which is why its snapshot is not: said above, with what to do
            unread = ": a record at that commit cannot be read" if why else ""
            gaps.append(
                f"{key}: the lockfile pins its snapshot at {commit[:7]}, made {_say.when(made_at)}, which is not "
                f"{where_said(store)}{unread}, so nothing says what it was made from. "
                f"`chartbook lock inputs --update {key}` pins one the store has."
            )
            continue
        if not held:
            before = len(gaps)
            for asset_id, record in sorted(plain.items()):
                if not any(t.content().get(local_name(record)) == record["content_hash"] for t in at_moment):
                    gaps.append(
                        f"{asset_id}: is pinned at {record['content_hash'][:19]}…, which its snapshot at "
                        f"{commit[:7]} does not hold as {local_name(record)}: the lockfile was changed by hand, "
                        f"or came from another store. `chartbook lock inputs --update {key}` pins it again."
                    )
            if len(gaps) == before:
                gaps.append(
                    f"{key}: what is pinned from it is not all from one snapshot at {commit[:7]}: the lockfile "
                    f"was changed by hand. `chartbook lock inputs --update {key}` pins it again."
                )
            continue
        # What the lockfile says of each table's rows is what that snapshot says
        for asset_id, record in sorted(plain.items()):
            theirs = held[0].assets.get(local_name(record)) or {}
            if any(record.get(name) != theirs.get(name) for name in rowhash.FIELDS):
                gaps.append(
                    f"{asset_id}: what the lockfile records of its rows is not what its snapshot at {commit[:7]} "
                    f"records: the lockfile was changed by hand, or merged from two. Restore it from git, or "
                    f"`chartbook lock inputs --update {key}` pins it again."
                )
            for which, part in record_companions(record):
                # One the store does not have stops nothing, and the check says it
                drawn = theirs.get(which) if isinstance(theirs.get(which), dict) else {}
                if drawn.get("content_hash") != part["content_hash"] and store.has(part["content_hash"], pinned_pipeline(entry)):
                    gaps.append(
                        f"{asset_id}: the {which} file the lockfile names is not the one its snapshot at {commit[:7]} "
                        f"holds: the lockfile was changed by hand, or merged from two. Restore it from git, or "
                        f"`chartbook lock inputs --update {key}` pins it again."
                    )
        # A label names a version: some snapshot of that pipeline must hold it
        pipelines = {t.pipeline for t in held}
        for asset_id, record in sorted(labels.items()):
            name = local_name(record)
            if not any(t.pipeline in pipelines and t.content().get(name) == record["content_hash"] for t in found):
                gaps.append(
                    f"{asset_id}: is pinned at {record['content_hash'][:19]}…, a version of {name} that no "
                    f"snapshot of it in the store holds: the lockfile was changed by hand, or came from "
                    f"another store. `chartbook lock inputs --update {key}` pins it again."
                )
    return gaps, stood_in


def require_lineage(directory: Union[str, Path], pipeline: str, store: Optional[Store] = None, displays: Optional[list] = None) -> dict:
    """Refuse a snapshot whose pins do not give its full lineage (:func:`lineage_gaps`).

    :param displays: As :func:`lineage_gaps` takes it.
    :returns: For each dependency whose pinned snapshot the store does not
        have, the snapshot of yours that stands in for it, by the
        dependency's key: what the snapshot records it was made from.
    :raises SnapshotError: Listing each gap and what to run.
    """
    from chartbook.lock import LockError, kept_here_only

    try:
        gaps, stood_in = _lineage_of_pins(directory, store, displays)
    except (LockError, ValueError) as error:
        raise SnapshotError(f"{pipeline} cannot have a snapshot: {error}") from None
    if gaps:
        said, here_only = gaps_said(gaps, directory), kept_here_only(directory)
        again = "commit chartbook.lock if it changed, and snapshot again" if not here_only else "snapshot again" if here_only in said else f"snapshot again ({here_only})"
        raise SnapshotError(
            f"{pipeline} cannot have a snapshot: its pins do not account for every dependency.\n{said}\nThen {again}."
        )
    return stood_in


def require_acyclic(directory: Union[str, Path], pipeline: str, store: Optional[Store] = None) -> None:
    """Refuse a snapshot of a pipeline that depends, through what it depends on, on itself (:func:`chartbook.lineage.cycle`).

    Dependencies between pipelines must form a directed acyclic graph: a
    snapshot carries its lineage, and this one's would lead back to it.

    :raises SnapshotError: Saying who depends on whom, where each was read,
        and what to do.
    """
    from chartbook.lineage import cycle, cycle_lead, explain_cycle

    found = cycle(directory, store)
    if found is not None:
        raise SnapshotError(
            f"{pipeline} cannot have a snapshot: {cycle_lead(found)}, so its lineage would carry a cycle.\n"
            f"{explain_cycle(found)}"
        )


def _first_commit_said(directory: Union[str, Path], error: SnapshotError) -> str:
    """The commands that give a folder its first commit, each on a line of its own, where it has none; else empty."""
    if not isinstance(error, (NotInARepository, NoCommitYet)):
        return ""
    from chartbook.missing import _quoted
    from chartbook.run import in_its_folder

    git = f"git -C {_quoted(directory)}" if in_its_folder(directory) else "git"
    first = [f"{git} init"] if isinstance(error, NotInARepository) else []
    return "\nTo commit the project's files, all but what .gitignore names:\n" + "\n".join(
        f"  {line}" for line in [*first, f"{git} add .", f'{git} commit -m "First commit"']
    )


def require_committed(
    directory: Union[str, Path], pipeline: str, ignoring: tuple = ()
) -> Code:
    """Check that a pipeline can have a snapshot now, and say where it is in git.

    :param ignoring: File names that may be uncommitted all the same; see
        :func:`uncommitted`.
    :raises SnapshotError: If its folder is not in git, or anything in it
        is not committed. The message lists what.
    """
    try:
        code = code_of(directory)
    except SnapshotError as error:
        raise SnapshotError(f"{pipeline} cannot have a snapshot: {error}.{_first_commit_said(directory, error)}") from None
    if not _manifest_tracked(directory):
        on_disk = os.path.relpath(Path(directory).resolve(), Path(code.top).resolve()).replace(os.sep, "/")
        if code.subdirectory and on_disk != code.subdirectory and on_disk.casefold() == code.subdirectory.casefold():
            # From a folder spelled so, `git status` leaves out the changes in its files, and they would go unsaid
            raise SnapshotError(
                f"{pipeline} cannot have a snapshot: its folder is {on_disk} on disk and {code.subdirectory} in git, and "
                f"from there git does not tell which files have changes. Rename the folder on disk to git's spelling "
                f"(on Windows and macOS by way of another name), and snapshot again."
            )
        # A folder git ignores has nothing uncommitted to show, and its commit holds none of its code. A new
        # chartbook.toml that git does not ignore is listed below with whatever else is not committed
        listed = ignored_by_git(Path(directory) / "chartbook.toml") is False and uncommitted(directory, ignoring)
        if not listed:
            raise SnapshotError(
                f"{pipeline} cannot have a snapshot: its chartbook.toml is not committed, so commit {code.commit[:7]} holds "
                f"none of its code. Where git ignores the pipeline's folder (`git check-ignore -v chartbook.toml` says by "
                f"which line), take it out of .gitignore; then commit the folder, and snapshot again."
            )
    changes = uncommitted(directory, ignoring)
    if changes:
        results = _results_the_build_wrote(directory, code, changes)
        deleted = _deleted(from_the_folder(changes, code))
        rewritten = [name for name in results if name not in deleted]
        if results and len(results) == len(changes) and deleted:
            also = f", and the build rewrote {', '.join(rewritten)}" if rewritten else ""
            raise SnapshotError(
                f"{pipeline} has changes that are not committed: {', '.join(deleted)} {'is' if len(deleted) == 1 else 'are'} deleted{also}.\n"
                f"{_to_bring_back(deleted)}\nIf you meant to delete {'it' if len(deleted) == 1 else 'them'}, take {'it' if len(deleted) == 1 else 'them'} out of chartbook.toml too, and commit."
            )
        if results and len(results) == len(changes):
            # Claims and tables are committed and written by the build: new data (mock data, a revision) rewrites them
            raise SnapshotError(
                f"{pipeline} has changes that are not committed: the build rewrote {', '.join(rewritten)}. "
                f"Review the diff (`git diff`) and commit, then snapshot."
            )
        shown = "\n".join(f"  {line}" for line in from_the_folder(changes, code)[:10])
        more = f"\n  and {len(changes) - 10} more" if len(changes) > 10 else ""
        raise SnapshotError(
            f"{pipeline} has changes that are not committed:\n{shown}{more}\n"
            + (f"A file with a D is deleted. {_to_bring_back(deleted)}\n" if deleted else "")
            + "A snapshot is labelled with the commit it was built from, so "
            "everything in the pipeline's folder must be committed first."
            + _ignore_hint(changes, _what_its_build_makes(directory, code, changes))
            + (
                f" The build rewrote {', '.join(rewritten)}: review the diff (`git diff`) and commit them."
                if rewritten else ""
            )
        )
    return code


def _deleted(changes: list) -> list:
    """The files among *changes* (``git status`` lines) that git has and the folder no longer does."""
    return [line[3:].strip('"') for line in changes if line[:2] in (" D", "D ", "MD")]


def _to_bring_back(files: list) -> str:
    """What to type to have files again that were deleted since the last commit, whether or not git was told of it (``git rm``)."""
    from chartbook.missing import _quoted

    named = " ".join(_quoted(file) for file in files) if len(files) < 4 else "FILE"
    return f"To bring {'it' if len(files) == 1 else 'them' if len(files) < 4 else 'one'} back:\n  git checkout HEAD -- {named}"


def on_a_branch(directory: Union[str, Path]) -> bool:
    """Whether a folder's repository is on a branch, and not at a commit alone, as after `git checkout COMMIT`. True where git cannot say."""
    try:
        return _git(Path(directory), "rev-parse", "--abbrev-ref", "HEAD").strip() != "HEAD"
    except SnapshotError:
        return True


def _results_the_build_wrote(directory: Union[str, Path], code: Code, changes: list) -> list:
    """Which of *changes* (``git status`` lines) are the data files of the pipeline's own claims and tables, as the pipeline's folder names them.

    Those are committed, and its build writes them: a build on other data
    rewrites them, and the change is one to review and commit, not a
    mistake. Empty where the manifest cannot be read.
    """
    try:
        raw, _ = read_merged_manifest(directory)
    except (OSError, ValueError):
        return []
    declared = set()
    for kind, fields in (("claims", ("data_path",)), ("tables", ("data_path", "path"))):
        section = raw.get(kind) if isinstance(raw.get(kind), dict) else {}
        for entry in section.values():
            if not isinstance(entry, dict):
                continue
            for field_name in fields:
                # A table's display file (its `path` beside a `data_path`) is built and git-ignored, not committed
                if kind == "tables" and field_name == "path" and entry.get("data_path"):
                    continue
                plain = safe_relative(entry[field_name]) if isinstance(entry.get(field_name), str) else None
                if plain:
                    declared.add(plain)
    prefix = (code.subdirectory.strip("/") + "/") if code.subdirectory else ""
    found = []
    for line in changes:
        path = line[3:].split(" -> ")[-1]
        local = path[len(prefix):] if prefix and path.startswith(prefix) else path
        if line[:2] not in ("??", "UU", "AA", "DD", "AU", "UA", "DU", "UD") and local in declared:  # not in a merge's conflict
            found.append(local)
    return found


def _manifest_tracked(directory: Union[str, Path]) -> bool:
    """Whether git tracks the pipeline's chartbook.toml; True where git cannot be asked, which code_of has found out already."""
    import subprocess

    try:
        done = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "--", "chartbook.toml"],
            cwd=str(directory), capture_output=True, text=True, encoding="utf-8", check=False,
            env={**_git_environment(), "GIT_OPTIONAL_LOCKS": "0"},
        )
    except OSError:
        return True
    return done.returncode == 0


def _for_gitignore(path: str, pattern: bool = False) -> str:
    """A line of ``.gitignore`` for one file, a folder (``_data/``) or a *pattern* beside it, and for nothing deeper down.

    With no ``/`` before it, ``data/`` is every folder of that name, and
    hid the code in ``src/data/``; and ``#1.csv`` is a comment.
    """
    return "/" + (path if pattern else re.sub(r"([\\*?\[])", r"\\\1", path))


def _what_its_build_makes(directory: Union[str, Path], code: Code, changes: list) -> dict:
    """The files that the manifest declares as built, by their paths from the top of the repository, with what to write of each in the pipeline's ``.gitignore``.

    Its whole folder (``/_data/``) only where nothing else is in it that git
    has or should: a line for ``src/`` would hide the code written there
    next. Else the path as the manifest declares it. The data of claims and
    tables is not among them, being committed, nor is a notebook, unless it
    is in a folder for what is built.
    """
    from chartbook.run import what_a_build_writes
    from chartbook.utils import is_glob_pattern

    prefix = (code.subdirectory.strip("/") + "/") if code.subdirectory.strip("/.") else ""
    top = Path(os.path.abspath(directory))
    made: dict = {}
    committed = set()
    try:
        tables = read_merged_manifest(directory)[0].get("tables") or {}
        for name, declared, files in what_a_build_writes(directory):
            line = posixpath.normpath(declared.replace("\\", "/"))
            theirs = [unicodedata.normalize("NFC", Path(os.path.relpath(file, top)).as_posix()) for file in files]
            kind, _, local = name.partition("/")
            table = tables.get(local) if kind == "table" else None
            # A table's own file, where its data is beside it, is drawn by the build
            its_data = isinstance(table, dict) and declared == (table.get("data_path") or table.get("path"))
            by_hand = kind == "notebook" and not re.match(r"_|(?:output|outputs|build|out|results)/", line)
            if kind == "claim" or its_data or by_hand:
                committed.update(theirs)
            elif not line.startswith(("/", "..")) and not os.path.isabs(declared):
                made.update({file: _for_gitignore(line, is_glob_pattern(line) and files != [top / line]) for file in theirs})
    except (OSError, ValueError, AttributeError):
        return {}
    for file in committed:
        made.pop(file, None)
    new = [unicodedata.normalize("NFC", line[3:].rstrip())[len(prefix):] for line in changes if line[:1] in ("?", "A")]
    whole = {}
    for folder in {file.split("/")[0] for file in made if "/" in file}:
        others = [file for file in new if file.startswith(f"{folder}/") and file not in made]
        try:
            tracked = [file for file in _git(top, "ls-files", "-z", "--", f":(literal){folder}").split("\0") if file and unicodedata.normalize("NFC", file) not in made]
        except SnapshotError:
            tracked = [folder]
        whole[folder] = not others and not tracked
    return {prefix + file: _for_gitignore(f"{file.split('/')[0]}/") if whole.get(file.split("/")[0]) and "/" in file else line for file, line in made.items()}


def from_the_folder(changes: list, code: Code) -> list:
    """Git's status lines with each path from the pipeline's folder, where a person types it, and not from the repository's top."""
    within = (code.subdirectory.strip("/") + "/") if code.subdirectory.strip("/.") else ""
    return [f"{line[:3]}{' -> '.join(path.removeprefix(within) for path in line[3:].split(' -> '))}" for line in changes]


def _ignore_hint(changes: list, made: Optional[dict] = None) -> str:
    """A line on .gitignore for a refusal of what is not committed: only where a file git does not track (other than the lockfile, which is committed) is among them.

    :param made: What the build makes, by its path from the repository's
        top, and the line of ``.gitignore`` for it. Such a file was among
        those that "must be committed", and people committed their data.
    """
    made = made or {}
    new = {unicodedata.normalize("NFC", line[3:].rstrip()): line[:2] for line in changes if line[:1] in ("?", "A") and not line.rstrip().endswith("chartbook.lock")}
    lines = {path: made.get(path) or (".venv/" if ".venv" in path.split("/") else None) for path in new}
    ignore = sorted({line for line in lines.values() if line})
    said = ""
    if ignore:
        shown = ", ".join(f"`{line}`" for line in ignore[:8]) + (f" and {len(ignore) - 8} more" if len(ignore) > 8 else "")
        said = (
            f" First commit any of these that you made by hand (`git add FILE`, then `git commit FILE`). The rest is what your build "
            f"writes, which git should not hold: for that, write {shown} in the .gitignore beside chartbook.toml, a line each, "
            f"and commit it."
        )
        if any(new[path][0] == "A" for path, line in lines.items() if line):
            said += " A file of the build that you have added to git already comes out of it with `git rm --cached -f FILE`, and stays on disk."
    if any(line is None and new[path] == "??" for path, line in lines.items()):
        said += " A file the build writes and the manifest does not declare (a log, a cache) belongs in .gitignore."
    return said


def check_within(directory: Union[str, Path], pipeline: str) -> None:
    """Refuse a manifest whose declared paths reach outside the pipeline's folder, or name a file with a glob character.

    What :func:`make` checks when it stores; here, so that it can be found
    out before a build, not after one.

    :raises SnapshotError: Naming the first asset that reaches out.
    """
    directory = Path(directory).resolve()
    for local, declared_path, absolute in declared_files(directory):
        reached = hashing.escapes(absolute, directory)
        if reached is not None:
            raise SnapshotError(
                f"{pipeline} declares {str(local.in_pipeline(pipeline))!r} at "
                f"{declared_path!r}, which reaches {reached}, outside the "
                f"pipeline's folder. A snapshot is what the pipeline built, so "
                f"everything in it must be under {directory}."
            )
        named = hashing.glob_named(declared_path, absolute)
        if named is not None:
            said = hashing.glob_named_said(declared_path, named)
            raise SnapshotError(f"{pipeline} declares {str(local.in_pipeline(pipeline))!r}, and its path {said}.")


    try:
        raw, _ = read_merged_manifest(directory)
    except (OSError, ValueError):
        raw = {}
    merged_claims = raw.get("claims") if isinstance(raw.get("claims"), dict) else {}
    for name, entry in sorted(merged_claims.items()):
        if not isinstance(entry, dict):
            continue
        for field_name in ("body_path", "data_path", "table_path", "docs_path"):
            declared_path = entry.get(field_name)
            if not isinstance(declared_path, str) or not declared_path.strip():
                continue
            absolute = directory / declared_path
            reached = hashing.escapes(absolute, directory)
            if reached is not None:
                raise SnapshotError(
                    f"{pipeline} declares 'claim/{name}' with {field_name} = {declared_path!r}, which reaches "
                    f"{reached}, outside the pipeline's folder. A snapshot is what the pipeline built, so "
                    f"everything in it must be under {directory}."
                )
    merged_tables = raw.get("tables") if isinstance(raw.get("tables"), dict) else {}
    for name, entry in sorted(merged_tables.items()):
        if not isinstance(entry, dict):
            continue
        for field_name in ("data_path", "preview_path", "docs_path"):
            declared_path = entry.get(field_name)
            if not isinstance(declared_path, str) or not declared_path.strip():
                continue
            absolute = directory / declared_path
            reached = hashing.escapes(absolute, directory)
            if reached is not None:
                raise SnapshotError(
                    f"{pipeline} declares 'table/{name}' with {field_name} = {declared_path!r}, which reaches "
                    f"{reached}, outside the pipeline's folder. A snapshot is what the pipeline built, so "
                    f"everything in it must be under {directory}."
                )
    merged_charts = raw.get("charts") if isinstance(raw.get("charts"), dict) else {}
    for name, entry in sorted(merged_charts.items()):
        if not isinstance(entry, dict):
            continue
        declared_path = entry.get("preview_path")
        if not isinstance(declared_path, str) or not declared_path.strip():
            continue
        absolute = directory / declared_path
        reached = hashing.escapes(absolute, directory)
        if reached is not None:
            raise SnapshotError(
                f"{pipeline} declares 'chart/{name}' with preview_path = {declared_path!r}, which reaches "
                f"{reached}, outside the pipeline's folder. A snapshot is what the pipeline built, so "
                f"everything in it must be under {directory}."
            )


#: What a tag name may be, to be recorded and shown: git's own rules are
#: looser, and a record in a shared store is anyone's to write
_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+-]{0,99}")


def _tag_names(value: object) -> list:
    """Tag names as a record holds them: text in a tag's shape, at most 50; anything else is left out."""
    if not isinstance(value, list):
        return []
    return [tag for tag in value if isinstance(tag, str) and _TAG.fullmatch(tag) and ".." not in tag][:50]


def _tags_at(directory: Path, commit: str) -> list:
    """The git tags on a commit, sorted: the names of the version a snapshot is of."""
    try:
        listed = _git(Path(directory), "tag", "--points-at", commit)
    except SnapshotError:
        return []
    return sorted(_tag_names(listed.split()))


def let_through_said(why: object) -> str:
    """The one line that every page and command says of a snapshot that was let through (:attr:`Snapshot.let_through`); empty for any other."""
    from chartbook.identity import plain_line

    lines = [line for one in (why if isinstance(why, list) else []) if (line := plain_line(one, 600))]
    return f"taken with --as-is: {' '.join(lines)}" if lines else ""


def _built_with(run: bool, lineage: str = "pins", let_through: tuple = ()) -> dict:
    """The conditions a snapshot is being made under, as far as they are recorded.

    ``lineage`` says how its lineage was checked: ``pins`` (its own pins
    account for every dependency, which every snapshot now needs) or
    ``deep`` (every snapshot upstream was walked and checked too).
    ``let_through`` is there only where a snapshot would have been refused
    and ``--as-is`` was typed: why it would have been.
    """
    from chartbook import __version__

    return {
        "run": run,
        **({"let_through": list(let_through)} if let_through else {}),
        "lineage": lineage,
        "chartbook": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
    }


def _inputs(directory: Path, stood_in: Optional[dict] = None) -> list:
    """What a pipeline is itself pinned to: the dependencies of its lockfile.

    Read from the file as it is, so that a snapshot says what it was built
    from. They hold no absolute path and no password. Where a snapshot of
    yours stood in for the one an entry names, which the store does not
    have, the entry gains ``stood_in``, when that snapshot was made: what
    was read was read from it, and the lineage goes on up from it.

    :param stood_in: The snapshots that stood in, by the dependency's key
        (:func:`require_lineage`).
    :raises SnapshotError: If there is a lockfile and it cannot be read.
    """
    lockfile = directory / "chartbook.lock"
    if not lockfile.is_file():
        return []
    try:
        from chartbook import tomlfile

        # Read raw JSON so legacy v1 lockfiles preserve their original pinned_hash verbatim
        with open(lockfile, "rb", opener=jsonfile.regular) as f:
            document = jsonfile.loads(tomlfile.text_of(f.read(), lockfile))
        if isinstance(document.get("inputs"), dict):
            deps = document["inputs"].get("dependencies") or []
            return [
                {**entry, "stood_in": stood_in[entry["id"]].made_at}
                if stood_in and isinstance(entry, dict) and entry.get("id") in stood_in else entry
                for entry in deps
            ]
        records = document.get("records")
        if isinstance(records, list):
            for record in records:
                if isinstance(record, dict) and record.get("kind") == "Pipeline":
                    return [
                        {**entry, "stood_in": stood_in[entry["id"]].made_at}
                        if stood_in and isinstance(entry, dict) and entry.get("id") in stood_in else entry
                        for entry in record.get("dependencies") or []
                    ]
        return []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise SnapshotError(f"Cannot read {lockfile}: {error}") from None


def _inputs_key(inputs: object) -> list:
    """A snapshot's inputs in one order and form, to tell whether two say the same.

    An entry's ``pinned_from``, the ID its pins are kept under, says where
    they are and not what they are, so it is left out: a lockfile that
    gained it says the same pins as before. So is ``stood_in``, the build
    of the maker's own that was read in the place of a pinned snapshot:
    the same bytes from the same pins are the same snapshot, whichever
    build of the upstream is the newest today, and the one that stays
    recorded is the one that stood in when those bytes were first
    declared ready.
    """
    listed = inputs if isinstance(inputs, list) else []
    return sorted(
        json.dumps(
            {k: v for k, v in entry.items() if k not in ("pinned_from", "stood_in")} if isinstance(entry, dict) else entry,
            sort_keys=True,
            default=str,
            allow_nan=True,
        )
        for entry in listed
    )


def _scores(directory: Path, entry) -> Optional[dict]:
    """A model's scores as its metrics file has them now, if it has a readable one."""
    from chartbook.models import read_metrics

    declared = entry.get("metrics_path") if isinstance(entry, dict) else None
    if not isinstance(declared, str) or not declared.strip():
        return None
    metrics_file = directory / declared
    if not looking.is_file(metrics_file):
        return None
    try:
        return read_metrics(metrics_file)
    except ValueError:
        return None  # `chartbook run --check` is what reports a malformed one


def pipeline_in(directory: Union[str, Path]) -> str:
    """The ID of the pipeline in a folder, which must hold one.

    :raises SnapshotError: If the folder holds no pipeline.
    """
    directory = Path(directory).resolve()
    manifest_path = directory / MANIFEST_NAME
    try:
        raw = _read_manifest_file(directory)
    except FileNotFoundError:
        from chartbook.errors import no_manifest_said

        raise SnapshotError(no_manifest_said(directory)) from None
    if resolve_project_type(raw, source=str(manifest_path)) != "pipeline":
        raise SnapshotError(
            f"{directory} is a catalog. A snapshot is of one pipeline: run "
            f"`chartbook snapshot` in the pipeline's own folder."
        )
    return derive_pipeline_id(raw.get("project") or {}, directory)


def unportable_id_said(directory: Union[str, Path], pipeline: str) -> Optional[str]:
    """Why a pipeline's ID can name no folder on every system, where it can't, with what to write; None where it can.

    A pipeline that already has snapshots by such an ID is another pipeline in the store under the ID it is
    given instead, and what pins it is moved to it with `chartbook lock inputs --update`.
    """
    from chartbook.manifest import _refuse_an_unportable_id

    try:
        raw = _read_manifest_file(Path(directory))
    except (OSError, ValueError):
        raw = {}
    try:
        _refuse_an_unportable_id(raw if isinstance(raw, dict) else {}, pipeline, Path(directory))
    except ValueError as error:
        return (
            f"{error} Snapshots made by this ID before stay in the store as they are; under another ID it is "
            f"another pipeline there, and a pipeline that reads it pins the new ID with `chartbook lock inputs --update`."
        )
    return None


def check_store_takes_one(pipeline: str, store: Optional[Store] = None) -> None:
    """Refuse a snapshot of a pipeline where the store it would be written to takes none: one laid out as ChartBook 0.5 laid one out.

    Asked of the stores :func:`make` would write it to, with nothing
    written: for a command that builds first (``chartbook run --snapshot``)
    to find out before the build, as it finds out that work is uncommitted.

    :param store: As for :func:`make`.
    :raises StoreError: What the store says of itself
        (:meth:`chartbook.store.Store.check_writable`): that it has the
        layout of 0.5, and which command moves it; or that it has no
        ``store.json`` and holds what such a store holds. Which stores a
        snapshot goes to, where that cannot be said now (one that is
        read-only, or cannot be reached), is left for :func:`make` to say.
    """
    from chartbook.multi_store import Stores

    if store is None or isinstance(store, Stores):
        try:
            targets = (Stores.configured() if store is None else store).for_writing(pipeline, None)
        except StoreNotAvailableError:
            raise
        except (StoreError, OSError):
            return
    else:
        targets = [store]
    for target in targets:
        check = getattr(target, "check_writable", None)
        if check is not None:
            check()
        _refuse_an_id_in_other_capitals(pipeline, target)


def _asked_which_stores(stores, pipeline: str, store_names, ask: bool = True) -> list:
    """The stores a person at a terminal is asked to choose among for a pipeline's snapshot (:func:`make`); empty where nobody is asked.

    Asked once, for a pipeline the catalog sends to no store by name,
    where more than one store may be written and no ``--store`` says which.
    """
    among = stores.goes().asks(pipeline) if ask and store_names is None and stores.catalog else ()
    if not among:
        return []
    import sys

    try:
        is_tty = sys.stdin is not None and sys.stdin.isatty()
    except (AttributeError, ValueError, OSError):
        is_tty = False
    from chartbook.config import in_ci
    from chartbook.resolve import batch

    return [e for e in stores.entries if e.name in among] if is_tty and not in_ci() and not batch() else []


def check_stores_take_one(pipeline: str, store_names: Optional[list[str]] = None):
    """Refuse a snapshot of a pipeline where a store it would be written to takes none, before anything is asked of the pipeline's folder: `chartbook snapshot` says this first.

    The stores are the ones :func:`make` would write it to, and what is
    raised is what :func:`make` would raise of them, with nothing
    written: a store laid out as ChartBook 0.5 laid one out, and the
    command that moves it; one the catalog marks read-only; one that
    cannot be reached; a name the catalog does not have. A person told
    first to build (a snapshot is held against what `chartbook run`
    built) would have built for a snapshot that could not be made.
    Nothing is checked where :func:`make` would first ask at a terminal
    which stores to write to: they are not known until it is answered.

    :param store_names: The stores named with ``--store``, if any.
    :returns: The stores, as asked: handed to :func:`make`, a snapshot asks
        no store again what this asked of it (a store in a synced folder
        answers each question in tens of milliseconds).
    :raises StoreError: What the store says of itself.
    :raises ValueError: For a store name the catalog does not have.
    """
    from chartbook.multi_store import Stores

    stores = Stores.configured()
    if _asked_which_stores(stores, pipeline, store_names):
        return stores
    for target in stores.for_writing(pipeline, store_names):
        check = getattr(target, "check_writable", None)
        if check is not None:
            check()
    return stores


def _files_listed(taken: Snapshot) -> dict[str, tuple]:
    """Every file a snapshot's record lists, by its path in the pipeline: its hash, its size, and the folder that keeps it where the record says one.

    Read where the record says how the store keeps each part (``stored``):
    its assets, its index and its documents. A file that is of two assets
    is one file.
    """
    listed: dict[str, tuple] = {}
    for part in stored_parts(taken.stored):
        for entry in part.get("files") or []:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str) and isinstance(entry.get("size_bytes"), int):
                listed.setdefault(entry["path"], (entry.get("content_hash"), entry["size_bytes"], entry.get("kept_in")))
    return listed


def _to_build_on(store: Store, taken: Snapshot, now: Optional[datetime] = None, listed: Optional[dict] = None) -> Optional[tuple]:
    """The complete snapshot that a snapshot about to be written to a store would be an increment on, and what the increments on it have added up to: ``(its record there, bytes)``; None where there is none to build on.

    The newest complete snapshot of the pipeline in that store that its
    owner made (one a pin made from a repository is built on by nothing),
    of the same repository as the records tell it, as a snapshot's making
    tells it before it says two are one pipeline's (:func:`_make`), whole
    (:meth:`chartbook.store.Store.holes_of`), and not dated after now.
    Complete by what its record is
    (:attr:`chartbook.store.KeptRecord.complete`): one of a pipeline's
    folder that ChartBook 0.5 laid out, copied into the store by hand,
    keeps files in earlier folders and is not built on. The
    bytes are the largest count that any increment on it carries in its
    record, whatever the dates of the two (a machine whose clock is ahead
    or behind makes increments too, and one that had not been brought
    another's writes one that counts from less): 0 where there is none,
    or where none carries one. The count is of what snapshots made in this
    store copied: an increment that ``chartbook store migrate`` wrote, or
    that was copied in from another store (``store move``, ``store
    import``), carries none, and the next snapshot counts from what this
    store's own increments carry.
    """
    records = [
        record for record in store.records()
        if record.readable and record.pipeline == taken.pipeline and record.made_by == "snapshot"
    ]
    if listed is not None:
        # Handed back to what makes the snapshot, which tells the pipeline's repositories from them
        # and asks the store nothing more (repositories_under)
        listed["records"] = records

    def when(record) -> tuple:
        return (record.made_at, record.folder.name)

    for record in sorted((record for record in records if record.complete), key=when, reverse=True):
        try:
            complete = read(record.path)
        except SnapshotError:
            continue
        keys, theirs = identity_keys(taken), identity_keys(complete)
        # An empty identity is not the same repository as one that names one: it would
        # build on any complete snapshot of this pipeline id, trusted by size alone.
        same_repository = keys <= theirs if keys else not theirs
        if not same_repository or made_in_the_future(complete, now) or store.holes_of(record.path):
            continue
        return record, max(
            (other.increments_bytes for other in records if other.increment and other.builds_on == record.folder.name), default=0
        )
    return None


def to_be_kept(
    store: Store, taken: Snapshot, complete: bool = False, now: Optional[datetime] = None, listed: Optional[dict] = None
) -> Kept:
    """How one store is to keep a snapshot that is about to be written to it: the rule of adding up.

    **A snapshot is kept as an increment until the increments since the
    last complete snapshot, with this one, add up to the size of a complete
    one. Then it is a complete one**
    (``docs_src/design/snapshots-and-increments.md``, "Which one
    ``chartbook snapshot`` makes"). The size of a complete one is the bytes
    of every file the snapshot's record lists. An increment's is the bytes
    of the files that the complete snapshot it builds on
    (:func:`_to_build_on`) does not have, by their hashes and sizes,
    whatever their names. So the first snapshot of a pipeline in a store
    is complete, and so is one where every file differs. Each store
    decides for itself, from its own records: this is the one place the
    rule is written, and it reads no file of the snapshot.

    :param taken: The snapshot, with where each of its files is listed
        (``stored``): one its pipeline's owner made.
    :param complete: Whether a complete one was asked for (``--complete``),
        whatever the rule would choose.
    :returns: How it is to be kept. An increment's ``increments_bytes`` is
        what its record is to carry beside what it builds on.
    """
    files = _files_listed(taken)
    size = sum(size for _, size, _ in files.values())
    whole = Kept(len(files), size, own_files=len(files), own_bytes=size)
    if complete or getattr(store, "increments_path", lambda: None)() is None:
        return whole
    found = _to_build_on(store, taken, now, listed)
    if found is None:
        return whole
    on, since = found
    has = {(file.content_hash, file.size_bytes) for asset in on.assets for file in asset.files}
    own = [size for content_hash, size, _ in files.values() if (content_hash, size) not in has]
    if since + sum(own) >= size:
        # Said to have added up only where this one alone is less than the whole: one where every file differs is complete for that
        return dataclasses.replace(whole, added_up=since > 0 and sum(own) < size)
    return Kept(len(files), size, on.folder.name, on.made_at, len(own), sum(own), since + sum(own))


def as_kept(store: Store, taken: Snapshot) -> Kept:
    """How a store keeps a snapshot it has, as its record there says: complete, or as an increment on which one."""
    from chartbook.store import read_kept_record

    files = _files_listed(taken)
    size = sum(size for _, size, _ in files.values())
    folder = Path(taken.path).parent.parent if taken.path is not None else None
    asked = getattr(store, "builds_on", None)
    on = asked(taken.path) if asked is not None and taken.path is not None else None
    if on is None:
        return Kept(len(files), size, own_files=len(files), own_bytes=size, folder=folder)
    own = [size for _, size, kept_in in files.values() if kept_in == folder.name]
    return Kept(
        len(files), size, on.parent.parent.name, read_kept_record(on).made_at, len(own), sum(own),
        read_kept_record(Path(taken.path)).increments_bytes, folder=folder,
    )


@looking.fetches()
def make(
    project_dir: Union[str, Path] = ".",
    store: Optional[Store] = None,
    made_at: Optional[str] = None,
    built_by_run: bool = False,
    ignoring: tuple = (),
    deep: bool = False,
    store_names: Optional[list[str]] = None,
    ask: bool = True,
    complete: bool = False,
    let_through: tuple = (),
    own_scores: Optional[Mapping[str, dict]] = None,
) -> SnapshotReport:
    """Make a snapshot of a pipeline: what it has built, at the commit it is on.

    Every asset the pipeline declares and has built is put in the store,
    as its own frozen copy, and a record of them is written under the
    commit. An asset that is declared and not built is in the record
    without a hash, and in the report.

    If nothing has changed since the newest snapshot at this commit (its
    bytes, and what the pipeline is pinned to), no new one is made; unless
    that one took its owner's word and this one follows a build, which is
    worth recording.

    A folder store keeps the snapshot complete, every file of it in its
    own folder, or as an increment, which holds only the files that one
    complete snapshot of the pipeline does not have. Which, each store
    decides for itself by the rule of adding up (:func:`to_be_kept`), and
    the report says (:attr:`SnapshotReport.kept`). To whatever reads or
    pins it, it is a snapshot either way.

    :param project_dir: The pipeline's folder.
    :param store: The store; this user's by default.
    :param made_at: The time to record, for a test; now by default.
    :param let_through: Why this snapshot would have been refused, where its owner takes the folder as it is
        (``--as-is``; :func:`chartbook.built.let_through`): its record says so.
    :param own_scores: The scores to record for a model, by its reference, where those on disk are another
        version's (:func:`own_scores_of`).
    :param built_by_run: Whether the build was run by the command that is
        making this snapshot (``chartbook run --snapshot``).
    :param ignoring: File names that may be uncommitted; see
        :func:`uncommitted`.
    :param deep: Also refuse if any snapshot upstream has a gap in its own
        lineage (:func:`chartbook.lineage.walk`), not only this pipeline's
        pins.
    :param store_names: The catalog's stores to write to; by default,
        those the catalog sends the pipeline to, or its first.
    :param ask: Whether, at a terminal, a pipeline the catalog sends
        nowhere may be asked about when there are several stores to write
        to. A run that makes a snapshot (``chartbook run --snapshot``, and
        ``--upstream`` of what it builds first) passes False: it asks
        nothing, and follows the catalog. A plain run makes none.
    :param complete: Write a complete snapshot in every store it goes to,
        whatever the rule of adding up would choose (``--complete``).
        Where the newest snapshot of the same commit, bytes and pins is
        kept as an increment, a new, complete one is made: the increment
        is left as it is, since a snapshot's folder is not changed once
        its record is written.
    :returns: The snapshot, and whether it is new.
    :raises SnapshotError: If the folder holds no pipeline, is not in git,
        has anything uncommitted, or has built nothing.
    """
    directory = Path(project_dir).resolve()
    if os.path.lexists(directory / "chartbook.links.toml"):
        raise SnapshotError(
            "Cannot snapshot while chartbook.links.toml exists. Delete it, run `chartbook lock inputs --update`, "
            "build again with `chartbook run`, then snapshot."
        )
    pipeline = pipeline_in(directory)
    # A snapshot names folders after its pipeline's ID on every machine that reads it: one Windows cannot hold,
    # or too long for a folder's name, is refused here as `chartbook run --check` refuses it, not stored
    unportable = unportable_id_said(directory, pipeline)
    if unportable:
        raise SnapshotError(unportable)
    from chartbook.manifest import names_only_case_tells_apart, section_that_is_no_table

    try:
        merged_for_check, _ = read_merged_manifest(directory)
    except ValueError as error:
        raise SnapshotError(f"{pipeline} cannot have a snapshot: {error}") from None
    no_table = section_that_is_no_table(merged_for_check, MANIFEST_NAME)
    if no_table:
        # What walks the tables would stop on it, each in its own way: said once, in the manifest's words
        raise SnapshotError(f"{pipeline} cannot have a snapshot: {no_table} `chartbook run --check` says more.")
    alike = names_only_case_tells_apart(merged_for_check, MANIFEST_NAME)
    if alike:
        # Two assets that would be one file in the store, on a disk that tells no letter case apart: said
        # before anything is put there, and on every system, since a snapshot is read on other machines
        raise SnapshotError(f"{pipeline} cannot have a snapshot: {alike} Then commit, and make the snapshot again.")
    before = _outputs_as_they_are(directory, merged_for_check)
    code = require_committed(directory, pipeline, ignoring)
    _check_output_locks_for_snapshot(directory, merged_for_check, store)

    def unchanged() -> None:
        """Refuse a snapshot of a folder that changed while it was made: part of one build and part of the next, or text that is in no commit."""
        if _outputs_as_they_are(directory, merged_for_check) != before or require_committed(directory, pipeline, ignoring).commit != code.commit:
            raise SnapshotError(
                f"{pipeline} changed while its snapshot was made (a build that is running, or a commit), so none was made. "
                f"Once nothing changes it, `chartbook snapshot` again."
            )

    no_readme = readme_missing(directory)
    if no_readme:
        # Said, not refused: a snapshot is still the pipeline's data, which other pipelines read
        warnings.warn(f"{pipeline}: {no_readme} `get-docs` will have no page of this snapshot either.", stacklevel=2)
    from chartbook.multi_store import Stores, may_write
    if store is None or isinstance(store, Stores):
        stores = Stores.configured() if store is None else store
        writable = _asked_which_stores(stores, pipeline, store_names, ask)
        if writable:
            import click
            choices = ", ".join(e.name for e in writable)
            answer = click.prompt(f"Write snapshots of {pipeline} to which stores? ({choices}; comma-separated)", default=writable[0].name)
            store_names = [name.strip() for name in answer.split(",") if name.strip()]
            if not store_names:
                raise ValueError("No store name given")
            for name in store_names:
                chosen = stores.named(name)
                if not chosen.read_only and not may_write(chosen.store):
                    # Said before the answer is kept: kept, every later snapshot would fail on it
                    raise SnapshotError(f"You cannot write to {name}, so no snapshot goes into it. `chartbook snapshot` asks again.")
            stores.for_writing(pipeline, store_names)
            from chartbook.catalog_config import route
            route(pipeline, store_names, stores.catalog)
        targets = stores.for_writing(pipeline, store_names)
        for target in targets:
            # A store laid out as ChartBook 0.5 laid one out takes no snapshot: said before the first is written
            check = getattr(target, "check_writable", None)
            if check is not None:
                check()
        # Validate every target before writing the first one. A partial fan-out
        # remains recoverable: repeating the command skips existing snapshots.
        # The lineage is checked in every store, where the pins were read
        # from: a snapshot pinned from a read-only store is written to another
        stood_in = _check_lineage(directory, pipeline, stores, deep, displays := [])
        _warn_if_derived_id_changed(directory, pipeline, code, stores)
        report = _make_in(
            directory, pipeline, code, targets[0], made_at, built_by_run, deep, stood_in, also=tuple(targets[1:]), complete=complete,
            unchanged=unchanged, let_through=let_through, own_scores=own_scores,
        )
        if len(targets) > 1:
            from chartbook.transfer import NotWholeThere, copy_snapshot
            for target in targets[1:]:
                try:
                    # Each store decides for itself how it keeps it, from its own snapshots (to_be_kept)
                    there = copy_snapshot(report.snapshot, targets[0], target, complete=complete, decides=True)
                    theirs = as_kept(target, read(there))
                    if report.made and report.kept is not None and theirs.increment != report.kept.increment:
                        # Kept the other way there: said, with that store's name
                        report.kept_otherwise.append((next((e.name for e in stores.entries if e.store is target), str(target)), theirs))
                except NotWholeThere as error:
                    # That store's own copy of this snapshot lacks a file, and nothing is written over it
                    raise NotInEveryStore(
                        f"{error}. The snapshot in {targets[0]} is whole. If a sync is still bringing the file "
                        f"there, it arrives with the sync. If it is lost for good, that store's copy stays as it "
                        f"is until a later snapshot of {pipeline} is sent there, and then goes with `chartbook "
                        f"store gc` there once nothing keeps it."
                    ) from error
                except (StoreError, SnapshotError, OSError) as error:
                    raise NotInEveryStore(f"Snapshot written to {targets[0]}, but copy to {target} failed: {error}. Rerun the snapshot to finish the remaining copies.") from error
        report.stores = [e.name for e in stores.entries if e.store in targets]
        report.passed_over = [] if store_names else stores.passed_over(pipeline)
        if report.passed_over and report.is_a_first:
            report.shared_in = stores.shared_in(pipeline, report.passed_over)
        report.several = len(stores.entries) > 1  # with one store there is nothing to tell apart
        report.without_displays = displays
        return report

    store = store if store is not None else default_store()
    stood_in = _check_lineage(directory, pipeline, store, deep, displays := [])
    _warn_if_derived_id_changed(directory, pipeline, code, store)
    report = _make_in(directory, pipeline, code, store, made_at, built_by_run, deep, stood_in, complete=complete, unchanged=unchanged, let_through=let_through, own_scores=own_scores)
    report.without_displays = displays
    return report


def _warn_if_derived_id_changed(directory: Path, pipeline: str, code: Code, store: Store) -> None:
    """Warn when a folder's derived ID changed in 0.7.0 and the store holds snapshots under the old one.

    An accented folder name such as ``café`` derived ``caf`` before 0.7.0 and
    now derives ``cafe``: without this warning, the next snapshot would start
    a new history under ``cafe`` without a word. Once the store already holds
    snapshots under the new ID, or when ``[project] id`` is set explicitly,
    nothing is said.
    """
    raw = _read_manifest_file(directory)
    project = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    old_id = previous_derived_pipeline_id(project, directory)
    if old_id is None:
        return
    found, _ = readable_snapshots(store)
    if not found:
        return
    our_sub = unicodedata.normalize("NFC", code.subdirectory)
    our_first = _first_commit(code.top)
    our_repo = repository_key(
        project.get("repo_url", "") if isinstance(project.get("repo_url"), str) else ""
    ) or repository_key(get_git_remote_url(directory) or "")

    def _same_pipeline_location(taken: Snapshot) -> bool:
        if unicodedata.normalize("NFC", taken.subdirectory) != our_sub:
            return False
        if taken.first_commit and our_first:
            return taken.first_commit == our_first
        taken_repo = repository_key(taken.repository)
        if taken_repo and our_repo:
            return taken_repo == our_repo
        return not taken.first_commit and not taken_repo

    if any(taken.pipeline == pipeline and _same_pipeline_location(taken) for taken in found):
        return
    if any(taken.pipeline == old_id and _same_pipeline_location(taken) for taken in found):
        warnings.warn(
            f"{pipeline}: this pipeline's derived ID changed from {old_id!r} (accented names now keep their "
            f"letters), and the store has snapshots under {old_id!r}. To keep the old ID, set "
            f'`id = "{old_id}"` under [project] in {MANIFEST_NAME}.',
            stacklevel=3,
        )


def _check_output_locks_for_snapshot(directory: Path, manifest: dict, store: Optional[Store] = None) -> None:
    """Refuse snapshot if locked outputs mismatch, are unverifiable, orphaned, drifted, or missing under policy."""
    from chartbook import lock
    from chartbook import manifest as manifest_mod

    manifest_path = directory / MANIFEST_NAME
    try:
        manifest_mod._resolve_policy(manifest, manifest_path)
        proj = manifest.get("project")
        if isinstance(proj, dict) and "lock_outputs" in proj and not isinstance(proj["lock_outputs"], bool):
            raise ValueError(f"{manifest_path}: [project] lock_outputs must be true or false.")
        for tbl_name in ("claims", "tables"):
            tbl = manifest.get(tbl_name)
            if isinstance(tbl, dict):
                for key, entry in tbl.items():
                    if isinstance(entry, dict) and "lock_output" in entry:
                        raise ValueError(
                            f"{manifest_path}: [{tbl_name}.{key}] lock_output is not used on {tbl_name}; "
                            f"they are already git-tracked plain text."
                        )
        for tbl_name in ("dataframes", "models", "charts", "notebooks", "notes", "files"):
            tbl = manifest.get(tbl_name)
            if isinstance(tbl, dict):
                for key, entry in tbl.items():
                    if isinstance(entry, dict) and "lock_output" in entry:
                        lo = entry["lock_output"]
                        if tbl_name == "dataframes":
                            if not (isinstance(lo, bool) or lo == "bytes"):
                                raise ValueError(f"{manifest_path}: [{tbl_name}.{key}] lock_output must be true, false, or \"bytes\".")
                        elif not isinstance(lo, bool):
                            raise ValueError(f"{manifest_path}: [{tbl_name}.{key}] lock_output must be true or false.")
        report = lock.verify_outputs(directory, manifest=manifest)
    except (lock.LockError, ValueError, OSError, RuntimeError) as error:
        raise SnapshotError(f"Cannot verify output locks before snapshot: {error}") from None
    req_outputs = report.require_outputs
    problems = []
    for check in report.mismatches:
        problems.append(lock.format_output_check(check))
    for check in report.unverifiable:
        problems.append(lock.format_output_check(check))
    for kind, name in report.orphans:
        problems.append(f"✗ {name} ({kind}): locked in chartbook.lock but no longer declared or eligible. {lock.orphan_remedy(kind, name, directory)}")
    for kind, name, lock_dc, man_dc in report.date_col_drift:
        problems.append(f"✗ {name} ({kind}): {lock.date_col_said(man_dc, lock_dc)}")
    if req_outputs and report.unlocked:
        joined = ", ".join(name for _, name in report.unlocked)
        problems.append(f"{_say.count(len(report.unlocked), 'output')} not locked, and [policy.locks] has require_outputs = true: {joined}")
    if problems:
        summary = "\n  ".join(problems[:10])
        more = f"\n  and {len(problems) - 10} more" if len(problems) > 10 else ""
        back = ""
        with contextlib.suppress(SnapshotError, lock.LockError, StoreError, OSError, ValueError):
            back = put_back_said(kept_otherwise(directory, store, lock.differing(report)), directory)
        here_only = lock.kept_here_only(directory, "locks")
        if_meant = (
            f"\nIf the change is meant, run `{lock.to_lock_outputs(directory, update=True)}`{'' if here_only else ', commit chartbook.lock,'} and snapshot again"
            f"{f' ({here_only})' if here_only else ''}."
        )
        raise SnapshotError(
            f"Output lock check failed, so no snapshot was made:\n  {summary}{more}"
            + (f"\n{lock.slips_said(report)}." if report.misspelled else if_meant)
            + (f"\n{back[0]}\n  {back[1]}" if back else "")
        )


def _check_lineage(directory: Path, pipeline: str, store: Store, deep: bool, displays: Optional[list] = None) -> dict:
    """Refuse a snapshot whose lineage, read in ``store`` (one, or all of a catalog's), has a gap or a cycle.

    :returns: The snapshots of yours that stood in for ones its pins name
        and the store does not have, by the dependency's key
        (:func:`require_lineage`).
    :raises SnapshotError: Saying what is wrong and what to run.
    """
    stood_in = require_lineage(directory, pipeline, store, displays)
    require_acyclic(directory, pipeline, store)
    if deep:
        from chartbook.lineage import walk

        upstream = [(node, gap) for node, gap in walk(directory, store).gaps() if node.kind != "working" and gap not in node.of_displays]
        if upstream:
            shown = "\n".join(f"  {node.label}: {gap}" for node, gap in upstream[:10])
            more = f"\n  and {len(upstream) - 10} more" if len(upstream) > 10 else ""
            raise SnapshotError(
                f"{pipeline} cannot have a snapshot with --deep: a snapshot upstream has a gap in its "
                f"own lineage.\n{shown}{more}\n`chartbook lineage` shows the whole graph."
            )
    return stood_in


def _refuse_untrusted_queries(directory: Path, pipeline: str, raw: dict) -> None:
    """Refuse a snapshot of a folder not trusted whose dataframes are read from a source.

    A snapshot keeps what such a dataframe's table or query reads, so it
    runs that query, against whatever the manifest's source names, and keeps
    the rows in the store. A folder trusted to render runs its queries for
    glimpses and the index, and one trusted to run does everything; one not
    trusted runs none (``docs_src/design/trust.md``).

    :raises SnapshotError: Naming the first such dataframe and the line that trusts the folder.
    """
    from chartbook.config import trust_of

    frames = raw.get("dataframes") if isinstance(raw.get("dataframes"), dict) else {}
    queried = [name for name, entry in frames.items() if isinstance(entry, dict) and entry.get("source")]
    if not queried or trust_of(directory) in ("render", "run"):
        return
    from chartbook.missing import _quoted

    raise SnapshotError(
        f"{pipeline} is not a pipeline you trust, and its snapshot would run the query of "
        f"[dataframes.{queried[0]}] (source = {frames[queried[0]]['source']!r}) to keep what it reads. ChartBook "
        f"runs nothing of a folder you have not trusted. `chartbook trust {_quoted(str(directory))}` trusts it, "
        f"once you have read its chartbook.toml."
    )


def _make_in(directory: Path, pipeline: str, code: "Code", store: Store, made_at: Optional[str],
             built_by_run: bool, deep: bool, stood_in: Optional[dict] = None, also: tuple = (),
             complete: bool = False, unchanged: Callable[[], None] = lambda: None, let_through: tuple = (),
          own_scores: Optional[Mapping[str, dict]] = None) -> SnapshotReport:
    """Write the snapshot to one store, its lineage already checked (:func:`_check_lineage`); *also* are the other stores it is then sent to."""
    raw, _ = read_merged_manifest(directory)
    check_within(directory, pipeline)
    check_own_name(directory, pipeline, raw)
    _refuse_untrusted_queries(directory, pipeline, raw)
    import tempfile

    from chartbook.store import FolderStore

    _refuse_an_id_in_other_capitals(pipeline, store)
    made_at = made_at or _now()
    # A folder store keeps a snapshot complete or as an increment, which is decided once every file of it
    # is known (to_be_kept): its folder there is claimed then, in the one place or the other
    undecided = {"undecided": True} if isinstance(store, FolderStore) else {}
    new_store = str(store) if isinstance(store, FolderStore) and not looking.is_dir(store.root) else ""
    if new_store:
        _refuse_with_nothing_built(directory, pipeline, raw)
    pending = store.begin(pipeline, code.commit, made_at, base=directory, **undecided)
    # What is staged for the snapshot (its documents, its index, a table written out of a DuckDB file) is
    # kept until the snapshot is written or let go (_staged)
    with tempfile.TemporaryDirectory(prefix="chartbook-snapshot-") as staging:
        try:
            report = _make(
                directory, pipeline, code, raw, store, pending, made_at, built_by_run, deep, stood_in, staging=Path(staging), also=also,
                complete=complete, unchanged=unchanged, let_through=let_through, own_scores=own_scores,
            )
            report.stores = [str(store)]
            report.new_store = new_store
            if isinstance(store, FolderStore) and report.snapshot is not None:
                from chartbook.multi_store import note_where_a_snapshot_went

                note_where_a_snapshot_went(directory, store.root)
            return report
        except BaseException:
            # What was put in a snapshot that is not written goes with it
            pending.discard()
            if new_store:
                warnings.warn(f"There was no store at {new_store}, so a new one was made there, with no snapshot in it.", stacklevel=2)
            raise


def _refuse_with_nothing_built(directory: Path, pipeline: str, raw: Mapping) -> None:
    """Refuse a snapshot of a pipeline that has none of its files on disk, before a store is made for it.

    A store made at a slip in ``CHARTBOOK_STORE`` is, for the next build, a
    new one with nothing in it, and a costly output is made again
    (:func:`chartbook.multi_store.named_and_not_there`). What is not a file
    with a ``path`` (a query, a table's bundle, a claim) is known only once
    it is read, by :func:`_make`, which says the same.

    :raises NothingToSnapshot: If every asset is a file, and none is there.
    """
    from chartbook.resolve import declared_files

    frames = raw.get("dataframes") if isinstance(raw.get("dataframes"), dict) else {}
    if raw.get("claims") or raw.get("tables") or any(isinstance(entry, dict) and entry.get("source") for entry in frames.values()):
        return
    not_built = []
    for local, declared_path, absolute in declared_files(directory):
        found = hashing.find_files(absolute)
        if found is not None and found.files:
            return
        not_built.append((str(local.in_pipeline(pipeline)), declared_path))
    if not_built:
        raise NothingToSnapshot(_nothing_built_said(pipeline), not_built)


def _nothing_built_said(pipeline: str) -> str:
    return f"{pipeline} has built nothing it declares, so there is nothing to take a snapshot of. Build it first: `chartbook run`."


def _refuse_an_id_in_other_capitals(pipeline: str, store: Store) -> None:
    """Refuse the first snapshot of a pipeline in a store that has snapshots of the same ID in other capitals.

    ``acme/Rates`` beside ``acme/rates`` are two pipelines, each with its
    own history, and no site can show both: a page is named by its
    pipeline's ID, one file for the two on macOS and Windows. So every
    catalog over the store would stop, for everybody who reads it, and gc
    keeps the newest snapshot of each. An ID the store has already goes
    on being taken: its catalog says what to leave out.

    :raises SnapshotError: Naming the ID the store has.
    """
    from chartbook.store import INCREMENTS_DIR, PIPELINES_DIR, SNAPSHOTS_DIR, FolderStore, _any_length, is_snapshot_folder

    if not isinstance(store, FolderStore):
        return
    own = pipeline_folder(pipeline)
    plain = pipeline.replace("/", "+").casefold()
    for top in dict.fromkeys((SNAPSHOTS_DIR, INCREMENTS_DIR, PIPELINES_DIR)):
        place = Path(store.root) / top
        try:
            names = os.listdir(_any_length(place))
        except OSError:
            continue
        if own in names:
            return
        for name in names:
            other = name.partition("~")[0]
            if other.casefold() != plain:
                continue
            with contextlib.suppress(OSError):
                if any(is_snapshot_folder(one) for one in os.listdir(_any_length(place / name))):
                    raise SnapshotError(
                        f"The store has snapshots of {other.replace('+', '/')}, and this pipeline's ID is {pipeline}: the same but for its "
                        f"capitals. They would be two pipelines, and a catalog cannot show both. Give it that ID ([project] id in "
                        f"{MANIFEST_NAME}), or one that differs by more than capitals. Nothing was put in the store."
                    )


def check_own_name(directory: Path, pipeline: str, raw: dict) -> None:
    """Refuse a pipeline that keeps a file a snapshot would hold under ``_chartbook/``, the one name a snapshot's folder keeps for ChartBook.

    :raises SnapshotError: Naming the first such file and what to do.
    """
    named = [(str(local), declared) for local, declared, _ in declared_files(directory)]
    named += [("a document", relative) for relative in document_paths(directory, raw)[0]]
    for what, declared in named:
        parts = [part for part in re.split(r"[\\/]+", str(declared).strip()) if part not in ("", ".")]
        if parts and parts[0].lower() == OWN_DIR:
            raise SnapshotError(
                f"{pipeline} keeps {what} at {declared!r}, under {OWN_DIR}/: a snapshot's folder in the store keeps "
                f"that name for ChartBook's own files. Rename the folder (and the paths in chartbook.toml), "
                f"commit, and make the snapshot again."
            )


def _holes_there(other: Store, taken: Snapshot) -> Optional[tuple]:
    """What another store's own record of one snapshot lacks there: that record, the files, and the store; None where it lacks nothing.

    Its record is found as any is (:func:`find`), by its commit and its
    folder in the repository, and is this snapshot by its pipeline and its
    time. A store with no record of it lacks nothing: the snapshot is
    written there whole. Nor does one that keeps each file once (a bucket),
    or one that cannot be asked now, whose copy then says what is wrong.
    """
    if getattr(type(other), "holes_of", Store.holes_of) is Store.holes_of:
        return None
    try:
        for theirs in find(other, taken.commit, taken.subdirectory):
            if theirs.pipeline == taken.pipeline and theirs.made_at == taken.made_at and theirs.path is not None:
                holes = other.holes_of(theirs.path)
                return (theirs, holes, other) if holes else None
    except (SnapshotError, StoreError, OSError):
        pass
    return None


def _kept_as_an_increment(taken: Snapshot, store: Store, also: tuple = ()) -> bool:
    """Whether a snapshot is kept as an increment in a store, or in any other store of *also* that has a record of it (found as :func:`_holes_there` finds it)."""
    def asked(one: Store, path) -> bool:
        builds_on = getattr(one, "builds_on", None)
        return builds_on is not None and path is not None and builds_on(path) is not None

    if asked(store, taken.path):
        return True
    for other in also:
        try:
            for theirs in find(other, taken.commit, taken.subdirectory):
                if theirs.pipeline == taken.pipeline and theirs.made_at == taken.made_at and asked(other, theirs.path):
                    return True
        except (SnapshotError, StoreError, OSError):
            continue
    return False


def _complete_and_reads_right(taken: Snapshot, store: Store) -> bool:
    """Whether the snapshot a store has is one ``--complete`` may name in place of making one: a complete snapshot of what its record says.

    Complete by what its record is
    (:attr:`chartbook.store.KeptRecord.complete`): not an increment, and
    not one that keeps files in another snapshot's folder, as one that
    ChartBook 0.5 laid out does. And each of its own files, read and
    hashed, is what its record says
    (:meth:`chartbook.store.Store.verify_snapshot`, as ``store move`` asks
    before it takes a snapshot for there). So every byte of it is read:
    only where a complete one was asked for, since the folder is then
    named for a person to look at, to copy or to hand on.
    """
    from chartbook.store import FolderStore, read_kept_record

    if taken.path is None:
        return False
    try:
        if isinstance(store, FolderStore) and not read_kept_record(Path(taken.path)).complete:
            return False
        return not store.verify_snapshot(Path(taken.path), taken.hashes())
    except (StoreError, OSError):
        return False


def _said_built(snapshot: Snapshot) -> Snapshot:
    """The same snapshot, said to hold what a run built, so with nothing let through: an earlier one of the same bytes, commit and pins says it."""
    return dataclasses.replace(snapshot, built_with={**{key: said for key, said in snapshot.built_with.items() if key != "let_through"}, "run": True})


def _make(directory: Path, pipeline: str, code: "Code", raw: dict, store: Store, pending, made_at: str,
          built_by_run: bool, deep: bool, stood_in: Optional[dict] = None, staging: Optional[Path] = None,
          also: tuple = (), complete: bool = False, unchanged: Callable[[], None] = lambda: None, let_through: tuple = (),
          own_scores: Optional[Mapping[str, dict]] = None) -> SnapshotReport:
    """The rest of :func:`make`, once the snapshot is begun: what is put in it, and whether it is written.

    :param staging: A folder for what is staged for the snapshot, which the
        caller removes once this has returned (:func:`_staged`).
    :param also: The other stores this run sends the snapshot to: the one
        it stands on must be whole in each that has a record of it.
    :param complete: As for :func:`make`.
    :param unchanged: Raises where the folder is no longer as it was when
        the snapshot was begun; asked just before the record is written.
    """
    assets: dict[str, dict] = {}
    held: dict[str, dict] = {}
    held_companions: dict[str, dict] = {}
    not_built: list[tuple[str, str]] = []
    marked, locked = keeps_of(raw), locks_of(raw)
    earlier: list = []  # this pipeline's snapshots, read once if a dataframe asks

    not_now: list[tuple[str, str]] = []  # the dataframes whose rows could not be hashed this time, each with why
    index_columns: list[str] = []  # the dataframes whose file has the column pandas makes of an index with no name
    index_names: dict = {}  # and which columns those are
    # Each dataframe put from files of the folder: where they are, how they are read, and each as it was just before
    # it was put (_as_they_are). What is said of its rows is told from the folder while they are still so (_rows_since)
    put_from: dict = {}

    def rows(name: str, record: dict, path: Path, entry, reading: Optional[dict]) -> dict:
        """What a dataframe's record says of its rows, taken from an earlier snapshot of these bytes where there is one.

        A snapshot is of the bytes, and is made whatever becomes of this:
        where the rows could not be hashed, for want of room for the
        scratch files say, the record says nothing of them and the report
        says why. So too where the folder no longer holds the files the
        dataframe was put from once its rows are hashed there: they are
        not known to be the rows of the bytes the snapshot holds.
        """
        from chartbook import rowhash

        if not earlier:
            try:
                earlier.append(history(directory, store))
            except SnapshotError:
                earlier.append([])
        table = rowhash.Table(path, (reading or {}).get("format"), (reading or {}).get("read_options"))
        made_of_an_index = rowhash.index_columns_of(table) if record.get("content_hash") else []
        if made_of_an_index:
            index_columns.append(record.get("id") or name)
            index_names[record.get("id") or name] = made_of_an_index
        put = put_from.get(name)
        try:
            return _rows_of(name, record, path, entry, reading, earlier[0], put if put is not None and put[0] == path else None)
        except rowhash.NotNow as error:
            not_now.append((record.get("id") or name, str(error)))
            return {}
    structured_tables = {
        name for name, entry in (raw.get("tables") or {}).items()
        if isinstance(entry, dict) and hashing.table_is_structured(entry)
    } if isinstance(raw.get("tables"), dict) else set()
    for local, declared_path, absolute in declared_files(directory):
        if local.kind == "table" and local.name in structured_tables:
            continue  # kept as its bundle, below (materialize_tables)
        ref = local.in_pipeline(pipeline)
        found = hashing.find_files(absolute)
        # Some of a folder's files, which a restore that was cut short left, are not the asset: not on disk, as one that is not there
        left = hashing.cut_short(absolute) if found is not None and found.files else None
        if found is None or not found.files or left is not None:
            assets[str(local)] = asset_record(ref, pipeline, declared_path, None, True, keep=str(local) in marked, locked=str(local) in locked)
            not_built.append((str(ref), declared_path if left is None else cut_short_said(declared_path, left)))
            continue
        _refuse_a_pointer(found.files, directory)
        reading = formats.declared((raw.get("dataframes") or {}).get(local.name)) if local.kind == "dataframe" else None
        if local.kind == "dataframe":
            put_from[str(local)] = (absolute, reading, _as_they_are(found.files))  # before a byte of them is hashed
        try:
            stored = pending.put(absolute, links=LINKS)
        except OSError as error:
            # The store is handed each file where it really is, so its error names where a link leads, and no link
            for file in found.files:
                named = hashing.not_there(file, error)
                if named is not error and not os.path.exists(file):
                    raise SnapshotError(f"{local}: {named} No snapshot was made.") from None
            raise
        held[str(local)] = stored.stored
        record = asset_record(ref, pipeline, declared_path, stored, found.single, keep=str(local) in marked, reading=reading,
                              locked=str(local) in locked)
        if local.kind == "model":
            scores = (own_scores or {}).get(str(local)) or _scores(directory, (raw.get("models") or {}).get(local.name))
            if scores is not None:
                # Kept with the version, so two versions can be compared
                # after the metrics file has been written over
                record["metrics"] = scores
        if local.kind == "dataframe":
            # Its rows as well as its bytes, by period: what a rebuild can meet
            record.update(rows(str(local), record, absolute, (raw.get("dataframes") or {}).get(local.name), reading))
        if local.kind == "chart":
            chart_entry = (raw.get("charts") or {}).get(local.name)
            preview_rel = chart_entry.get("preview_path") if isinstance(chart_entry, dict) else None
            if (
                isinstance(preview_rel, str)
                and preview_rel.strip()
                and os.path.normpath(preview_rel) != os.path.normpath(declared_path)
                and not is_glob_pattern(preview_rel)
            ):
                preview_abs = directory / preview_rel
                if preview_abs.is_file():
                    _refuse_a_pointer([preview_abs], directory)
                    put = pending.put(preview_abs, links=LINKS)
                    part = {"path": preview_rel, "content_hash": put.content_hash, "size_bytes": put.size_bytes}
                    if put.stored:
                        held_companions.setdefault(str(local), {})["preview"] = put.stored
                    record["preview"] = part
        assets[str(local)] = record

    # A dataframe that is a table or a query in a DuckDB file has no file of
    # its own: it is written out as parquet into the store, so that a pin
    # copies it like any file and another pipeline reads it by name
    unread = []
    for local, record, reason in materialize_in_source(directory, pipeline, raw, pending, rows=rows, staging=staging):
        if "stored" in record:
            held[str(local)] = record.pop("stored")
        assets[str(local)] = record
        if reason is not None:
            (unread if isinstance(reason, NotRead) else not_built).append((record["id"], reason))
    if unread:
        # Its DuckDB file is there, and the engine could not read the table or the query from it: no
        # snapshot is made of a build in which a dataframe it declares is missing
        raise SourceNotRead(_said_unread(pipeline, unread), unread)

    # Structured [tables.*] (Tier 2 and 3): each bundle under _chartbook/table_bundles/<name>/, and its companions
    for local, record, reason in materialize_tables(directory, pipeline, raw, pending, staging=staging):
        if "stored" in record:
            held[str(local)] = record.pop("stored")
        for which, part in record_companions(record):
            if "stored" in part:
                held_companions.setdefault(str(local), {})[which] = part.pop("stored")
        assets[str(local)] = record
        if reason is not None:
            not_built.append((record["id"], reason))

    # First-class [claims.*] assets: stage each claim's canonical bundle under _chartbook/claims/<name>/
    for local, record, reason in materialize_claims(directory, pipeline, raw, pending, staging=staging):
        if "stored" in record:
            held[str(local)] = record.pop("stored")
        assets[str(local)] = record
        if reason is not None:
            not_built.append((record["id"], reason))

    # The code that an asset names: a pin has its hash, and a review of the asset's method is held to it
    code_of_assets.give_the_hashes(raw, code_of_assets.in_folder(raw, directory), assets, directory)

    # What each model was trained on: the hashes staleness is later judged
    # against. A version keeps the inputs it was first made with, so a later
    # snapshot of the same bytes copies the first one's record forward;
    # only bytes no snapshot has held yet take the inputs as they are now
    now = training_inputs(directory, raw, assets)
    for model_name, record in assets.items():
        if not model_name.startswith("model/") or not record.get("content_hash"):
            continue
        first = _first_holding(directory, model_name, record["content_hash"], store)
        if first is not None and first.get("trained_on"):
            record["trained_on"] = dict(first["trained_on"])
        elif model_name in now:
            record["trained_on"] = now[model_name]

    if not assets:
        raise NothingToSnapshot(
            f"{pipeline} declares nothing with a path, so there is nothing to "
            f"take a snapshot of."
        )
    if len(not_built) == len(assets):
        raise NothingToSnapshot(
            _nothing_built_said(pipeline),
            not_built,
        )

    snapshot = Snapshot(
        pipeline,
        code.commit,
        code.subdirectory,
        made_at,
        assets,
        built_with=_built_with(built_by_run, "deep" if deep else "pins", let_through),
        inputs=_inputs(directory, stood_in),
        labels=labels_of(raw),
        tags=_tags_at(directory, code.commit),
        repository=web_link(remote_to_web_url(get_git_remote_url(code.top))),
        first_commit=_first_commit(code.top),
        stored={"records": held, **({"companions": held_companions} if held_companions else {})},
    )
    # The files a writer needs that are not assets, worked out before anything
    # is compared, so that a pipeline with none is not given a new snapshot on
    # every run
    documents, documents_skipped = document_paths(directory, raw)
    # Not one dated after now: it would stand for this commit for as long as its date says
    before = [taken for taken in find(store, code.commit, code.subdirectory) if not made_in_the_future(taken)]
    # The newest record of this commit that says at least as much of its
    # repository as this one would, with nothing newer that holds other
    # bytes or other pins: a clone with a path remote, or a shallow one,
    # reuses its main checkout's, and the main checkout makes its own once.
    # A newer record with other bytes, or pinned to other snapshots (a clone
    # whose own lockfile has moved, with nothing committed), would otherwise
    # be the one a pin takes. What it was pinned to is part of what a
    # snapshot says, so one whose pins have moved since is not given back
    # Each that this could stand on is asked whether it is whole: its own files, at the sizes its
    # record says, one question for each (Store.holes_of), here and in every other store this run
    # sends it to that has a record of it already (one that has none is sent it whole). The newest
    # that is whole in each of them is stood on. One that is not is not stood on, nor written to,
    # since a snapshot's folder is not changed once its record is written; and only where none is
    # whole is a new one made from the files at hand, the report saying which file the newest of
    # them lacks, and in which store where that is not this one
    same = None
    not_whole = None
    newer, newer_why = None, ""  # the pipeline's newest snapshot, where it is a later one than that of these files
    rows_first_said, rows_first_count = None, 0  # the one of the same files that says nothing of the rows this one records
    reviews_first: list[str] = []  # the assets whose method or text that one says nothing of, and this one does
    for taken in before:
        if (
            taken.content() != snapshot.content()
            or taken.companion_content() != snapshot.companion_content()
            or _inputs_key(taken.inputs) != _inputs_key(snapshot.inputs)
        ):
            break
        # One made under another ID is not this pipeline's, whose ID has
        # changed since (a remote added, a folder renamed): it gets its own
        if taken.pipeline == snapshot.pipeline and identity_keys(snapshot) <= identity_keys(taken):
            holed = (taken, store.holes_of(taken.path), None) if taken.path is not None else (taken, [], None)
            for other in also:
                if holed[1]:
                    break
                holed = _holes_there(other, taken) or holed
            if not holed[1]:
                same, not_whole = taken, None
                break
            not_whole = not_whole or holed
    if not_whole is not None and not_whole[0].built_by_run:
        # The bytes are still the ones a run built, from these same pins: the whole one says so too
        snapshot = _said_built(snapshot)
    if same is not None:
        # The same bytes; made again only to say more than the one before:
        # its documents, that a run built them, or the commit's tags, since
        # a commit is often tagged after it is built. Or because the store
        # has lost its index or its documents, where it keeps each file
        # once (a bucket): an index is made again with the time it is made,
        # so it is not the same object, and the new snapshot holds both
        # Or the rows of a dataframe, which a snapshot made before rows were hashed does not
        # say, and one made before its entry named its dates says otherwise
        from chartbook import rowhash

        says_its_rows = all(
            not any(key in record for key in ("rows", "not_hashed"))
            or all(record.get(key) == (same.assets.get(name) or {}).get(key) for key in rowhash.FIELDS)
            for name, record in snapshot.assets.items()
        )
        # Or a model's scores, computed again since from the same bytes: a snapshot is where they are kept
        same_scores = all(
            "metrics" not in record
            or jsonfile.dumps(record["metrics"], sort_keys=True) == jsonfile.dumps((same.assets.get(name) or {}).get("metrics"), sort_keys=True)
            for name, record in snapshot.assets.items()
        )
        same_docs = True
        if documents:
            if same.documents is None:
                same_docs = False
            else:
                # Which documents it keeps, not their bytes: at one commit, with everything
                # committed, they differ only by how a checkout wrote them (CRLF in a Windows
                # clone), and two clones taking turns would make a record each time. One that
                # lacks a document this one keeps (a claim's file) says less
                present = {
                    rel for rel in documents
                    if plain_name(rel) is not None and not _through_a_link(directory, rel) and (directory / rel).is_file()
                }
                same_docs = present <= set(same.documents.get("files") or ())
        reviews_first = _said_first(snapshot, same, store)
        says_as_much = same_docs and same.tags == snapshot.tags and says_its_rows and same_scores and not reviews_first
        lost = [
            part["content_hash"] for part in (same.index, same.documents)
            if part and (not store.has(part["content_hash"], same.pipeline) or store.incomplete(part["content_hash"], part.get("size_bytes"), pipeline=same.pipeline))
        ]
        # A file the store lacked (`placed`) is kept only if this snapshot is written
        # Asked for complete, the one there is stood on only where it is a complete snapshot of what its record
        # says: complete by its record, each of its own files read and hashed. Where it is kept as an increment
        # (here, or in another store this run sends it to), keeps files in another folder, or does not read
        # right, a new, complete one is made, and that one is left as it is. Not asked, nothing is read
        tells = says_as_much and (same.built_by_run or not built_by_run) and not lost and not pending.placed
        # The pipeline's newest snapshot is another commit's: the one of a side branch, or of an old commit made
        # again for somebody's pin. Who depends on this pipeline is given that one, and nothing the owner could
        # type here changed it, since these files were in the store already. So they are made the newest again;
        # but in a folder that is only behind the newest, whose owner would move everybody back
        if made_at >= same.made_at:
            newer, newer_why = _newer_than(code, same, store, made_at)
        if newer is not None and not newer_why:
            tells = False
        wanted_complete = tells and complete and (
            _kept_as_an_increment(same, store, also) or not _complete_and_reads_right(same, store)
        )
        if tells and not wanted_complete:
            pending.discard()
            _origins_can_be_read(store, code)
            store.note_origin(code.commit, record_name(code.subdirectory), str(code.top))
            return SnapshotReport(
                same, False, not_built, skipped_labels=labels_skipped(raw), not_hashed=_not_hashed(same), not_hashed_now=not_now,
                index_columns=index_columns,
                index_column_names=index_names,
                kept=as_kept(store, same),
                asked_complete=complete,
                newer=newer,
                newer_why=newer_why,
            )
        if same.built_by_run:
            # Made again for what the one before lacks: the bytes are still
            # the ones a run built, from these same pins
            snapshot = _said_built(snapshot)
        # The dataframes whose rows this one records and that one said nothing of. A table whose rows
        # are not hashed is not of them: of it the command says why, and no rebuild meets a pin of it
        rows_first_count = sum(
            1 for name, record in snapshot.assets.items()
            if "rows" in record and not any(key in (same.assets.get(name) or {}) for key in ("rows", "not_hashed"))
        )
        if rows_first_count:
            rows_first_said = same

    # A model whose bytes no snapshot of this pipeline has had is a new version
    new_versions = []
    for name in sorted(assets):
        content_hash = assets[name].get("content_hash")
        if not name.startswith("model/") or not content_hash:
            continue
        had = [h for h, _ in versions_of(directory, name, store)]
        if content_hash not in had:
            new_versions.append((name, version_name(content_hash, had)))

    # The version's own description, and the files a writer needs, with the
    # bytes. The bytes are what a snapshot is for: an index that cannot be
    # built (a manifest a docs build would refuse) is said, not fatal. It is
    # not tried again at this commit unless the bytes change
    index_skipped = None
    stored = dict(snapshot.stored)
    try:
        index, stored["index"] = _put_index(_version_index(directory, own_scores or {}), pending, staging)
    except Exception as error:  # noqa: BLE001 - whatever the docs build would have raised
        said = str(error).strip()
        index, index_skipped = None, said.splitlines()[0].rstrip(".") if said else type(error).__name__
        stored.pop("index", None)
    if same is None:
        newer, newer_why = _newest_of_elsewhere(code, snapshot, store)  # this one takes its place
    kept_documents, stored["documents"] = _put_documents(directory, documents, pending, staging)
    snapshot = dataclasses.replace(snapshot, index=index, documents=kept_documents, stored={k: v for k, v in stored.items() if v})
    # Complete, or an increment: decided now that every file of it is listed, from the hashes and sizes
    # the record is about to carry. If the snapshot it would build on goes before the record is written,
    # or loses a file, the store writes this one complete (_FolderPending.write)
    listed: dict = {}  # this pipeline's records in the store, where deciding how it is kept lists them
    decided = to_be_kept(store, snapshot, complete, listed=listed)
    if decided.increment and getattr(pending, "undecided", False):
        pending.keep_as_increment(decided.builds_on, decided.increments_bytes)
    unchanged()
    # What a reader would refuse is not written: the one snapshot that cannot be read stops `store gc` for the whole store
    if wrong := next(filter(None, (misshapen(record) for record in snapshot.assets.values())), None):
        raise SnapshotError(f"No snapshot was made, since none could be read again: {wrong}. Correct its entry in chartbook.toml")
    _origins_can_be_read(store, code)
    path = pending.write(snapshot.to_document())
    store.note_origin(code.commit, record_name(code.subdirectory), str(code.top))
    snapshot = dataclasses.replace(snapshot, path=path)
    # As its record says it is kept, and whether it is complete because the increments had added up
    kept = dataclasses.replace(as_kept(store, snapshot), added_up=decided.added_up)
    beside, rows_said = _rows_since(directory, snapshot, store, put_from)
    return SnapshotReport(
        snapshot,
        True,
        not_built,
        new_versions,
        labels_skipped(raw),
        index_skipped=index_skipped,
        documents_skipped=documents_skipped,
        not_hashed=_not_hashed(snapshot),
        not_hashed_now=not_now,
        rows_said=rows_said,
        rows_beside=beside,
        index_columns=index_columns,
        index_column_names=index_names,
        rows_first_said=rows_first_said,
        rows_first_count=rows_first_count,
        reviews_first=reviews_first,
        not_whole=not_whole,
        newer=newer,
        newer_why=newer_why,
        kept=kept,
        asked_complete=complete,
        repositories=repositories_under(snapshot, store, listed.get("records")),
    )


def _is_before(top: Path, commit: str, other: str) -> bool:
    """Whether one commit is another, or comes before it, in a repository's history; False where git cannot say."""
    try:
        _git(top, "merge-base", "--is-ancestor", commit, other)
    except SnapshotError:
        return False
    return True


def _newest_of_elsewhere(code: "Code", snapshot: Snapshot, store: Store) -> tuple[Optional[Snapshot], str]:
    """The pipeline's newest snapshot as another is made, where that one does not come after it; and why, in the words of :func:`_newer_than`.

    A snapshot of an old commit, built again for somebody's pin, or the
    first one of a feature branch, is the newest as it is made, and
    everybody who depends on the pipeline is given it by their next
    update. ``unknown``: this clone does not have its commit, a
    colleague's that is not pulled here. ``follows``: a later commit than
    this one. ``main``: of the main branch, and this one is of another.
    None where this one comes after it, or that cannot be told.

    Its record is the one read, of all there are: a store may be a synced folder.
    """
    from chartbook.store import INCREMENTS_DIR, OWN_DIR, PIPELINES_DIR, RECORD_FILE, SNAPSHOTS_DIR, FolderStore, _any_length, is_snapshot_folder, read_kept_record

    if not isinstance(store, FolderStore):
        return None, ""
    folders = []
    for top in dict.fromkeys((SNAPSHOTS_DIR, INCREMENTS_DIR, PIPELINES_DIR)):
        place = Path(store.root) / top / pipeline_folder(snapshot.pipeline)
        with contextlib.suppress(OSError):
            folders += [(name, place / name / OWN_DIR / RECORD_FILE) for name in os.listdir(_any_length(place)) if is_snapshot_folder(name)]
    for _, path in sorted(folders, reverse=True):
        with contextlib.suppress(SnapshotError, StoreError, OSError, ValueError):
            if read_kept_record(path).made_by == "pin":
                continue
            taken = read(path)
            if taken.pipeline != snapshot.pipeline or taken.subdirectory != snapshot.subdirectory or made_in_the_future(taken):
                continue
            if identity_keys(taken) and identity_keys(snapshot) and not identity_keys(taken) & identity_keys(snapshot):
                continue
            if taken.commit == code.commit:
                return None, ""
            try:
                _git(code.top, "cat-file", "-e", taken.commit + "^{commit}")
            except SnapshotError:
                return taken, "unknown"
            if _is_before(code.top, code.commit, taken.commit):
                return taken, "follows"
            tips = _main_branch(code.top)
            on_main = [any(_is_before(code.top, commit, tip) for tip in tips) for commit in (code.commit, taken.commit)]
            return (taken, "main") if on_main == [False, True] else (None, "")
    return None, ""


def _newer_than(code: "Code", same: Snapshot, store: Store, now: str) -> tuple[Optional[Snapshot], str]:
    """The newest snapshot of a pipeline in a store, where it was made after *same* and at another commit; and why *same*'s files are not to be made the newest again.

    Only the records made since are read: a snapshot's folder says when it
    was made. One another repository made under this ID is not this
    pipeline's, one dated after now is no pin's newest, and one that cannot
    be read says nothing.

    A folder on a side branch, or on an old commit, does not take the
    place of the main branch's newest: whoever types ``chartbook snapshot``
    in a feature branch that is behind would move everybody back. The main
    branch takes its place back from both.

    :param now: When the snapshot being made is dated.
    :returns: The snapshot, or None where *same* is the newest; and ``""``
        where *same*'s files are to be the newest again, else why not:
        ``unknown`` where this clone does not have its commit, ``ahead``
        where a clock ahead of this one dated it later than now, so that
        none made now would be the newest, ``follows`` where the folder is
        on a commit before it, and ``main`` where it is of the main branch
        and the folder is of another.
    """
    from chartbook.store import INCREMENTS_DIR, OWN_DIR, PIPELINES_DIR, RECORD_FILE, SNAPSHOTS_DIR, FolderStore, _any_length, is_snapshot_folder, read_kept_record

    def order(taken: Snapshot) -> tuple:
        return taken.made_at, _count(taken.path, taken.made_at)

    paths = []
    if isinstance(store, FolderStore):
        since = same.made_at[:10] + "T" + same.made_at[11:19].replace(":", "")
        for top in dict.fromkeys((SNAPSHOTS_DIR, INCREMENTS_DIR, PIPELINES_DIR)):
            place = Path(store.root) / top / pipeline_folder(same.pipeline)
            with contextlib.suppress(OSError):
                paths += [
                    place / name / OWN_DIR / RECORD_FILE for name in os.listdir(_any_length(place))
                    if is_snapshot_folder(name) and name[:17] >= since
                ]
    else:
        paths = store.all_snapshot_files()
    later = []
    for path in paths:
        with contextlib.suppress(SnapshotError, StoreError, OSError, ValueError):
            if isinstance(store, FolderStore) and read_kept_record(path).made_by == "pin":
                continue  # made by a pin, from a clone: no snapshot of the owner's
            taken = read(path)
            if (
                taken.pipeline == same.pipeline and taken.subdirectory == same.subdirectory and not made_in_the_future(taken)
                and (not identity_keys(taken) or not identity_keys(same) or identity_keys(taken) & identity_keys(same))
            ):
                later.append(taken)
    newest = max(later, key=order, default=None)
    if newest is None or order(newest) <= order(same) or newest.commit == code.commit:
        return None, ""
    try:
        _git(code.top, "cat-file", "-e", newest.commit + "^{commit}")
    except SnapshotError:
        return newest, "unknown"
    if newest.made_at > now:
        return newest, "ahead"
    before = _is_before(code.top, code.commit, newest.commit)
    tips = _main_branch(code.top)
    if any(_is_before(code.top, newest.commit, tip) for tip in tips):
        # Of the main branch: only a later commit of that branch takes its place
        if before:
            return newest, "follows"
        return newest, "" if any(_is_before(code.top, code.commit, tip) for tip in tips) else "main"
    if before and code.commit not in tips:
        return newest, "follows"  # a folder left behind, or an old commit somebody is looking at
    return newest, ""  # a side branch's, seen from the main branch or from another side branch


def _main_branch(top: Path) -> list[str]:
    """The commits a repository's main branch is at: here, and where it is pulled from as last fetched; none where git does not say which branch that is."""
    def asked(*arguments: str) -> str:
        try:
            return _git(top, *arguments).strip()
        except SnapshotError:
            return ""

    name = asked("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").partition("/")[2]
    if not name:
        here = asked("for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").splitlines()
        there = asked("for-each-ref", "--format=%(refname:lstrip=3)", "refs/remotes/origin").splitlines()
        # With no remote that says: the names git itself gives a first branch, or the only branch there is
        name = next((one for one in ("main", "master", asked("config", "init.defaultBranch")) if one in [*here, *there]), here[0] if len(here) == 1 else "")
    if not name:
        return []
    return [tip for tip in (asked("rev-parse", "-q", "--verify", f"{ref}/{name}^{{commit}}") for ref in ("refs/heads", "refs/remotes/origin")) if tip]


def _outputs_as_they_are(directory: Path, manifest: Mapping) -> dict:
    """Each file in the pipeline's folder that its snapshot takes, with its size and time as the disk has them now; None for a path with nothing there."""
    paths = [absolute for _, _, absolute in declared_files(directory)]
    for section in ("tables", "claims", "charts", "sources"):
        entries = manifest.get(section)
        for entry in entries.values() if isinstance(entries, Mapping) else ():
            for key, value in entry.items() if isinstance(entry, Mapping) else ():
                if (key == "path" or key.endswith("_path")) and isinstance(value, str) and value.strip() and safe_relative(value) is not None:
                    paths.append(directory / value)
    seen = {}
    for path in paths:
        try:
            found = hashing.find_files(path)
        except (OSError, ValueError):
            found = None  # said by what takes it
        seen[str(path)] = None if found is None else _as_they_are(found.files)
    return seen


def _as_they_are(files) -> Optional[dict]:
    """Each of some files with its size and when it was last written, as the disk has them now; None where one cannot be asked about."""
    seen = {}
    for file in files:
        try:
            looked = os.stat(file)
        except OSError:
            return None
        seen[str(file)] = (looked.st_size, looked.st_mtime_ns)
    return seen


def _at_hand(put: Optional[tuple]):
    """What gives a dataframe's table where it was put from, in the pipeline's folder, for as long as it is there as it was put; None for a dataframe put from no file of the folder.

    Asked, it gives the table to read (:class:`chartbook.rowhash.Table`)
    where the folder holds the files the dataframe was put from, no more
    and no fewer, each at the size and the time it had just before it was
    put. It gives None once any of that is no longer so (a build under
    way again while the snapshot is made), and whoever asks reads the
    store's copy.

    A look, and no proof: a file written again and put back at the size
    and the time it had passes it with other bytes. So it chooses where a
    line of output is read, and what is read there is remembered as the
    snapshot's by nobody (:func:`chartbook.standins.rows_compared`).

    :param put: Where its files are, how they are read, and each as it was
        (:func:`_as_they_are`), as :func:`_make` notes them.
    """
    if put is None or put[2] is None:
        return None
    path, reading, _ = put

    def table():
        from chartbook import rowhash

        if not _still_as_put(put):
            return None
        return rowhash.Table(path, (reading or {}).get("format"), (reading or {}).get("read_options"))

    return table


def _still_as_put(put: tuple) -> bool:
    """Whether the folder holds the files a dataframe was put from, no more and no fewer, each at the size and the time it had just before it was put.

    :param put: As :func:`_make` notes it: where its files are, how they
        are read, and each as it was (:func:`_as_they_are`), which is None
        where one could not be asked about, and then nothing is known.
    """
    path, _, as_put = put
    if as_put is None:
        return False
    found = hashing.find_files(path)
    return found is not None and _as_they_are(found.files) == as_put


def _rows_since(directory: Path, taken: Snapshot, store: Store, put_from: Optional[dict] = None) -> tuple:
    """The snapshot of this pipeline before one just made, and what each dataframe's rows are beside it: ``(snapshot, [(asset ID, what)])``.

    Only a dataframe whose file is another than the one before is told
    of: ``24 new rows, through 2026-11-11; earlier rows unchanged``, or
    ``earlier rows changed: …`` (:func:`chartbook.standins.since`). Telling
    it reads nothing where the two records already show every period to
    be the same. Otherwise the new table is read, every file of it, and
    its rows hashed in the periods still to be told, which for a table
    that gained rows is its last. Nothing here stops a snapshot: what
    cannot be told is left unsaid.

    **The table is read where it was put from, in the pipeline's folder,
    and not in the store,** where its files are still as they were put
    (:func:`_at_hand`). Its rows were hashed there a moment ago; the store
    may be a folder a sync service keeps, where reading the table back was
    more than a dozen questions of the disk for each of its files, and
    every byte of it. Where the folder has changed since, the store's
    copy is read, as it always was. What is read in the folder is said and
    is not remembered: only what the store's copy gave is taken later for
    what the snapshot's rows are. A table written out of a DuckDB file has
    no file in the folder, and is read in the store.

    :param put_from: The dataframes put from files of the folder, by name,
        each as :func:`_make` notes it.
    """
    from chartbook import standins

    try:
        earlier = [one for one in history(directory, store) if one.made_at < taken.made_at]
    except (SnapshotError, OSError):
        return None, []
    if not earlier:
        return None, []
    before = earlier[-1]
    told = []
    read = standins.reads_here(store)  # a line of output is not worth fetching a table for
    for name, record in sorted(taken.assets.items()):
        if (record.get("ref") or {}).get("kind") != "dataframe" or name not in before.assets:
            continue
        # A snapshot is made whatever becomes of what is said of it: since() raises nothing
        what = standins.since(before.assets[name], record, taken, store, read=read, at_hand=_at_hand((put_from or {}).get(name)))
        if what:
            told.append((record["id"], what))
    try:
        moved = {
            name for name, record in taken.assets.items()
            if name in before.assets and record.get("content_hash") != before.assets[name].get("content_hash")
            and not (record.get("rows") and record["rows"] == before.assets[name].get("rows"))  # the same rows, in other bytes
        }
        for name, sources in kept_from_what_moved(read_merged_manifest(directory)[0], moved) if moved else ():
            if name in taken.assets and name in before.assets:
                trained_on = taken.assets[name].get("trained_on")
                if isinstance(trained_on, dict) and all(
                    source in taken.assets and taken.assets[source].get("content_hash") in (trained_on.get(source), trained_on.get(taken.assets[source].get("id")))
                    for source in sources
                ):
                    continue  # a model trained on just these files: it is the snapshot before that had others beside it
                told.append((taken.assets[name]["id"], kept_said(sources)))
    except (OSError, ValueError):
        pass  # a manifest that cannot be read is said by what reads it
    return (before, told) if told else (None, [])


def _not_hashed(taken: Snapshot) -> list:
    """The dataframes of a snapshot whose rows have no hash, each with why."""
    return [
        (record["id"], record["not_hashed"])
        for name, record in sorted(taken.assets.items()) if isinstance(record.get("not_hashed"), str)
    ]


def _rows_of(name: str, record: dict, path: Path, entry, reading: Optional[dict], earlier: list, put: Optional[tuple] = None) -> dict:
    """What a dataframe's record says of its rows: their hash by period, up to its last date (:mod:`chartbook.rowhash`).

    ``date_col``, ``as_of``, ``rows`` and ``row_count``; or ``not_hashed``,
    why its rows have no hash, with the ``date_col`` they would be dated
    by; or nothing, for a file that cannot be read as a table
    (``docs_src/design/pins-and-rebuilds.md``, "A dataframe's record").
    Hashing reads every row, so what an earlier snapshot of the same bytes
    said, read the same way and dated by the same column, is taken as it
    is: its rows, or why it has none. The column is the one that dates
    the rows now, which is the entry's ``date_col`` where the table has it
    and it holds dates: so an entry that declares one since, or another,
    is hashed again, and one that names a column of numbers is not hashed
    again at every snapshot.

    **The rows are hashed in the pipeline's folder, once its files are
    put, and are said only where the folder still holds those files.**
    *put* says each as it was just before it was put, and the folder is
    looked at again when the rows are hashed: the same files, no more and
    no fewer, each at that size and time, and the rows are those of the
    bytes the snapshot holds. A build that writes the table again while
    the snapshot is made gave the record the rows of a file it does not
    hold; now nothing is said of the rows this time, with why, and a
    snapshot of the same bytes made again says them. (Reading them from
    what the store was given instead is not built: before the record, the
    store has the files under other names, or in an earlier snapshot's
    folder that nothing has looked at.)

    :param record: Its record so far, with its ``content_hash``.
    :param path: Its file, glob or folder, on disk.
    :param entry: Its entry in the manifest, for its ``date_col``.
    :param reading: Its ``format`` and ``read_options``, if it has them.
    :param earlier: This pipeline's snapshots, oldest first.
    :param put: Its files as they were just before they were put
        (:func:`_make` notes them); None for a table put from no file of
        the folder, which is hashed without the look.
    :raises chartbook.rowhash.NotNow: If its rows could not be hashed this
        time, for no fault of the table's, or were hashed from a folder
        that no longer holds the files put.
    """
    from chartbook import rowhash

    if not record.get("content_hash"):
        return {}
    declared = entry.get("date_col") if isinstance(entry, dict) else None
    declared = declared if isinstance(declared, str) and declared else None
    reading = reading or {}
    table = rowhash.Table(path, reading.get("format"), reading.get("read_options"))

    def folder_changed() -> None:
        """The files the rows would be read from are not the ones that were put.

        A read that fails is nothing to say of a file that was never a table.
        The same failure after those files have gone, or been replaced, is
        this snapshot's: the rows of the bytes it holds were not read, and
        the report says why.
        """
        if put is not None and not _still_as_put(put):
            raise rowhash.NotNow("its files in the pipeline's folder changed while the snapshot was made")

    try:
        dated = rowhash.dated_by(table, declared)
    except rowhash.NotRead:
        folder_changed()
        return {}
    except rowhash.NotHashed:
        dated = None  # a file not read at all, its footer too large: said below, with why
    except (OSError, MemoryError, RuntimeError) as error:
        if rowhash._this_machines(error) is None:
            folder_changed()
            return {}
        # A file that may not be opened now, no memory, no scratch dir: this machine's, this time
        raise rowhash.NotNow(f"{type(error).__name__}: {rowhash._first_line(error)}") from None
    for taken in reversed(earlier):
        before = taken.assets.get(name) or {}
        if before.get("content_hash") != record["content_hash"] or before.get("location") != record.get("location"):
            continue
        said = {key: before[key] for key in rowhash.FIELDS if key in before}
        if ("rows" in said or "not_hashed" in said) and said.get("date_col") == dated:
            return said
    folder_changed()
    said = rowhash.fields_of(
        table,
        declared,
        content_hash=record.get("content_hash"),
        location=record.get("location"),
        verify=folder_changed,
    )
    folder_changed()
    return said


#: The one file in a snapshot's index object.
INDEX_FILE = "index.json"


def _version_index(directory: Path, own_scores: Mapping[str, dict]) -> dict:
    """The pipeline's own index as a docs build of its folder would write it now, published.

    Published: no path of this machine is in it, so it may sit in a store a
    team shares. A model's versions in it are those made before this
    snapshot, since this one is not written yet. Every file is hashed again,
    as a docs build hashes it; the cost of that is the price of an index
    that says exactly what a build of this commit would say. The manifest's
    warnings are passed on, saying where they come from.

    :param own_scores: As for :func:`make`: a model's page shows the scores the snapshot records.
    """
    import os
    import warnings

    from chartbook import index as index_module
    from chartbook.config import UNTRUSTED_ENV_VAR, trust_of, untrusted_source
    from chartbook.manifest import apply_code_change_times, load_manifest

    # A folder the user has not trusted is indexed as a docs build of it renders it, as files from a store are:
    # no query of its sources is run, and no file outside it is read (docs_src/design/trust.md)
    untrusted = not untrusted_source() and trust_of(directory) is None
    before = os.environ.get(UNTRUSTED_ENV_VAR)
    if untrusted:
        os.environ[UNTRUSTED_ENV_VAR] = "1"
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            manifest = load_manifest(directory)
            of_the_manifest = len(caught)
            apply_code_change_times(manifest)
            built = index_module.build_index(manifest, cache=hashing.HashCache())
    finally:
        if untrusted:
            if before is None:
                os.environ.pop(UNTRUSTED_ENV_VAR, None)
            else:
                os.environ[UNTRUSTED_ENV_VAR] = before
    for number, warning in enumerate(caught):
        # The manifest's own are its words, as a command that has read it before says them
        said = str(warning.message) if number < of_the_manifest else f"While recording the version's index: {warning.message}"
        warnings.warn(said, UserWarning, stacklevel=3)
    for record in built["records"]:
        if record.get("kind") == "Model" and f"model/{record['ref']['name']}" in own_scores:
            record["metrics"] = jsonfile.in_words(own_scores[f"model/{record['ref']['name']}"])
    return index_module.published(built)


def _put_index(published: dict, pending: PendingSnapshot, staging: Optional[Path] = None) -> tuple[dict, Optional[dict]]:
    """Put an index in a snapshot being made, as ``_chartbook/index.json``; its record, and where it is kept.

    :param staging: Where the file is written first (:func:`_staged`).
    """
    from chartbook import index as index_module

    with _staged(staging, "index", pending, prefix="chartbook-index-") as scratch:
        path = Path(scratch) / INDEX_FILE
        index_module.write_index(published, path)
        stored = pending.put(path, place=f"{OWN_DIR}/{INDEX_FILE}", links=LINKS)
    return {"content_hash": stored.content_hash, "size_bytes": stored.size_bytes}, stored.stored


def safe_relative(text: object) -> Optional[str]:
    """A path from a manifest or a record, if it is a plain path inside a folder; else None.

    Judged by its text alone, since it may come from a store a team shares
    or from a manifest written to mislead: nothing absolute on any system
    (``/x``, ``\\x``, ``C:x``, ``C:\\x``), no ``..`` anywhere, no part named
    ``.git``, no ``:`` (a Windows drive, an alternate stream, git's pathspec
    magic). ``/`` and ``\\`` both separate parts.

    :returns: The path with ``/`` between its parts and no ``.`` part.
    """
    from pathlib import PurePosixPath, PureWindowsPath

    if not isinstance(text, str) or not text.strip() or "\0" in text:
        return None
    text = text.strip()
    for pure in (PurePosixPath(text), PureWindowsPath(text)):
        if pure.drive or pure.root:
            return None
    parts = [part for part in re.split(r"[\\/]+", text) if part not in ("", ".")]
    if not parts:
        return None
    for part in parts:
        if part == ".." or ":" in part or _is_dot_git(part):
            return None
    return "/".join(parts)


#: Code points HFS+ drops from a name, so that ``.g\u200cit`` is ``.git`` there (git's ``is_hfs_dotgit``).
_HFS_IGNORED = re.compile("[\u200c-\u200f\u202a-\u202e\u206a-\u206f\ufeff]")


def _is_dot_git(part: str) -> bool:
    """Whether a name is, or a filesystem may take it for, ``.git``.

    As git judges it: case does not count; HFS+ drops certain invisible code
    points; NTFS drops trailing dots and spaces and has the short name
    ``git~1``.
    """
    name = _HFS_IGNORED.sub("", part).lower().rstrip(". ")
    return name == ".git" or name.startswith("git~")


def plain_name(name: str) -> Optional[str]:
    """A name exactly as git or a store gave it, if it is already a plain path; else None.

    :func:`safe_relative` puts a path written by a person in order. A name
    a program gave is not put in order: one that differs from its plain
    form (a trailing space, a ``\\`` on a system where it is a letter) may
    name some other file, an ignored one, once put in order.
    """
    return name if safe_relative(name) == name else None


def _through_a_link(root: Path, relative: str) -> bool:
    """Whether a path inside *root* is a link, or is under one."""
    current = root
    for part in relative.split("/"):
        current = current / part
        if current.is_symlink():
            return True
    return False


#: Why a document is not kept, by the reason's key.
NOT_A_PLAIN_PATH = "not a plain path inside the pipeline's folder"
A_LINK = "a link, or under one: only files that are themselves in the folder are kept"
NOT_A_FILE = "not a file"
NOT_TRACKED = "not tracked by git"


def document_paths(
    directory: Union[str, Path], raw: Optional[dict] = None
) -> tuple[list[str], list[tuple[str, str]]]:
    """The files of a pipeline a writer needs that are not assets, as git tracks them.

    The manifest and the lockfile; the README; every write-up an asset
    names (``docs_path``); the pipeline's own site pages, every file under
    its ``site_dir`` (``docs_src/site/`` by default); the logo and the
    favicon if the manifest names them; each picture a notebook's markdown
    shows from the pipeline's folder (``../assets/figure.png``), so that a
    version's site shows it too. Read from the manifest's text, so
    that a manifest a docs build would refuse still has its documents kept.

    What is taken: only files git tracks, so nothing ignored, a ``.env``
    above all, can reach the store (a picture whose very bytes git tracks
    under another name is no more than that: :func:`_copies_of_tracked`); only files that are themselves in the
    folder, so no link and nothing under a link; only plain paths
    (:func:`safe_relative`), asked of git literally, so that no glob
    character or pathspec magic reaches past what was named.

    :returns: The paths kept, relative to the pipeline's folder, with ``/``,
        sorted; and each path not kept, with why.
    """
    from chartbook.resolve import ASSET_TABLES

    directory = Path(directory)
    include_files: list[Path] = []
    try:
        merged_raw, _, include_files, _ = read_merged_manifest_with_files(directory)
        raw = merged_raw if raw is None else {**raw, **{t: merged_raw.get(t, {}) for t in ASSET_TABLES if merged_raw.get(t)}}
    except (OSError, ValueError):
        raw = raw if raw is not None else _read_manifest_file(directory)
    project = raw.get("project") or {}
    wanted = {MANIFEST_NAME, "chartbook.lock"}
    for key, default in (("readme", "README.md"), ("site_dir", "docs_src/site"), ("logo", ""), ("favicon", "")):
        value = project.get(key) if isinstance(project.get(key), str) and project[key].strip() else default
        if value:
            wanted.add(value.strip())
    for table in ASSET_TABLES:
        for entry in (raw.get(table) or {}).values():
            if isinstance(entry, dict) and isinstance(entry.get("docs_path"), str) and entry["docs_path"].strip():
                wanted.add(entry["docs_path"].strip())

    # Include multi-file [project] includes TOML manifests and claim/structured-table git-tracked files
    extra_files_rel: set[str] = set()
    base_resolved = directory.resolve()
    for inc_f in include_files:
        try:
            rel = inc_f.resolve().relative_to(base_resolved).as_posix()
        except ValueError:
            continue
        extra_files_rel.add(rel)
        wanted.add(rel)
    for entry in (raw.get("claims") or {}).values():
        if not isinstance(entry, dict):
            continue
        for field_name in ("body_path", "data_path", "table_path", "docs_path"):
            val = entry.get(field_name)
            if isinstance(val, str) and val.strip():
                extra_files_rel.add(val.strip())
                wanted.add(val.strip())
    # For [tables.*]: include docs_path (above), Tier 2 structured path (.csv/.toml), and Tier 3 data_path —
    # NEVER Tier 1/3 display path or preview_path (those are laid out exclusively by _place_asset).
    # A build makes most of them, so git tracks none: the snapshot has them as the table's own files, and no more is said
    of_a_table: set[str] = set()
    for entry in (raw.get("tables") or {}).values():
        if not isinstance(entry, dict):
            continue
        dp = entry.get("data_path")
        if isinstance(dp, str) and dp.strip():
            of_a_table.add(dp.strip())
            wanted.add(dp.strip())
        elif isinstance(entry.get("path"), str) and entry["path"].strip():
            p_low = entry["path"].strip().lower()
            if p_low.endswith((".csv", ".toml")):
                of_a_table.add(entry["path"].strip())
                wanted.add(entry["path"].strip())

    pictures = _notebook_pictures(directory, raw) | _markdown_pictures(directory, raw)
    wanted.update(pictures)

    explicit = {project.get(key, "").strip() for key in ("readme", "site_dir", "logo", "favicon") if isinstance(project.get(key), str)}
    explicit.update(extra_files_rel)
    for table in ASSET_TABLES:
        for entry in (raw.get(table) or {}).values():
            if isinstance(entry, dict) and isinstance(entry.get("docs_path"), str):
                explicit.add(entry["docs_path"].strip())

    # Include discovered review TOML files (default ./reviews/*.toml or [project] reviews)
    try:
        from chartbook.reviews import discover_review_files

        for rf in discover_review_files(raw, directory, source=str(directory / MANIFEST_NAME)):
            rel_rf = rf.relative_to(directory.resolve()).as_posix()
            wanted.add(rel_rf)
            explicit.add(rel_rf)
    except ValueError:
        pass

    skipped: list[tuple[str, str]] = []
    asked = []
    for path in sorted(wanted):
        plain = safe_relative(path)
        if plain is None:
            skipped.append((path, NOT_A_PLAIN_PATH))
        else:
            asked.append((path, plain))
    if not asked:
        return [], skipped
    listed = _git(directory, "--literal-pathspecs", "ls-files", "-z", "--", *sorted({p for _, p in asked}))
    names = sorted({name for name in listed.split("\0") if name})
    root = Path(os.path.realpath(directory))
    kept = []
    for name in names:
        plain = plain_name(name)
        if plain is None:
            skipped.append((name, NOT_A_PLAIN_PATH))
        elif _through_a_link(directory, plain):
            skipped.append((plain, A_LINK))
        elif not (directory / plain).is_file():
            skipped.append((plain, NOT_A_FILE))
        elif not Path(os.path.realpath(directory / plain)).is_relative_to(root):
            skipped.append((plain, NOT_A_PLAIN_PATH))
        else:
            kept.append(plain)
    kept.extend(_copies_of_tracked(directory, {plain for path, plain in asked if path in pictures} - set(names)))
    kept.sort()
    # A path the manifest names, that is there and that git does not track, is said too
    tracked = {place.as_posix() for name in names for place in (PurePosixPath(name), *PurePosixPath(name).parents)}
    for path, plain in asked:
        if path in explicit and os.path.lexists(directory / plain):
            if plain.rstrip("/") not in tracked:
                skipped.append((plain, NOT_TRACKED))
    return kept, skipped


def _copies_of_tracked(directory: Path, untracked: set) -> list[str]:
    """Of pictures that git does not track, those with the bytes of one that it does: a build copied ``assets/`` beside its notebook.

    The page of a version shows them by the copy's name, and what is kept is
    in the repository already, so nothing that git ignores is shared by it.
    """
    import filecmp

    def is_plain_file(name: str) -> bool:
        path = directory / name
        return not _through_a_link(directory, name) and path.is_file() and Path(os.path.realpath(path)).is_relative_to(root)

    root = Path(os.path.realpath(directory))
    left = sorted(name for name in untracked if is_plain_file(name))
    if not left:
        return []  # git is not asked: most notebooks show none
    by_size: dict = {}
    kinds = {Path(name).suffix.lower() for name in left}
    for name in _git(directory, "ls-files", "-z").split("\0"):
        if name and Path(name).suffix.lower() in kinds and plain_name(name) is not None and is_plain_file(name):
            by_size.setdefault((directory / name).stat().st_size, []).append(directory / name)
    return [
        name for name in left
        if any(filecmp.cmp(directory / name, tracked, shallow=False) for tracked in by_size.get((directory / name).stat().st_size, []))
    ]


def _notebook_pictures(directory: Path, raw: dict) -> set:
    """The pictures the notebooks a manifest names show from the pipeline's folder, by their paths in it.

    Read from each notebook as it is built now; one not built, or not a
    notebook, names none. Only git's tracked files are kept of them
    (:func:`document_paths`).
    """
    from chartbook.sitefiles import notebook_pictures, read_notebook

    found: set = set()
    for name, entry in (raw.get("notebooks") or {}).items():
        if not isinstance(entry, dict):
            continue
        path = entry.get("path") if isinstance(entry.get("path"), str) and entry["path"].strip() else f"_output/{name}.ipynb"
        plain = safe_relative(path)
        if plain is None or not plain.endswith(".ipynb") or _through_a_link(directory, plain):
            continue
        notebook = read_notebook(directory / plain)
        if notebook is not None:
            found.update(notebook_pictures(notebook, directory / plain, directory, untrusted=True).values())
    return found


def readme_missing(directory: Path, raw: Optional[dict] = None) -> Optional[str]:
    """What is wrong when the pipeline has no README, in a sentence; None when it has one.

    The README is a site's front page (``run --check`` and ``docs build`` stop
    without it): a snapshot made without one was kept, and its version then had
    no site in any catalog, and ``get-docs`` no page, with no word until then.
    """
    raw = raw if raw is not None else _read_manifest_file(directory)
    project = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    named = project.get("readme") if isinstance(project.get("readme"), str) and project["readme"].strip() else "README.md"
    plain = safe_relative(named.strip())
    if plain is not None and (Path(directory) / plain).is_file():
        # As the snapshot keeps it: git tracks it and it is no link (document_paths); one git ignores is not kept
        try:
            if plain in document_paths(directory, raw)[0]:
                return None
        except Exception:  # noqa: BLE001 - no git to ask: the file is there, which is what can be said
            return None
    return (
        f"it has no {named.strip()}, which is its site's front page: this version will have no site in a "
        f"catalog. Write one (a title and a line on what the pipeline makes will do), commit, then `chartbook run` and `chartbook snapshot` again."
    )


def _markdown_pictures(directory: Path, raw: dict) -> set:
    """The pictures the write-ups, notes and README a manifest names show from the pipeline's folder, by their paths in it.

    A version's site is built from what its snapshot keeps (``versions.render``):
    a picture a write-up shows that was not kept is a broken one there. Each
    text is read as it is now, from a plain path not through a link; only
    git's tracked files are kept of them (:func:`document_paths`).
    """
    from chartbook.resolve import ASSET_TABLES
    from chartbook.sitefiles import _NOTEBOOK_READ_LIMIT, markdown_pictures

    texts: list[tuple[str, Path]] = []

    def read(path) -> None:
        plain = safe_relative(path) if isinstance(path, str) and path.strip() else None
        if plain is None or _through_a_link(directory, plain):
            return
        try:
            if (directory / plain).is_file() and (directory / plain).stat().st_size <= _NOTEBOOK_READ_LIMIT:
                texts.append((jsonfile.read_text(directory / plain, errors="replace"), directory / plain))
        except OSError:
            pass

    project = raw.get("project") or {}
    read(project.get("readme") if isinstance(project.get("readme"), str) and project["readme"].strip() else "README.md")
    # The site's own pages, whose pictures outside the site folder are not kept with it
    site = safe_relative(project["site_dir"]) if isinstance(project.get("site_dir"), str) and project["site_dir"].strip() else "docs_src/site"
    if site is not None and not _through_a_link(directory, site) and (directory / site).is_dir():
        for page in sorted((directory / site).rglob("*.md"))[:1000]:
            read(page.relative_to(directory).as_posix())
    try:
        merged_raw, _ = read_merged_manifest(directory)
        merged_raw = {**raw, **{t: merged_raw.get(t, {}) for t in ASSET_TABLES if merged_raw.get(t)}}
    except (OSError, ValueError):
        merged_raw = raw
    for table in ASSET_TABLES:
        for entry in (merged_raw.get(table) or {}).values():
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("docs"), str) and entry["docs"].strip():
                texts.append((entry["docs"], directory / MANIFEST_NAME))
            read(entry.get("docs_path"))
            if table == "notes":
                read(entry.get("path"))
            if table == "claims":
                if isinstance(entry.get("body"), str) and entry["body"].strip():
                    texts.append((entry["body"], directory / MANIFEST_NAME))
                read(entry.get("body_path"))
    found: set = set()
    for text, written_in in texts:
        try:
            found.update(markdown_pictures([text], written_in, directory, untrusted=True).values())
        except (OSError, ValueError):
            continue
    return found


#: The most a snapshot's stored index is read of: more than a pipeline's
#: index, and little enough that parsing it (JSON takes many times its
#: size in memory) does not trouble the machine reading it
STORED_INDEX_LIMIT = 8 * 1024 * 1024


def _read_regular_file(path: Path, limit: int) -> bytes:
    """A file's bytes, only if it is a regular file of at most ``limit`` bytes, not read through a link.

    As :func:`_copy_regular_file` copies: looked at, opened without following
    a final link (and without waiting, should it have become a pipe), and the
    two must be one file. What a store holds was written by whoever can
    write to it, so a link out of it, a device or a pipe is not read.

    :raises OSError: If it is not such a file, or is longer.
    """
    import stat

    looked = os.lstat(path)
    if not stat.S_ISREG(looked.st_mode) or looked.st_size > limit:
        raise OSError(f"{path} is not a regular file of at most {limit} bytes")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as reader:
        opened = os.fstat(reader.fileno())
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (looked.st_dev, looked.st_ino):
            raise OSError(f"{path} changed while it was opened")
        read = reader.read(limit + 1)
    if len(read) > limit:
        raise OSError(f"{path} is longer than {limit} bytes")
    return read


def _machine_mark() -> Optional[str]:
    """Six hex digits that tell this machine from another, in the name of what a copy is still writing (:func:`_arriving`); None where the machine has no name to make them of."""
    try:
        from chartbook.store import this_machine

        name = this_machine(create=False)
    except Exception:  # noqa: BLE001 - no home folder, no name: nothing here is worth stopping a copy for
        return None
    return hashlib.sha256(str(name).encode("utf-8")).hexdigest()[:6] if name else None


def _in_base_36(number: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    written = ""
    while True:
        number, last = divmod(number, 36)
        written = digits[last] + written
        if not number:
            return written


def _arriving_name(process: Optional[int] = None, machine: Optional[str] = None) -> str:
    """A name for what this process is still writing, which no other process has: ``.cb-restoring-<machine>-<process>-<twelve at random>``.

    The mark of this machine and the number of this process say whose it
    is, so that what a process that is gone left can be told from what
    one is writing now (:func:`_left_by_the_dead`); the twelve hex digits
    at random make each one of a process its own, among the thousands of
    a folder of shards too, and a name that is taken all the same is
    drawn again (:data:`_DRAWS`). The name says nothing of the file's own
    name, so it is as long for every file (40 characters or less): the
    path of what is being written is longer than the file's own only
    where the file's name is shorter than that.
    """
    import secrets

    machine = machine or _machine_mark() or secrets.token_hex(3)
    return f"{hashing.ARRIVING_PREFIX}{machine}-{_in_base_36(os.getpid() if process is None else process)}-{secrets.token_hex(6)}"


#: How many names :func:`_arriving` is asked for before a copy gives up for want of one that is free.
_DRAWS = 20


def _arriving(target: Path) -> Path:
    """Where a file, or a folder, is written until it is whole: beside where it goes, under a name of this process's own (:func:`_arriving_name`), new each time.

    A copy is written under such a name and put in place once all of it
    is there, so that what is at a declared path is never part of an
    asset: `chartbook restore` cut short (Ctrl-C, a kill, the power) left
    part of a file where the whole was expected, and every later command
    took it for the file. No asset's files include what is so named, or
    anything inside it, and it is no change in the pipeline's folder
    (:func:`chartbook.hashing.is_arriving`). Two restores at once write
    under two names, and neither touches the other's.
    """
    return target.with_name(_arriving_name())


def _process_is_there(number: int) -> bool:
    """Whether this machine has a process of that number now. Where that cannot be told, it is taken to have one."""
    import sys

    if number <= 0:
        return False
    if number == os.getpid():
        return True
    if sys.platform == "win32":
        # Asked of Windows itself: os.kill would end the process there
        try:
            import ctypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel.OpenProcess(0x1000, False, number)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: there is no such process
            try:
                code = ctypes.c_ulong()
                return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259  # STILL_ACTIVE
            finally:
                kernel.CloseHandle(handle)
        except Exception:  # noqa: BLE001 - taken to run still, which removes nothing of it
            return True
    try:
        os.kill(number, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # another user's process (PermissionError), or it cannot be asked
    return True


def _left_by_the_dead(path: Path) -> bool:
    """Whether what is under a name of :func:`_arriving_name` was left by a process that is gone for certain: one of this machine, by the mark in its name, whose number no process has now.

    Anything else may be being written this moment (by another restore
    here, or by one on another machine that shares the folder, whose
    processes cannot be asked about from here), and is left alone.
    """
    told = hashing.arriving_parts(path.name)
    own = _machine_mark()
    return told is not None and own is not None and told[0] == own and not _process_is_there(told[1])


def _clear_arriving(path: Path) -> None:
    """Remove what is under a name of :func:`_arriving_name`, a file or a folder with all in it: this process's own, taken back; or what a process that is gone left. Nothing under any other name is touched."""
    import shutil

    if not hashing.is_arriving(path.name):
        return
    with contextlib.suppress(OSError):
        if path.is_symlink() or not path.is_dir():
            path.unlink()
        else:
            shutil.rmtree(path)


def _sweep_arriving(folder: Path, below: bool = False) -> list[Path]:
    """Look in a folder for what a restore left there or is writing there (:func:`chartbook.hashing.is_arriving`): what a process that is gone left is removed, and the rest is returned, to be said.

    :param below: Whether to look in the folders below it too.
    """
    found: list[Path] = []
    pending = [folder]
    while pending:
        here = pending.pop()
        try:
            with os.scandir(here) as listing:
                entries = list(listing)
        except OSError:
            continue
        for entry in entries:
            if hashing.is_arriving(entry.name):
                found.append(Path(entry.path))
            elif below and entry.is_dir(follow_symlinks=False):
                pending.append(Path(entry.path))
    staying = []
    for path in sorted(found):
        if _left_by_the_dead(path):
            _clear_arriving(path)
        if os.path.lexists(path):
            staying.append(path)
    return staying


def _make_folder(folder: Path) -> list[Path]:
    """Make a folder and those above it that are not there; the ones made, the deepest first, for :func:`_take_back`."""
    made = []
    above = folder
    while not os.path.lexists(above) and above != above.parent:
        made.append(above)
        above = above.parent
    folder.mkdir(parents=True, exist_ok=True)
    return made


def _take_back(files=(), folders=(), arriving=()) -> None:
    """Undo a copy that did not finish: the files it put in place, what it was still writing, and the folders it made, where they are empty."""
    for file in files:
        with contextlib.suppress(OSError):
            file.unlink()
    for path in arriving:
        _clear_arriving(path)
    for folder in sorted(folders, key=lambda made: len(made.parts), reverse=True):
        with contextlib.suppress(OSError):
            folder.rmdir()


def _opened_to_copy(source: Path):
    """*source* opened to be read, only if it is a regular file, not a link, and the very file that was looked at; None where it is not.

    It is looked at, then opened without following a final link, and the
    two must be one file (device and inode): a file swapped for a link, or
    a folder above it swapped for one, between the two is not opened.
    """
    import stat

    try:
        looked = os.lstat(source)
        if not stat.S_ISREG(looked.st_mode):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        descriptor = os.open(source, flags)
    except OSError:
        return None
    reader = os.fdopen(descriptor, "rb")
    opened = os.fstat(reader.fileno())
    if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (looked.st_dev, looked.st_ino):
        reader.close()
        return None
    return reader


def _write_all(reader, writer) -> None:
    """Write all that *reader* gives to *writer*, a file just made, and close it."""
    with writer:
        while chunk := reader.read(1024 * 1024):
            writer.write(chunk)


def _copy_to_arriving(source: Path, target: Path, why: Optional[list] = None) -> Optional[Path]:
    """Copy a file to a name of this process's own beside *target* (:func:`_arriving`); that name, or None where it was not copied.

    Only a regular file is copied, not a link, and the very file that was
    looked at (:func:`_opened_to_copy`). The folder of *target* is there
    already. A name that is taken (another process's, or one drawn twice)
    is not written to, and another is drawn. Where the copy does not
    finish, for an error or because it is interrupted, what it wrote goes.

    :param why: Where the reason is added, if the file could not be written.
    """
    reader = _opened_to_copy(source)
    if reader is None:
        return None
    with reader:
        for _ in range(_DRAWS):
            temporary = _arriving(target)
            try:
                writer = open(temporary, "xb")
            except FileExistsError:
                continue  # someone else's, and left as it is: another name
            except OSError as error:
                _add_why(why, error)
                return None
            try:
                _write_all(reader, writer)
            except OSError as error:
                _clear_arriving(temporary)
                _add_why(why, error)
                return None
            except BaseException:  # interrupted (Ctrl-C): nothing of it is left
                _clear_arriving(temporary)
                raise
            return temporary
    return None


def _add_why(why: Optional[list], error: OSError) -> None:
    """Add what the system said (``No space left on device``) to *why*, where a caller wants it."""
    if why is not None:
        why.append(error.strerror or str(error))


def _so(why: list) -> str:
    """The reason of :func:`_add_why` as the end of a sentence, or nothing."""
    return f": {why[-1]}" if why else ""


def _copy_staged(source: Path, path: Path, why: Optional[list] = None) -> bool:
    """Copy a file into a staging folder of this process's own (:func:`_copy_kept`), straight to its name there; whether it was copied.

    Nothing but this process writes in that folder, and nothing takes
    what is in it for an asset until the whole folder is put in place, so
    no file needs a name of its own on the way: a temporary, a hard link
    and an unlink for every one of thousands of files made a restore, and
    a version laid out for the catalog, take twice as long. Only a regular
    file is copied, not a link, and the very file that was looked at
    (:func:`_opened_to_copy`).
    """
    reader = _opened_to_copy(source)
    if reader is None:
        return False
    with reader:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            writer = open(path, "xb")
        except OSError as error:
            _add_why(why, error)
            return False
        try:
            _write_all(reader, writer)
        except BaseException as error:  # an error, or interrupted (Ctrl-C): nothing of it is left
            with contextlib.suppress(OSError):
                os.unlink(path)
            if isinstance(error, OSError):
                _add_why(why, error)
                return False
            raise
    return True


def _put_in_place(temporary: Path, target: Path) -> bool:
    """Give a file that is whole under its temporary name the name it is to have, and never in the place of one that is there; whether it was put there.

    Looking first and renaming after would write over a file that came
    to be there between the two (a build writing it, a second restore).
    So the step itself refuses a name that is taken. On Windows a rename
    does. Elsewhere a second name is made for the file (a hard link),
    which the system refuses where the name is taken, and the temporary
    name is then removed. Where a disk has no second names (exFAT, some
    network and synced folders), the whole file is renamed into place
    where nothing is there the moment before: at no moment is anything
    but the whole file at *target*.

    :returns: False where something is at *target*, which stays: the
        file under its temporary name is the caller's to remove.
    :raises OSError: Where it could not be put there for another reason.
    """
    import sys

    from chartbook.replacing import rename_when_let

    if sys.platform == "win32":
        try:
            rename_when_let(temporary, target)
        except OSError:
            if os.path.lexists(target):
                return False
            raise
        return True
    try:
        os.link(temporary, target)
    except FileExistsError:
        return False
    except (OSError, NotImplementedError, AttributeError):
        # No second name can be made here: the whole file is renamed into place where nothing is there. Taking the name
        # first with an empty file left that empty file at the path when the restore was killed between the two, and
        # every command took it for the asset. What is left is a file put there between the look and the rename, which
        # this rename would replace: in practice a second restore of the same bytes in the same instant, which loses
        # nothing
        if os.path.lexists(target):
            return False
        os.replace(temporary, target)
        return True
    with contextlib.suppress(OSError):
        os.unlink(temporary)
    return True


@contextlib.contextmanager
def _ends_held(arrived: list):
    """Hold a request to end the process (SIGTERM, SIGHUP) that arrives in the block: it is added to *arrived*, for the caller to pass on (:func:`_pass_on`) once what it began is whole.

    For the step that puts a folder's files in place one after another,
    which takes no time to speak of: ended part way, it left some of the
    files there. Ctrl-C is held by that step itself. A handler can be set
    only in the main thread; elsewhere nothing is held.
    """
    import signal
    import threading

    before: dict = {}
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is not None:
                with contextlib.suppress(OSError, ValueError):
                    before[number] = signal.signal(number, lambda got, frame: arrived.append(got))
    try:
        yield
    finally:
        for number, handler in before.items():
            with contextlib.suppress(OSError, ValueError, TypeError):
                signal.signal(number, signal.SIG_DFL if handler is None else handler)


def _pass_on(arrived: list) -> None:
    """Send this process again the request to end it that :func:`_ends_held` held, as it came, to whatever was to take it."""
    if arrived:
        os.kill(os.getpid(), arrived[0])


def _copy_regular_file(source: Path, target: Path, why: Optional[list] = None) -> bool:
    """Copy a file only if it is a regular file, not a link, and the very file that was looked at; whole, or not at all.

    It is written beside *target* under a name of this process's own
    (:func:`_copy_to_arriving`) and put in place once all of it is there
    (:func:`_put_in_place`): a copy that is interrupted, or killed, leaves
    nothing at *target*. Nothing is written over: a file that is there,
    or comes to be there while this one is copied, stays, and the copy
    is not made.
    """
    if os.path.lexists(target):
        return False
    made: list[Path] = []
    temporary = None
    try:
        made = _make_folder(target.parent)
        temporary = _copy_to_arriving(source, target, why)
        if temporary is not None and _put_in_place(temporary, target):
            return True
    except OSError as error:
        _add_why(why, error)
    except BaseException:
        _take_back(folders=made, arriving=[temporary] if temporary is not None else [])
        raise
    _take_back(folders=made, arriving=[temporary] if temporary is not None else [])
    return False


def _put_documents(
    directory: Path, paths: list[str], pending: PendingSnapshot, staging: Optional[Path] = None
) -> tuple[Optional[dict], Optional[dict]]:
    """Put a pipeline's documents in a snapshot being made, each at its own path; their record and where they are kept, or None if there are none.

    :param staging: Where they are copied first (:func:`_staged`).
    """
    if not paths:
        return None, None
    with _staged(staging, "documents", pending, prefix="chartbook-documents-") as scratch:
        staged = Path(scratch)
        copied = 0
        for relative in paths:
            # Checked again, and opened so that what is read is what was checked:
            # the folder may change while it is read
            if plain_name(relative) is None or _through_a_link(directory, relative):
                continue
            if _copy_regular_file(directory / relative, staged / relative):
                copied += 1
        if not copied:
            return None, None
        for file in staged.rglob("*"):
            if file.is_symlink():  # never written above; checked all the same
                raise SnapshotError(f"A link appeared among the documents being stored: {file.relative_to(staged).as_posix()}")
        stored = pending.put(staged, place="", links=LINKS)
    return {"content_hash": stored.content_hash, "size_bytes": stored.size_bytes, "files": list(stored.files)}, stored.stored


@dataclass
class Materialized:
    """What :func:`materialize` laid out.

    Attributes:
        folder: The folder the version was laid out in.
        documents: The documents written, by path in the folder.
        assets: The assets written, by reference.
        left_out: The assets and documents not written, each with why.
        from_index: The data assets not laid out on purpose (``data=False``),
            by reference: the site built there shows them from the
            snapshot's index.
    """

    folder: Path
    documents: list[str] = field(default_factory=list)
    assets: list[str] = field(default_factory=list)
    left_out: list[tuple[str, str]] = field(default_factory=list)
    from_index: list[str] = field(default_factory=list)


#: The kinds of asset whose files are data, which a version rendered for a catalog does without.
DATA_KINDS = frozenset({"Dataframe", "File", "Model"})
#: A document that the page of a files asset offers, by its ending: the paper as a PDF, a Word or PowerPoint file
#: A spreadsheet is not one: it is data, which a site copies only where the project says so (enable_data_download)
DOCUMENT_ENDINGS = (".pdf", ".docx", ".pptx", ".doc", ".ppt", ".odt", ".odp")
#: The largest document a site copies for its page to offer
MAX_DOCUMENT_BYTES = 40 * 1024 * 1024


def is_document(record: Mapping) -> bool:
    """Whether a files asset is one document a reader opens, which a site copies for its page to offer.

    One file, declared by its own path, with an ending of
    :data:`DOCUMENT_ENDINGS`, no larger than :data:`MAX_DOCUMENT_BYTES`. A
    folder of files, a glob and a file of any other kind are data: a site
    lists them and copies none. A version rendered for a catalog is laid
    out without its data and with its documents (:func:`materialize`).
    """
    location = record.get("location") or {}
    declared = location.get("path")
    size = record.get("size_bytes")
    return (
        record.get("kind") == "File" and location.get("kind") in ("file", "store") and isinstance(declared, str)
        and not is_glob_pattern(declared) and Path(declared).suffix.lower() in DOCUMENT_ENDINGS
        and isinstance(size, int) and not isinstance(size, bool) and size <= MAX_DOCUMENT_BYTES
        and len(record.get("files") or [None]) == 1
    )


def _not_told_private(name: str, error: Exception) -> str:
    """Why a snapshot is not laid out for a published site: a file that says what is private cannot be read."""
    return f"The snapshot's {name} cannot be read, so what it does not publish is not known: {error}"


def _unpublished_in_documents(kept: dict) -> tuple[set[str], set[str]]:
    """Inspect a snapshot's stored ``chartbook.toml`` (+ ``[project] includes``) for ``publish = false`` assets.

    Returns ``(unpublished_local_names, private_doc_paths)`` where:
    - ``unpublished_local_names`` holds both wire local names (e.g. ``"rates"``, ``"chart/c"``)
      and explicit ``kind/name`` strings for every ``publish = false`` asset;
    - ``private_doc_paths`` holds plain relative document paths referenced exclusively by
      ``publish = false`` assets (never manifest/include files or paths shared with a
      ``publish = true`` asset).

    :raises SnapshotError: If one of those files cannot be read. Taken to
        declare nothing, a site would show what its owner keeps private.
    """
    from chartbook import tomlfile
    from chartbook.manifest import ENTITY_SECTIONS, keep_back_what_is_declared_twice
    from chartbook.refs import KIND_TABLES
    from chartbook.utils import path_matches

    manifest_file = kept.get(MANIFEST_NAME)
    if manifest_file is None:
        return set(), set()
    try:
        raw = with_normal_paths(tomlfile.loads(tomlfile.text_of(_read_regular_file(Path(manifest_file), STORED_INDEX_LIMIT))))
    except Exception as error:  # noqa: BLE001 - whatever it is, what is private is not known
        raise SnapshotError(_not_told_private(MANIFEST_NAME, error)) from error
    if not isinstance(raw, dict):
        return set(), set()

    merged: dict = dict(raw)
    for section_name in ENTITY_SECTIONS:
        if isinstance(merged.get(section_name), dict):
            merged[section_name] = dict(merged[section_name])

    public_docs: set[str] = {MANIFEST_NAME, "chartbook.lock"}
    proj = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    for k, default in (("readme", "README.md"), ("logo", ""), ("favicon", "")):
        val = proj.get(k) if isinstance(proj.get(k), str) and proj[k].strip() else default
        plain = safe_relative(val) if val else None
        if plain:
            public_docs.add(plain)

    include_patterns = proj.get("includes") or proj.get("claims")
    if isinstance(include_patterns, list):
        seen_inc: set[str] = set()
        for pat in include_patterns:
            if not isinstance(pat, str) or not pat.strip():
                continue
            norm_pat = pat.strip().removeprefix("./")
            for rel_doc in sorted(kept):
                if rel_doc == MANIFEST_NAME or rel_doc in seen_inc:
                    continue
                if rel_doc == norm_pat or path_matches(rel_doc, norm_pat):
                    seen_inc.add(rel_doc)
                    public_docs.add(rel_doc)
                    try:
                        inc_data = with_normal_paths(tomlfile.loads(
                            tomlfile.text_of(_read_regular_file(Path(kept[rel_doc]), STORED_INDEX_LIMIT))
                        ))
                    except Exception as error:  # noqa: BLE001 - as of the manifest itself
                        raise SnapshotError(_not_told_private(rel_doc, error)) from error
                    if not isinstance(inc_data, dict):
                        continue
                    for section_name in ENTITY_SECTIONS:
                        sec = inc_data.get(section_name)
                        if isinstance(sec, dict):
                            target = merged.setdefault(section_name, {})
                            if isinstance(target, dict):
                                for k, v in sec.items():
                                    if k not in target:
                                        target[k] = v

    if isinstance(merged.get("files"), dict):
        merged["files"] = {name: dict(entry) if isinstance(entry, dict) else entry for name, entry in merged["files"].items()}
        keep_back_what_is_declared_twice(merged["files"])

    unpublished_names: set[str] = set()
    private_candidates: set[str] = set()
    table_to_kind = {tbl: kind for kind, tbl in KIND_TABLES.items()}
    for table_name, kind in table_to_kind.items():
        entries = merged.get(table_name)
        if not isinstance(entries, dict):
            continue
        for name, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            is_unpub = entry.get("publish") is False
            target_set = private_candidates if is_unpub else public_docs
            if is_unpub:
                try:
                    ref = AssetRef(kind=kind, name=name)
                    unpublished_names.add(str(ref))
                    unpublished_names.add(ref.explicit_str())
                except ValueError:
                    unpublished_names.add(f"{kind}/{name}")
            for field_name in ("docs_path", "body_path", "data_path", "table_path"):
                val = entry.get(field_name)
                if isinstance(val, str) and val.strip():
                    plain = safe_relative(val)
                    if plain:
                        target_set.add(plain)
            if table_name in ("notes", "tables") and isinstance(entry.get("path"), str) and entry["path"].strip():
                plain = safe_relative(entry["path"])
                if plain:
                    target_set.add(plain)

    return unpublished_names, (private_candidates - public_docs)


def materialize(
    taken: Snapshot,
    into: Union[str, Path],
    store: Optional[Store] = None,
    data: bool = True,
    *,
    published_only: bool = False,
) -> Materialized:
    """Lay a snapshot out as a folder: its documents and its assets at their paths, from the store alone.

    The folder is then the pipeline at that version, as far as a site is
    concerned: ``chartbook docs build`` builds the version's site there with the
    repository gone. Its code is not in it; the commit names that. Beside
    the documents and the assets:

    - each model's scores, as the snapshot recorded them, are written to
      its ``metrics_path``, which a build writes and git does not keep;
    - a ``site_dir`` the manifest names is made if none of its files were
      kept, so that a docs build there does not refuse it;
    - :data:`chartbook.identity.VERSION_FILE` says which pipeline and which
      version this is, so the folder keeps the pipeline's ID wherever it is
      and says when its code last changed without asking git.

    A dataframe that is a table or a query is in the store as parquet while
    the manifest names its database, so it is left out and said. A record
    is read from a store that may be shared, so every path in it is judged
    by its text (:func:`safe_relative`), no link in an object is followed,
    and nothing is written until every object it names is there, whole as
    its record has it (:func:`not_whole`).

    :param into: A folder that does not exist yet or is empty.
    :param data: Whether to lay out the data too: dataframes, files assets
        and models (:data:`DATA_KINDS`), and tables written out as parquet.
        A version rendered for a catalog is laid out without (``False``):
        its site shows each from the snapshot's own index, which recorded
        their columns, rows, dates and glimpse when it had the files
        (``chartbook.index``), so no data is copied or read, and the data
        need not be in the store for the pages to be built. They are listed
        in :attr:`Materialized.from_index`. A files asset that is one
        document (:func:`is_document`: the paper as a PDF) is no data: it
        is laid out where the store has it whole, for its page to offer,
        and is shown from the index like the rest where the store has not.
    :raises StoreNotReadyError: If an object it names is not in the store,
        or not whole: a sync that has not finished, perhaps.
    :raises SnapshotError: If the snapshot carries no documents (it was made
        before snapshots did), or *into* is a file or has something in it.
    """
    import shutil

    from chartbook.identity import VERSION_FILE

    store = store if store is not None else default_store()
    if not taken.documents:
        raise SnapshotError(
            f"The snapshot of {taken.pipeline} at {taken.commit[:7]} ({taken.made_at}) carries no "
            f"documents: it was made before snapshots did. Make a new one at that commit."
        )
    folder = Path(into)
    if folder.exists() and not folder.is_dir():
        raise SnapshotError(f"{folder} is a file; a snapshot is laid out in an empty folder.")
    if folder.exists() and any(folder.iterdir()):
        raise SnapshotError(f"{folder} has something in it; a snapshot is laid out in an empty folder.")
    # Ensure taken.documents is present before inspecting it for published_only filtering
    docs_hash = taken.documents.get("content_hash")
    try:
        docs_present = isinstance(docs_hash, str) and store.has(docs_hash, taken.pipeline)
    except ValueError as error:
        raise SnapshotError(f"The snapshot of {taken.pipeline} names an object that is not a hash: {error}") from None
    unpublished_names: set[str] = set()
    private_doc_paths: set[str] = set()
    kept_docs_preview: Optional[dict] = None

    def refuse_half_synced(record: dict) -> None:
        unsynced = not_whole(store, record, taken.pipeline)
        if unsynced:
            raise StoreNotReadyError(
                f"The snapshot of {taken.pipeline} at {taken.commit[:7]} names {record['content_hash']}, "
                f"and {unsynced}."
            )

    if published_only and docs_present:
        refuse_half_synced(taken.documents)
        # Not read, it stops here: laid out without this, a site would show what its owner does not publish
        kept_docs_preview = store.files(docs_hash, taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
        unpublished_names, private_doc_paths = _unpublished_in_documents(kept_docs_preview)

    def _is_unpublished_asset(asset_key: str, rec: dict) -> bool:
        if not published_only:
            return False
        if rec.get("publish") is False:
            return True
        if asset_key in unpublished_names:
            return True
        return local_name(rec) in unpublished_names

    def has_whole(record: dict) -> bool:
        try:
            return store.has(record["content_hash"], taken.pipeline) and not not_whole(store, record, taken.pipeline)
        except (StoreNotAvailableError, StoreUnreachableError):
            raise  # a store that is away holds every document it held: nothing is laid out as if it had none
        except (StoreError, ValueError, OSError):
            return False

    # The documents among the files assets: laid out with no data, where the store has them
    documents = set() if data else {
        k for k, r in taken.assets.items()
        if not _is_unpublished_asset(k, r) and isinstance(r.get("content_hash"), str) and is_document(r) and has_whole(r)
    }
    named = [docs_hash]
    named += [
        r["content_hash"] for k, r in taken.assets.items()
        if not _is_unpublished_asset(k, r)
        and r.get("content_hash")
        and (
            ((r.get("location") or {}).get("kind") == "file" and (data or r.get("kind") not in DATA_KINDS or k in documents))
            or (
                data
                and r.get("kind") == "Dataframe"
                and (r.get("location") or {}).get("kind") in ("table", "query")
                and isinstance(r.get("ref", {}).get("name"), str)
                and plain_name(materialized_name(r)) is not None
            )
        )
    ]
    # A structured table's display file and preview (snapshot/v3): laid out with it, data or none, as a chart is
    companions = [
        companion
        for k, r in taken.assets.items()
        if not _is_unpublished_asset(k, r)
        for which, part in record_companions(r)
        for companion in [companion_record(r, which, part)]
        if companion is not None
    ]
    named += [companion["content_hash"] for companion in companions]
    # The snapshot's own index: without its data laid out, a version's pages are built from it
    index_record = None
    if isinstance(taken.index, dict) and isinstance(taken.index.get("content_hash"), str):
        index_record = {**taken.index, "location": {"kind": "file", "path": INDEX_FILE}}
        named.append(taken.index["content_hash"])
    try:
        missing = [h for h in named if not isinstance(h, str) or not store.has(h, taken.pipeline)]
    except ValueError as error:  # a hash that is not one: a record written to mislead
        raise SnapshotError(f"The snapshot of {taken.pipeline} names an object that is not a hash: {error}") from None
    if missing:
        several = len(getattr(store, "entries", ())) > 1
        raise (StoreNotReadyError if all(isinstance(h, str) for h in missing) else SnapshotError)(
            f"{'The stores' if several else 'The store'} {store} {'do' if several else 'does'} not have "
            f"{_say.count(len(missing), 'object')} the snapshot of {taken.pipeline} at "
            f"{taken.commit[:7]} names, {missing[0]} first; in a store a sync service keeps, the sync may "
            f"not have finished. `chartbook store verify` says more."
        )
    # Each object whole as its record has it: a site built from a file a
    # sync has half delivered would be wrong, and kept
    for record in [taken.documents, *taken.assets.values(), *companions, *([index_record] if index_record else [])]:
        location_kind = (record.get("location") or {}).get("kind")
        declared = (record.get("location") or {}).get("path")
        is_materialized_table = (
            data
            and record.get("kind") == "Dataframe"
            and location_kind in ("table", "query")
            and isinstance(record.get("ref", {}).get("name"), str)
            and plain_name(materialized_name(record)) is not None
        )
        if record is not taken.documents and record is not index_record and not is_materialized_table and safe_relative(declared) is None:
            continue  # not laid out at all, and said so below
        if record is taken.documents and kept_docs_preview is not None:
            continue  # asked above
        if record.get("content_hash") in named:
            refuse_half_synced(record)
    folder.mkdir(parents=True, exist_ok=True)
    report = Materialized(folder.resolve())

    # The version file first, so that nothing a record names can take its place
    marker = {"pipeline": taken.pipeline, "commit": taken.commit, "made_at": taken.made_at, "repository": taken.repository}
    if taken.subdirectory:
        marker["subdirectory"] = taken.subdirectory
    code_changed_at = _code_changed_at(taken, store)
    if code_changed_at:
        marker["code_changed_at"] = code_changed_at
    (folder / VERSION_FILE).write_text(jsonfile.dumps(marker, indent=2) + "\n", encoding="utf-8", newline="\n")

    # Each document where the store keeps it; a file that is a link, or under one, the store never hands out
    kept = (
        kept_docs_preview
        if kept_docs_preview is not None
        else store.files(taken.documents["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
    )
    for relative in taken.documents.get("files", []):
        plain = plain_name(relative) if isinstance(relative, str) else None
        if plain is None or plain.split("/")[0] == VERSION_FILE:
            report.left_out.append((str(relative), NOT_A_PLAIN_PATH))
            continue
        if published_only and plain in private_doc_paths:
            continue
        source = kept.get(plain)
        if source is None or os.path.lexists(folder / plain) or not _copy_regular_file(source, folder / plain):
            report.left_out.append((plain, NOT_A_FILE))
            continue
        report.documents.append(plain)

    for name in sorted(taken.assets):
        record = taken.assets[name]
        if _is_unpublished_asset(name, record):
            continue
        if not data and record.get("kind") in DATA_KINDS and name not in documents:
            if (record.get("location") or {}).get("kind") == "file":
                report.from_index.append(record["id"])
            continue  # shown from the index; a table or query is dealt with below
        why = _place_asset(record, store, folder, taken)
        if why is not None and why != NOTHING_PLACED:
            report.left_out.append((record["id"], why))
            continue
        report.assets.append(record["id"])

    # Materialized tables are file inputs to the version renderer; no database
    # or warehouse connection is opened while rendering a published snapshot.
    from chartbook.config import reading_a_stored_version

    manifest_path = folder / "chartbook.toml"
    with reading_a_stored_version():
        try:
            raw = read_merged_manifest(folder)[0] if manifest_path.is_file() else {}
        except (OSError, ValueError):
            raw = _read_manifest_file(folder) if manifest_path.is_file() else {}
    changed = False
    for k, record in taken.assets.items():
        if _is_unpublished_asset(k, record):
            continue
        if record.get("kind") != "Dataframe" or (record.get("location") or {}).get("kind") not in ("table", "query") or not record.get("content_hash"):
            continue
        name = record.get("ref", {}).get("name")
        if not isinstance(name, str) or plain_name(materialized_name(record)) is None:
            continue
        relative = f"_chartbook/tables/{materialized_name(record)}"
        if data:
            written = files_where_whole(store, record, taken.pipeline, materialized_name(record), (taken.commit, taken.made_at)).one.location
            if not _copy_regular_file(written, folder / relative):
                continue
        # The manifest names the database; here the table is a parquet file (laid out, or shown from the index)
        dataframes_table = raw.get("dataframes")
        entry = dataframes_table.get(name) if isinstance(dataframes_table, dict) else None
        if isinstance(entry, dict):
            for key in ("source", "table", "query", "format", "read_options"):
                entry.pop(key, None)
            entry["path"] = relative
            entry["format"] = "parquet"
            changed = True
            if data:
                report.assets.append(record["id"])
                report.left_out = [(key, why) for key, why in report.left_out if key != record["id"]]
            else:
                report.from_index.append(record["id"])
    if changed:
        import tomli_w

        from chartbook import textcharts
        from chartbook.publish import strip_internal_keys

        # Strip [project] includes (and legacy claims), loader-filled text-chart paths, and internal keys
        if isinstance(raw.get("project"), dict):
            raw["project"].pop("includes", None)
            raw["project"].pop("claims", None)
        for chart_id, chart_entry in (raw.get("charts") or {}).items():
            if isinstance(chart_entry, dict) and chart_entry.get("_text_chart"):
                html_p, pdf_p = textcharts.paths_of(chart_id)
                if chart_entry.get("path") == html_p:
                    chart_entry.pop("path", None)
                if chart_entry.get("preview_path") == pdf_p:
                    chart_entry.pop("preview_path", None)
        manifest_path.write_text(tomli_w.dumps(strip_internal_keys(raw)), encoding="utf-8", newline="\n")
    if index_record is not None:
        try:
            held = store.files(taken.index["content_hash"], taken.pipeline, name=INDEX_FILE, snapshot=(taken.commit, taken.made_at)).one.location
            copied = _copy_regular_file(held, folder / "_chartbook" / INDEX_FILE)
        except StoreError as error:
            copied, error_said = False, str(error)
        else:
            error_said = "it is not a regular file, or could not be read"
        if not copied:
            # Tried again next time (a sync not finished): a version with no index would show no data at all
            raise StoreNotReadyError(
                f"The snapshot of {taken.pipeline} at {taken.commit[:7]} names its index {taken.index['content_hash']}, "
                f"and the store {store} does not give it: {error_said.rstrip('.')}."
            )
    _write_back(taken, folder, report)
    # Whatever the filesystem made of the names written, there is no repository here
    if os.path.lexists(folder / ".git"):
        planted = folder / ".git"
        if planted.is_dir() and not planted.is_symlink():
            shutil.rmtree(planted)
        else:
            planted.unlink()
        raise SnapshotError(
            f"Laying out the snapshot of {taken.pipeline} at {taken.commit[:7]} made a .git in {folder}, which "
            f"this filesystem took one of its names for; it was removed, and the folder is not to be used."
        )
    return report


#: What :func:`_place_asset` says of a folder or a glob whose every file was there already, or came to be there while it
#: was copied (a second restore put them in place first): it is on disk, and nothing of it was written by this one.
NOTHING_PLACED = "on disk already: each of its files was there, or came to be there while it was copied"


#: Why :func:`_place_asset` put nothing back, where it read the store's copy first and found other bytes than its record says
NOT_ITS_BYTES = "its copy in the store is not what its record says"


def _a_link_to_nothing(target: Path, declared: str) -> Optional[str]:
    """Why nothing is put back at *target*, where a link that leads to nothing is there; None where no such link is.

    Nothing is written through a link, and nothing on disk is written over,
    so the output cannot be put back until the link is gone: said, with
    where the link leads, in place of "could not be written".
    """
    if not os.path.islink(target) or os.path.exists(target):
        return None
    from chartbook.store import link_target

    try:
        leads_to = f" ({link_target(target)})"
    except (OSError, ValueError):
        leads_to = ""
    return (
        f"{declared} is a link to a file or a folder that is not there{leads_to}, and nothing is written through a link: "
        f"remove the link, and `chartbook restore` puts the output there"
    )


def _place_asset(
    record: dict, store: Store, folder: Path, of: Snapshot, at: Optional[str] = None, read_first: bool = False,
    found_bad: Optional[set] = None,
) -> Optional[str]:
    """Copy one asset's bytes from the store to its path under *folder*; why it was not, if it was not: the copy in the snapshot *of* which it is, or in the newest of its pipeline that holds it whole.

    The path is the record's, or *at*, the path the manifest declares now,
    for :func:`restore`; either is judged as a record's is
    (:func:`safe_relative`), and nothing on disk is written over: a file
    that is there stays, and a folder's files that are there stay.

    :param read_first: Hash each file of the store's copy before anything is
        copied, and put nothing back where one is not what its record says
        (:data:`NOT_ITS_BYTES`, with the file): for :func:`restore`, whose
        copy is the asset from then on. A copy damaged at its size passes
        every other check.
    :param found_bad: Store files already found not what their records say,
        added to here: snapshots that share one file are not read again for it.
    """
    from chartbook.hashing import glob_root
    from chartbook.identity import VERSION_FILE

    location = record.get("location") or {}
    if not record.get("content_hash"):
        return "not built when the snapshot was made"
    if location.get("kind") in ("claim", "table_bundle"):
        # Claim and structured-table source files (TOML, CSV, Markdown body) are git-tracked
        # and laid out via taken.documents; canonical store bundles are not unpacked. A
        # structured table's display file and preview (snapshot/v3) are laid out as the files they are
        if at is None:
            for which, part in record_companions(record):
                companion = companion_record(record, which, part)
                if companion is None:
                    continue
                why = _place_asset(companion, store, folder, of, read_first=read_first, found_bad=found_bad)
                if why is not None and why != NOTHING_PLACED:
                    return f"its {which} file: {why}"
        return None
    if location.get("kind") != "file":
        return "a table or a query: in the store as parquet, and the manifest names its database"
    declared = location.get("path", "") if at is None else at
    plain = safe_relative(declared)
    if plain is None or plain.split("/")[0] == VERSION_FILE:
        return f"its path {declared} is not a plain path inside the pipeline's folder"
    then = safe_relative(location.get("path", "")) if at is not None else plain
    if then != plain and (record.get("files") or is_glob_pattern(plain) or is_glob_pattern(then or "")):
        # A folder or a glob laid out under a new name may not be what the
        # new path means (a folder written where a file is now expected)
        return (
            f"its path is {declared} now and was {location.get('path')} when the snapshot was made, and the "
            f"snapshot holds a folder: put it back by hand"
        )
    single = not is_glob_pattern(plain) and not record.get("files")
    why: list = []  # what the system says where a file is not written
    try:
        kept = files_where_whole(store, record, of.pipeline, Path(plain).name if single else None, (of.commit, of.made_at))
    except StoreError as error:
        # A file of it is a link, or not synced yet: the rest of the version is laid out
        return f"the store does not give it: {str(error).rstrip('.')}"
    if read_first:
        from chartbook.hashing import hash_file

        found_bad = set() if found_bad is None else found_bad
        for file in kept.files:
            if str(file.location) in found_bad:
                return f"{NOT_ITS_BYTES} ({file.location})"
            try:
                same = hash_file(file.location).content_hash == file.content_hash
            except OSError as error:
                # not read (not synced yet, no permission): said as it is, not as damage
                return f"the store does not give it: {file.location} could not be read: {error.strerror or error}"
            if not same:
                found_bad.add(str(file.location))
                return f"{NOT_ITS_BYTES} ({file.location})"
    in_the_way = _a_link_to_nothing(folder / (glob_root(plain) if is_glob_pattern(plain) else plain), declared)
    if in_the_way is not None:
        return in_the_way
    if is_glob_pattern(plain) or record.get("files") or not kept.single:
        copied = _copy_kept(kept, folder / (glob_root(plain) if is_glob_pattern(plain) else plain), why)
        if copied is False:
            return f"its files could not be written where its path says{_so(why)}"
        if copied is None:
            return NOTHING_PLACED
    else:
        if not kept.files:
            return "its object holds no file"
        # The same bytes may be held under several names: the one asked for by its name, else the first
        target = folder / plain
        # One chart's file may be another's preview: laid out already, as the same bytes
        shared = at is None and os.path.lexists(target) and _holds(target, kept.files[0].content_hash)
        if not shared and (os.path.lexists(target) or not _copy_regular_file(kept.files[0].location, target, why)):
            return f"its file could not be written where its path says{_so(why)}"
    if at is None:
        for which, part in record_companions(record):
            companion = companion_record(record, which, part)
            if companion is None:
                continue
            why = _place_asset(companion, store, folder, of, read_first=read_first, found_bad=found_bad)
            if why is not None and why != NOTHING_PLACED:
                return f"its {which} file: {why}"
    return None


def _holds(path: Path, content_hash: str) -> bool:
    """Whether a regular file, and no link, holds the bytes of a hash."""
    from chartbook.hashing import hash_file

    try:
        return path.is_file() and not path.is_symlink() and hash_file(path).content_hash == content_hash
    except OSError:
        return False


#: Why a kept asset is not put back where no snapshot holds it yet (a first build): no failure of a bare `chartbook restore`.
NO_SNAPSHOT_HOLDS_IT = "no snapshot of this pipeline holds it"
#: Why a structured table's display file or preview is not put back, where its data on disk is in no snapshot
NO_SNAPSHOT_OF_THIS_DATA = "no snapshot holds it drawn from the data that is on disk now; `chartbook run` draws it"


def newest_holder(
    snapshots: list, store: Store, name: str, pipeline: str = "", commits: Optional[Iterable[str]] = None, folder: Optional[Path] = None,
) -> tuple[Optional[Snapshot], str]:
    """The newest snapshot holding an asset built, with its bytes in the store and whole; or why there is none.

    Walked newest first and stopped at the first that holds the asset: an
    older version is never handed over in place of a newer one whose bytes
    are missing, which would be stale data with nothing said. Shared by
    :func:`restore` and the stop before a build
    (:func:`chartbook.run.kept_missing`), so that the two agree. A record
    from a store others can write to may name an object that is not one;
    that is said, not raised.

    :param snapshots: The pipeline's snapshots, oldest first (:func:`history`).
    :param pipeline: The pipeline's ID, so that a newer snapshot whose record
        cannot be read is not passed over (:class:`CannotTell`).
    :param commits: The commits whose snapshots are asked for, where not
        any: one of another that cannot be read then stops nothing.
    :param folder: The pipeline's folder, where it is known: a store that a
        snapshot of it went to, and that has nothing in it now, is away
        (:func:`chartbook.multi_store.stores_away_said`).
    :returns: The snapshot and ``""``, or None and the reason.
    """
    of = None if commits is None else {commit[:12] for commit in commits}

    def cannot_tell(newest: Optional[Snapshot]) -> str:
        # With none that can be read, one with no record is all there may be of it: never passed over, however old
        return unreadable_newer(store, pipeline, newest, commits=of, holding=newest is None, last=newest is None) if pipeline else ""

    for taken in reversed(snapshots):
        record = taken.assets.get(name) or {}
        content_hash = record.get("content_hash")
        if not content_hash:
            continue
        unread = cannot_tell(taken)
        if unread:
            return None, CannotTell(unread)
        where = f"the newest snapshot holding it, at {taken.commit[:7]},"
        try:
            if not store.has(content_hash, taken.pipeline):
                return None, f"{where} names bytes the store does not have"
            unsynced = not_whole(store, record, taken.pipeline)
        except (ValueError, TypeError) as error:  # not a hash: a record written to mislead
            return None, f"{where} names an object that is not one: {error}"
        if unsynced:
            return None, f"{where} names an object that {unsynced}"
        return taken, ""
    from chartbook.multi_store import stores_away_said

    unread = cannot_tell(None) or stores_away_said(store, pipeline, folder=folder)
    return None, CannotTell(unread) if unread else NO_SNAPSHOT_HOLDS_IT


@dataclass(frozen=True)
class LockedOutput:
    """One of a pipeline's own outputs as ``chartbook.lock`` locks it.

    Attributes:
        record: What the lockfile records of it.
        entry: Its entry in the manifest.
        by_rows: Whether another file with the same rows passes the lock (a
            dataframe that is not locked by its bytes).
    """

    record: Mapping
    entry: Mapping
    by_rows: bool


class Line(NamedTuple):
    """What a folder's history is, to tell this branch's snapshots from another's (:func:`history_line`)."""

    head: str = ""  #: The commit the folder is on; empty where git does not say, and then no branch is told from another
    before: frozenset = frozenset()  #: That commit and every one before it
    elsewhere: frozenset = frozenset()  #: The commits another branch has, here or on a remote, and this one does not
    once: frozenset = frozenset()  #: The commits this branch was at once and does not have now: amended, or rebased
    brought: frozenset = frozenset()  #: Commits it never was at, of snapshots, whose work it has (:func:`with_work_brought`)
    folder: Optional[Path] = None  #: The pipeline's folder, where git may be asked which of two versions the branch ended with

    def has(self, commit: str) -> bool:
        """Whether a commit is this branch's: one of its own, one it had in another form, or one whose work it has."""
        return commit in self.before or commit in self.once or commit in self.brought


def history_line(directory: Union[str, Path]) -> Line:
    """The commit a folder is on, those before it, and those that only another branch has."""
    try:
        top = code_of(directory).top
        line = _git(top, "rev-list", "HEAD").split()
        elsewhere = _git(top, "rev-list", "--branches", "--remotes", "--not", "HEAD").split()
    except (SnapshotError, IndexError):
        return Line()
    before = frozenset(line)
    return Line(line[0], before, frozenset(elsewhere), _written_again(top, before) - before)


def with_work_brought(line: Line, directory: Path, snapshots: Iterable[Snapshot]) -> Line:
    """A folder's history, with the commits of its pipeline's snapshots that this branch never had and whose work it has.

    The log of a branch tells of a rebase only in the clone where it was
    typed (:func:`_written_again`). In a colleague's clone, in one made
    since, or once that log has gone, the commit a snapshot was made at
    is on no branch, and the branch's own version of a costly output was
    taken for a stranger's: ``chartbook restore`` put back the one of the
    branch it was rebased on. So such a commit is asked about as the file
    on disk is (:func:`_is_here`): all that it changed in the pipeline's
    folder, since it parted from this branch, is as it left it here.
    That is so after a rebase, after its branch was squashed into this
    one, and after a cherry-pick; and not of a branch that is not merged.

    Only the newest few are asked about (:data:`_MOST_ASKED`), and only
    commits that the clone has.
    """
    if not line.head:
        return line
    asked = list(dict.fromkeys(
        taken.commit for taken in sorted(snapshots, key=lambda taken: taken.made_at, reverse=True)
        if taken.commit not in line.before and taken.commit not in line.once
    ))[:_MOST_ASKED]
    brought = frozenset(commit for commit in asked if _is_here(directory, line.head, commit, all))
    return line._replace(brought=brought, folder=directory)


#: What the log of a branch says of a commit that takes the place of others: `git commit --amend`, `git rebase` and `git pull --rebase`
_IN_PLACE_OF_OTHERS = re.compile(r"commit \(amend\)|(?:pull|rebase)\b.*\(finish\): |rebase finished")


def _written_again(top: Path, before: frozenset) -> frozenset:
    """The commits that this branch had, and has now in another form: amended, or rebased.

    As the branch's own log has each step, newest first. One that a ``git
    reset`` took off is not among them: that is how a commit made on the
    wrong branch is moved to another, and how an experiment is thrown
    away. Nor is one that was amended before its new form was taken off.
    """
    try:  # a detached HEAD is no branch, and a branch may have no log
        branch = _git(top, "symbolic-ref", "-q", "HEAD").strip()
        steps = [step.split("\t", 1) for step in _git(top, "log", "--walk-reflogs", "--no-show-signature", "--format=%H%x09%gs", branch, "--").splitlines()]
    except SnapshotError:
        return frozenset()
    # What each commit that is not in HEAD's history comes after, asked for once however many there are
    after: dict = {}
    others = sorted({commit for commit, *_ in steps} - before)
    if others and any(_IN_PLACE_OF_OTHERS.match(said) and not said.startswith("commit") for _, said in steps):
        with contextlib.suppress(SnapshotError):  # some that git has pruned since: then only those the log names
            listed = _git(top, "rev-list", "--parents", "--ignore-missing", "--stdin", stdin="".join(f"{one}\n" for one in [*others, "^HEAD"]))
            after = {one: parents for one, *parents in map(str.split, listed.splitlines())}
    found: set = set()
    for (commit, said), (was, _) in zip(steps, steps[1:]):
        if (commit in before or commit in found) and _IN_PLACE_OF_OTHERS.match(said):
            # An amended commit takes one's place; a rebase, that of all those before it that are not in HEAD's history
            todo = [was]
            while todo:
                one = todo.pop()
                if one not in found and one not in before:
                    found.add(one)
                    todo += [] if said.startswith("commit") else after.get(one, [])
    return frozenset(found)


def _as_the_branch_ended(near: list, line: Line) -> list:
    """This branch's snapshots that hold an asset, oldest first, with the one of a rebased commit last where the branch ended with its work.

    A branch trains a model; the branch it came from trains another, later;
    the first is rebased on the second. Both versions are this branch's
    now, and the one made later is not the one its code makes: the
    rebased commit came on top. Git tells which, where both changed a
    file since they parted, each to another content: the branch ended with
    the version of the one whose content those files have now. Where they
    changed no file in common, the one made later stays the newest.
    """
    own = [taken for taken in near if taken.commit in line.before]
    came = [taken for taken in near if taken.commit not in line.before]
    if line.folder is None or not own or not came or came[-1].made_at >= own[-1].made_at:
        return near
    theirs, ours = own[-1].commit, came[-1].commit
    try:
        code = code_of(line.folder)
        parted = _git(code.top, "merge-base", ours, theirs).split()[0]

        def differ(one: str, other: str) -> set:
            in_it = ["--", code.subdirectory] if code.subdirectory else []
            return set(_git(code.top, "--literal-pathspecs", "diff-tree", "-r", "-z", "--no-renames", "--name-only", one, other, *in_it).split("\0")) - {""}

        both = differ(parted, ours) & differ(parted, theirs) & differ(ours, theirs)
        if not both or both & differ(ours, code.commit):
            return near
    except (SnapshotError, IndexError):
        return near
    return [*(taken for taken in near if taken is not came[-1]), came[-1]]


def _whose(taken: Snapshot, line: Line) -> str:
    """Whose commit a snapshot is of, where this branch does not have it."""
    if taken.commit in line.elsewhere:
        return "a commit of another branch"
    return "a commit no branch has now, of one that was deleted, squashed, rebased or reset"


def newest_of_this_line(snapshots: list, store: Store, name: str, pipeline: str, line: Line) -> tuple[Optional[Snapshot], str]:
    """The snapshot an asset is put back from where no lock says which: this commit's newest, else this branch's, else the newest of all; with what a person is to know of it.

    A commit of this branch that was amended or rebased counts as its own,
    as git's log of the branch has it (:func:`_written_again`): it is still
    the same work, and its version is newer than what the commits before
    it have. Any other that this branch does not have may be of a branch
    that was squashed into this one, or of an experiment that was moved to
    another branch or thrown away: where it is newer, that is said, and a
    person decides.
    """
    def holding(which) -> list:
        return [taken for taken in snapshots if which(taken.commit) and (taken.assets.get(name) or {}).get("content_hash")]

    if not line.head:
        return newest_holder(snapshots, store, name, pipeline, folder=line.folder)
    # One that cannot be read stops this only where, read, it would be the one: another branch's is not, where this one has its own
    for ours in ({line.head}, line.before | line.once | line.brought):
        near = _as_the_branch_ended(holding(ours.__contains__), line)
        if near:
            found, why = newest_holder(near, store, name, pipeline, ours)
            break
    else:
        # Where no snapshot at all holds it, the last thing asked says so (:func:`newest_holder`): a leftover is not
        # said to be passed over here, and to stop the command there
        elsewhere = pipeline and holding(lambda commit: True)
        unread = unreadable_newer(store, pipeline, commits={commit[:12] for commit in ours}, holding=True) if elsewhere else ""
        found, why = (None, CannotTell(unread)) if unread else newest_holder(snapshots, store, name, pipeline, folder=line.folder)
    if found is None:
        return None, why
    if not near:
        return found, f"It is of {found.commit[:7]}, {_whose(found, line)}: no snapshot of this branch holds one."
    said = [] if found.commit in line.before else [
        f"It is of {found.commit[:7]}, a commit this branch had before it was amended or rebased." if found.commit in line.once else
        f"It is of {found.commit[:7]}, whose work this branch has: by a rebase, a squash or a cherry-pick."
    ]
    newest = holding(lambda commit: True)[-1]
    if newest.made_at > found.made_at and newest.assets[name]["content_hash"] != found.assets[name]["content_hash"]:
        own = "an older commit of this branch" if line.has(newest.commit) else _whose(newest, line)
        said.append(f"One made later, on {newest.made_at[:10]}, is of {newest.commit[:7]}, {own}.")
    return found, " ".join(said)


def _newest_that_can_be_told(snapshots: list, store: Store, name: str, pipeline: str, line: Line) -> tuple[Optional[Snapshot], str]:
    """:func:`newest_of_this_line`, or why not where the store that the catalog sends this pipeline to is away; where another that is may have a newer version, that is said (:func:`chartbook.multi_store.newest_may_be_away`)."""
    from chartbook.multi_store import newest_may_be_away

    found, why = newest_of_this_line(snapshots, store, name, pipeline, line)
    away, stops = newest_may_be_away(store, pipeline) if found is not None else ("", False)
    if stops:
        return None, CannotTell(away)
    return found, f"{why} {away}.".strip() if away else why


def version_to_restore(
    snapshots: list, store: Store, name: str, locked: Optional[LockedOutput] = None, damaged: Iterable[str] = (), pipeline: str = "",
    line: Line = Line(),
) -> tuple[Optional[Snapshot], str, bool]:
    """The snapshot :func:`restore` puts an asset back from, and the stop before a build names (:func:`chartbook.run.kept_missing`).

    Of an asset that ``chartbook.lock`` does not lock, the newest of this
    commit, else of this branch (*line*, :func:`newest_of_this_line`), else
    of all, and then it is said that it is another branch's: a model of a
    side branch put back on ``main`` was snapshotted there as ``main``'s
    own. While the store the catalog sends it to is away, none, as it may have a newer one. Of one it
    locks, the newest version that passes the lock and that the store has
    whole: a newer one that cannot be had just now is passed over, and
    that is said. Only where none can be had is it as for one not locked.

    :param damaged: The hashes of versions found not to be what they say.
    :param pipeline: The pipeline's ID (:func:`newest_holder`).
    :param line: The folder's history (:func:`history_line`); without it, no branch is told from another.
    :returns: The snapshot, or None; what a person is to know, in one
        sentence or the reason there is none; and whether the version
        passes the lock.
    """
    def of_this_line() -> tuple[Optional[Snapshot], str]:
        return _newest_that_can_be_told(snapshots, store, name, pipeline, line)

    if locked is None:
        found, why = of_this_line()
        return found, why, True
    passed_over, seen = "", set(damaged)
    for taken in reversed(snapshots):
        record = taken.assets.get(name) or {}
        content_hash = record.get("content_hash")
        if not content_hash or content_hash in seen:
            continue
        seen.add(content_hash)
        passes = _passes_the_lock(locked, record, taken, store)
        if passes is False:
            continue
        # Locked by its bytes, or with those very bytes or rows: nothing in one that cannot be read would pass the lock better
        exact = not locked.by_rows or content_hash == locked.record.get("content_hash") or bool(record.get("rows")) and record["rows"] == locked.record.get("rows")
        found, why = newest_holder([taken], store, name, "" if exact else pipeline)
        if found is not None and passes:
            said = f"A newer version could not be had ({passed_over}), so this is an older one that passes chartbook.lock."
            return found, said if passed_over else "", True
        passed_over = passed_over or why or f"the file of the snapshot at {taken.commit[:7]} could not be read in the store"
    from chartbook.multi_store import stores_away_said

    away = stores_away_said(store, pipeline, folder=line.folder)
    if away:  # the version locked may be in it: an older one is never put back in its place
        return None, CannotTell(away), False
    found, why = of_this_line()
    if found is None:
        return None, why, False
    if locked.by_rows and _read_another_way(locked.record.get("location") or {}, locked.entry):
        return found, f"{MANIFEST_NAME} reads it another way than when it was locked, so this is the newest one. {why}".strip(), False
    lacked = (
        f"The version chartbook.lock has could not be had ({passed_over})" if passed_over
        else "No snapshot holds the version chartbook.lock has"
    )
    return found, f"{lacked}, so this is the newest one. {why}".strip(), False


def line_and_history(directory: Path, store: Store, raw: Mapping, names: Iterable[str]) -> tuple[Line, list]:
    """A folder's history (:func:`history_line`, :func:`with_work_brought`), and the snapshots that its pipeline's own assets are put back from (:func:`to_put_back_from`)."""
    raws = history(directory, store)
    line = with_work_brought(history_line(directory), directory, raws)
    return line, to_put_back_from(directory, store, raw, names, line, raws)


def to_put_back_from(directory: Path, store: Store, raw: Mapping, names: Iterable[str], line: Line = Line(), raws: Optional[list] = None) -> list:
    """The snapshots that a pipeline's own assets are put back from, oldest first: its :func:`history`, and what a rename hides from it.

    A store has a costly output by the folder the pipeline was in, and by
    the name it had (:func:`by_the_names_of_now`). Where one of *names* is
    in no snapshot of this branch (*line*), those made before the folder
    moved are looked for too.

    :param raws: The pipeline's :func:`history`, where it was read already.
    """
    raws = history(directory, store) if raws is None else raws
    found = by_the_names_of_now(raws, directory, raw, line)
    if _built_in(taken for taken in found if not line.head or line.has(taken.commit)).issuperset(names):
        return found
    before = _made_in_another_folder(directory, store, raw)
    if not before:
        return found
    every = {taken.path: taken for taken in [*before, *raws]}.values()
    return by_the_names_of_now(sorted(every, key=lambda taken: (taken.made_at, _count(taken.path, taken.made_at))), directory, raw, line)


def _built_in(snapshots: Iterable[Snapshot]) -> set:
    """The assets that some of these snapshots hold built, by their reference within the pipeline."""
    return {name for taken in snapshots for name, record in taken.assets.items() if isinstance(record, dict) and record.get("content_hash")}


def is_shallow(directory: Union[str, Path]) -> bool:
    """Whether a folder is in a shallow clone, which lacks the commits before some point, and so finds no snapshot of them (:func:`history`)."""
    try:
        return _git(code_of(directory).top, "rev-parse", "--is-shallow-repository").strip() == "true"
    except SnapshotError:
        return False


def beyond_the_clone(directory: Union[str, Path], store: Store, names: Iterable[str]) -> list:
    """Of a pipeline's own assets, those that a snapshot of a commit this clone does not have holds, each with the newest such snapshot.

    By the pipeline's ID, since the clone cannot say more of a commit it
    lacks. One made in a repository of another address is another's.
    """
    directory = Path(directory).resolve()
    top, pipeline = code_of(directory).top, pipeline_in(directory)
    ours = repository_key(web_link(remote_to_web_url(get_git_remote_url(top))))
    theirs = [
        taken for taken in readable_snapshots(store)[0]
        if taken.pipeline == pipeline and not (ours and taken.repository and repository_key(taken.repository) != ours)
    ]
    there = _git(top, "cat-file", "--batch-check=%(objectname) %(objecttype)", stdin="".join(f"{taken.commit}\n" for taken in theirs)).splitlines()
    here = {line.split()[0] for line in there if line.endswith(" commit")}
    found = []
    for name in names:
        holding = [taken for taken in theirs if taken.commit not in here and (taken.assets.get(name) or {}).get("content_hash")]
        if holding:
            found.append((name, holding[-1]))
    return found


def unshallow_command(directory: Union[str, Path]) -> str:
    """The command that gets the history a shallow clone lacks, to be typed where the person stands."""
    from chartbook.missing import _quoted
    from chartbook.run import in_its_folder

    return f"git{f' -C {_quoted(directory)}' if in_its_folder(directory) else ''} fetch --unshallow"


def _made_in_another_folder(directory: Path, store: Store, raw: Mapping) -> list:
    """The snapshots of this pipeline from before its folder was moved in its repository, as git tells of its chartbook.toml.

    Those with its ID. Where chartbook.toml gives no ID, it came of the
    folder and changed with it: then those of a commit before the move,
    since another pipeline may be in the old folder now.
    """
    code = code_of(directory)
    path = f"{code.subdirectory}/{MANIFEST_NAME}" if code.subdirectory else MANIFEST_NAME
    try:
        log = _git(code.top, "-c", "core.quotePath=false", "log", "--no-show-signature", "--follow", "-M", "--diff-filter=R", "--name-status", "--format=%x01%H", "--", path)
    except SnapshotError:
        return []  # a git that cannot say: then as for a folder that never moved
    moves: dict = {}
    commit = ""
    for line in log.splitlines():
        if line.startswith("\1"):
            commit = line[1:].strip()
        elif line.startswith("R") and line.count("\t") == 2:
            folder, _, file = line.split("\t")[1].rpartition("/")
            if file == MANIFEST_NAME and folder != code.subdirectory:
                moves.setdefault(folder, commit)
    if not moves:
        return []
    pipeline, commits, found = pipeline_in(directory), store.snapshot_commits(), []
    there = _git(code.top, "cat-file", "--batch-check=%(objectname) %(objecttype)", stdin="".join(f"{one}\n" for one in sorted(commits)))
    ours = [line.split()[0] for line in there.splitlines() if line.endswith(" commit")]
    for folder, moved in moves.items():
        earlier = set() if (raw.get("project") or {}).get("id") else set(_git(code.top, "rev-list", moved).split()) - {moved}
        found += [taken for one in ours for taken in find(store, one, folder) if one in earlier or taken.pipeline == pipeline]
    return found


def by_the_names_of_now(snapshots: list, directory: Path, raw: Mapping, line: Line = Line()) -> list:
    """The same snapshots, with an asset of theirs under the name chartbook.toml gives it now, where no snapshot of this branch (*line*) has that name (:func:`_by_the_names`)."""
    return _by_the_names(snapshots, directory, raw, line)[0]


def _by_the_names(snapshots: list, directory: Path, raw: Mapping, line: Line = Line()) -> tuple[list, list]:
    """The same snapshots, with an asset of theirs under the name chartbook.toml gives it now, where no snapshot of this branch (*line*) has that name; and with it there by every name it had.

    So a costly output that was renamed is found where it is missing from
    the disk, and is not made again: in a clone made after the rename,
    say, where the store has it under its old name only. It is the one of
    its kind that the manifest declares no more, and that has its path; or,
    where no snapshot has the new name, the bytes chartbook.lock has for
    it. Its record then says what it was called, as ``formerly``.

    Where this branch has a snapshot by the present name, those of that name
    alone count: a different model may have had the path for a while, and
    the commit that made it was reverted. A newer one by another name is
    noted in the records as ``later_as``, to be said. Nor is another
    branch's version by the present name passed over where its work is here,
    as after a squash.

    What is put back and what is told of a file on disk
    (:func:`kept_otherwise`) both go by this list: with one of its own each,
    the one asked for a version that the other never gave.

    The second list gives each snapshot that has the asset by an old name,
    and not by the present one, that record under the present name, also
    where this branch has a snapshot by the present name. Nothing is put
    back from it. It tells whose a file on disk is: after a switch of
    branches it may be the version of a branch that still has the old name,
    and that is no version of this branch for having another name there.
    """
    from chartbook.lock import LockError

    built = _built_in(snapshots)
    declared = {str(local): path for local, path, _ in declared_files(directory)}
    new = {name: path for name, path in declared.items() if structured_table_entry(raw, name) is None}
    gone = sorted(name for name in built if name not in declared and not _in_the_manifest(raw, name))
    if not new or not gone:
        return snapshots, snapshots
    try:
        locked = {name: one.record.get("content_hash") for name, one in locked_outputs(directory, raw).items() if name not in built}
    except (LockError, OSError, ValueError):
        locked = {}  # said by what reads the lockfile next

    def of(taken: Snapshot, old: str, name: str) -> bool:
        record = taken.assets.get(old) or {}
        return bool(record.get("content_hash")) and (
            record["content_hash"] == locked.get(name) or _same_path((record.get("location") or {}).get("path"), new[name])
        )

    called = {
        name: [old for old in gone if old.rpartition("/")[0] == name.rpartition("/")[0] and any(of(taken, old, name) for taken in snapshots)]
        for name in new
    }

    def ours(taken: Snapshot) -> bool:
        return not line.head or line.has(taken.commit)

    def came_here(name: str) -> bool:
        commits = dict.fromkeys(taken.commit for taken in reversed(snapshots) if (taken.assets.get(name) or {}).get("content_hash"))
        # A commit that changed the manifest alone renamed the asset, and made nothing in another way
        return any(_is_here(directory, line.head, commit, all, besides=MANIFEST_NAME) for commit in list(commits)[:_MOST_ASKED])

    def under(called: dict, later: dict) -> list:
        found = []
        for taken in snapshots:
            renamed = {}
            for name, olds in called.items():
                olds = [old for old in olds if (taken.assets.get(old) or {}).get("content_hash")]
                if olds and not (taken.assets.get(name) or {}).get("content_hash"):
                    old = next((one for one in olds if of(taken, one, name)), olds[0])
                    renamed[name] = {**taken.assets[old], "formerly": old}
            for name, (old, newer) in later.items():
                record = taken.assets.get(name) or {}
                if record.get("content_hash") not in (None, newer.assets[old]["content_hash"]) and taken.made_at < newer.made_at:
                    renamed[name] = {**record, "later_as": (old, newer.commit[:7])}
            found.append(replace(taken, assets={**taken.assets, **renamed}) if renamed else taken)
        return found

    built_here = _built_in(filter(ours, snapshots))
    later = {}
    by_every_name = dict(called)
    for name, olds in called.items():
        if olds and (name in built_here or (name in built and came_here(name))):
            old, taken = next((old, taken) for taken in reversed(snapshots) for old in olds if of(taken, old, name))
            later[name] = (old, taken)
            called[name] = []
    found = under(called, later)
    return found, under(by_every_name, {}) if later else found


def _same_path(one: object, other: str) -> bool:
    """Whether two declared paths are of one place in the pipeline's folder."""
    one, other = (safe_relative(path) if isinstance(path, str) else None for path in (one, other))
    return one is not None and other is not None and os.path.normcase(one) == os.path.normcase(other)


def _in_the_manifest(raw: Mapping, name: str) -> bool:
    """Whether the manifest declares an asset, by its reference within the pipeline."""
    kind, _, own = name.rpartition("/")
    return own in (raw.get(KIND_TABLES.get(kind or "dataframe", "")) or {})


def formerly_said(taken: Snapshot, name: str) -> str:
    """What a snapshot calls an asset that was renamed since, or what a newer one at its path is called (:func:`by_the_names_of_now`), in a sentence; empty for any other."""
    record = taken.assets.get(name) or {}
    if record.get("later_as"):
        other, commit = record["later_as"]
        return f"The snapshot of {commit} is newer, and has {other} at this path."
    return f"It is called {record['formerly']} there, its name before." if record.get("formerly") else ""


class KeptOtherwise(NamedTuple):
    """A ``keep = true`` output that is on disk in another version than this branch's, which the store has."""

    name: str  #: Its reference within the pipeline
    path: str  #: Its path, as declared
    own: Snapshot  #: The snapshot `chartbook restore` would put this branch's version back from
    said: str  #: What is there instead, in a few words
    stops: bool = False  #: Whether a snapshot is refused for it: not where it is of a commit that no branch has now
    in_store: bool = True  #: Whether what is on disk is known to be in the store too, and may be deleted
    scores: str = ""  #: Of a model, its scores file where that holds other scores than *own* has: the restore writes over none


#: Of how many commits that hold a version git is asked whether what they changed is here, the newest first
_MOST_ASKED = 10


def _is_here(directory: Path, since: str, commit: str, how: Callable[[Iterable[bool]], bool], besides: str = "") -> bool:
    """Whether what a commit has changed in a pipeline's folder, *besides* one file of it, since it and another parted, is as it left it in the commit the folder is on: *how* many of the files, all or any. Not where it changed none, or git cannot say."""
    try:
        code = code_of(directory)
        parted = _git(code.top, "merge-base", since, commit).split()[0]

        def differ(one: str, other: str) -> set:
            in_it = ["--", code.subdirectory] if code.subdirectory else []
            return set(_git(code.top, "--literal-pathspecs", "diff-tree", "-r", "-z", "--no-renames", "--name-only", one, other, *in_it).split("\0")) - {""}

        changed, now = differ(parted, commit), differ(commit, code.commit)
        changed -= {f"{code.subdirectory}/{besides}".lstrip("/")} if besides else set()
    except (SnapshotError, IndexError):
        return False
    return bool(changed) and how(name not in now for name in changed)


def kept_otherwise(directory: Union[str, Path], store: Optional[Store] = None, differs: Iterable[str] = ()) -> list:
    """The ``keep = true`` outputs that are on disk in another version than the one this branch has in the store, each a :class:`KeptOtherwise`.

    A kept output is made once, and a build leaves the file that is there.
    So after a switch of branches it is still the other branch's, and
    after a build that broke off it may be half of one, and the next
    snapshot would say that this commit made it. For one that
    ``chartbook.lock`` locks, its check tells (*differs*). For any other
    the snapshots tell. What is on disk is a version of a commit that this
    branch does not have, and no snapshot of this branch holds it; unless
    all that that commit changed is here, as after its branch was squashed
    into this one, or it was cherry-picked. Or it is an older version of
    this branch's, and what was changed since to make the newer one is
    still so, as after a switch from `main` to a branch that is ahead of
    it: where that was taken back, the older version is right.

    Only what may be such a version, by its size, is hashed, and once for
    as long as it does not change: where there was never another, nothing
    is read. A structured table is not looked at: its data is told by the
    lockfile and by git.

    :param differs: The outputs that do not pass their lock, by their reference.
    """
    from chartbook.assets import _hash_cache

    directory = Path(directory).resolve()
    raw, _ = read_merged_manifest(directory)
    marked, differs = keeps_of(raw), set(differs)
    there = []
    for local, path, absolute in declared_files(directory) if marked else ():
        name = str(local)
        if name in marked and structured_table_entry(raw, name) is None:
            found = hashing.find_files(absolute)
            if found is not None and found.files and hashing.cut_short(absolute) is None:
                there.append((name, path, absolute, sum(file.stat().st_size for file in found.files)))
    locked = locked_outputs(directory, raw) if there else {}
    there = [one for one in there if one[0] not in locked or one[0] in differs]  # a store may be far: asked only where there is a question
    if not there:
        return []
    store = store if store is not None else default_store()
    pipeline = pipeline_in(directory)
    line = history_line(directory)
    if not line.head:
        return []
    # Whose the file on disk is, is asked of every name the output had at its path: a branch that renamed it has the
    # other branch's versions by the old name, and one of those left on disk by a switch is no version of this branch
    snapshots, by_any_name = _by_the_names(history(directory, store), directory, raw, line)
    otherwise = []
    asked = False
    for name, path, absolute, size in there:
        if name in locked:
            own, _, passes = version_to_restore(snapshots, store, name, locked[name], pipeline=pipeline, line=line)
            if own is not None and passes:
                otherwise.append(KeptOtherwise(name, path, own, "not the version chartbook.lock has", in_store=False))
            continue
        held_at: dict = {}  # by their hash, the snapshots that hold each version, oldest first
        for taken in by_any_name:
            record = taken.assets.get(name) or {}
            if record.get("content_hash"):
                held_at.setdefault(record["content_hash"], []).append(taken)
        if len(held_at) < 2 or not any(taken.assets[name].get("size_bytes") == size for all_ in held_at.values() for taken in all_):
            continue
        cache = _hash_cache(absolute)
        held = hashing.hash_path(absolute, cache)
        with contextlib.suppress(OSError):
            cache.save()
        holding = held_at.get(held.content_hash, []) if held is not None else []
        if holding and not asked:
            line, asked = with_work_brought(line, directory, snapshots), True  # git is asked only now that there is a question
        own, _ = newest_of_this_line(snapshots, store, name, pipeline, line) if holding else (None, "")
        if own is None or not line.has(own.commit):
            continue
        entry = (raw.get("models") or {}).get(name.partition("/")[2]) if name.startswith("model/") else None
        scores = _scores_beside(directory, entry, own.assets[name])
        if own.assets[name]["content_hash"] == held.content_hash:
            # Scores made anew of the same model are no fault: only those that another version has, and none of this one
            alike = [taken for taken in reversed(snapshots) if scores and (taken.assets.get(name) or {}).get("content_hash") and not _scores_beside(directory, entry, taken.assets[name])]
            alike = [taken for taken in alike if isinstance(taken.assets[name].get("metrics"), dict)]
            if alike and all(taken.assets[name]["content_hash"] != held.content_hash for taken in alike):
                # Said alone: two versions may well score the same
                otherwise.append(KeptOtherwise(name, scores, own, f"this branch's version with the scores of the version of {alike[0].commit[:7]}", scores=scores))
            continue
        here = [taken for taken in holding if line.has(taken.commit)]
        if here:
            if _is_here(directory, here[-1].commit, own.commit, any):
                otherwise.append(KeptOtherwise(name, path, own, f"the version of {here[-1].commit[:7]}, an older commit of this branch", True, scores=scores))
        elif not any(_is_here(directory, line.head, commit, all) for commit in list(dict.fromkeys(taken.commit for taken in reversed(holding)))[:_MOST_ASKED]):
            theirs = next((taken for taken in reversed(holding) if taken.commit in line.elsewhere), holding[-1])
            otherwise.append(KeptOtherwise(name, path, own, f"the version of {theirs.commit[:7]}, {_whose(theirs, line)}", theirs.commit in line.elsewhere, scores=scores))
    return otherwise


def _scores_beside(directory: Path, entry: object, record: Mapping) -> str:
    """Where a model's scores are on disk, as declared, when they are not the ones that *record* has of it; empty where they are, where there are none, and where the record has none."""
    from chartbook.models import metrics_text, read_metrics

    declared = entry.get("metrics_path") if isinstance(entry, dict) else None
    plain = safe_relative(declared) if isinstance(declared, str) else None
    if plain is None or not isinstance(record.get("metrics"), dict) or not os.path.lexists(directory / plain):
        return ""
    model = entry.get("path")
    model = safe_relative(model) if isinstance(model, str) else None
    if model is not None and plain.startswith(f"{model}/"):
        return ""  # one of the model's own files, which comes and goes with it
    try:
        # As text, since a NaN is no number that equals itself
        same = metrics_text(dict(sorted(read_metrics(directory / plain).items()))) == metrics_text(dict(sorted(record["metrics"].items())))
    except (OSError, ValueError):
        same = False
    return "" if same else declared


#: Said where a snapshot is made of a model beside the scores of another version
ITS_OWN_SCORES = "The snapshot has the scores of this branch's version, and not those."


def own_scores_of(mixed: Iterable[KeptOtherwise]) -> dict[str, dict]:
    """The scores that a snapshot is to record for the models of :func:`refuse_another_branchs`, whose scores on disk are another version's: each version's own."""
    return {one.name: one.own.assets[one.name]["metrics"] for one in mixed}


def put_back_said(otherwise: list, directory: Union[str, Path]) -> tuple:
    """How the versions of :func:`kept_otherwise` are had again: what to do, and the command to type then; empty for none. Nothing puts a file over one that is there, so a person deletes that first."""
    if not otherwise:
        return ()
    from chartbook.run import in_its_folder

    commits, paths = sorted({one.own.commit[:7] for one in otherwise}), list(dict.fromkeys(path for one in otherwise for path in (one.path, one.scores) if path))
    # What may be in no snapshot is not to be deleted: it may be the output of a costly run that ended just now
    how = "delete {}" if all(one.in_store for one in otherwise) else "move {} to another folder"
    which = f"version of {commits[0]}" if len(commits) == 1 else "store's versions"
    listed = " and ".join(filter(None, (", ".join(paths[:-1]), paths[-1])))
    return f"To have the {which} back, {how.format(listed)}, then:", f"chartbook restore{in_its_folder(directory)}"


def _kept_otherwise_if_known(directory: Union[str, Path], store: Optional[Store]) -> list:
    """:func:`kept_otherwise`; nothing where it cannot be told, which the snapshot itself, made next, says: a store that is away, a lockfile that cannot be read."""
    from chartbook.lock import LockError

    try:
        return kept_otherwise(directory, store)
    except (SnapshotError, LockError, StoreError, OSError, ValueError):  # a store that is away stops the snapshot itself, made next, in its own words
        return []


def _another_branchs_said(one) -> str:
    return f"{one.name} is kept, and what is on disk is {one.said}"


def another_branchs(directory: Union[str, Path], store: Optional[Store]) -> list[str]:
    """What :func:`refuse_another_branchs` would refuse, a sentence each: what ``--as-is`` lets through."""
    return [f"{_another_branchs_said(one)}." for one in _kept_otherwise_if_known(directory, store) if one.stops]


def refuse_another_branchs(directory: Union[str, Path], store: Optional[Store], as_is: str = "chartbook snapshot --as-is") -> list:
    """Refuse a snapshot that would say this commit made a kept output that another branch's commit made (:func:`kept_otherwise`).

    Or an older one of this branch. One of a commit that no branch has now
    stops nothing: a branch that was squashed into this one, changed on
    the way, and deleted is meant to be here, and the run says it.

    :param as_is: The command that takes what is on disk as it is.
    :returns: The models that are right and have the scores of another version beside them, to be said: they stop nothing.
    """
    otherwise = _kept_otherwise_if_known(directory, store)
    found = [one for one in otherwise if one.stops]
    if found:
        first, restore_ = put_back_said(found, directory)
        said = "; ".join(_another_branchs_said(one) for one in found)
        raise SnapshotError(
            f"{said}, so no snapshot was made.\n" + _say.then(first, restore_, restore_.replace("chartbook restore", "chartbook run", 1))
            + "\n" + _say.then("If it is meant to be this branch's:", as_is)
        )
    return [one for one in otherwise if one.path == one.scores]


def _read_another_way(then: Mapping, now: Mapping, format_only: bool = False) -> bool:
    """Whether two entries of a dataframe read its file differently: in another format, or, unless *format_only*, with other options."""
    from chartbook import lock

    one, other = lock._read_as(then), lock._read_as(now)
    if format_only:
        return isinstance(one, tuple) and isinstance(other, tuple) and one[0] != other[0]
    return one != other


def _ending(path: str) -> str:
    """The ending that says a chart's format: a file's, with the two spellings of one format as one."""
    ending = Path(path).suffix.lower()
    return {".htm": ".html", ".jpeg": ".jpg"}.get(ending, ending)


def in_another_format(directory: Union[str, Path], name: str, holder: Snapshot, raw: Optional[Mapping] = None) -> bool:
    """Whether the manifest gives a dataframe or a chart another format than the file that a snapshot holds of it, which is then not put back."""
    if "/" in name and not name.startswith("chart/"):
        return False
    if raw is None:
        from chartbook.manifest import read_merged_manifest

        raw, _ = read_merged_manifest(directory)
    if name.startswith("chart/"):
        entry = (raw.get("charts") or {}).get(name.split("/", 1)[1]) or {}
        now, held = entry.get("path"), ((holder.assets.get(name) or {}).get("location") or {}).get("path")
        if not isinstance(now, str) or not isinstance(held, str):
            return False
        return _ending(now) != _ending(held)
    entry = (raw.get("dataframes") or {}).get(name) or {}
    record = holder.assets.get(name) or {}
    return bool(entry) and _read_another_way(record.get("location") or {}, entry, format_only=True)


def _passes_the_lock(locked: LockedOutput, record: Mapping, taken: Snapshot, store: Store) -> Optional[bool]:
    """Whether the version of an output that a snapshot holds passes its lock where it would be put back; None where its bytes are needed to tell, and cannot be read in the store.

    The locked bytes pass, unless a dataframe locked by its rows is read
    another way now. Another file does only for a dataframe locked by
    its rows, read the way that the manifest says now, with those rows, or
    with newer ones after them. Its bytes are read only
    where the two records cannot tell: a period both name alike with
    another hash is rows that differ.
    """
    from chartbook import standins

    pinned, location = locked.record, record.get("location") or {}
    if locked.by_rows and _read_another_way(pinned.get("location") or {}, locked.entry):
        return False  # the manifest reads it another way since it was locked: no version is the locked one, the same bytes included
    if record["content_hash"] == pinned.get("content_hash"):
        return True
    rows, own = pinned.get("rows"), record.get("rows")
    if not locked.by_rows or not isinstance(rows, dict) or not rows:
        return False
    if _read_another_way(location, locked.entry):
        return False
    then, now = str(location.get("path") or ""), str(locked.entry.get("path") or "")
    if (record.get("files") or is_glob_pattern(then) or is_glob_pattern(now)) and safe_relative(then) != safe_relative(now):
        return False  # a folder or a glob is not put back under a new name (:func:`_place_asset`)
    if isinstance(own, dict) and record.get("date_col") == pinned.get("date_col") and any(own.get(key, rows[key]) != rows[key] for key in rows):
        return False
    try:
        whole = store.has(record["content_hash"], taken.pipeline) and not not_whole(store, record, taken.pipeline)
        return standins.rows_compared(pinned, record, taken, store, read=whole).same
    except Exception:  # noqa: BLE001 - its bytes are not there to read, are damaged, or a record was written to mislead: it is not shown to pass
        return None


@dataclass
class Restored:
    """What :func:`restore` did.

    Attributes:
        put_back: Each asset put back: its reference within the pipeline,
            the path it was written at as the manifest declares it, the
            snapshot it came from, and its size in bytes.
        left: Each asset asked for and not put back, with why: it is on
            disk already, no snapshot of the pipeline holds it, the store
            does not have its bytes, it is a table or a query, or the
            manifest does not declare it.
        arriving: What was found beside these assets under a name a
            restore gives what it is still writing
            (:func:`chartbook.hashing.is_arriving`) and was left alone,
            since the process that wrote it may be writing it now:
            another restore on this machine, or one on another machine
            that shares the folder. What a process of this machine that
            is gone left is removed, and is not listed.
    """

    put_back: list[tuple[str, str, Snapshot, int]] = field(default_factory=list)
    left: list[tuple[str, str]] = field(default_factory=list)
    arriving: list[Path] = field(default_factory=list)
    #: Of *left*, the names a snapshot holds and that could not be put back from it (the store lacks its bytes,
    #: they are not what the record says, a sync is still bringing them, or the file could not be written where
    #: it goes): a failure even where nothing was named, unlike one no snapshot holds yet
    lost: list[str] = field(default_factory=list)
    #: Of *put_back*, the names whose version is not the newest that passes ``chartbook.lock``, each with a sentence that says why
    remarks: dict[str, str] = field(default_factory=dict)
    #: Of *left*, the names that have ways on, each a line of words and the command to type after it
    ways: dict[str, list] = field(default_factory=dict)


def _ways_on(report: Restored, name: str, why: str, directory: Path, kept: bool) -> None:
    """Note what a person may type about an asset that was not put back, where the reason has it (:class:`CannotTell`): as the stop before a build prints it, and for a kept one the build that goes on without it."""
    from chartbook.run import in_its_folder

    ways = list(getattr(why, "ways", ()))
    if kept and getattr(why, "remake", ""):
        ways.append((why.remake, f"chartbook run --remake{in_its_folder(directory)}"))
    if ways:
        report.ways[name] = ways


def _is_this_pipeline(written: str, pipeline: str) -> bool:
    """Whether *written* names *pipeline*: its ID in any letter case, or its last part alone (`costly` for `org/costly`)."""
    written, pipeline = written.casefold(), pipeline.casefold()
    return written == pipeline or ("/" not in written and pipeline.rpartition("/")[2] == written)


def restore(
    project_dir: Union[str, Path] = ".", names: Optional[list] = None, store: Optional[Store] = None
) -> Restored:
    """Put a pipeline's own assets back on disk from its snapshots: `chartbook restore`.

    With no *names*, every asset the manifest marks ``keep = true``
    (:func:`keeps_of`) that is not on disk; a kept table or query, which
    has no file, is passed over. With *names*, those assets, marked or
    not: any asset a snapshot holds can be put back. Each comes from the
    newest snapshot of this pipeline that holds it built, with its bytes
    in the store and whole (:func:`newest_holder`), or, where
    ``chartbook.lock`` locks it, from the newest whose version passes that
    lock if one does; and is written at the
    path the manifest declares now. The store's copy is hashed before
    anything is copied: one that is not what its record says is not put
    back, and the same bytes held whole by an older snapshot are put back
    in its place, where one holds them; never an older version. Nothing
    on disk is written over: an asset that is there is left, and said. An asset arrives whole or not
    at all: a file is copied beside its path under a name of this
    process's own and put in place once whole, a folder's or a glob's
    files together (:func:`_copy_kept`), so a restore that is
    interrupted leaves no part of an asset where the next command would
    take it for the asset. Two restores at once each write under their
    own names: the first to put a file in place does, and the other is
    told it is on disk. What a restore that was killed left under such a
    name is removed by the next one on that machine, once no process has
    its number; what may still be being written is left, and said
    (:attr:`Restored.arriving`). A folder or a glob that holds such a
    name is not on disk whole (:func:`chartbook.hashing.cut_short`): the
    files it lacks are put back beside those that are there. The mirror of :func:`make`,
    which copies the folder into the store (``docs_src/design/keep.md``).
    The snapshots are found through the commits the clone has
    (:func:`history`): a shallow clone sees only its own.

    :param names: References within the pipeline, as `chartbook path` takes
        them: ``embeddings``, ``model/forecaster``.
    :raises SnapshotError: If the folder holds no pipeline, or is not in git
        (its snapshots are found through its repository's commits).
    :raises ValueError: If a name is not a reference.
    """
    from chartbook.lock import LockError
    from chartbook.resolve import declared_in_source, parse_declared_ref

    directory = Path(project_dir).resolve()
    pipeline = pipeline_in(directory)
    store = store if store is not None else default_store()
    raw, _ = read_merged_manifest(directory)
    declared = {str(local): (path, absolute) for local, path, absolute in declared_files(directory)}
    in_source = {str(local) for local, _ in declared_in_source(directory)}
    report = Restored()
    if names is None:
        wanted = sorted(keeps_of(raw))
    else:
        wanted = []
        for name in names:
            ref = parse_declared_ref(name)
            if not ref.is_local and _is_this_pipeline(ref.pipeline_id, pipeline):
                raise ValueError(
                    f"{name} names this pipeline, {pipeline}. Name its own assets by their own names "
                    f"({ref.local_name!r}), as `chartbook path` does."
                )
            if not ref.is_local:
                raise ValueError(
                    f"{name} names another pipeline's asset. `chartbook restore` puts this pipeline's own "
                    f"assets back; another pipeline's are read where they are pinned."
                )
            wanted.append(str(ref))
    _refuse_to_restore_outside(directory, raw, wanted)
    from chartbook import built

    snapshots = locked = None  # read once, when an asset needs one
    left = None  # what the last build here left, read once
    line = Line()
    had = built.before_a_restore(directory)
    by_preview: dict = {}  # the snapshot each chart's preview was put back from, by the preview's path
    for name in wanted:
        table_entry = structured_table_entry(raw, name)
        if table_entry is not None:
            # A structured table is its data file and the display file and preview drawn from it: each part
            # missing is put back at the path the manifest declares for it now
            if snapshots is None and missing_table_parts(directory, table_entry):
                line, snapshots = line_and_history(directory, store, raw, wanted)
            _restore_table(name, table_entry, directory, store, snapshots or [], report, asked=names is not None, pipeline=pipeline, line=line)
            continue
        if name in in_source:
            if names is not None:
                report.left.append((name, "a table or a query in a source: it has no file to put back"))
            continue  # nothing of it is on disk to be missing
        if name not in declared:
            # A chart or a model named bare, as a dataframe is: say its name, as `chartbook path` does
            other = sorted(key for key in declared if "/" in key and key.split("/", 1)[1] == name)
            if other:
                report.left.append((name, f"not a dataframe: it is declared as {other[0].split('/', 1)[0]}; name it {other[0]}"))
            else:
                report.left.append((name, f"not declared with a path in {MANIFEST_NAME}"))
            continue
        path, absolute = declared[name]
        # What a restore that was killed left beside it, under a name of its own: never the asset. Removed where the
        # process that wrote it is gone for certain; and said where it may still be writing
        plain = safe_relative(path)
        goes = directory / (hashing.glob_root(plain) if is_glob_pattern(plain) else plain) if plain is not None else directory
        if goes != directory:
            _add_new(report.arriving, _sweep_arriving(goes.parent))
        found = hashing.find_files(absolute)
        # Where a restore that was cut short left some of a folder's files, they are not the asset: this one finishes it
        preview_only = False
        p_rel_to_restore: Optional[str] = None
        p_on_disk: Optional[str] = None
        if name.startswith("chart/"):
            centry = (raw.get("charts") or {}).get(name.split("/", 1)[1])
            p_rel = centry.get("preview_path") if isinstance(centry, dict) else None
            if (
                isinstance(p_rel, str)
                and p_rel.strip()
                and not is_glob_pattern(p_rel)
                and safe_relative(p_rel) is not None
                and os.path.normpath(p_rel) != os.path.normpath(path)
            ):
                if os.path.lexists(Path(os.path.normpath(directory / p_rel))):
                    p_on_disk = p_rel
                else:
                    p_rel_to_restore = p_rel
        # A folder or a glob that is there and has lost some of its files is not on disk whole: the rest is put back
        # beside them, where they are the files of the version that comes back. Told first by the last build's note
        gone: Optional[Gone] = None
        fewer = False
        if found is not None and found.files and not found.single and hashing.cut_short(absolute) is None:
            if left is None:
                left = built.left(directory) or {}
            gone = files_gone(absolute, found, left, directory=directory)
            fewer = gone is None or bool(gone.files)
        if found is not None and found.files and hashing.cut_short(absolute) is None and not fewer:
            if p_rel_to_restore is None:
                # Two charts may share a file, or one's file be another's preview: put back for the first, it is there for this one
                here = next((h for _, there, h, _ in report.put_back if os.path.normpath(there) == os.path.normpath(path)), None) or by_preview.get(os.path.normpath(path))
                record = (here.assets.get(name) if here is not None else None) or {}
                if here is not None and isinstance(record.get("content_hash"), str) and _holds(absolute, record["content_hash"]):
                    size = record.get("size_bytes")
                    report.put_back.append((name, path, here, size if type(size) is int else 0))
                    continue
                if names is None:
                    continue  # a kept asset that is on disk needs nothing
                report.left.append((name, f"on disk at {path}; nothing is written over"))
                continue
            preview_only = True
        if goes != directory and goes.is_dir():
            _add_new(report.arriving, _sweep_arriving(goes, below=True))
        if snapshots is None:
            line, snapshots = line_and_history(directory, store, raw, wanted)
        if preview_only:
            _restore_preview(name, path, absolute, p_rel_to_restore, directory, store, snapshots, report)
            continue
        if locked is None:
            try:
                locked = locked_outputs(directory, raw)
            except LockError as error:
                # Which version is the locked one cannot be told, and any other would be put back in its place
                raise SnapshotError(f"{str(error).rstrip('.')}. Nothing was put back") from None
        holder, why, passes = version_to_restore(snapshots, store, name, locked.get(name), pipeline=pipeline, line=line)
        if fewer:
            if gone is None and holder is not None:
                gone = files_gone(absolute, found, None, files_held(store, holder, name))
            if gone is None or not gone.files:
                # Nothing of it is known to be gone: it is on disk, as before
                if names is not None:
                    report.left.append((name, f"on disk at {path}; nothing is written over"))
                continue
            if holder is None:
                report.left.append((name, f"{gone_said(path, gone)}, and {why}"))
                if why != NO_SNAPSHOT_HOLDS_IT:
                    report.lost.append(name)
                    _ways_on(report, name, why, directory, name in keeps_of(raw))
                continue
            cannot, ways = _not_filled_in(path, found, gone, holder, files_held(store, holder, name), directory)
            if cannot:
                report.left.append((name, cannot))
                report.lost.append(name)
                report.ways[name] = ways
                continue
            lost = ", ".join(gone.files[:3]) + (f" and {len(gone.files) - 3} more" if len(gone.files) > 3 else "")
            why = f"It had lost {len(gone.files)} of its {gone.of} files ({lost}): put back beside the others, which are this version's. {why}".strip()
        if holder is None:
            report.left.append((name, why))
            if why != NO_SNAPSHOT_HOLDS_IT:
                report.lost.append(name)
                _ways_on(report, name, why, directory, name in keeps_of(raw))
            continue
        if in_another_format(directory, name, holder, raw):
            from chartbook.run import in_its_folder

            # Its bytes under a name of another format would be read as what they are not
            report.left.append((
                name, f"{MANIFEST_NAME} gives it another format than the snapshot at {holder.commit[:7]} has: "
                f"build it again with `chartbook run --remake{in_its_folder(directory)}`",
            ))
            report.lost.append(name)
            continue
        found_bad: set = set()
        damaged: set = set()
        placed = None
        while True:
            record = holder.assets[name]
            this = _place_asset(record, store, directory, holder, at=path, read_first=True, found_bad=found_bad)
            if this is not None and this.startswith(NOT_ITS_BYTES):
                # The same version, whole, in an older snapshot that holds the same bytes
                for other in reversed(snapshots):
                    same = other.assets.get(name) or {}
                    if other is holder or same.get("content_hash") != record.get("content_hash"):
                        continue
                    if _place_asset(same, store, directory, other, at=path, read_first=True, found_bad=found_bad) is None:
                        holder, record, this = other, same, None
                        break
            if this is None or not this.startswith(NOT_ITS_BYTES):
                placed = this
                break
            placed = placed or f"{this}; `chartbook store verify` names every file of the store that is not what its record says"
            # Never an older version in its place, but one that passes the lock as it did
            damaged.add(record["content_hash"])
            older, _, passes = version_to_restore(snapshots, store, name, locked.get(name), damaged, pipeline, line) if name in locked else (None, "", False)
            if older is None or not passes:
                break
            holder, why = older, f"A newer version is damaged in the store ({this}), so this is an older one that passes chartbook.lock."
        if placed is not None:
            # A second restore, or a build, put it there while this one was copying: it is on disk, and that is said
            now = hashing.find_files(absolute)
            if now is not None and now.files:
                placed = f"on disk at {path}; nothing is written over"
            else:
                report.lost.append(name)
            report.left.append((name, placed))
            continue
        if p_rel_to_restore is not None:
            drawn, c_why = _place_preview(name, record.get("content_hash"), p_rel_to_restore, directory, store, snapshots, found_bad)
            if drawn is None and c_why is None:
                # Made before the chart had this preview, as by ChartBook 0.7: the chart itself is back
                why = f"{why} No snapshot of this version has its preview, {p_rel_to_restore}: the build makes it.".strip()
            elif c_why is not None and c_why != NOTHING_PLACED:
                report.lost.append(name)
                report.left.append((name, f"its preview, {p_rel_to_restore}: {c_why}"))
            elif drawn is not None:
                by_preview[os.path.normpath(p_rel_to_restore)] = drawn[0]
                why = f"{why} Its preview is back too, at {p_rel_to_restore}.".strip()
        elif p_on_disk is not None:
            drawn = _preview_companion(record, p_on_disk)
            if drawn is not None and not _holds(Path(os.path.normpath(directory / p_on_disk)), drawn["content_hash"]):
                why = f"{why} Its preview on disk, {p_on_disk}, is not the one this version was kept with: the build draws it again.".strip()
        why = f"{formerly_said(holder, name)} {why}".strip()
        if why:
            report.remarks[name] = why
        size = record.get("size_bytes")
        report.put_back.append((name, path, holder, size if type(size) is int else 0))
    _restore_scores(wanted, raw, declared, directory, store, snapshots, report)
    placed = [path for _, declared, *_ in report.put_back for path in declared.split(", ")]
    for name, *_ in report.put_back:
        kind, _, own = name.rpartition("/")
        entry = (raw.get(KIND_TABLES.get(kind, "")) or {}).get(own)
        placed += [entry[key] for key in ("preview_path", "metrics_path") if isinstance(entry, dict) and isinstance(entry.get(key), str)]
    built.after_a_restore(directory, had, placed)
    return report


def _not_filled_in(declared: str, found, gone: "Gone", holder: Snapshot, held: Mapping, directory: Path) -> tuple[str, list]:
    """Why the files a folder or a glob lost are not put back beside those that are there, and the ways on, each with its command; nothing where they are to be.

    They are, where every file that is there is one of the version's, by
    its bytes: the asset is then that version, whole. Beside the files of
    another version they would make a folder that no build ever made.
    """
    from chartbook.hashing import hash_file
    from chartbook.run import in_its_folder

    there = in_its_folder(directory)
    remake = ("To make the missing files again, which the build does:", f"chartbook run --remake{there}")
    if not held.keys() & set(gone.files):
        return f"{gone_said(declared, gone)}, which the last build here left, and the store's version from {holder.commit[:7]} does not have them", [remake]
    for file in sorted(found.files):
        within = os.path.relpath(file, found.root).replace(os.sep, "/")
        try:
            same = within in held and hash_file(file).content_hash == held[within]
        except OSError:
            same = False
        if not same:
            return (
                f"{gone_said(declared, gone)}, and the files that are there are not those of the store's version from "
                f"{holder.commit[:7]} ({within} is not), so none was put beside them",
                [(f"To have that version whole, move {declared} to another folder, then:", f"chartbook restore{there}"), remake],
            )
    return "", []


def _restore_scores(wanted: list, raw: dict, declared: dict, directory: Path, store: Store, snapshots: Optional[list], report: "Restored") -> None:
    """Write the scores of each model put back, or on disk, whose ``metrics_path`` is not: the build that made them trained the model, and one that finds it there makes neither again.

    Scores that are there are left, as every file is; where a model was put
    back beside those of another version, that is said, or the next snapshot
    would have them as its own.
    """
    from chartbook.models import metrics_text

    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    for name in wanted:
        entry = models.get(name.partition("/")[2]) if name.startswith("model/") else None
        plain = safe_relative(entry.get("metrics_path")) if isinstance(entry, dict) and isinstance(entry.get("metrics_path"), str) else None
        if plain is None or name not in declared:
            continue
        holder = next((taken for one, _, taken, _ in report.put_back if one == name), None)
        if holder is not None:
            holder = _with_its_own_scores(name, holder.assets[name].get("content_hash"), snapshots or []) or holder
        if os.path.lexists(directory / plain):
            if holder is not None and _scores_beside(directory, entry, holder.assets[name]):
                report.remarks[name] = (
                    f"{report.remarks.get(name, '')} The scores on disk, {plain}, are not this version's. "
                    f"To have its own, delete that file, and restore again."
                ).strip()
            continue
        placed = holder is not None
        if holder is None:
            found = hashing.find_files(declared[name][1])
            if found is None or not found.files:
                continue
            snapshots = snapshots if snapshots is not None else history(directory, store)
            scored = [taken for taken in snapshots if isinstance((taken.assets.get(name) or {}).get("metrics"), dict)]
            if not scored:
                continue
            try:
                here = getattr(hashing.hash_path(declared[name][1]), "content_hash", None)
            except (OSError, ValueError):
                continue
            holder = _with_its_own_scores(name, here, scored)
        scores = ((holder.assets.get(name) if holder is not None else None) or {}).get("metrics")
        if not isinstance(scores, dict):
            continue
        text = metrics_text(scores)
        try:
            (directory / plain).parent.mkdir(parents=True, exist_ok=True)
            with open(directory / plain, "x", encoding="utf-8", newline="\n") as file:
                file.write(text)
        except OSError as error:
            report.left.append((name, f"its scores could not be written to {plain}: {error.strerror or error}"))
            continue
        if placed:
            report.remarks[name] = f"{report.remarks.get(name, '')} Its scores are back too, at {plain}.".strip()
        else:
            report.left = [(one, why) for one, why in report.left if one != name]
            report.put_back.append((name, plain, holder, len(text)))


def _with_its_own_scores(name: str, content_hash: Optional[str], snapshots: list) -> Optional[Snapshot]:
    """The newest snapshot of one version of a model (*content_hash*) that has scores of it, and not those of another version where any other has its own.

    Scores made anew of the same model are kept by a later snapshot of it.
    One that ChartBook 0.9.1 or earlier made with another branch's scores
    on disk has those, and the snapshot before it the version's own.
    """
    from chartbook.models import metrics_text

    def said(taken: Snapshot) -> str:
        return metrics_text(dict(sorted(taken.assets[name]["metrics"].items())))  # as text, since a NaN is no number that equals itself

    scored = [taken for taken in reversed(snapshots) if isinstance((taken.assets.get(name) or {}).get("metrics"), dict)]
    of_it = [taken for taken in scored if taken.assets[name].get("content_hash") == content_hash]
    of_others = {said(taken) for taken in scored if taken.assets[name].get("content_hash") != content_hash} if len(of_it) > 1 else set()
    return next((taken for taken in of_it if said(taken) not in of_others), of_it[0] if of_it else None)


def _preview_companion(record: dict, declared: str) -> Optional[dict]:
    """A chart's preview as its snapshot's record names it, if that has one of the format the manifest gives it now (*declared*)."""
    part = record.get("preview")
    companion = companion_record(record, "preview", part) if isinstance(part, dict) else None
    if companion is None or _ending(part["path"]) != _ending(declared):
        return None
    return companion


def _place_preview(
    name: str, content_hash: Optional[str], declared: str, directory: Path, store: Store, snapshots: list, found_bad: set
) -> tuple[Optional[tuple[Snapshot, dict]], Optional[str]]:
    """Put a chart's preview at its path, from the newest snapshot of that very chart (*content_hash*) that has it whole.

    Another version's preview is a picture of another chart, which
    ``chartbook export tex`` would put in a paper: it is never taken.

    :returns: The snapshot it came from with the preview's record, or None;
        and why not, which is None as well where no snapshot of this
        version has one.
    """
    failed = None
    for holder in reversed(snapshots):
        record = holder.assets.get(name) or {}
        if content_hash is None or record.get("content_hash") != content_hash:
            continue
        companion = _preview_companion(record, declared)
        if companion is None:
            continue
        why = _place_asset(companion, store, directory, holder, at=declared, read_first=True, found_bad=found_bad)
        if why is None:
            return (holder, companion), None
        if why == NOTHING_PLACED:
            return None, why
        failed = failed or why  # an older snapshot may hold it whole
    return None, failed


def _refuse_to_restore_outside(directory: Path, raw: dict, wanted: Iterable[str]) -> None:
    """In a folder that nobody trusted, refuse to put a file back through a link that leads out of it, or into its ``.git``.

    Git keeps links, so a stranger's repository could have one from the
    folder of a kept output to one of this person's, and the store that
    they share the bytes: a new file wherever its maker chose. In a
    folder of one's own such a link is how outputs are kept on a larger
    disk, and it is followed once the folder is trusted.

    :raises SnapshotError: If it would, naming the path.
    """
    from chartbook.config import trust_of
    from chartbook.missing import _quoted

    if trust_of(directory) is not None:
        return
    for name in wanted:
        kind, _, own = name.rpartition("/")
        entry = (raw.get(KIND_TABLES.get(kind or "dataframe")) or {}).get(own)
        for key, path in entry.items() if isinstance(entry, dict) else ():
            plain = safe_relative(path) if key.endswith("path") else None
            if plain is not None and leads_out(directory, hashing.glob_root(plain) if is_glob_pattern(plain) else plain):
                raise SnapshotError(
                    f"{path} is under a link that leads out of {directory}, and nobody said that this folder is trusted, so nothing was "
                    f"put back. If the link is yours, `chartbook trust {_quoted(str(directory))}`, then `chartbook restore` again"
                )


def leads_out(directory: Path, relative: str, below: bool = True) -> bool:
    """Whether what is written at a path, or *below* it, lands outside *directory* or in its ``.git``, by a link."""
    root, goes = os.path.realpath(directory), directory / relative
    asked = [goes]
    for folder, folders, files in os.walk(goes) if below else ():
        asked += [Path(folder) / name for name in folders + files if os.path.islink(os.path.join(folder, name))]
    for path in asked:
        inside = hashing.parts_below(Path(os.path.realpath(path)), Path(root))
        if inside is None or any(_is_dot_git(part) for part in inside):
            return True
    return False


def _restore_preview(
    name: str, path: str, absolute: Path, declared: str, directory: Path, store: Store, snapshots: list, report: Restored
) -> None:
    """Put back the missing preview of a chart that is on disk, if a snapshot has it for the chart as it is there."""
    on_disk = hashing.hash_path(absolute)
    drawn, why = _place_preview(name, on_disk.content_hash if on_disk is not None else None, declared, directory, store, snapshots, set())
    if drawn is not None:
        holder, companion = drawn
        size = companion.get("size_bytes")
        report.remarks[name] = f"This is its preview; the chart is on disk at {path}."
        report.put_back.append((name, declared, holder, size if type(size) is int else 0))
    elif why is None:
        report.left.append((name, f"on disk at {path}, and no snapshot has its preview, {declared}, for the chart as it is there: the build makes it"))
    elif why != NOTHING_PLACED:
        report.lost.append(name)
        report.left.append((name, f"its preview, {declared}: {why}"))


def locked_outputs(directory: Path, raw: Mapping) -> dict[str, LockedOutput]:
    """Each of the pipeline's own outputs that ``chartbook.lock`` locks and the manifest *raw* still does, by its reference within the pipeline.

    :raises chartbook.lock.LockError: If the lockfile cannot be read.
    """
    from chartbook import lock
    from chartbook.manifest import effective_lock_output

    found = lock.read_lock(directory / lock.LOCK_FILE)
    locked = {}
    for (kind, name), record in (found.outputs if found is not None else {}).items():
        table = next((table for table, of in lock._OUTPUT_TABLE_TO_KIND if of == kind), "")
        entries = raw.get(table)
        entry = entries.get(name) if isinstance(entries, dict) else None
        mode = effective_lock_output(raw.get("project") or {}, table, entry) if isinstance(entry, dict) else False
        if mode:
            locked[name if kind == "dataframe" else f"{kind}/{name}"] = LockedOutput(record, entry, kind == "dataframe" and mode != "bytes")
    return locked


def _refuse_a_pointer(files: Iterable[Path], directory: Path) -> None:
    """Stop a snapshot that would keep a Git LFS pointer in place of the file it stands for.

    :raises SnapshotError: Naming the file.
    """
    pointer = hashing.lfs_pointer(files)
    if pointer is not None:
        shown = pointer.relative_to(directory).as_posix() if pointer.is_relative_to(directory) else pointer
        raise SnapshotError(f"{shown} is a Git LFS pointer, and not the file itself: `git lfs pull` fetches it. No snapshot was made.")


def structured_table_entry(raw: dict, name: str) -> Optional[dict]:
    """The manifest's entry of a structured ``[tables.*]`` (Tier 2 or 3) named ``table/<name>``; None for any other name."""
    if not name.startswith("table/"):
        return None
    entries = raw.get("tables") if isinstance(raw.get("tables"), dict) else {}
    entry = entries.get(name.split("/", 1)[1])
    return entry if isinstance(entry, dict) and hashing.table_is_structured(entry) else None


def table_parts(entry: dict) -> list[tuple[str, str]]:
    """A structured table's files on disk, each ``(which, its declared path)``: ``data`` (its data file), ``display`` and ``preview``.

    Inline data has no file; a glob, or a path that is not a plain one
    inside the pipeline's folder, is left out.
    """
    data_file = hashing.table_data_file(entry)
    parts = [("data", data_file)] if data_file is not None else []
    for which, field_name in (("display", "path"), ("preview", "preview_path")):
        declared = entry.get(field_name)
        if isinstance(declared, str) and declared.strip() and declared != data_file:
            parts.append((which, declared))
    return [(which, declared) for which, declared in parts if safe_relative(declared) is not None and not is_glob_pattern(declared)]


def missing_table_parts(directory: Path, entry: dict) -> list[tuple[str, str]]:
    """Of a structured table's files (:func:`table_parts`), those not on disk under *directory*."""
    return [
        (which, declared) for which, declared in table_parts(entry)
        if not os.path.lexists(Path(os.path.normpath(directory / declared)))
    ]


def table_holder(
    directory: Path, entry: dict, missing: list, snapshots: list, store: Store, name: str, pipeline: str = "", line: Line = Line()
) -> tuple[Optional[Snapshot], str]:
    """The snapshot that says which version of a structured table its *missing* parts are of, with what to know of it; or None, and why.

    Where its data file is missing too, the newest of this branch (:func:`_newest_that_can_be_told`).
    Where its data is on disk, or inline, the newest that holds that data as
    it is now, whatever has been written about it since: a display is put
    back beside the data it was drawn from only.
    """
    if any(which == "data" for which, _ in missing):
        return _newest_that_can_be_told(snapshots, store, name, pipeline, line)
    try:
        data = hashing.table_data_hash(entry, directory)
    except (OSError, ValueError) as error:
        return None, f"its data on disk could not be read: {error}"
    holding = [taken for taken in snapshots if (taken.assets.get(name) or {}).get("content_hash")]
    for taken in reversed(holding):
        if any(
            str(file.get("path", "")).startswith("data.") and file.get("content_hash") == data
            for file in taken.assets[name].get("files") or () if isinstance(file, dict)
        ):
            # Where the store has it whole, its picture with it, and nothing newer that may be of this data
            # cannot be read: never an older drawing in place of the newest
            return newest_holder([taken], store, name, pipeline)
    # One that cannot be read may be the snapshot of this data
    from chartbook.multi_store import stores_away_said

    unread = unreadable_newer(store, pipeline, holding[-1] if holding else None, holding=not holding) if pipeline else ""
    unread = unread or stores_away_said(store, pipeline, folder=directory)
    return None, CannotTell(unread) if unread else NO_SNAPSHOT_OF_THIS_DATA


def _table_part_sources(snapshots: list, holder: Snapshot, name: str, which: str) -> list[tuple[Snapshot, dict]]:
    """Where a structured table's display file or preview (*which*) can come from: the snapshot holding its data, else an older one holding the same data; each with its companion's record.

    Never one of another version of its data: a display is of the data it was drawn from.
    """
    bundle = (holder.assets.get(name) or {}).get("content_hash")
    found = []
    for taken in [holder, *(other for other in reversed(snapshots) if other is not holder)]:
        record = taken.assets.get(name) or {}
        part = record.get(which)
        if record.get("content_hash") != bundle or not isinstance(part, dict):
            continue
        companion = companion_record(record, which, part)
        if companion is not None:
            found.append((taken, companion))
    return found


def restorable_table(
    directory: Path, entry: dict, missing: list, snapshots: list, store: Store, name: str, pipeline: str = "", line: Line = Line()
) -> tuple[Optional[Snapshot], str]:
    """The snapshot a structured table's missing parts would be put back from (:func:`restore`), where its data is among them, or every one of them can be; else None, and why.

    Shared with the stop before a build (:func:`chartbook.run.kept_missing`), so that a build is never stopped to
    restore a picture no snapshot holds. Its data is what cost something: it is put back, and the build draws the rest.
    """
    holder, why = table_holder(directory, entry, missing, snapshots, store, name, pipeline, line)
    if holder is None:
        return None, why
    if any(which == "data" for which, _ in missing):
        return holder, ""
    for which, _ in missing:
        if which != "data" and not _table_part_sources(snapshots, holder, name, which):
            return None, NO_SNAPSHOT_HOLDS_IT
    return holder, ""


def _place_table_data(record: dict, store: Store, folder: Path, of: Snapshot, at: str, found_bad: set) -> Optional[str]:
    """Copy a structured table's data file out of its bundle in the store to *at*, its declared path now; why it was not, if it was not."""
    from chartbook.hashing import TABLE_BUNDLE_DATA_FILES, hash_file

    wanted = TABLE_BUNDLE_DATA_FILES.get((record.get("location") or {}).get("data_format") or "")
    plain = safe_relative(at)
    if wanted is None or plain is None:
        return f"its data file {at} is not a plain path inside the pipeline's folder"
    try:
        kept = files_where_whole(store, record, of.pipeline, None, (of.commit, of.made_at))
    except StoreError as error:
        return f"the store does not give it: {str(error).rstrip('.')}"
    file = next((file for file in kept.files if file.relative == wanted), None)
    if file is None:
        return f"its bundle in the store holds no {wanted}"
    if str(file.location) in found_bad:
        return f"{NOT_ITS_BYTES} ({file.location})"
    try:
        same = hash_file(file.location).content_hash == file.content_hash
    except OSError as error:
        return f"the store does not give it: {file.location} could not be read: {error.strerror or error}"
    if not same:
        found_bad.add(str(file.location))
        return f"{NOT_ITS_BYTES} ({file.location})"
    target = folder / plain
    if os.path.lexists(target):
        return NOTHING_PLACED
    why: list = []
    if not _copy_regular_file(Path(file.location), target, why):
        return f"its file could not be written where its path says{_so(why)}"
    return None


def _restore_table(
    name: str, entry: dict, directory: Path, store: Store, snapshots: list, report: "Restored", asked: bool, pipeline: str = "",
    line: Line = Line(),
) -> None:
    """Put back each of a structured table's files that is not on disk (:func:`restore`): its data file from its bundle, its display file and preview from the snapshot holding them."""
    missing = missing_table_parts(directory, entry)
    if not missing:
        if asked:
            shown = ", ".join(declared for _, declared in table_parts(entry)) or "nowhere: its data is inline"
            report.left.append((name, f"on disk at {shown}; nothing is written over"))
        return
    holder, why = table_holder(directory, entry, missing, snapshots, store, name, pipeline, line)
    remark = why
    if holder is None:
        if why == NO_SNAPSHOT_OF_THIS_DATA:
            why = f"{', '.join(declared for _, declared in missing)}: {why}"
        elif why != NO_SNAPSHOT_HOLDS_IT:
            report.lost.append(name)
        report.left.append((name, why))
        return
    record = holder.assets[name]
    found_bad: set = set()
    placed: list[str] = []
    failed: list[str] = []
    size = 0
    for which, declared in missing:
        if which == "data":
            why = _place_table_data(record, store, directory, holder, declared, found_bad)
            if why is not None and why.startswith(NOT_ITS_BYTES):
                # The same data, whole, in an older snapshot that holds the same bundle: never an older version
                for other in reversed(snapshots):
                    same = other.assets.get(name) or {}
                    if other is not holder and same.get("content_hash") == record.get("content_hash"):
                        if _place_table_data(same, store, directory, other, declared, found_bad) is None:
                            why = None
                            break
            data_size = next(
                (f.get("size_bytes") for f in record.get("files") or () if isinstance(f, dict) and str(f.get("path", "")).startswith("data.")),
                0,
            )
            size += data_size if type(data_size) is int else 0
        else:
            sources = _table_part_sources(snapshots, holder, name, which)
            if not sources and missing[0][0] == "data":
                remark = f"{remark} No snapshot of this version has its {which} file, {declared}: the build makes it.".strip()
                continue
            if not sources:
                why = f"no snapshot holding this version of it holds its {which} file (it was not drawn when the snapshot was made)"
            else:
                first_hash = sources[0][1]["content_hash"]
                why = None
                for taken, companion in sources:
                    if companion["content_hash"] != first_hash:
                        continue  # another drawing: never one in place of the newest
                    why = _place_asset(companion, store, directory, taken, at=declared, read_first=True, found_bad=found_bad)
                    if why is None or not why.startswith(NOT_ITS_BYTES):
                        break
                if why is None:
                    part_size = sources[0][1].get("size_bytes")
                    size += part_size if type(part_size) is int else 0
        if why is None:
            placed.append(declared)
        elif why == NOTHING_PLACED or os.path.lexists(Path(os.path.normpath(directory / declared))):
            continue  # a second restore, or a build, put it there while this one was copying
        else:
            failed.append(f"its {which} file {declared}: {why}")
    if failed:
        report.lost.append(name)
        report.left.append((name, "; ".join(failed)))
    if placed:
        report.put_back.append((name, ", ".join(placed), holder, size))
        if remark:
            report.remarks[name] = remark
    elif not failed and asked:
        report.left.append((name, f"on disk at {', '.join(declared for _, declared in missing)}; nothing is written over"))


def _add_new(listed: list, found: list) -> None:
    listed += [path for path in found if path not in listed]


def arriving_said(path: Path) -> str:
    """What to say of a thing found under a name a restore gives what it is still writing, and left alone (:attr:`Restored.arriving`)."""
    told = hashing.arriving_parts(path.name)
    if told is not None and told[0] == _machine_mark():
        whose = f"process {told[1]} of this machine began it, and a process of that number is running"
    else:
        whose = "a restore on another machine began it, and from here it cannot be told whether that one is still running"
    return (
        f"{path} is what a `chartbook restore` writes before it puts an asset in place: {whose}. It is no part of "
        f"any asset, and is left alone. Where no restore is running, remove it."
    )


def cut_short_said(declared: str, left: Path) -> str:
    """What to say of an asset whose folder holds what a restore writes before it puts a file in place (:func:`chartbook.hashing.cut_short`): it is not on disk."""
    return (
        f"{declared}, where a `chartbook restore` was cut short, or is running now: {left} is what it writes before "
        f"it puts a file in place, so the files there may not be all of it. `chartbook restore` puts the rest back"
    )


@dataclass(frozen=True)
class Gone:
    """The files that a folder or a glob on disk has lost (:func:`files_gone`).

    Attributes:
        files: Each by its path in the asset, sorted; none where it is whole.
        of: How many files it had.
        since_the_build: True where the last build here left them; False where
            the version the store would put back has them.
    """

    files: tuple
    of: int
    since_the_build: bool


def files_gone(absolute: Path, found, left: Optional[Mapping], held: Optional[Mapping] = None, directory: Optional[Path] = None) -> Optional[Gone]:
    """Of an asset that is a folder or a glob, and on disk: the files it has lost.

    A costly output that lost a file is made again in part by a build that
    finds the file missing, and nothing said so. It has lost files where
    it has fewer than, and no other than,

    - what the last build here left (*left*, :func:`chartbook.built.left`);
      or, where it has files which that build did not leave, or no note says,
    - the version the store would put back (*held*, :func:`files_held`).

    By their names: :func:`restore` reads the bytes of those that are there
    before it puts the rest back. A folder with a file of another name was
    written again by something, and is another version, which a snapshot
    holds against its build.

    :param absolute: The declared path, joined to the pipeline's folder.
    :param found: What :func:`chartbook.hashing.find_files` found there.
    :param directory: The pipeline's folder, which the paths of *left* are in.
    :returns: None where only *held* could tell, and none was given.
    """
    def within(path) -> str:
        return os.path.relpath(path, found.root).replace(os.sep, "/")

    disk = {within(file) for file in found.files}
    if left and directory is not None:
        declared = os.path.relpath(absolute, directory).replace(os.sep, "/").split("/")
        globbed = hashing.is_pattern(absolute)
        noted = set()
        for name in left:
            parts = name.split("/")
            if hashing._globbed(tuple(parts), declared) if globbed else (parts[: len(declared)] == declared and len(parts) > len(declared)):
                noted.add(within(directory / name))
        if noted and disk <= noted:
            return Gone(tuple(sorted(noted - disk)), len(noted), True)
    if held is None:
        return None
    return Gone(tuple(sorted(held.keys() - disk)) if disk < held.keys() else (), len(held), False)


def files_held(store: Store, holder: Snapshot, name: str) -> dict:
    """The files of an asset as a snapshot holds it, by their paths inside the asset, each with its hash; none where the store does not give them.

    :raises StoreNotAvailableError: If the store is away: what the version holds cannot be told then, which is not that it holds nothing.
    :raises StoreUnreachableError: The same.
    """
    try:
        kept = files_where_whole(store, holder.assets[name], holder.pipeline, None, (holder.commit, holder.made_at))
    except (StoreNotAvailableError, StoreUnreachableError):
        raise
    except (StoreError, KeyError, OSError):
        return {}  # a file of it is a link, or not synced yet: putting it back says so
    return {file.relative: file.content_hash for file in kept.files}


def gone_said(declared: str, gone: Gone) -> str:
    """What is said of an asset that lost files, after "NAME is kept, and": how many of how many, and which."""
    count = len(gone.files)
    named = ", ".join(gone.files[:3]) + (f" and {count - 3} more" if count > 3 else "")
    return f"{count} of its {gone.of} files {'is' if count == 1 else 'are'} not on disk ({declared}: {named})"


def _write_back(taken: Snapshot, folder: Path, report: Materialized) -> None:
    """What a build writes, git does not keep and the snapshot recorded: scores, and an empty site folder."""
    from chartbook.identity import VERSION_FILE
    from chartbook.models import metrics_text

    try:
        raw = read_merged_manifest(folder)[0] if (folder / MANIFEST_NAME).is_file() else {}
    except (OSError, ValueError):
        return  # the docs build says what is wrong with a manifest
    models_table = raw.get("models")
    for name, entry in (models_table if isinstance(models_table, dict) else {}).items():
        record = taken.assets.get(f"model/{name}") or {}
        plain = safe_relative(entry.get("metrics_path")) if isinstance(entry, dict) else None
        if plain is None or plain.split("/")[0] == VERSION_FILE:
            continue
        if not isinstance(record.get("metrics"), dict) or os.path.lexists(folder / plain):
            continue
        try:
            target = folder / plain
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(metrics_text(record["metrics"]), encoding="utf-8", newline="\n")
        except OSError:
            report.left_out.append((f"model/{name}", f"its scores could not be written to {plain}"))
    project_table = raw.get("project")
    site_dir = safe_relative((project_table if isinstance(project_table, dict) else {}).get("site_dir"))
    if site_dir is not None and site_dir.split("/")[0] != VERSION_FILE:
        try:
            (folder / site_dir).mkdir(parents=True, exist_ok=True)
        except OSError:
            report.left_out.append((site_dir, "the site folder could not be made"))


#: Why a snapshot's index gives no records, as a page or a listing says it after "whose index"
INDEX_NOT_RECORDED = "was not recorded when the snapshot was made"
INDEX_NOT_READ = "cannot be read here now"


def stored_index(taken: Snapshot, store: Store) -> tuple:
    """The records of the index a snapshot holds, and why there are none where it has no index that can be read.

    The index is whatever its owner put in the store, so nothing is assumed
    of its shape: anything but a JSON object with a list of records reads
    as none, and each record is still to be checked by what reads it.

    A snapshot is made without an index where a site's build would refuse
    the pipeline's manifest (``chartbook snapshot`` says ``index not
    recorded`` and why), and its index may not have arrived yet in a store
    that is a synced folder. Neither says that the snapshot holds nothing:
    its own record lists its assets (:attr:`Snapshot.assets`).

    :returns: The records, and ``""``; or no records and
        :data:`INDEX_NOT_RECORDED` or :data:`INDEX_NOT_READ`.
    """
    if not isinstance(taken.index, dict) or not isinstance(taken.index.get("content_hash"), str):
        return [], INDEX_NOT_RECORDED
    try:
        held = store.files(taken.index["content_hash"], taken.pipeline, name=INDEX_FILE, snapshot=(taken.commit, taken.made_at)).one.location
        recorded = jsonfile.loads(_read_regular_file(held, STORED_INDEX_LIMIT).decode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError, RecursionError, StoreError):
        return [], INDEX_NOT_READ
    records = recorded.get("records") if isinstance(recorded, dict) else None
    if not isinstance(records, list):
        return [], INDEX_NOT_READ
    generator = recorded.get("generator")
    records = [_without_a_reason_withdrawn(record) for record in records]
    return _with_tags_as_written(records, generator.get("version") if isinstance(generator, dict) else None, taken, store), ""


def _without_a_reason_withdrawn(record: object) -> object:
    """A review's record without what 0.9.0 and 0.9.1 said of one whose definition had not changed: that it is out of date, and to be recorded again. It counts."""
    said = record.get("why") if isinstance(record, dict) and record.get("kind") == "Review" else None
    if not isinstance(said, str) or not said.startswith(reviewed.SAID_BY_0_9_0):
        return record
    return {key: value for key, value in record.items() if key not in ("why", "hashed_before")}


def units_changed(before: Snapshot, after: Snapshot, store: Store) -> dict:
    """The columns whose declared unit is another in a later snapshot, in a few words, by the dataframe's ID in its pipeline: ``the unit of 'hy' was pct and is bps``.

    The rows do not say it: the same numbers under another unit are the
    same file. Of a column both snapshots have, and declare; nothing
    where either's index cannot be read.
    """
    from chartbook.identity import plain_line

    if isinstance(before.index, dict) and isinstance(after.index, dict) and before.index.get("content_hash") == after.index.get("content_hash"):
        return {}
    units = []
    for taken in (before, after):
        found = {}
        for record in stored_index(taken, store)[0]:
            if isinstance(record, dict) and record.get("kind") == "Series" and all(isinstance(record.get(key), str) for key in ("dataframe", "column")):
                found[record["dataframe"], record["column"]] = record.get("unit") if isinstance(record.get("unit"), str) else None
        units.append(found)
    was, now = units
    changed: dict = {}
    for (dataframe, column), unit in sorted(now.items()):
        old = was.get((dataframe, column), unit)
        if old != unit:
            is_now = f"is {plain_line(unit, 40)}" if unit else "is not given"
            changed.setdefault(dataframe, []).append(f"{plain_line(column, 60)!r} {'was ' + plain_line(old, 40) if old else 'had none'} and {is_now}")
    return {
        dataframe: f"the unit of {columns[0]}" if len(columns) == 1
        else f"units changed: {'; '.join(columns[:5])}" + (f"; and {len(columns) - 5} more" if len(columns) > 5 else "")
        for dataframe, columns in changed.items()
    }


#: The tags each manifest file of a snapshot gives its assets, and the files it includes, by the file's hash: the same
#: file is in snapshot after snapshot, and a store may be a synced folder, where each file read is slow
_MANIFEST_TAGS: dict[str, tuple] = {}


def _kept_tags_file(taken: Snapshot) -> Optional[Path]:
    """Where the cache keeps the tags of a snapshot's manifest: named by the hash of all its documents, which its manifest is one of."""
    known = taken.documents.get("content_hash") if isinstance(taken.documents, dict) else None
    if not isinstance(known, str) or not known:
        return None
    try:
        from chartbook.config import get_cache_path

        return Path(get_cache_path()) / "tags" / f"{hashlib.sha256(known.encode('utf-8')).hexdigest()}.json"
    except Exception:  # noqa: BLE001 - no cache folder to be had
        return None


def _tags_of_its_manifest(taken: Snapshot, store: Store) -> dict:
    """:func:`_read_tags_of_its_manifest`, kept in the cache: every ``ls`` and ``search`` reads them of each pipeline, and a snapshot never changes."""
    file = _kept_tags_file(taken)
    if file is not None:
        with contextlib.suppress(OSError, ValueError, TypeError, RecursionError):
            kept = jsonfile.loads(jsonfile.read_text(file))
            if isinstance(kept, list) and all(
                isinstance(kind, str) and isinstance(name, str) and all(isinstance(tag, str) for tag in tags) for kind, name, tags in kept
            ):
                return {(kind, name): tags for kind, name, tags in kept}
    written, whole = _read_tags_of_its_manifest(taken, store)
    if file is not None and whole:
        from chartbook.replacing import replace_when_let

        temporary = file.with_name(f"{file.name}.{uuid.uuid4().hex}.tmp")
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(jsonfile.dumps([[kind, name, tags] for (kind, name), tags in written.items()]), encoding="utf-8", newline="\n")
            replace_when_let(temporary, file)
        except OSError:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
    return written


def _read_tags_of_its_manifest(taken: Snapshot, store: Store) -> tuple:
    """The tags of each asset, by its kind and name, as a snapshot's own ``chartbook.toml`` and the files it includes have them; and whether each of those files could be read."""
    from fnmatch import fnmatch

    from chartbook import tomlfile
    from chartbook.refs import KIND_TABLES

    listed = taken.documents.get("files") if isinstance(taken.documents, dict) else None
    files = [path for path in listed if isinstance(path, str)] if isinstance(listed, list) else []
    parts = taken.stored.get("documents") if isinstance(taken.stored, dict) else None
    parts = parts.get("files") if isinstance(parts, dict) else None
    hashes = {part.get("path"): part.get("content_hash") for part in parts if isinstance(part, dict)} if isinstance(parts, list) else {}
    held: Optional[dict] = None  # where the store has each document: asked once, and only for a file not read before
    whole = True

    def read(path: str) -> tuple:
        nonlocal held, whole
        known = hashes.get(path)
        if isinstance(known, str) and known in _MANIFEST_TAGS:
            return _MANIFEST_TAGS[known]
        manifest: dict = {}
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, RecursionError, StoreError):
            if held is None:
                held = {}
                held = store.files(taken.documents["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
            if path not in held:
                whole = False
                return {}, ()
            manifest = with_normal_paths(tomlfile.loads(tomlfile.text_of(_read_regular_file(held[path], STORED_INDEX_LIMIT))))
        whole = whole and bool(manifest)  # a synced folder may still be bringing it
        tags: dict = {}
        for kind, table in KIND_TABLES.items():
            for name, entry in manifest[table].items() if isinstance(manifest.get(table), dict) else ():
                own = (entry.get("tags") or entry.get("topic_tags")) if isinstance(entry, dict) else None
                if isinstance(own, list) and all(isinstance(tag, str) for tag in own):
                    tags[(kind, name)] = own
        project = manifest.get("project") if isinstance(manifest.get("project"), dict) else {}
        patterns = project.get("includes", project.get("claims"))
        found = tags, tuple(p for p in patterns if isinstance(p, str)) if isinstance(patterns, list) else ()
        if isinstance(known, str) and manifest:
            _MANIFEST_TAGS[known] = found
        return found

    if MANIFEST_NAME not in files:
        return {}, False
    tags, patterns = read(MANIFEST_NAME)
    written = dict(tags)
    # fnmatch's * goes over folders too, so this may read a file more than the manifest does: its tags are taken for an
    # asset of the index alone, and only where they differ in capitals alone
    patterns = tuple(os.path.normpath(pattern).replace("**/", "*") for pattern in patterns)
    for path in files:
        if path != MANIFEST_NAME and path.endswith(".toml") and any(fnmatch(path, pattern) for pattern in patterns):
            for key, own in read(path)[0].items():
                written.setdefault(key, own)
    return written, whole


def _since_0_9(version: object) -> bool:
    """Whether a ChartBook that gives this version is 0.9.0 or later; not for a development version of 0.9.0, which may have been before any change of it."""
    numbers = re.match(r"(\d+)\.(\d+)", version) if isinstance(version, str) and not version.startswith("0.9.0.dev") else None
    return numbers is not None and (int(numbers[1]), int(numbers[2])) >= (0, 9)


def _said_first(snapshot: Snapshot, earlier: Snapshot, store: Store) -> list[str]:
    """The assets whose record in *snapshot* has a hash that a review names, or that of its code, which *earlier*, of the same files, neither has nor can give."""
    lacking = {}
    for name, record in snapshot.assets.items():
        had = earlier.assets.get(name) or {}
        keys = [key for key in ("method_hash", "text_hash", reviewed.CODE_HASH) if key in record and key not in had]
        if keys:
            lacking[name] = {key: record[key] for key in keys}
    made = hashes_to_review(earlier, store, lacking) if lacking else {}
    return [name for name, hashes in lacking.items() if any((made.get(name) or {}).get(key) != value for key, value in hashes.items())]


def hashes_words_alone(taken: Snapshot) -> bool:
    """Whether the index of *taken* has each ``spec_hash`` without the checked numbers, as every ChartBook since 0.9.0 gives it."""
    return _since_0_9(taken.built_with.get("chartbook")) if isinstance(taken.built_with, dict) else False


def _with_tags_as_written(records: list, version: object, taken: Snapshot, store: Store) -> list:
    """An index's records with each tag as the snapshot's own ``chartbook.toml`` has it, for an index of a ChartBook that changed a tag's capitals.

    Before 0.9.0 an index had ``Gdp`` for ``GDP``. A project whose files
    have not changed since makes no new snapshot, so its assets stayed
    under ``Gdp`` in a catalog, apart from those of every project
    snapshotted since. A record's tags are taken from the manifest only
    where the two differ in capitals alone.
    """
    if _since_0_9(version):
        return records
    changed = [tag for r in records if isinstance(r, dict) and isinstance(r.get("tags"), list) for tag in r["tags"] if isinstance(tag, str)]
    if not changed or any(re.sub(r"['\u2019]\w+", "", tag) != re.sub(r"['\u2019]\w+", "", tag.title()) for tag in changed):
        return records  # no tags; or one that such a ChartBook would have changed, so another made this index
    written = _tags_of_its_manifest(taken, store)

    def own(record: object) -> object:
        ref = record.get("ref") if isinstance(record, dict) else None
        had = record.get("tags") if isinstance(ref, dict) else None
        if not isinstance(had, list) or not all(isinstance(tag, str) for tag in had):
            return record
        tags = written.get((str(ref.get("kind")), str(ref.get("name"))))
        if tags is None or [tag.casefold() for tag in tags] != [tag.casefold() for tag in had]:
            return record
        return {**record, "tags": list(tags)}

    return [own(record) for record in records]


def _stored_records(taken: Snapshot, store: Store) -> list:
    """The records of the index a snapshot holds; empty when it has none or it cannot be read (:func:`stored_index`)."""
    return stored_index(taken, store)[0]


def stored_pipeline_record(taken: Snapshot, store: Store, *, index_records: Optional[list] = None) -> dict:
    """The snapshot's own Pipeline record, from the index it holds; empty when it has none or it cannot be read.

    Anything but a record of the pipeline's own ID is no record.
    """
    records = index_records if index_records is not None else _stored_records(taken, store)
    for record in records:
        if isinstance(record, dict) and record.get("kind") == "Pipeline" and record.get("id") == taken.pipeline:
            return record
    return {}


def document_files(taken: Snapshot, store: Store) -> dict:
    """Where the store keeps each document a snapshot holds, by its path in the pipeline's folder; empty where that cannot be read."""
    try:
        return store.files(taken.documents["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
    except (OSError, ValueError, KeyError, TypeError, StoreError):
        return {}


def stored_document(taken: Snapshot, store: Store, path: object, limit: int = 1024 * 1024, kept: Optional[dict] = None) -> Optional[str]:
    """The text of one document a snapshot holds, a write-up say, by its path in the pipeline's folder.

    For a catalog's page of an asset, whose write-up is in the store and
    not in a folder here. The path is what a record's ``docs.path`` says,
    and is judged as any path of a record is (:func:`safe_relative`); the
    file is read as the stored index is, only a regular file and not
    through a link.

    :param limit: The most bytes read; a longer document is none.
    :param kept: For a caller that reads many, a dictionary of its own: where
        each snapshot's documents are is asked of the store once, and noted
        there. Asked for each document, 1,000 of them took 20 s.
    :returns: Its text, or None when the snapshot has no documents, none at
        that path, or one that cannot be read as UTF-8 text of that size.
    """
    plain = safe_relative(path)
    if plain is None or not isinstance(taken.documents, dict) or not isinstance(taken.documents.get("content_hash"), str):
        return None
    listed = taken.documents.get("files")
    if not isinstance(listed, list) or plain not in listed:
        return None
    try:
        at = str(taken.path)
        files = kept[at] if kept is not None and at in kept else document_files(taken, store)
        if kept is not None:
            kept[at] = files
        held = files.get(plain)
        return _read_regular_file(held, limit).decode("utf-8") if held is not None else None
    except (OSError, ValueError, KeyError, TypeError, StoreError):
        return None


def rehashed_definitions(taken: Snapshot, store: Store, records: Mapping, kept: Optional[dict] = None) -> dict[str, tuple[str, str]]:
    """The two hashes of the definition of each asset, as *taken* holds it: its ``spec_hash``, and that of it as typed (:func:`chartbook.hashing.definition_hashes`).

    For a review that names the one which the snapshot's index does not
    have. A claim's or a structured table's is of the ``definition.json`` in
    its bundle. Any other asset's is worked out as a project's is: its
    manifest is laid out with its write-up, and read by the loader. An asset
    is left out where what is read is not what its record in the index has,
    or cannot be read, and so is every such asset of a manifest that names a
    file outside its folder: whoever can write to the store wrote it.

    :param records: The asset records of the snapshot's index asked for, by ID.
    :param kept: As :func:`stored_document` takes it.
    """
    import tempfile

    found: dict[str, tuple[str, str]] = {}
    own = {record.get("id"): record for record in taken.assets.values() if isinstance(record, dict)}
    declared = {}
    for asset_id, record in records.items():
        held = own.get(asset_id, {})
        listed = held.get("files") if isinstance(held.get("files"), list) else ()
        typed = next((file.get("content_hash") for file in listed if isinstance(file, dict) and file.get("path") == "definition.json"), None)
        if typed is None:
            declared[asset_id] = record
        elif record.get("spec_hash") != typed:
            found[asset_id] = record.get("spec_hash"), typed  # an index made since 0.9.0: nothing to read
        else:
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError, RecursionError, StoreError):
                definition = _definition_held(taken, store, held)
                found[asset_id] = hashing.spec_hash_of_definition(definition, claim=record.get("kind") == "Claim"), hashing.format_hash(hashlib.sha256(definition).hexdigest())
    if declared:
        kept = kept if kept is not None else {}
        at = str(taken.path)
        if at not in kept:
            kept[at] = document_files(taken, store)
        with tempfile.TemporaryDirectory(prefix="chartbook-definitions-", ignore_cleanup_errors=True) as folder:
            found.update(_declared_definitions(taken, store, declared, kept[at], Path(folder)))
    return {asset_id: hashes for asset_id, hashes in found.items() if records[asset_id].get("spec_hash") in hashes}


def _definition_held(taken: Snapshot, store: Store, record: Mapping) -> bytes:
    """The ``definition.json`` in the bundle of a claim or a structured table that *taken* holds."""
    held = store.files(record["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()["definition.json"]
    return _read_regular_file(held, STORED_INDEX_LIMIT)


def hashes_to_review(taken: Snapshot, store: Store, names: Iterable[str]) -> dict[str, dict[str, str]]:
    """The hashes that a review of each asset names (``spec_hash``, ``method_hash``, ``text_hash``), by its name in the pipeline, where its record in *taken* lacks them.

    A snapshot from before 0.9.2 does not say them, and holds what they are
    made from: the ``definition.json`` of a claim or a structured table, and
    of any other asset the manifest and its write-up. They are made here by
    the functions that make them for a new snapshot
    (:func:`chartbook.hashing.claim_hashes`,
    :func:`chartbook.hashing.spec_hash_of_definition` and
    :func:`chartbook.code.give_the_hashes`), so that the two give one hash
    at one commit. One that cannot be made so is left out: its write-up is
    not among the documents, or it names code, which no snapshot holds. Of a
    claim or a structured table whose entry cannot be read, the
    ``method_hash`` alone is left out (:func:`chartbook.hashing.beside_its_bundle`).
    Nothing is read where no record lacks any.
    """
    import tempfile

    from chartbook.config import reading_a_stored_version

    def lacks(name: str, record: Optional[dict]) -> bool:
        return isinstance(record, dict) and bool(record.get("content_hash")) and not record.get("method_hash") and parse_asset_ref(name).kind not in code_of_assets.TEXTS

    asked = {name: taken.assets[name] for name in names if lacks(name, taken.assets.get(name))}
    found: dict[str, dict[str, str]] = {}
    if not asked:
        return found
    with tempfile.TemporaryDirectory(prefix="chartbook-definitions-", ignore_cleanup_errors=True) as folder:
        manifest, entries = _lay_out_the_definitions(taken, store, asked, document_files(taken, store), Path(folder))
        unknown = {
            name for name, (ref, entry) in entries.items()
            if (code_of_assets.named(manifest, entry) and not asked[name].get(reviewed.CODE_HASH))
            or ((write_up := hashing.write_up_file(ref.kind, entry)) is not None and not (Path(folder) / write_up).is_file())
        }
        made: dict[str, dict] = {name: {} for name in entries if name not in unknown}
        with reading_a_stored_version():
            code_of_assets.give_the_hashes(manifest, {}, made, folder)
    for name, record in asked.items():
        kept_as = (record.get("location") or {}).get("kind")
        if name in unknown:
            continue
        if kept_as not in ("claim", "table_bundle"):
            found.update({name: {"method_hash": made[name]["method_hash"]}} if made.get(name, {}).get("method_hash") else {})
            continue
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, RecursionError, StoreError):
            definition = _definition_held(taken, store, record)
            entry = entries[name][1] if name in entries else None
            if kept_as == "claim":
                hashes = hashing.claim_hashes(definition, entry or {})
            else:
                spec_hash = hashing.spec_hash_of_definition(definition)
                hashes = {"spec_hash": spec_hash, "method_hash": hashing.method_of_a_table(spec_hash, entry or {})}
            found[name] = hashes if entry is not None else {key: one for key, one in hashes.items() if key != "method_hash"}
    return found


def with_hashes_to_review(record: dict, hashes: Optional[Mapping[str, str]]) -> dict:
    """An asset's *record* with *hashes* of it (:func:`hashes_to_review`), each where a record of today has it."""
    found = dict(record)
    for key, value in (hashes or {}).items():
        if key in found:
            found[key] = value
        else:
            code_of_assets._before_its_content(found, key, value)
    return found


def _declared_definitions(taken: Snapshot, store: Store, records: Mapping, documents: Mapping, folder: Path) -> dict[str, tuple[str, str]]:
    """The two hashes of the definition of each of *records*, by its entry in the snapshot's ``chartbook.toml`` as the loader reads it from *folder* (:func:`_lay_out_the_definitions`)."""
    from chartbook.config import reading_a_stored_version

    found = {}
    manifest, laid = _lay_out_the_definitions(taken, store, records, documents, folder)
    with reading_a_stored_version():
        for asset_id, (ref, entry) in laid.items():
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError):  # left out, and the review is then not of a definition anybody can see
                found[asset_id] = hashing.definition_hashes(ref.kind, entry, folder, name=ref.name, manifest=manifest)
    return found


def _lay_out_the_definitions(taken: Snapshot, store: Store, records: Mapping, documents: Mapping, folder: Path) -> tuple[dict, dict]:
    """The snapshot's manifest as the loader reads it from *folder*, and of it the reference and the entry of each of *records*; both empty where it cannot be read.

    What that takes is laid out there, and nothing else: the manifest, the
    files it includes, and the write-ups of these assets. The loader reads
    them as the build of a version does (:func:`chartbook.config.reading_a_stored_version`),
    so it opens nothing outside *folder*, whatever the manifest names.
    """
    from chartbook.config import reading_a_stored_version
    from chartbook.identity import VERSION_FILE
    from chartbook.manifest import _PROJECT_PATH_KEYS, _read_manifest_file, load_manifest
    from chartbook.utils import path_matches

    def lay_out(path: object, held: Optional[Path]) -> None:
        plain = safe_relative(path)
        if plain is None or held is None:
            return
        with contextlib.suppress(OSError):  # not there, too long, or not a file: what needs it is left out
            text = _read_regular_file(held, STORED_INDEX_LIMIT)
            (folder / plain).parent.mkdir(parents=True, exist_ok=True)
            with open(folder / plain, "xb") as laid:
                laid.write(text)

    (folder / VERSION_FILE).write_text(jsonfile.dumps({"pipeline": taken.pipeline, "commit": taken.commit, "made_at": taken.made_at}), encoding="utf-8", newline="\n")
    lay_out(MANIFEST_NAME, documents.get(MANIFEST_NAME))
    try:
        with reading_a_stored_version(), warnings.catch_warnings():
            warnings.simplefilter("ignore")  # its owner was told, and who reads the snapshot can change nothing
            raw = _read_manifest_file(folder)  # refused if it is a catalog's, for which the loader would open the stores it names
            project = raw["project"] if isinstance(raw.get("project"), dict) else {}
            for key in _PROJECT_PATH_KEYS:
                project.pop(key, None)  # of the site, and of no definition: not laid out
            patterns = project.get("includes") or project.get("claims")
            patterns = [pattern.strip().removeprefix("./") for pattern in patterns if isinstance(pattern, str)] if isinstance(patterns, list) else []
            for path, held in documents.items():
                if path != MANIFEST_NAME and any(path == pattern or path_matches(path, pattern) for pattern in patterns):
                    lay_out(path, held)
            for record in records.values():
                if record.get("kind") in ("Note", "Notebook"):  # its text, or the heading that names it: kept as the asset it is
                    with contextlib.suppress(OSError, ValueError, KeyError, TypeError, StoreError):
                        location = record.get("location") if isinstance(record.get("location"), dict) else {}
                        lay_out(location.get("path"), store.files(record["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).one.location)
            manifest = load_manifest(folder, raw)
    except Exception:  # noqa: BLE001 - whatever is wrong with it, what it declares is not known: no review is said to be of it
        return {}, {}
    found = {}
    for asset_id in records:
        try:
            ref = parse_asset_ref(asset_id)
            entry = manifest[KIND_TABLES[ref.kind]][ref.name]
            write_up = hashing.write_up_file(ref.kind, entry)
            if write_up is not None and safe_relative(write_up) is None:
                continue
            lay_out(write_up, documents.get(safe_relative(write_up)))
            found[asset_id] = ref, entry
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return manifest, found


def stored_pictures(taken: Snapshot, store: Store) -> dict:
    """Where the store keeps each picture among a snapshot's documents, by its path in the pipeline's folder.

    For a catalog's page of a notebook, which shows the pictures its markdown
    names. No SVG, as nowhere in a site laid out from a store. Empty when the
    snapshot has no documents, or they cannot be read. A caller copies each
    with :func:`_read_regular_file`: whoever writes to the store wrote them.
    """
    from chartbook.sitefiles import PICTURES

    documents = taken.documents if isinstance(taken.documents, dict) else {}
    content_hash, listed = documents.get("content_hash"), documents.get("files")
    if not isinstance(content_hash, str) or not isinstance(listed, list):
        return {}
    wanted = {
        plain for path in listed
        if (plain := safe_relative(path)) is not None and Path(plain).suffix.lower() in PICTURES - {".svg"}
    }
    if not wanted:
        return {}
    try:
        kept = store.files(content_hash, taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
    except (OSError, ValueError, KeyError, TypeError, StoreError):
        return {}
    return {plain: str(kept[plain]) for plain in sorted(wanted) if plain in kept}


def stored_asset_text(taken: Snapshot, store: Store, content_hash: object, limit: int = 1024 * 1024) -> Optional[str]:
    """The UTF-8 text of a single-file asset a snapshot holds (e.g. a Note), by its content hash.

    Reads only a regular file (never through a symlink), bounded by *limit* bytes.
    """
    if not isinstance(content_hash, str) or not content_hash:
        return None
    try:
        kept = store.files(content_hash, taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
        if len(kept) != 1:
            return None
        held = next(iter(kept.values()))
        return _read_regular_file(held, limit).decode("utf-8") if held is not None else None
    except (OSError, ValueError, KeyError, TypeError, StoreError):
        return None


#: How many of a pipeline's assets known from the store alone a page or ``chartbook ls`` lists,
#: of each pipeline: anyone who can write to the store chose how many there are
STORED_ASSETS_SHOWN = 100

#: The records of an index that are a pipeline's assets, each with the kind its ID names
RECORD_KINDS = {kind.capitalize(): kind for kind in KINDS}


def stored_assets(
    taken: Snapshot, store: Store, *, published_only: bool = False, index_records: Optional[tuple] = None
) -> list[dict]:
    """The assets the index a snapshot holds lists, each as ``{"kind", "id", "name", "description"}``, by ID; empty when it has none.

    For a pipeline known from the store alone, whose folder is not here to
    say what it declares. Only a record whose ID reads as a reference to
    an asset of the snapshot's own pipeline, of the kind the record says,
    is listed; its name is one line of plain text
    (:func:`chartbook.identity.plain_line`), empty when it has none, and
    so is its description.
    Anyone who can write to the store wrote these.

    Where the snapshot has no index that can be read (:func:`stored_index`),
    its assets are those its own record lists, which names and describes
    none of them: a snapshot with no index still holds what it holds.
    """
    from chartbook.identity import plain_line

    listed: dict[str, dict] = {}
    records, why = index_records if index_records is not None else stored_index(taken, store)
    if not records and why:
        records = list(taken.assets.values())
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("kind"), str) or record["kind"] not in RECORD_KINDS:
            continue  # a kind that is no text is no kind: one that cannot be looked up is not looked up
        if published_only and record.get("publish") is False:
            continue
        text = record.get("id")
        if not isinstance(text, str) or len(text) > 500:
            continue
        try:
            ref = parse_asset_ref(text)
        except ValueError:
            continue
        if ref.pipeline_id != taken.pipeline or ref.registry or ref.kind != RECORD_KINDS[record["kind"]] or ref.part or ref.rev:
            continue
        listed.setdefault(str(ref), {
            "kind": record["kind"], "id": str(ref), "name": plain_line(record.get("name"), 200),
            "description": plain_line(record.get("description"), 2000),
        })
    return [listed[asset_id] for asset_id in sorted(listed)]


def _code_changed_at(taken: Snapshot, store: Store) -> Optional[str]:
    """When the version's code last changed, as its index recorded it; None if it has none."""
    changed = stored_pipeline_record(taken, store).get("code_changed_at")
    return changed if isinstance(changed, str) else None


def _identity(path: Path) -> Optional[tuple]:
    """A file's device and number, by which it is known under another name; None where nothing is there, or the disk gives no number (some on Windows give 0)."""
    try:
        found = os.lstat(path)
    except OSError:
        return None
    return (found.st_dev, found.st_ino) if found.st_ino else None


def _copy_kept(kept, target: Path, why: Optional[list] = None) -> Optional[bool]:
    """Copy an asset's files from where the store keeps them to a folder, under their paths inside the asset, writable: all of them, or none; nothing on disk is written over.

    :returns: True where it put them there; False where it could not;
        None where it put none there, since each was there already or came
        to be there while it copied (a second restore put the folder in
        place first): the asset is on disk, and this one did not put it
        there.

    A file that is there already stays, and is not copied. The rest
    arrive together. Where there is no folder yet, they are copied into
    a folder of this process's own beside it (:func:`_arriving`), each
    straight to its name there (:func:`_copy_staged`), and one rename
    puts the folder in its place. Where the folder is there, empty or
    not (a folder its build made ahead, a glob's folder with other files
    in it, a link to another disk, a place where another disk is
    mounted), each is copied beside where it goes, under a name of this
    process's own, and only when every one is copied are they put in
    place, one after another (:func:`_put_in_place`): that takes no time
    to speak of, so an interruption (Ctrl-C, SIGTERM, SIGHUP) that arrives
    then is held until the last is in place, and passed on after. A file
    that came to be there meanwhile stays (a second restore put it there,
    or a build did), and the copy of it is dropped.

    A copy that fails, or is interrupted while it copies, takes back
    what it began. One that is killed leaves only what no asset counts,
    but for a kill that cannot be held (SIGKILL, the power) between two
    of those last steps: that leaves some of the files with temporaries
    beside them, and every command takes such a folder for an asset that
    is not on disk (:func:`chartbook.hashing.cut_short`) until a restore
    finishes it.
    """
    from chartbook.replacing import rename_when_let

    if not kept.files:
        return False
    wanted = []
    from chartbook.store import file_parts

    for file in kept.files:
        parts = file_parts(file.relative)
        if parts is None:
            return False
        if not os.path.lexists(target.joinpath(*parts)):
            wanted.append((file.location, parts))
    if not wanted:
        return None
    made: list[Path] = []
    placed: list[Path] = []
    arriving: list[Path] = []
    held = None  # an interruption that arrived as the files were being put in place
    ended: list = []  # and a request to end the process
    try:
        pairs: Optional[list] = None  # each file whole under a name of this process's own, and where it goes
        if not os.path.lexists(target):
            made += _make_folder(target.parent)
            for _ in range(_DRAWS):
                staging = _arriving(target)
                try:
                    os.mkdir(staging)
                except FileExistsError:
                    continue  # someone else's, and left as it is: another name
                break
            else:
                _take_back(folders=made)
                return False
            arriving.append(staging)
            staged = []
            for location, parts in wanted:
                if not _copy_staged(location, staging.joinpath(*parts), why):
                    _take_back(folders=made, arriving=arriving)
                    return False
                staged.append((staging.joinpath(*parts), target.joinpath(*parts)))
            # Every one is still there: a folder that something else removed part way is not put in place in part
            if not all(file.is_file() and not file.is_symlink() for file, _ in staged):
                _take_back(folders=made, arriving=arriving)
                return False
            try:
                # Refused where a folder that holds something has come to be there, on every system; an empty one that
                # has (which holds nothing to write over) gives way to the whole one where the system lets it
                rename_when_let(staging, target)
                return True
            except OSError:
                if not os.path.lexists(target):
                    raise
                pairs = staged  # a folder came to be there meanwhile: each file is put in beside what it holds
        if pairs is None:
            pairs = []
            for folder in dict.fromkeys(target.joinpath(*parts).parent for _, parts in wanted):
                if folder.is_dir():
                    _sweep_arriving(folder)  # what a restore that is gone left where these go
            for location, parts in wanted:
                destination = target.joinpath(*parts)
                made += _make_folder(destination.parent)
                temporary = _copy_to_arriving(location, destination, why)
                if temporary is None:
                    _take_back(folders=made, arriving=arriving)
                    return False
                arriving.append(temporary)
                pairs.append((temporary, destination))
        with _ends_held(ended):
            for file, destination in pairs:
                # The file is known again by this under its new name, should an interruption come part way through
                # the step that puts it there, before or after the temporary name is gone
                written = _identity(file)
                while True:
                    try:
                        made += _make_folder(destination.parent)
                        if _put_in_place(file, destination) or (written is not None and _identity(destination) == written):
                            placed.append(destination)
                        # Else a file came to be there meanwhile, and stays
                        _clear_arriving(file)
                        break
                    except (KeyboardInterrupt, SystemExit) as stop:
                        if held is not None:
                            if written is not None and _identity(destination) == written:
                                placed.append(destination)  # put there just before the interruption: taken back too
                            raise
                        held = stop
        _take_back(arriving=arriving)  # the folder they were staged in, where there was one
    except OSError as error:
        _add_why(why, error)
        _take_back(placed, made, arriving)
        return False
    except BaseException:  # interrupted (Ctrl-C) while it copied, or a second time: the asset is as it was before, not part of it
        _take_back(placed, made, arriving)
        raise
    _pass_on(ended)  # every file is in place: the asset is whole, and what would end the process is passed on
    if held is not None:
        raise held
    return True if placed else None
