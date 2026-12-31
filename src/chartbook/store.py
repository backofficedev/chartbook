"""The store: where the snapshots of pipelines are kept, each in its own folder.

A pipeline's data is read by other pipelines from the store, never from
its folder. What a pipeline has built is put there by ``chartbook
snapshot``, and what a pin takes from another repository by ``chartbook
lock inputs``. The store's layout is made to be read by a person as well::

    ~/.chartbook/store/
      snapshots/
        ftsfr+fed_yield_curve/                  one folder per pipeline (pipeline_folder)
          2026-10-12T091500Z_4f2a91c0e1b2/      a snapshot: when it was made _ its commit
            _data/treasury_rates.parquet        the pipeline's files, in their own places
            _chartbook/snapshot.json            the record, and the dictionary of every file
      increments/
        ftsfr+fed_yield_curve/
          2026-10-26T182205Z_9b1e22d7a0c4/      a later one, kept as an increment:
            _output/curve.html                  only the files the one above does not have
            _chartbook/snapshot.json
      _chartbook/                               ChartBook's own notes; nothing here is for a person
        roots/                                  the lockfiles that pin what is here
        origins/                                the folders snapshots were made from
        tmp/                                    what is being written
        unowned/7f3a9c…/rates.parquet           an object no pipeline owns
      store.json                                which layout this is
      README.txt                                what the folder is, for whoever opens it

**A snapshot under ``snapshots/`` is complete.** Its folder holds every
file of every asset, of its documents and of its index, each at its own
path, so it can be read, copied and sent as it is. Its record says, for
every file, its hash, its size and the folder that keeps it (``kept_in``),
which is the snapshot's own. **One under ``increments/`` is a snapshot
kept in less room:** its folder holds the files that one complete snapshot
of its pipeline does not have, and its record names that one
(``stored.builds_on``, at its top) and says of each file which of the two
folders keeps it. ``chartbook snapshot`` decides which to make
(:func:`chartbook.snapshot.to_be_kept`). The record is written last, so a
folder without one is never taken for a snapshot, and nothing in the store
is moved or rewritten once written: only ``store gc`` removes. That is
what makes a store in a synced folder, and a pipeline's folder copied by
hand into another store, safe. The design is
``docs_src/design/snapshots-and-increments.md``.

**A store of ChartBook 0.5** (:data:`V2_LAYOUT`: ``pipelines/``,
``roots/``, ``origins/`` and ``tmp/`` at the top) kept each file once in
its pipeline's folder: a later snapshot's folder held only what was new,
and its record named the earlier folder that keeps each other file. Such
a store is read as it is, and the notes of who uses it are written where it
keeps them. Nothing else is written to it or removed from it
(:class:`EarlierLayoutError`) until ``chartbook store migrate`` has moved
it. A bucket (:mod:`chartbook.stores.s3`) has that layout still.

An asset is still named by its content hash (:mod:`chartbook.hashing`):
one file's, or the hash of the listing of its files. A reader asks for it
by that hash (:meth:`Store.files`) and is handed its files, each by its
path inside the asset (``year=2024/part-0.parquet``) and where the store
keeps it, which in a store of 0.5 or a bucket may be another snapshot's
folder.
Readers take the list: polars and DuckDB read a list of files, Hive keys
included. Nothing gathers a version into one folder on each machine; the
one folder a version is laid out in is one a command was asked for
(``store export``, ``restore``, a catalog's rendering).

What a store is, whatever holds it, is :class:`Store`. The folder store,
:class:`FolderStore`, is the one every install has::

    from chartbook.store import FolderStore

    store = FolderStore("~/.chartbook/store")
    pending = store.begin("ftsfr/fed_yield_curve", commit, made_at, base=pipeline_folder)
    stored = pending.put(pipeline_folder / "_data/treasury_rates.parquet")
    pending.write(record)                                  # the snapshot, last
    store.files(stored.content_hash)                       # its files, where they are kept

Another kind, an object store or a database, is a plugin: a class that
provides the same methods, found by the scheme of the store's URL in the
entry-point group ``chartbook.stores`` (:func:`store_for_url`). The store
is a setting of the machine, never of a pipeline; see
:func:`chartbook.config.get_store_url`.

**The declared file never moves.** A snapshot's file is the store's own
bytes: a copy-on-write clone where the disk allows (``reflink``: APFS,
btrfs, XFS), else a copy, so nothing outside the store can change it.
:meth:`Store.verify` hashes every file again and reports each that is no
longer what its record says.

A project that uses a snapshot leaves a note under ``_chartbook/roots/``: who,
which project, and when last (:class:`Root`). ``store gc`` goes by the notes
alone. ``store.json`` says who owns the store, and only the owner's ``gc``
moves anything out of it (``docs_src/design/store-owners-and-gc.md``).

**A store in a synced folder.** A folder that a sync service (Google
Drive, Dropbox, OneDrive) keeps in step between machines is a store they
share, and the service leaves two marks of its own in it. A file can be
there before all of its bytes are: a record says how many each file has,
and :meth:`Store.incomplete` compares the sizes on disk with it, which
costs no read. And a file changed in two places at once is kept twice, the
second under a name of the service's (``snapshot (1).json``): a record is
read under its own name only, so such a copy is passed over; a copy of a
note is read too (:attr:`Root.copy`), as a note only ever adds
to what is kept.
"""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import abc
import calendar
import functools
import hashlib
import itertools
import json
import os
import re
import shutil
import stat
import sys
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional, Union

from chartbook import hashing, jsonfile, looking
from chartbook.replacing import rename_when_let, replace_when_free, replace_when_let
from chartbook.utils import and_also

#: The ways the store can hold a file, cheapest first. The order is the
#: design's ("Links, not copies").
LINKS = ("reflink", "hardlink", "symlink", "copy")

#: The link kinds whose result is the store's own bytes, which nothing
#: outside the store can change.
FROZEN_LINKS = frozenset({"reflink", "copy"})

#: The layout of a store of ChartBook 0.3 to 0.5 (:data:`V2_LAYOUT`): what a
#: bucket has still (:mod:`chartbook.stores.s3`), what ``chartbook store
#: migrate`` moves a store of 0.2 to, and what a folder store is read in and
#: not written (:class:`EarlierLayoutError`).
SCHEMA = "chartbook/store/v2"

#: The layout of a folder store this ChartBook makes and writes (:data:`V3_LAYOUT`).
FOLDER_SCHEMA = "chartbook/store/v3"

#: The layout of a store made by ChartBook 0.2: objects named by their hash,
#: records by their commit. ``chartbook store migrate`` moves one to that of 0.5.
V1_SCHEMA = "chartbook/store/v1"

#: The file at the store's root that says which layout it has.
MARKER_FILE = "store.json"

#: Where the pipelines are, under the root, in the layout of 0.5: one folder each (:func:`pipeline_folder`).
PIPELINES_DIR = "pipelines"

#: The folder, among the pipelines' in the layout of 0.5, of objects no
#: pipeline owns: one put with no snapshot to put it in, or one ``store
#: migrate`` found no owner for. No ID has a ``+`` of its own, so no
#: pipeline's folder has this name.
UNOWNED_DIR = "+unowned"

#: The one name in a snapshot's folder that is ChartBook's own; and, at the
#: top of a store of this layout, the folder of ChartBook's own notes.
OWN_DIR = "_chartbook"

#: A snapshot's record, its dictionary, in its folder's ``_chartbook/``.
RECORD_FILE = "snapshot.json"

#: Where a folder store of this layout keeps the snapshots that are increments: each holds the files
#: that one complete snapshot of its pipeline, under ``snapshots/``, does not have
#: (``docs_src/design/snapshots-and-increments.md``).
INCREMENTS_DIR = "increments"

#: The one line in an increment's ``_chartbook/`` that tells a person where the rest of its files are.
INCREMENT_FILE = "INCREMENT.txt"


def increment_note(pipeline_folder: str, builds_on: str) -> str:
    """The one line of an increment's :data:`INCREMENT_FILE`: where the rest of its files are, by its pipeline's folder and the folder of the complete snapshot it builds on.

    What the writer puts there; and what a plan of ``store gc`` that may
    look at no file takes the note's size from, as its record says what it
    builds on (:func:`chartbook.lock.plan_gc`).
    """
    return f"The rest of this snapshot's files are in {V3_LAYOUT.pipelines}/{pipeline_folder}/{builds_on}\n"

#: What a snapshot's ``_chartbook/`` holds once ``store gc`` has cleared its
#: record, until its folder is gone. In a store of 0.5 the folder stays while
#: later snapshots use files in it. In this layout nothing does: one is there
#: only where a removal was cut short, until the next ``store gc``.
CLEARED_FILE = "CLEARED.txt"

#: Where ``store gc`` puts what it removes, under the store's top: one folder for each run of it
#: (:class:`TrashRun`), which holds each thing it moved at its path under the store's top. Nothing
#: that lists or reads the store looks here; ``chartbook store gc --undo`` puts the last run back, and a
#: run is emptied for good by the gc runs after :data:`chartbook.snapshot.TRASH_DAYS` days.
TRASH_DIR = f"{OWN_DIR}/trash"

#: The file in a run's folder of the trash that says when it ran, on which machine, by which command, and what it moved.
TRASH_RECORD = "gc.json"

#: What a trash run's :data:`TRASH_RECORD` says it is.
TRASH_SCHEMA = "chartbook/trash/v1"

#: A run's folder in the trash: when it ran, in UTC to the microsecond, and six hex digits of its own.
_TRASH_RUN_NAME = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6})\.([0-9]{6})Z-[0-9a-f]{6}\Z")


def _trash_clock() -> float:
    """The time a trash run is named by, and its age is told from: the time now (a test sets another)."""
    return time.time()


def trash_run_time(name: str) -> Optional[float]:
    """When the trash run of this folder name ran, in seconds since the epoch; None for a name that is not a run's."""
    matched = _TRASH_RUN_NAME.match(name)
    if matched is None:
        return None
    try:
        whole = time.strptime(matched.group(1), "%Y-%m-%dT%H%M%S")
    except ValueError:
        return None
    import calendar

    return calendar.timegm(whole) + int(matched.group(2)) / 1e6


def _trash_when(ran_at: float) -> str:
    """When a trash run ran, for a person: ``2026-11-29 10:15 UTC``."""
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ran_at))


def _plain_path(path: Union[str, Path]) -> Path:
    """A path without the ``\\\\?\\`` form :func:`_any_length` gives it on Windows."""
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + text[len("\\\\?\\UNC\\"):])
    if text.startswith("\\\\?\\"):
        return Path(text[len("\\\\?\\"):])
    return Path(text)


def _size_on_disk(path: Union[str, Path]) -> tuple[int, int]:
    """How many files a file or a folder is, and their bytes, as the disk has them; a link not followed."""
    text = _any_length(path)
    if os.path.isdir(text) and not os.path.islink(text):
        count = total = 0
        for folder, _, names in os.walk(text):
            for name in names:
                try:
                    seen = os.lstat(os.path.join(folder, name))
                except OSError:
                    continue
                count += 1
                total += seen.st_size if stat.S_ISREG(seen.st_mode) else 0
        return count, total
    try:
        seen = os.lstat(text)
    except OSError:
        return 0, 0
    return 1, seen.st_size if stat.S_ISREG(seen.st_mode) else 0


def _write_cleared(path: Path, text: str) -> None:
    """Write a snapshot's ``CLEARED.txt``, its folder made writable for it where it is not and given its permissions back after.

    Without it, a read-only snapshot folder whose record ``store gc`` had
    moved kept its files with no record and no note, which every later
    gc took for a snapshot being made, and left.
    """
    try:
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    except PermissionError:
        if sys.platform == "win32":
            raise
    folder = path.parent
    mode = stat.S_IMODE(os.stat(folder).st_mode)
    os.chmod(folder, mode | stat.S_IRWXU)
    try:
        path.write_text(text, encoding="utf-8", newline="\n")
    finally:
        try:
            os.chmod(folder, mode)
        except OSError:
            pass


def _rename_into_trash(source: str, target: str) -> None:
    """Rename one file or folder of the store into the trash, as :func:`_remove_file` removes one: the folder that holds it is made writable for the rename where it is not, and given its permissions back after."""
    try:
        rename_when_let(source, target)
        return
    except PermissionError:
        if sys.platform == "win32":
            raise  # waited for already: whatever holds it has not let go
    folder = os.path.dirname(source)
    mode = stat.S_IMODE(os.stat(folder).st_mode)
    os.chmod(folder, mode | stat.S_IRWXU)
    try:
        rename_when_let(source, target)
    finally:
        try:
            os.chmod(folder, mode)
        except OSError:
            pass


class TrashRun:
    """One run of ``store gc``'s folder in the store's trash: what it removes is moved there, by rename, and not removed.

    Each thing keeps its path under the store's top, under
    ``_chartbook/trash/<when>-<six hex digits>/``, so the run's folder is a
    picture of what went, and ``chartbook store gc --undo`` renames each
    back. The folder is made at the first thing moved, with
    :data:`TRASH_RECORD` saying when, on which machine and by which
    command; at the end of the run it says what moved, each with its
    bytes. A run cut short has the things it moved in its folder all the
    same: what is in the folder is what moved, and ``--undo`` goes by that.

    :param store: The store it is a run of.
    :param command: The command, as the person typed it, for the record.
    :param gc: What the runs of one ``store gc`` in several stores share, so
        that ``--undo`` puts back all of them.
    """

    def __init__(self, store: "FolderStore", command: str = "chartbook store gc", gc: str = ""):
        self.store = store
        self.command = command
        self.gc = gc
        now = _trash_clock()
        self.made_at = now
        self.name = (
            time.strftime("%Y-%m-%dT%H%M%S", time.gmtime(now)) + f".{int(round(now * 1e6)) % 1_000_000:06d}Z-{uuid.uuid4().hex[:6]}"
        )
        self.folder = store.root / TRASH_DIR / self.name
        #: Each thing moved, by its path under the store's top, with how many files it was and their bytes
        self.moved: list[tuple[str, int, int]] = []
        self._moved_paths: set[str] = set()
        self._begun = False

    @property
    def files(self) -> int:
        return sum(count for _, count, _ in self.moved)

    @property
    def size_bytes(self) -> int:
        return sum(size for _, _, size in self.moved)

    def _record(self, finished: bool) -> dict:
        from chartbook.config import get_machine_id

        try:
            machine = get_machine_id(create=False)
        except (OSError, RuntimeError, ValueError):
            machine = ""
        return {
            "schema": TRASH_SCHEMA,
            "made_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self.made_at)) + f".{int(round(self.made_at * 1e6)) % 1_000_000:06d}Z",
            "machine": machine,
            "host": this_host(),
            "command": self.command,
            "gc": self.gc,
            "finished": finished,
            "files": self.files,
            "size_bytes": self.size_bytes,
            "moved": [{"path": path, "files": count, "size_bytes": size} for path, count, size in self.moved],
        }

    def _write_record(self, finished: bool) -> None:
        """Write :data:`TRASH_RECORD` whole, or leave the one there: it is for a person, and ``--undo`` goes by the folder."""
        target = Path(_any_length(self.folder / TRASH_RECORD))
        temporary = target.with_name(f"{TRASH_RECORD}.{uuid.uuid4().hex[:12]}.tmp")
        try:
            with open(temporary, "w", encoding="utf-8", newline="\n") as f:
                jsonfile.dump(self._record(finished), f, indent=1)
                f.write("\n")
            replace_when_let(temporary, target)
        except BaseException as error:
            with contextlib.suppress(OSError):
                os.remove(temporary)
            if not isinstance(error, OSError):
                raise

    def take(self, path: Union[str, Path]) -> None:
        """Move one file or folder of the store into this run's folder, at its path under the store's top.

        :raises OSError: What the system said, where it could not be moved:
            it is then where it was, as a removal that failed leaves it.
        """
        plain = _plain_path(path)
        try:
            relative = plain.relative_to(self.store.root)
        except ValueError:
            raise OSError(errno.EXDEV, f"{plain} is not in the store at {self.store}, and is not moved to its trash") from None
        if not self._begun:
            os.makedirs(_any_length(self.folder), exist_ok=True)
            self._write_record(finished=False)
            self._begun = True
        target = self.folder / relative
        count, size = _size_on_disk(plain)
        made = []
        parent = target.parent
        while parent != self.folder and not os.path.lexists(_any_length(parent)):
            made.append(parent)
            parent = parent.parent
        os.makedirs(_any_length(target.parent), exist_ok=True)
        try:
            _rename_into_trash(_any_length(plain), _any_length(target))
        except OSError as error:
            # The folders made for it go again, emptiest first: an empty folder left in the run would be taken for one
            # that moved, and put back over the one that stayed
            for folder in made:
                with contextlib.suppress(OSError):
                    os.rmdir(_any_length(folder))
            if error.errno == errno.EXDEV:
                raise OSError(
                    errno.EXDEV,
                    f"{self.store._shown(plain)} is on another disk than the store's trash ({self.store._shown(self.folder)}), "
                    f"through a link, and is not moved there",
                ) from None
            raise
        self.moved.append((relative.as_posix(), count, size))
        self._moved_paths.add(relative.as_posix())

    def moved_record_of(self, folder: Path) -> bool:
        """Whether this run moved the record of the snapshot whose folder this is: the ``CLEARED.txt`` there is then this run's own."""
        try:
            relative = _plain_path(folder).relative_to(self.store.root)
        except ValueError:
            return False
        return f"{relative.as_posix()}/{OWN_DIR}/{RECORD_FILE}" in self._moved_paths

    def close(self) -> None:
        """Say in the run's record what it moved; nothing where it moved nothing, and made no folder."""
        if self._begun:
            self._write_record(finished=True)


@dataclass
class TrashRunFound:
    """A run of ``store gc`` in the store's trash, as :meth:`FolderStore.trash_runs` finds it.

    Attributes:
        name: Its folder's name under ``_chartbook/trash/``.
        folder: Its folder.
        ran_at: When it ran, in seconds since the epoch, from its folder's name.
        record: What its :data:`TRASH_RECORD` says; empty where it has none, or one that cannot be read (a run cut short).
    """

    name: str
    folder: Path
    ran_at: float
    record: dict

    @property
    def host(self) -> str:
        host = self.record.get("host")
        return host if isinstance(host, str) else ""

    @property
    def command(self) -> str:
        command = self.record.get("command")
        return command if isinstance(command, str) else ""

    @property
    def gc(self) -> str:
        """What the runs of one ``store gc`` in several stores share; empty for a run from before they shared one."""
        gc = self.record.get("gc")
        return gc if isinstance(gc, str) else ""

    def size(self) -> tuple[int, int]:
        """How many files it holds and their bytes: what its record says, where it finished; otherwise as the disk has them."""
        record = self.record
        if record.get("finished") is True and isinstance(record.get("files"), int) and isinstance(record.get("size_bytes"), int):
            return record["files"], record["size_bytes"]
        count, size = _size_on_disk(self.folder)
        held = self.folder / TRASH_RECORD
        if os.path.isfile(_any_length(held)):
            count -= 1
            size -= _size_on_disk(held)[1]
        return max(count, 0), max(size, 0)


@dataclass
class PutBack:
    """What ``chartbook store gc --undo`` put back of one trash run (:meth:`FolderStore.undo_trash`).

    Attributes:
        run: The run.
        snapshots: How many snapshots' records it put back.
        objects: How many objects no pipeline owns.
        notes: How many notes of who uses it.
        files: How many files in all.
        size_bytes: Their bytes.
        before: How many trash runs are left before it.
        lacking: The pipelines of which it put back a snapshot that builds
            on a complete one that is not in the store, nor in its trash:
            moved to another store since, most likely.
    """

    run: TrashRunFound
    snapshots: int = 0
    objects: int = 0
    notes: int = 0
    files: int = 0
    size_bytes: int = 0
    before: int = 0
    lacking: list[str] = field(default_factory=list)


#: Where a table or a query written out as parquet is, in a snapshot's folder.
TABLES_DIR = "_chartbook/tables"

#: Where the store notes the folders each pipeline's snapshots were made from, in the layout of 0.5.
ORIGINS_DIR = "origins"

#: Where a file is written before it is moved into place, and where a
#: snapshot being made notes the files of earlier ones it uses, in the layout of 0.5.
TMP_DIR = "tmp"

#: The journal of ``chartbook store migrate``, where the store keeps what is being written: while it is there, the move has not finished.
MIGRATE_JOURNAL = "migrate.jsonl"

#: Where the store remembers which lockfiles name its objects, so that
#: removing what nothing needs never removes another project's pins, in the layout of 0.5.
ROOTS_DIR = "roots"

#: Where ChartBook 0.4 gathered, in this machine's cache, assets whose files
#: are kept in more than one snapshot's folder. 0.5 reads files where they
#: are kept; the folder is removed when it is found (``chartbook.cli``).
OLD_VIEWS_DIR = "views"

#: The marker ``chartbook.cli`` leaves in the cache once the folder above has been removed.
OLD_VIEWS_REMOVED = ".views-removed"

#: The note left at the top of a folder store when it is made, and in each pipeline's folder, for a person
#: who finds the folder: what it holds, and that ``store gc`` is how to remove snapshots. Written once, never rewritten.
README_FILE = "README.txt"

#: What the note at the top of a store says.
STORE_README = """This folder is a ChartBook store: the snapshots of pipelines, kept for other pipelines to read.

snapshots/   One folder for each pipeline, and in it one folder for each snapshot, named by when
             it was made and the commit it was made at. Each snapshot's folder here is complete:
             it holds every file of that version, and can be read or copied as it is.
increments/  Snapshots kept in less room, pipeline by pipeline; there once one is kept that way.
             A snapshot's folder here holds only the files that one complete snapshot of its
             pipeline, under snapshots/, does not have. _chartbook/INCREMENT.txt in each says
             where the rest is. A folder here is not the whole snapshot by itself.
_chartbook/  ChartBook's own notes. Nothing in it is for a person.
store.json   Which layout this is, for ChartBook.

Remove a snapshot with `chartbook store gc`, not by hand.
"""

#: What the note in a pipeline's folder says.
PIPELINE_README = """This folder holds the snapshots of one pipeline, kept by ChartBook.

Each folder here is one complete snapshot, named by when it was made and the commit it was made
at. It holds every file of that version in its own place, and _chartbook/snapshot.json, the
record that lists each file with its hash. A snapshot's folder can be read or copied as it is.

Remove one with `chartbook store gc`, not by hand: gc keeps what a project uses, and a snapshot
that an increment builds on (increments/, beside snapshots/, keeps the files such a one has and
this folder's snapshot does not; the rest of its files are read from here).
"""

#: What the note in a pipeline's folder under ``increments/`` says.
INCREMENTS_README = """This folder holds snapshots of one pipeline that ChartBook keeps as increments.

Each folder here is one snapshot, named by when it was made and the commit it was made at. It
holds only the files that one complete snapshot of the pipeline, under snapshots/, does not
have: _chartbook/INCREMENT.txt says which one, and _chartbook/snapshot.json lists every file of
the version with the folder that keeps it. A folder here is not the whole snapshot by itself.

Remove one with `chartbook store gc`, not by hand.
"""

#: What the note in a pipeline's folder says in a store of ChartBook 0.5, which ``store migrate`` still writes from a store of 0.2.
PIPELINE_README_OF_0_5 = """This folder holds the snapshots of one pipeline, kept by ChartBook.

Each snapshot is a folder named by when it was made and the commit it was made at, and a
complete record of that version: _chartbook/snapshot.json lists every file of every asset,
with its hash and the folder that keeps it.

A file is kept once, usually in the first snapshot that had it. So a snapshot's folder may hold
only what is new or changed (a "shared" snapshot), and the rest of its files sit in other
snapshots' folders of this pipeline. A snapshot whose folder holds every file of its version is
"standalone". `chartbook store ls` says which each is.

Do not delete a snapshot's folder by hand: another snapshot may keep files in it, and would
lose them. `chartbook store gc` removes snapshots safely, keeping every file a remaining
snapshot uses. `chartbook store export PIPELINE --latest --to FOLDER` writes one complete,
standalone copy of the newest version wherever you say.
"""


def write_readme(folder: Path, text: str) -> None:
    """Leave :data:`README_FILE` in a folder of the store if there is none; nothing in the store is ever rewritten."""
    note = folder / README_FILE
    if note.exists() or os.path.lexists(note):
        return
    try:
        with open(note, "x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except OSError:
        pass  # a store read-only for this user, or a race with another writer: the note is a courtesy


@dataclass(frozen=True)
class Layout:
    """Where a folder store keeps each thing under its root, and whether this ChartBook writes a store laid out so.

    Attributes:
        schema: What ``store.json`` says of it.
        pipelines: The folder of the pipelines' folders, one each
            (:func:`pipeline_folder`), a snapshot's folder for each snapshot in it.
        unowned: The folder of the objects no pipeline owns, each a folder named by its hash.
        roots: Where the notes of the lockfiles that pin what is here are.
        origins: Where the notes of the folders snapshots were made from are.
        tmp: Where a file is written before it is moved into place, and
            where a snapshot being made keeps its note.
        writes: Whether a snapshot is made in a store laid out so, an
            object put in it, and anything removed from it. Its notes of
            lockfiles are written either way.
        readme: What the note in each pipeline's folder says.
        cleared: What :data:`CLEARED_FILE` says, after the line that says when.
    """

    schema: str
    pipelines: str
    unowned: str
    roots: str
    origins: str
    tmp: str
    writes: bool
    readme: str
    cleared: str
    #: The folder of the pipelines' folders for the snapshots kept as increments; empty where the layout has none
    increments: str = ""


#: The layout of ChartBook 0.5: read as it is, and never written with data.
V2_LAYOUT = Layout(
    schema=SCHEMA,
    pipelines=PIPELINES_DIR,
    unowned=f"{PIPELINES_DIR}/{UNOWNED_DIR}",
    roots=ROOTS_DIR,
    origins=ORIGINS_DIR,
    tmp=TMP_DIR,
    writes=False,
    readme=PIPELINE_README_OF_0_5,
    cleared=(
        "The files left in this folder are used by later snapshots of the same pipeline,\n"
        "whose _chartbook/snapshot.json says so; the folder goes once none is.\n"
    ),
)

#: The layout a folder store is made in: two names at the top for a person (``snapshots/`` and
#: ``README.txt``), ``store.json``, and the rest under ``_chartbook/``.
V3_LAYOUT = Layout(
    schema=FOLDER_SCHEMA,
    pipelines="snapshots",
    unowned=f"{OWN_DIR}/unowned",
    roots=f"{OWN_DIR}/roots",
    origins=f"{OWN_DIR}/origins",
    tmp=f"{OWN_DIR}/tmp",
    writes=True,
    readme=PIPELINE_README,
    cleared=(
        "This folder is no snapshot any more. `chartbook store gc` removes what is left of it once no\n"
        "snapshot uses a file in it: one being made, or one whose _chartbook/snapshot.json names it.\n"
    ),
    increments=INCREMENTS_DIR,
)

#: How long a note of a snapshot being made keeps the files it uses from
#: ``store gc``, in seconds; a snapshot's folder with no record is left as
#: long, as one being made.
PENDING_SECONDS = 3600

#: The folders of a store laid out as ChartBook 0.2 laid one out, which
#: ``store migrate`` reads: ``objects/<algorithm>/<2 hex>/<rest>``.
OBJECTS_DIR = "objects"

_HEX = re.compile(r"^[0-9a-f]{64}\Z")
_READ_ONLY = stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH


class StoreError(Exception):
    """Raised when the store cannot do what was asked of it."""


class ObjectNotFoundError(StoreError, LookupError):
    """Raised when the store holds no object with a given hash."""


class ReadOnlyStoreError(StoreError):
    """Raised when a store refused a write for want of permission.

    A store a team shares is read-only for most machines on purpose, so a
    caller that can do without the write (the note a pin leaves for ``gc``)
    catches this and carries on; see :func:`chartbook.lock.is_read_only`.
    """


class NoWritableStoreError(ReadOnlyStoreError):
    """Every store of the catalog is read-only, so there is none to write to.

    The first line of the message says so, and the rest what to type to
    open one. A command that somebody is there to answer asks instead
    (``cli._open_a_store_of_yours``).

    :ivar why: The first line, alone.
    :ivar offered: The store to open (:class:`chartbook.multi_store.OwnStore`),
        or None where there is none to offer.
    """

    def __init__(self, why: str, way: str = "", offered=None):
        super().__init__(f"{why}\n{way}" if way else why)
        self.why, self.way, self.offered = why, way, offered


class BuiltOnGoneError(StoreError):
    """Raised when an increment is about to be written and the complete snapshot it builds on has gone from the store: whoever writes it has every file at hand, and writes it complete."""


class StoreNotAvailableError(StoreError):
    """Raised for a store of a kind this version of ChartBook does not open, with why and what to do: a store in a bucket, withdrawn in 0.6 until it is brought to this version's layout."""


class TrashTakenError(StoreError):
    """Raised by ``chartbook store gc --undo`` where a path it would put back is taken again: nothing is put back."""


class TrashLockedError(TrashTakenError):
    """Raised by ``chartbook store gc --undo`` where a folder a file is moved out of or into is read-only: nothing is put back."""


class TrashBusyError(TrashTakenError):
    """Raised by ``chartbook store gc --undo`` where the run it would put back may still be moving things in (a gc on another machine, or in another terminal): nothing is put back."""


#: How long a trash run that has not said it finished, with nothing in it changed, may still be a gc moving things in.
TRASH_BUSY_SECONDS = 15 * 60


#: The command that moves a store to this version's layout, where it needs no store named (:func:`migrate_command`).
MIGRATE_COMMAND = "chartbook store migrate"


def migrate_command(store: object = None) -> str:
    """The command that moves *store* to this version's layout, as a message prints it, to be pasted.

    ``chartbook store migrate``; and ``chartbook store migrate --store
    NAME`` for a store reached by its name in a catalog of several stores
    (:attr:`Store.catalog_name`), where the bare command cannot tell
    which one is meant and says only to select one. With one store, or
    the store ``CHARTBOOK_STORE`` names, the bare command is the one that
    works.
    """
    name = getattr(store, "catalog_name", None)
    return f"{MIGRATE_COMMAND} --store {name}" if isinstance(name, str) and name else MIGRATE_COMMAND


class EarlierLayoutError(StoreError):
    """Raised when a store laid out as ChartBook 0.5 laid one out is asked to take a snapshot or an object, or to let go of anything.

    This ChartBook reads such a store as it is, and writes its notes of
    lockfiles there. It makes no snapshot in it and removes nothing from
    it: ``chartbook store migrate`` moves it first.

    Attributes:
        store: The store, as a message names it.
    """

    def __init__(self, store: object):
        self.store = str(store)
        super().__init__(
            f"The store at {self.store} has the layout of ChartBook 0.5, which this ChartBook reads and does not "
            f"write.\nTo move it to this version's, which an earlier ChartBook will not read:\n  {migrate_command(store)}"
        )


class TidyError(StoreError):
    """Raised by :meth:`Store.tidy` when some of what no snapshot uses could not be removed: the rest was.

    Attributes:
        removed: What was removed, each as its name in the store and its size.
        failed: What was not, each as its name in the store and why, with what to do.
    """

    def __init__(self, message: str, removed: list, failed: list):
        super().__init__(message)
        self.removed = removed
        self.failed = failed


class PathTooLongError(StoreError):
    """Raised on Windows, before anything is written, when a path the store would write is longer than Windows takes (#136)."""


#: Windows' limit on a path's length, unless long paths are turned on (MAX_PATH).
WINDOWS_PATH_LIMIT = 260

#: Windows' limit on a folder's path when it is made: MAX_PATH less room for a file's 8.3 name.
WINDOWS_FOLDER_LIMIT = 248

#: Whether this is Windows, where a path has a limit; a test of another system sets it.
_ON_WINDOWS = os.name == "nt"


@functools.lru_cache(maxsize=None)
def long_paths_enabled() -> bool:
    """Whether this machine takes a path past Windows' limit: any but Windows, or Windows with ``LongPathsEnabled``.

    Python itself is long-path aware, so on Windows the setting alone decides.
    """
    if not _ON_WINDOWS:
        return True
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return winreg.QueryValueEx(key, "LongPathsEnabled")[0] == 1
    except (OSError, ImportError):
        return False


_TURN_LONG_PATHS_ON = (
    "Either turn long paths on (an administrator sets LongPathsEnabled to 1 under "
    "HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem, or turns on \"Enable Win32 long paths\" in Group "
    "Policy), or "
)

#: How to lift Windows' limit, or keep under it: said wherever a path is too long.
LONG_PATHS_REMEDY = _TURN_LONG_PATHS_ON + "use a store in a shorter folder ([store] url in your settings, or CHARTBOOK_STORE)"


def too_long(path: Union[str, Path], folder: bool = False, remedy: str = LONG_PATHS_REMEDY) -> Optional[str]:
    """Why a path cannot be written or read on this machine, in a sentence; None when it can.

    Windows refuses a path of :data:`WINDOWS_PATH_LIMIT` characters or more,
    and a folder of :data:`WINDOWS_FOLDER_LIMIT` or more, unless long paths
    are turned on, and says only "No such file or directory" (#136). A path
    in the ``\\\\?\\`` form has no limit.

    :param folder: Whether *path* is a folder to be made.
    :param remedy: What to do, where *path* is not in a store.
    """
    text = str(path)
    limit = WINDOWS_FOLDER_LIMIT if folder else WINDOWS_PATH_LIMIT
    if not _ON_WINDOWS or len(text) < limit or text.startswith("\\\\?\\") or long_paths_enabled():
        return None
    return (
        f"{text} is {len(text)} characters long, and Windows refuses {'a folder' if folder else 'a path'} of {limit} "
        f"or more unless long paths are turned on, which they are not on this machine. {remedy}."
    )


def limits_paths() -> bool:
    """Whether this machine does not take a path past Windows' limit: some programs write one all the same (polars, DuckDB), and Python then says that it is not there."""
    return not long_paths_enabled()


def refuse_an_output_too_long(path: Union[str, Path], folder: bool = False) -> None:
    """Stop where a built file, or a folder in an output, is there and Windows gives it to no program that asks as most do: the output would be taken without it.

    :raises PathTooLongError: If its path is too long.
    """
    why = too_long(path, folder, _TURN_LONG_PATHS_ON + "keep the project in a shorter folder")
    if why is not None:
        raise PathTooLongError(why)


def _check_length(path: Union[str, Path], folder: bool = False) -> None:
    why = too_long(path, folder)
    if why is not None:
        raise PathTooLongError(why)
    if not folder:
        _check_length(Path(path).parent, folder=True)


def _is_there(path: Union[str, Path]) -> bool:
    """Whether a snapshot's record is there: no only where the disk says there is no such file.

    A drive that does not answer just now says neither, and a record taken
    to be missing for it would leave its snapshot's files to a tidy.
    """
    try:
        os.stat(_any_length(path))
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def _any_length(path: Union[str, Path]) -> str:
    """*path* in the form Windows takes whatever its length, for ChartBook's own questions and reads of the store.

    A file another machine wrote may be past this one's limit, and Windows
    says only that it is not there. A reader such as polars or DuckDB is
    not sure to take the ``\\\\?\\`` form, so a file handed to one is
    checked with :func:`_check_length` instead.
    """
    text = str(path)
    if _ON_WINDOWS and len(text) >= WINDOWS_FOLDER_LIMIT and not text.startswith("\\\\?\\"):
        absolute = os.path.abspath(text)
        text = "\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute
    return text


def _long_form(path: Union[str, Path]) -> str:
    """*path* in the ``\\\\?\\`` form on Windows whatever its length, so that what is walked below it may be of any length; as it is elsewhere."""
    text = str(path)
    if not _ON_WINDOWS or text.startswith("\\\\?\\"):
        return text
    absolute = os.path.abspath(text)
    return "\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute


def _exists(path: Union[str, Path]) -> bool:
    """Whether a file is there, asked in the form Windows takes whatever its length: a file another machine wrote may be past this one's limit."""
    return os.path.lexists(_any_length(path))


class StoreUnreachableError(StoreError):
    """Raised when a remote store cannot be reached at all: no network, no service."""


class CatalogNotThereError(StoreUnreachableError, ValueError):
    """The settings name a catalog, and it is not there: which stores there are is not known, so nothing is looked for in another (:func:`chartbook.config.catalog_not_there_said`)."""


@dataclass(frozen=True)
class StoredObject:
    """An object in the store.

    Attributes:
        content_hash: The asset's content hash, ``sha256:<hex>``, which is
            the object's name.
        size_bytes: The total size of its files.
        path: The object's directory in the store.
        files: Its files, as paths inside that directory with forward
            slashes, sorted.
        entries: For an asset of several files, each file with its own
            size and hash, as it was just stored. Empty for an asset that
            is one file.
        links: The kinds of link that were used to make it, in the order of
            :data:`LINKS`. Empty when the object was already there.
        created: True if this call made the object; False if the store
            already held it.
        stored: For an asset a snapshot holds, where its files are, as its
            record keeps it: ``{"at": …, "files": [{"path", "content_hash",
            "size_bytes", "kept_in"}, …]}``, and ``"single": true`` for one
            file. None for an object no pipeline owns.
    """

    content_hash: str
    size_bytes: int
    path: Path
    files: tuple[str, ...]
    links: tuple[str, ...] = ()
    created: bool = True
    entries: tuple[hashing.FileEntry, ...] = ()
    stored: Optional[dict] = None

    @property
    def frozen(self) -> bool:
        """Whether nothing outside the store can change what was just stored.

        True when every file was cloned or copied. False when one was
        hard-linked or symlinked, or when the object was already there and
        how it was made is not known.
        """
        return bool(self.links) and set(self.links) <= FROZEN_LINKS


@dataclass(frozen=True)
class Root:
    """A note in a store: who uses what of it, for which project, and when last. ``store gc`` keeps what a note names.

    One is kept for each lockfile on each computer. Its file's name is a
    hash of the two (:func:`root_name`), so two clones of a project, or two
    computers, never replace each other's; what it says is for a person:
    never a folder, and never a computer.

    Attributes:
        hashes: The objects the project's lockfile names.
        person: Who uses them (:func:`chartbook.config.get_person`): an
            email, as git has it. Empty for a note from before notes named
            their person (:attr:`old`).
        project: The project's ID, as its lockfile says it.
        last_used: The day the project last used the store, ``2026-12-23``.
        snapshots: The snapshots the lockfile pins, each ``(pipeline,
            commit, made_at)``. A note from before notes recorded the
            pipeline has ``""`` for it. None for a note from before notes
            recorded snapshots: the newest snapshot holding each of its
            objects is kept then.
        labelled: The model versions the lockfile pins by label, each
            ``(commit, made_at, name, content_hash)``: a label resolves to a
            version an older snapshot may hold, which the moment alone does
            not keep. None for a note from before notes recorded them.
        commits: Each ``(pipeline, commit)`` the lockfile pins from a
            repository, and so from no snapshot: a table's display file is
            kept by it (:func:`chartbook.lock._keep_a_display_of_each_pinned_commit`).
        keep_newest: Whether, beside any snapshots it lists, the note still
            keeps the newest snapshot holding each of its objects
            (:meth:`keeps_newest`).
        note: The name of the note's file; another name than the store gives
            a note is a sync service's copy of one (:attr:`copy`).
        lockfile, machine, host: What a note said before it named its
            person: the lockfile's path as it was written, and the computer.
            Empty in a note of this version.
    """

    hashes: tuple[str, ...]
    person: str = ""
    project: str = ""
    last_used: str = ""
    snapshots: Optional[tuple[tuple[str, str, str], ...]] = None
    labelled: Optional[tuple[tuple[str, str, str, str], ...]] = None
    commits: tuple[tuple[str, str], ...] = ()
    keep_newest: bool = False
    note: str = field(default="", compare=False)
    lockfile: str = ""
    machine: str = ""
    host: str = ""

    def keeps_newest(self) -> bool:
        """Whether ``store gc`` keeps the newest snapshot holding each object this note names.

        True when the note lists no snapshots (one from before notes recorded
        them) and when it lists some and still says to keep that newest holder
        (a partial read merged into such a note).
        """
        return self.snapshots is None or self.keep_newest

    @property
    def old(self) -> bool:
        """Whether this note is from before notes named their person: ``chartbook store own`` converts it."""
        return not self.person

    @property
    def copy(self) -> bool:
        """Whether this is a sync service's copy of a note, not a note the store wrote."""
        return bool(self.note) and not is_root_name(self.note)


@dataclass(frozen=True)
class StoreProblem:
    """One object that is not what its name says.

    Attributes:
        content_hash: The object's name.
        path: Its directory in the store.
        message: What is wrong with it.
        of_snapshot: Whether it is of a file of a snapshot, said with the
            name of the folder the file is in, or is missing from, which
            is ``path``.
        no_record: With *of_snapshot*: whether that folder has no record,
            and so is no snapshot (one cleared in a store of ChartBook
            0.5, a complete snapshot that has gone and that increments
            still name). The snapshots that lack the file are then the
            ones whose records name it there, which ``store ls`` says.
            Without *of_snapshot*: the problem is the folder itself, which
            holds files and is not read (:class:`WaitingSnapshot`).
        kept_by: With *no_record*: the folder names of those snapshots,
            the ones whose records keep the file in that folder, newest
            first.
        of_record: Whether it is a snapshot's record that cannot be read:
            ``path`` is then the folder the record is in, and nothing of
            that snapshot is checked.
    """

    content_hash: str
    path: Path
    message: str
    of_snapshot: bool = False
    no_record: bool = False
    of_record: bool = False
    kept_by: tuple = ()

    def format(self) -> str:
        """Render as ``hash: message``, one line."""
        return f"{self.content_hash}: {self.message}" if self.content_hash else self.message


def _split_hash(content_hash: str) -> tuple[str, str]:
    """Check a content hash and split it into its algorithm and hex digest.

    A hash becomes part of a path, and may come from a file someone else
    wrote, so nothing but ``sha256:<64 hex digits>`` is let through.
    """
    algorithm, _, digest = str(content_hash).partition(":")
    if algorithm != hashing.ALGORITHM or not _HEX.match(digest):
        raise ValueError(
            f"{content_hash!r} is not a content hash. Expected "
            f"'{hashing.ALGORITHM}:' followed by 64 hexadecimal digits."
        )
    return algorithm, digest


def _reflink(source: str, destination: str) -> None:
    """Clone a file copy-on-write: a second file that shares the first's blocks.

    :raises OSError: Where it cannot be done: the filesystem has no such
        thing, the two paths are on different disks, or the platform is
        one this function does not know how to ask.
    """
    if sys.platform == "darwin":
        import ctypes
        import ctypes.util

        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        libc.clonefile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
        libc.clonefile.restype = ctypes.c_int
        if libc.clonefile(os.fsencode(source), os.fsencode(destination), 0) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), destination)
        return
    if sys.platform.startswith("linux"):
        import fcntl

        ficlone = 0x40049409  # FICLONE, from <linux/fs.h>
        with open(source, "rb", opener=jsonfile.regular) as original, open(destination, "xb") as clone:
            fcntl.ioctl(clone.fileno(), ficlone, original.fileno())
        return
    raise OSError(errno.ENOTSUP, "no copy-on-write clone here", destination)


def _link(source: str, destination: str, links: Iterable[str]) -> str:
    """Make *destination* from *source* by the first kind of link that works.

    :returns: The kind that worked.
    :raises StoreError: If none did.
    """
    failures = []
    full = False
    refused = None
    for kind in links:
        try:
            if kind == "reflink":
                _reflink(source, destination)
            elif kind == "hardlink":
                os.link(source, destination)
            elif kind == "symlink":
                os.symlink(source, destination)
            else:
                shutil.copyfile(source, destination)
        except (OSError, NotImplementedError, AttributeError) as error:
            failures.append(f"{kind}: {error}")
            full = full or getattr(error, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
            if getattr(error, "errno", None) in (errno.EACCES, errno.EPERM, errno.EROFS) and str(getattr(error, "filename", "")) == str(destination):
                refused = error
            # A failed attempt may leave part of a file behind
            if os.path.lexists(destination):
                os.remove(destination)
            continue
        if kind in FROZEN_LINKS:
            # The store's own bytes: keep them from being written through
            # the store. A hard link is the original file under another
            # name, with the original's one set of permissions, so it is
            # left as it is.
            os.chmod(destination, _READ_ONLY)
        return kind
    if full:
        raise StoreError(f"Could not store {source}: the disk that holds the store is full ({destination}).")
    raise StoreError(
        f"Could not store {source}. Tried " + "; ".join(failures) + "."
    ) from refused  # the store may not be written: the command says so, from this


def _new_marker() -> dict:
    """What the marker of a store made now says: this version's layout, and whoever makes it as its owner, where git knows them."""
    from chartbook.config import get_person

    person = get_person()
    return {"schema": FOLDER_SCHEMA, **({"owner": person} if person else {})}


def _write_whole(path: Path, text: str) -> None:
    """Write a file of the store whole or not at all, over the one there: a half-written one is never left, nor read by another process."""
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        replace_when_let(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def marker_there(root: Union[str, Path]) -> bool:
    """Whether a store's ``store.json`` is in a folder, or something that is no file in its place.

    A folder or a link that leads to no file where ``store.json`` belongs
    is a store that is there and damaged, which whatever reads it then
    names (:meth:`FolderStore._check_layout`). Taken for a folder with no
    store in it yet, a command passed over the whole store without a word:
    ``store gc --undo`` said the trash was empty, ``store forget`` that
    nobody had a note there.

    One look at the path (:func:`chartbook.jsonfile.is_file`). A folder
    that may not be opened says no here, as it did: what lists it says so.
    """
    try:
        return jsonfile.is_file(_any_length(os.path.join(root, MARKER_FILE)))
    except jsonfile.NoFileError as error:
        return error.seen


def _read_marker(marker: Path):
    """The layout a store's marker names (:func:`_read_marker_document`)."""
    return _read_marker_document(marker).get("schema")


def _read_marker_document(marker: Path) -> dict:
    """What a store's marker says: its layout, and its owner.

    On Windows a file another thread or process is replacing cannot be
    opened for a moment (it is "delete pending"): it is tried again for a
    second before that is said.
    """
    for attempt in range(20):
        try:
            with open(_any_length(marker), encoding="utf-8-sig", opener=jsonfile.small) as f:  # one written by hand may begin with a byte-order mark
                return jsonfile.load(f)
        except PermissionError:
            if os.name != "nt" or attempt == 19:
                raise
            time.sleep(0.05)


#: How this system joins the parts of a path. A message names a file of the
#: store with it (:meth:`FolderStore._shown`), so that the path has one kind
#: of separator and is the one the system itself would write: on Windows,
#: backslashes from the drive to the file
_join = os.path.join


def link_target(path) -> str:
    """Where a symlink points, as a path is written: on Windows without the ``\\\\?\\`` that ``os.readlink`` may give."""
    target = os.readlink(path)
    if os.name == "nt" and target.startswith("\\\\?\\UNC\\"):
        return "\\\\" + target[8:]  # \\?\UNC\server\share is \\server\share
    if os.name == "nt" and target.startswith("\\\\?\\"):
        target = target[4:]
    return target


def _make_removable(path: str, own: bool = False) -> None:
    """Give back the permissions that removing *path* needs, to the store only.

    Removal can fail on a read-only file (Windows) or in a read-only
    directory. The directory holding *path* is the store's, and so is a
    file that is a clone or a copy. A symlink, or a hard link in an object
    put by one, leads to a file that is not the store's, and its
    permissions are never touched: unless the caller says the files are
    ChartBook's *own* (a snapshot's, the cache's, a view's), whose second
    names are ChartBook's too.
    """
    os.chmod(os.path.dirname(path), stat.S_IRWXU)
    if os.path.islink(path):
        return
    if os.path.isdir(path):
        os.chmod(path, stat.S_IRWXU)
    elif own or os.lstat(path).st_nlink == 1:
        os.chmod(path, stat.S_IWUSR | stat.S_IRUSR)


def _is_frozen(directory: Path) -> bool:
    """Whether every file under a directory is the store's own bytes.

    A symlink is not, and neither is a file that has another name somewhere:
    a hard link to a file outside the store.
    """
    for file in hashing.directory_files(directory):
        if file.is_symlink() or os.lstat(file).st_nlink > 1:
            return False
    return True


def _remove_file(path: Path) -> None:
    """Remove one file of the store, read-only or not: it and the folder holding it are the store's.

    Permissions are touched only when the removal is refused without them,
    and the folder's are given back after, so that what stays beside it is
    still read by whoever shares the store.

    :raises OSError: What the system said, when it cannot be: another
        user's file, in a store users share.
    """
    try:
        os.remove(path)
        return
    except PermissionError:
        pass
    folder = os.path.dirname(path)
    mode = stat.S_IMODE(os.stat(folder).st_mode)
    os.chmod(folder, mode | stat.S_IRWXU)
    try:
        if not os.path.islink(path):
            os.chmod(path, stat.S_IWUSR | stat.S_IRUSR)
        os.remove(path)
    finally:
        try:
            os.chmod(folder, mode)
        except OSError:
            pass


def _remove_tree(directory: Path, own: bool = False) -> None:
    """Remove a directory and what is in it, read-only files included.

    :raises OSError: What the system said of the first file or folder that
        could not be removed, once given the permissions removing it needs:
        another user's folder in a store users share, whose permissions
        are not this user's to give.
    """

    def retry_writable(function, path, error):
        try:
            _make_removable(path, own)
        except OSError:
            # Not this user's to make removable: what the removal itself
            # said is the plainer error (``onerror`` hands the exc_info tuple)
            raise (error[1] if isinstance(error, tuple) else error) from None
        function(path)

    if sys.version_info >= (3, 12):
        shutil.rmtree(directory, onexc=retry_writable)
    else:
        shutil.rmtree(directory, onerror=retry_writable)


#: Where a store of ChartBook 0.2 kept snapshot records: ``snapshots/<commit>/<name>/<time>.json``.
SNAPSHOTS_DIR = "snapshots"
#: The file beside a pipeline's records, in a store of ChartBook 0.2, that notes the folders they were made from.
ORIGINS_FILE = "origins"
_FULL_COMMIT = re.compile(r"^[0-9a-f]{40}\Z")
#: A record's name in a store of ChartBook 0.2: when it was made, ``20261013T182205.123456Z``, and a count if two share that time.
_RECORD_NAME = re.compile(r"^[0-9]{8}T[0-9]{6}(\.[0-9]{1,9})?Z(-[0-9]+)?\.json\Z")
#: The name of a note's file: 32 hex digits of a hash (:func:`root_name`).
_ROOT_NAME = re.compile(r"^[0-9a-f]{32}\.json\Z")


def is_record_name(name: str) -> bool:
    """Whether a file is named as a store names a snapshot record.

    A sync service that finds a file changed in two places keeps both, the
    second under a name of its own, ``20261017T163232.294414Z (1).json``.
    That copy is not a record the store wrote, and is passed over.
    """
    return bool(_RECORD_NAME.match(name))


def is_root_name(name: str) -> bool:
    """Whether a file is named as a store names a note; a sync service's copy of one is not."""
    return bool(_ROOT_NAME.match(name))


_WINDOWS_ABS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


def _root_path(lockfile: Union[str, Path]) -> str:
    """The path a note records for *lockfile*, preserving an absolute path from another operating system verbatim.

    On POSIX, a Windows drive or UNC path (``C:\\Users\\...``, ``\\\\server\\...``)
    is not recognized as absolute by :func:`os.path.abspath`, which would
    prepend this machine's working directory; on Windows, a POSIX path
    (``/Users/...``) would gain a drive letter and backslashes. Either stays
    as it was written so moving or looking up another machine's note keeps
    both its stored path and its file name.
    """
    text = os.fspath(lockfile)
    if os.name != "nt" and _WINDOWS_ABS_PATH.match(text):
        return text
    if os.name == "nt":
        # A string "/Users/..." still starts with "/". pathlib on Windows has
        # already rewritten that to "\Users\..." by the time fspath sees it,
        # and as_posix puts the slash back. A drive path stays a drive path.
        posix = lockfile.as_posix() if hasattr(lockfile, "as_posix") else text
        if posix.startswith("/") and not posix.startswith("//"):
            return posix
    return os.path.abspath(text)


def root_name(lockfile: Union[str, Path], machine: str = "") -> str:
    """The name of a store's note of one lockfile: a hash of the machine and the lockfile's path.

    Two machines can have a lockfile at one path, and each keeps its own
    note. With no machine, the name a note had before notes named theirs.
    """
    path = _root_path(lockfile)
    key = f"{machine}\n{path}" if machine else path
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32] + ".json"


def this_machine(create: bool = True) -> str:
    """What tells this machine's notes in a store from another's (:func:`chartbook.config.get_machine_id`).

    :param create: Whether to make it if there is none yet: only writing a note needs one.
    """
    from chartbook.config import get_machine_id

    return get_machine_id(create=create)


def this_host() -> str:
    """This machine's host name, as a note records it, for a person to read."""
    import socket

    return socket.gethostname()


def today() -> str:
    """The day it is here, as a note says when it was last used: ``2026-12-23``."""
    from datetime import date

    return date.today().isoformat()  # noqa: DTZ011 - the day it is here


def root_document(root: Root) -> dict:
    """A note, as a store keeps it in a file."""
    document: dict = (
        {"lockfile": root.lockfile, "machine": root.machine, "host": root.host}
        if root.old
        else {"person": root.person, "project": root.project, "last_used": root.last_used}
    )
    document["hashes"] = sorted(set(root.hashes))
    if root.snapshots is not None:
        document["snapshots"] = [
            entry for entry in (
                _snapshot_entry(item) for item in sorted(set(root.snapshots), key=_snapshot_sort_key)
            ) if entry is not None
        ]
        if root.keep_newest:
            # Beside the snapshots a partial read saw: the newest holder of each object stays kept
            document["newest"] = True
    document["labelled"] = [
        {"commit": commit, "made_at": made_at, "name": name, "content_hash": content_hash}
        for commit, made_at, name, content_hash in sorted(set(root.labelled or ()))
        if _is_labelled_entry(commit, made_at, name, content_hash)
    ]
    if root.commits:
        document["commits"] = [{"pipeline": pipeline, "commit": commit} for pipeline, commit in sorted(set(root.commits))]
    return document


def _snapshot_entry(item: tuple) -> Optional[dict]:
    """One snapshot pin as a note writes it; None if it is not a full commit and a time."""
    pipeline, commit, made_at = _snapshot_triple(item)
    if not isinstance(commit, str) or not _FULL_COMMIT.match(commit) or not isinstance(made_at, str):
        return None
    entry = {"commit": commit, "made_at": made_at}
    if pipeline:
        entry["pipeline"] = pipeline
    return entry


def _snapshot_triple(item: tuple) -> tuple[str, str, str]:
    """``(pipeline, commit, made_at)`` from a note's pin or an older ``(commit, made_at)``."""
    if len(item) == 2:
        return "", item[0], item[1]
    if len(item) >= 3:
        pipeline, commit, made_at = item[0], item[1], item[2]
        return pipeline if isinstance(pipeline, str) else "", commit, made_at
    return "", "", ""


def _snapshot_sort_key(item: tuple) -> tuple:
    """Order snapshot pins so a note writes them the same way twice."""
    return _snapshot_triple(item)


def _is_labelled_entry(commit: object, made_at: object, name: object, content_hash: object) -> bool:
    """Whether four values are a labelled version as a note records one: a moment (or none), a name, a content hash."""
    if not all(isinstance(value, str) for value in (commit, made_at, name, content_hash)):
        return False
    if (commit or made_at) and not _FULL_COMMIT.match(commit):
        return False
    try:
        _split_hash(content_hash)
    except ValueError:
        return False
    return bool(name)


def read_root(stored: dict, note: str = "") -> Root:
    """A note of who uses the store, from what a store kept in the file named *note*.

    :raises ValueError: If it is not a note a store writes, or a hash in it
        is not a content hash. So may ``KeyError`` and ``TypeError``.
    """
    if not isinstance(stored, dict):
        raise ValueError("it is not a table")
    person, project, last_used, lockfile, machine, host = (
        stored.get(key, "") for key in ("person", "project", "last_used", "lockfile", "machine", "host")
    )
    if not all(isinstance(said, str) for said in (person, project, last_used, lockfile, machine, host)):
        raise ValueError("what it says of its person and project is not text")
    if not person and not lockfile:
        raise ValueError("it names no person")
    snapshots = None
    keep_newest = stored.get("newest") is True
    if isinstance(stored.get("snapshots"), list):
        # A pair that is not a full commit and a time (a lockfile edited by
        # hand) is passed over: the note's objects are kept all the same.
        # A note from before notes recorded the pipeline has "" for it.
        snapshots = tuple(sorted({
            (
                entry["pipeline"] if isinstance(entry.get("pipeline"), str) else "",
                entry["commit"],
                entry["made_at"],
            )
            for entry in stored["snapshots"]
            if isinstance(entry, dict) and isinstance(entry.get("commit"), str)
            and _FULL_COMMIT.match(entry["commit"]) and isinstance(entry.get("made_at"), str)
        }))
    labelled = None
    if isinstance(stored.get("labelled"), list):
        # An entry that is not a labelled version as a note records one (a
        # lockfile edited by hand) is passed over, as a snapshot pair is
        labelled = tuple(sorted({
            (entry["commit"], entry["made_at"], entry["name"], entry["content_hash"])
            for entry in stored["labelled"]
            if isinstance(entry, dict)
            and _is_labelled_entry(entry.get("commit"), entry.get("made_at"), entry.get("name"), entry.get("content_hash"))
        }))
    commits = tuple(sorted({
        (entry["pipeline"], entry["commit"])
        for entry in (stored["commits"] if isinstance(stored.get("commits"), list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("pipeline"), str) and isinstance(entry.get("commit"), str)
    }))
    root = Root(
        tuple(stored["hashes"]), person, project, last_used, snapshots, labelled, commits, keep_newest, note,
        lockfile, machine, host,
    )
    for content_hash in root.hashes:
        _split_hash(content_hash)
    return root


def _read_note(note: Path) -> Optional[Root]:
    """One note, read from its file; None if there is none, or it cannot be read."""
    try:
        with open(note, encoding="utf-8", opener=jsonfile.small) as f:
            return read_root(jsonfile.record(f.read()), note.name)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _unreadable_note_remedy(name: str, error: Optional[Exception] = None, folder: str = ROOTS_DIR) -> str:
    """What to do about a file among a store's notes that cannot be read.

    A sync that has not finished is the likeliest cause when the file cannot
    be opened or is not JSON (a file can be there before its bytes), for a
    note under its proper name as for a sync service's copy of one. A note
    that is JSON of another shape is not one this version reads, and is said
    so. Nothing is removed from the store until it is read or gone, since it
    may be the only record of a machine's pins.

    :param folder: Where the store keeps its notes, under its root.
    """
    if is_root_name(name) and error is not None and not isinstance(error, (OSError, json.JSONDecodeError)):
        return (
            f" It is not a note this version of ChartBook reads: remove {folder}/{name}; the next `chartbook lock inputs`, "
            f"`chartbook lock inputs --update`, `chartbook run --frozen` or read through its lockfile writes it again. Nothing is removed "
            f"from the store until it is read or gone"
        )
    if is_root_name(name):
        return (
            f" A sync that has not finished is the likeliest cause (a file there before its bytes): run this "
            f"again once it has finished. If it stays unreadable, remove {folder}/{name}; the next `chartbook lock inputs`, "
            f"`chartbook lock inputs --update`, `chartbook run --frozen` or read through its lockfile writes it again. Nothing is removed "
            f"from the store until it is read or gone"
        )
    return (
        f" It is not named as a note is: a sync service's copy of one, perhaps, half synced. Wait for the "
        f"sync, or remove {folder}/{name} if it is a copy nobody needs; nothing is removed from the store "
        f"until it is read or gone"
    )


def unreadable_detail(path: Path, error: Exception) -> str:
    """What is wrong with a JSON file that could not be read, for a message: ``the file is empty`` for one of no bytes, else the error."""
    try:
        if isinstance(error, ValueError) and path.stat().st_size == 0:
            return "the file is empty"
    except OSError:
        pass
    return str(error)


def why_not_read(path: Path) -> str:
    """Why a snapshot's record is not one the store reads, for the line ``store verify`` says of it.

    A file that cannot be opened, or is not JSON (a sync has brought part
    of it, most likely), is said as that. One that is JSON is asked of
    the reader of records (:func:`chartbook.snapshot.read`), which says
    what it will not take: a schema of another version, a commit or a
    pipeline that is not its folder's. Where that reader takes it and the
    store's does not, no more is known than that.
    """
    try:
        with open(_any_length(path), encoding="utf-8", opener=jsonfile.small) as f:
            jsonfile.load(f)
    except OSError as error:
        return f"it cannot be opened ({error.strerror or error})"
    except ValueError as error:
        return f"it is not JSON ({unreadable_detail(path, error)}), as a file is that a sync has brought part of"
    from chartbook.snapshot import SnapshotError, read  # which imports this module

    try:
        read(path)
    except SnapshotError as error:
        said, lead = str(error), f"Cannot read the snapshot {path}: "
        return (said[len(lead):] if said.startswith(lead) else said).rstrip(".")
    return "it is not a record this ChartBook reads"


def declared_name(declared: str) -> Optional[str]:
    """The name a declared file has inside its object: the last part of its path, ``/`` and ``\\`` both separating parts.

    One rule for the three that must agree: :meth:`Store.put`, which names
    the file in the object; a record's list of what a reader opens
    (``chartbook.snapshot.files_read``); and the reader
    (``chartbook.resolve._held``). A manifest written on Windows says
    ``_output\\m.json``, and the object holds ``m.json`` on every system;
    a file whose own name holds a backslash, which only POSIX allows, is
    stored under what follows it, so that it reads the same everywhere.
    None for a path of no name.
    """
    parts = [part for part in re.split(r"[\\/]+", str(declared).strip()) if part not in ("", ".")]
    return parts[-1] if parts else None


def plain_parts(relative: str) -> Optional[list[str]]:
    """The parts of a path inside an object, if it is a plain relative path; else None.

    Plain: parts joined by single ``/``, none empty, ``.`` or ``..``, and no
    NUL; on Windows, also no backslash or colon, which it reads as a
    separator or a drive (elsewhere they are ordinary characters of a name,
    and an object may have a file named with them, ``part-2024-01-01T00:00``).
    A file of an object that is opened goes by :func:`file_parts`.
    A record or a key may come from anyone who can write to a store, and a
    reader makes a path of each.
    """
    if not isinstance(relative, str) or not relative or "\0" in relative:
        return None
    if os.name == "nt" and any(c in relative for c in "\\:"):
        return None
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return parts


def file_parts(relative: str) -> Optional[list[str]]:
    """The parts of the path of a file of an object that is opened, as :func:`plain_parts`; on Windows, also none
    Windows cannot name (:func:`windows_can_name`): ``q?.csv``, ``x.``, which it opens as ``x``, or ``con``, a
    device. Elsewhere they are names like any other."""
    parts = plain_parts(relative)
    if parts is not None and os.name == "nt" and not all(windows_can_name(part) for part in parts):
        return None
    return parts


def windows_can_name(part: str) -> bool:
    """Whether Windows can hold a file or folder of this name: none of ``<>:"|?*\\`` or a control character,
    no ``.`` or space at its end (which Windows drops, so that ``x.`` opens ``x``), and no device name
    (``con``, ``nul.txt``)."""
    return not (
        any(c in part for c in '\\:<>"|?*')
        or any(ord(c) < 32 for c in part)
        or part.endswith((".", " "))
        or part.split(".")[0].lower() in _RESERVED_ON_WINDOWS
    )


def on_disk(folder: Path, parts: list[str]) -> Path:
    """The file at these parts of a path under a folder, as the disk names it.

    A name with a letter outside ASCII may be written in either of
    Unicode's forms (``é`` as one character, or as ``e`` and an accent),
    and a sync between macOS and Linux may hand a file over in the other:
    where the name as written is not there, a name equal to it under NFC
    is taken. An ASCII name is the same in both, and nothing is looked at.
    """
    exact = folder.joinpath(*parts)
    if all(part.isascii() for part in parts) or exact.exists() or exact.is_symlink():
        return exact
    here = folder
    for part in parts:
        wanted = here / part
        if not (wanted.exists() or wanted.is_symlink()):
            name = unicodedata.normalize("NFC", part)
            try:
                wanted = next((entry for entry in here.iterdir() if unicodedata.normalize("NFC", entry.name) == name), wanted)
            except OSError:
                pass
        here = wanted
    return here


#: The objects found whole as a record has them, in this process: an object does not change.
_found_whole: set = set()

#: The hash of the one file of an object, by its path, time and size, worked out once a process.
_hashed_once: dict = {}


def _hash_once(file: Path) -> Optional[str]:
    """The content hash of a file, worked out once a process while it is unchanged; None if it cannot be read."""
    try:
        seen = file.stat()
        key = (str(file), seen.st_mtime_ns, seen.st_size)
        if key not in _hashed_once:
            _hashed_once[key] = hashing.hash_file(file, hashing.HashCache()).content_hash
        return _hashed_once[key]
    except OSError:
        return None


#: How :meth:`Store.incomplete` says that a folder pinned by its hash alone holds other files than were pinned, which no sync mends.
NOT_AS_PINNED = "does not hold the files that were pinned"


def _not_the_folder(path: Path, size_bytes: int, content_hash: str) -> Optional[tuple[str, bool]]:
    """What :func:`unsynced_part` says of an object, for one that only its hash describes; None if it holds the files pinned.

    Its files are hashed, and the hash of their listing is *content_hash*
    or it is not the folder. Two things that a sync does to a folder are no
    change to it: a file added whose name, or whose folder's, starts with
    "." (Syncthing's ``.stfolder`` and ``.syncthing.*.tmp``), and names
    written in the other of Unicode's forms. So the listing is hashed
    without such files too, and with every name in each form. Whichever
    gives *content_hash* has each file that was pinned, with its bytes: a
    dot file that was pinned and is gone or changed gives another hash.
    """
    try:
        sizes = [(file, file.relative_to(path).as_posix(), file.stat().st_size) for file in hashing.directory_files(path)]
    except OSError as error:
        return f"cannot be read ({error})", False
    if not sizes:
        return "has none of its files yet", True
    plain = [one for one in sizes if not any(part.startswith(".") for part in one[1].split("/"))]
    whole = [files for files in (sizes, plain) if sum(size for _, _, size in files) == size_bytes]
    if not whole:
        total = sum(size for _, _, size in sizes)
        if total < size_bytes:
            return f"has {total:,} bytes where its record says {size_bytes:,}", True
        return NOT_AS_PINNED, False
    cache = hashing.HashCache()  # fresh, so every byte is read
    try:
        hashes = {file: hashing.hash_file(file, cache).content_hash for file, _, _ in whole[0]}
    except OSError as error:
        return f"cannot be read ({error})", False
    if set(hashes.values()) == {content_hash}:
        return None  # one file, asked of with no name (a table's display file)
    for files in whole:
        for form in (None, "NFC", "NFD"):
            listing = [
                hashing.FileEntry(unicodedata.normalize(form, relative) if form else relative, size, hashes[file])
                for file, relative, size in files
            ]
            if hashing.hash_listing(listing).content_hash == content_hash:
                return None
    return NOT_AS_PINNED, False


def unsynced_part(
    path: Path, size_bytes: int, files: Optional[dict] = None, every: bool = False, content_hash: str = ""
) -> Optional[tuple[str, bool]]:
    """What of an object's folder is not as its record gives it, in a few words; None when nothing is.

    *files* are the files a reader opens, by their path in the object, each
    with its size, as the record gives them: the one file of an asset that
    is a file, under its own name (the object may hold the same bytes under
    other names too, which are other pins' business), or each file of a
    directory, which are then *every* file of it. Without them, as for a
    glob, the files the object holds are summed, as they were hashed; so
    they are when the one file named is not in it and what it holds is not
    those bytes under other names (by size, and for that rare case by the
    hash of one, against *content_hash*), as a directory pinned before
    records listed its files, which a reader reads as the folder.

    A file that is a link is no sync's doing, and is not judged here:
    :meth:`Store.verify` and a reader's own checks see to it. Only sizes and
    names are looked at, but in that rare case.

    :returns: What is wrong, and whether a sync that has not finished would
        explain it (False for a file the record does not list, a sync
        service's copy most likely, which waiting does not mend).
    """

    def size_of(file: Path) -> Optional[int]:
        try:
            return file.stat().st_size if file.is_file() else None
        except OSError:
            return None

    held = hashing.directory_files(path)
    present = [file for file in held if not file.is_symlink()]
    if files and len(files) == 1 and not every:
        ((relative, expected),) = files.items()
        parts = plain_parts(relative)
        if parts is not None:
            own = on_disk(path, parts)
            if not own.is_file() and not own.is_symlink():
                same = [file for file in present if file.parent == path and size_of(file) == expected]
                # The same bytes under other names, and this one on its way; or a
                # directory pinned before records listed its files, with one file
                # of the directory's size. Its hash tells which, in this rare case
                if content_hash and present and len(same) == len(present) and _hash_once(same[0]) == content_hash:
                    return f"does not have {relative} yet", True
                files = None
    if files:
        listed = set()
        for relative, expected in sorted(files.items()):
            parts = plain_parts(relative)
            if parts is None:
                return (
                    f"is named by a record that lists {relative!r}, which is not a plain path in it: "
                    f"the record is not one a store wrote",
                    False,
                )
            listed.add(unicodedata.normalize("NFC", "/".join(parts)))
            file = on_disk(path, parts)
            if file.is_symlink():
                continue
            size = size_of(file)
            if size is None:
                return f"does not have {relative} yet", True
            if size != expected:
                return f"has {size:,} bytes of {relative} where its record says {expected:,}", True
        if every:
            for file in present:
                relative = file.relative_to(path).as_posix()
                # Compared as Unicode's one form: a sync between macOS and Linux may
                # write a listed name in the other. And a name starting "." no
                # reader reads (a Finder .DS_Store, a Syncthing .syncthing.*.tmp)
                if any(part.startswith(".") for part in relative.split("/")):
                    continue
                if unicodedata.normalize("NFC", relative) not in listed:
                    return (
                        f"holds {relative}, which its record does not list (a sync service's copy, most "
                        f"likely, which a reader of the folder would read as its own: remove that file "
                        f"from the object's folder)",
                        False,
                    )
        return None
    if len(present) != len(held):
        return None  # a link among its files: not judged by size
    if not present:
        return "has none of its files yet", True
    total = sum(size_of(file) or 0 for file in present)
    if total != size_bytes:
        return f"has {total:,} bytes where its record says {size_bytes:,}", True
    return None


class Store(abc.ABC):
    """What a store is, whatever holds it.

    The snapshots of pipelines, each in its pipeline's folder with a record
    of every file it holds; assets named by their content hash; and the
    lockfiles (roots) that keep them. A kind of store provides these
    methods and nothing else is asked of it. :class:`FolderStore` is the
    one every install has; :class:`chartbook.stores.s3.S3Store` is a
    bucket, which this version does not open (:func:`store_for_url`).
    """

    #: The store's name in a catalog of several stores, where it was reached by one
    #: (:meth:`chartbook.multi_store.Stores.configured`); None for the only store there is. A message
    #: that names a command for this store names it with ``--store`` (:func:`migrate_command`).
    catalog_name: Optional[str] = None

    #: The catalog that the settings name and that is not there, where this store stands in for the ones it lists
    #: (:func:`default_store`): what this one does not hold, one of those may.
    missing_catalog: Optional[Path] = None

    @abc.abstractmethod
    def begin(
        self, pipeline: str, commit: str, made_at: str, base: Optional[Union[str, Path]] = None, made_by: str = "snapshot"
    ) -> "PendingSnapshot":
        """Begin a snapshot of a pipeline at a commit, to put its assets in and then write (:class:`PendingSnapshot`).

        :param pipeline: The pipeline's ID, whose folder it goes in.
        :param commit: The commit, in full.
        :param made_at: When it was made, as a record has it.
        :param base: The pipeline's own folder, from which an asset's place
            in it is worked out.
        :param made_by: ``snapshot`` for one the pipeline's owner makes;
            ``pin`` for one a pin makes from a clone of its repository.
        :raises ValueError: If the ID, the commit or the time is not one.
        """

    @abc.abstractmethod
    def put(self, path: Union[str, Path], links: Iterable[str] = LINKS) -> "StoredObject":
        """Store what a declared ``path`` names as an object no pipeline owns, and return its hash."""

    @abc.abstractmethod
    def has(self, content_hash: str, pipeline: Optional[str] = None) -> bool:
        """Whether the store holds an asset with this hash; with *pipeline*, whether one of that pipeline's own snapshots does (or it is an object no pipeline owns): an asset of a pipeline is never read from another pipeline's copy, whatever its bytes."""

    @abc.abstractmethod
    def files(
        self, content_hash: str, pipeline: Optional[str] = None, name: Optional[str] = None,
        snapshot: Optional[tuple[Optional[str], Optional[str]]] = None,
    ) -> "KeptFiles":
        """The files of the asset with this hash, each by its path inside the asset and where the store keeps it.

        A reader reads the files where they are, each with the Hive keys of
        its path inside the asset, which where it is kept need not say.
        Nothing is copied or gathered.

        :param pipeline: The pipeline it is of, whose snapshots are looked in first.
        :param name: For an asset that is one file, the name it is read by:
            the same bytes may be two assets', each under its own name, and
            kept once.
        :param snapshot: The snapshot it is read from, as ``(commit, made
            at)``, as far as the read knows them: a lockfile's entry names
            both, a ``git`` dependency's its commit alone, and a version
            read by its hash neither. Where each snapshot holds its own
            copy of every file, the copy handed out is then, of the
            snapshots that hold the asset whole: the one made then at that
            commit; else the earliest made at that commit; else the
            earliest made. So the path does not move when a later snapshot
            of the same bytes is made. With None, the newest holder's. A
            store that keeps each file once has one place for it, and
            takes no notice.
        :raises ObjectNotFoundError: If the store has no such asset.
        :raises StoreError: If a file of it is missing, not synced yet, or
            leads out of the store.
        """

    @abc.abstractmethod
    def delete(self, content_hash: str) -> bool:
        """Remove the object with this hash; True if there was one."""

    @abc.abstractmethod
    def hashes(self) -> Iterator[str]:
        """The hash of every object in the store, in order."""

    @abc.abstractmethod
    def size_of(self, content_hash: str) -> int:
        """The total size in bytes of an object's files."""

    @abc.abstractmethod
    def age_of(self, content_hash: str, now: Optional[float] = None) -> float:
        """How many seconds ago an object was put in the store."""

    @abc.abstractmethod
    def verify(self, content_hashes: Optional[Iterable[str]] = None, pipeline: Optional[str] = None) -> list["StoreProblem"]:
        """Hash objects again, and report each that is not what its name says; with *pipeline*, as that pipeline's own snapshots hold them."""

    def lacks(self, content_hash: str, names: Iterable[str], single: bool = True) -> bool:
        """Whether a put of the same bytes would add a file the store's object lacks under one of these names.

        Two assets with the same bytes share one object, under each one's
        name; put back one at a time, the object may hold one name and not
        the other. False when nothing would be added, or that cannot be
        told without reading. Reads nothing.

        :param single: Whether the bytes are one file, not a directory.
        """
        return False

    def incomplete(
        self, content_hash: str, size_bytes: Optional[int], files: Optional[dict] = None, every: bool = False,
        pipeline: Optional[str] = None,
    ) -> Optional[str]:
        """Why an object the store has is not whole as its record has it; None if it is, or if that cannot be told cheaply.

        A record says how many bytes an asset has (``size_bytes``), and the
        files a reader opens with the size of each (*files*, by their path
        in the object, *every* one of them for a directory; see
        :func:`unsynced_part`); a store in a folder a sync service keeps
        can have an object before all of them have arrived, or with a copy
        of one of them that the service made. Asked of every pin and every
        read, so it reads nothing; :meth:`verify` reads every byte. A store
        that cannot tell without reading says None. The one exception is
        *every* with no *files*, a folder that a lockfile pins by its hash
        alone: where no record here lists its files either, a folder store
        hashes it, once a process. (A bucket checks such an object's hash
        when it downloads it.) Several stores read as one ask so of a glob
        too, where more than one has its bytes and none lists them.

        :param pipeline: The pipeline the asset is of. Where each snapshot
            holds its own copy of every file, the asset is whole if one of
            that pipeline's own snapshots holds every file of it: never file
            by file across snapshots, and never by another pipeline's copy.
        """
        return None

    def holds_whole(
        self, pipeline: str, content_hashes: Iterable[str], commit: Optional[str] = None, made_by: Optional[str] = None
    ) -> bool:
        """Whether one recorded snapshot of a pipeline holds every one of these assets whole, its own files at the sizes its record says.

        What says that a pin from a clone would add nothing. A store that
        keeps each file once has one place for each: there, whether it has
        them all.

        :param commit: Where given, only a snapshot of that commit counts:
            a table's display file is read from a snapshot of the commit
            its pin names (:func:`chartbook.resolve.pinned_companion`).
            A store that cannot list its records then says no: the pin's
            snapshot is written rather than lost.
        :param made_by: Where given (``pin``), only a snapshot made so
            counts: a pin keeps the displays of its commit in a small
            snapshot of its own, so that ``store gc`` need not keep the
            owner's whole snapshot for a display file.
        """
        wanted = set(content_hashes)
        if commit is None and made_by is None:
            return all(self.has(content_hash) for content_hash in wanted)
        if not wanted:
            return True
        records = getattr(self, "records", None)
        if not callable(records):
            return False
        # One snapshot of that commit names every asset, and its files are there
        return any(
            record.readable and record.pipeline == pipeline and (commit is None or record.commit == commit)
            and (made_by is None or record.made_by == made_by)
            and wanted <= {asset.content_hash for asset in record.assets}
            for record in records()
        ) and all(self.has(content_hash, pipeline) for content_hash in wanted)

    def verify_snapshot(
        self, record: Path, content_hashes: Iterable[str] = (), only: bool = False, read: Optional[dict] = None
    ) -> list["StoreProblem"]:
        """What is wrong with the snapshot with this record, reading every byte of its own files: empty when it is whole.

        Asked before another store's copy of the same snapshot is removed
        (``store move``), and before one is said to be here already
        (``store import``, a snapshot sent to several stores). A store that
        keeps each file once checks the assets by their hashes.
        """
        return self.verify(content_hashes)

    def add_root(
        self,
        lockfile: Union[str, Path],
        hashes: Iterable[str],
        snapshots: Optional[Iterable[tuple]] = (),
        machine: Optional[str] = None,
        labelled: Iterable[tuple[str, str, str, str]] = (),
        *,
        project: str = "",
        person: Optional[str] = None,
        last_used: Optional[str] = None,
        commits: Iterable[tuple[str, str]] = (),
        keep_newest: bool = False,
    ) -> None:
        """Note that a project uses these objects and snapshots, so that they are kept (:class:`Root`).

        One note is kept per lockfile and computer, and a later call replaces it.

        :param lockfile: The project's ``chartbook.lock``: with *machine*,
            what the note's file is named by. The note does not say it.
        :param snapshots: Each ``(pipeline, commit, made_at)``, or the older
            ``(commit, made_at)``. None leaves the list out, so the note
            keeps the newest snapshot holding each object.
        :param machine: The computer the lockfile is on: this one by
            default; ``""`` for the path alone (a CI runner with no name of
            its own).
        :param person: Who uses them: this user by default.
        :param last_used: The day: today by default.
        :param keep_newest: With a snapshot list, also keep that newest holder.
        :raises ValueError: If one of *hashes* is not a content hash.
        """
        from chartbook.config import get_person_said

        self.put_root(Root(
            hashes=tuple(hashes),
            person=get_person_said() if person is None else person,
            project=project,
            last_used=today() if last_used is None else last_used,
            snapshots=None if snapshots is None else tuple(snapshots),
            labelled=tuple(labelled),
            commits=tuple(commits),
            keep_newest=keep_newest,
            note=root_name(lockfile, this_machine() if machine is None else machine),
        ))

    @abc.abstractmethod
    def put_root(self, root: "Root") -> None:
        """Write a note as it is, in the file it names (:attr:`Root.note`), over the one there."""

    @abc.abstractmethod
    def remove_note(self, name: str) -> bool:
        """Remove the note in the file of this name; True if there was one. What it named is then kept by nothing."""

    def remove_root(self, lockfile: Union[str, Path], machine: Optional[str] = None) -> bool:
        """Remove this machine's note of a lockfile (or *machine*'s); True if the store had one."""
        return self.remove_note(root_name(lockfile, this_machine(create=False) if machine is None else machine))

    @abc.abstractmethod
    def roots(self) -> list["Root"]:
        """Every note the store has."""

    def note_named(self, name: str) -> Optional["Root"]:
        """The note in the file of this name; None if there is none, or it cannot be read."""
        return next((root for root in self.roots() if root.note == name), None)

    def root_of(self, lockfile: Union[str, Path], machine: Optional[str] = None) -> Optional["Root"]:
        """This machine's note of a lockfile (or *machine*'s), if the store has one it can read."""
        return self.note_named(root_name(lockfile, this_machine(create=False) if machine is None else machine))

    def root_unread(self, lockfile: Union[str, Path], machine: Optional[str] = None) -> str:
        """Why this machine's note of a lockfile (or *machine*'s) cannot be read, where there is one; else empty. No other note is asked about."""
        return ""

    def owner(self) -> str:
        """Who the store belongs to, as its ``store.json`` says; empty where it says no one."""
        return ""

    def set_owner(self, person: str) -> None:
        """Say in the store who it belongs to. A label: it changes nothing about who can read or write it."""
        raise StoreError(f"The store at {self} cannot say who owns it.")

    @abc.abstractmethod
    def snapshot_commits(self) -> set[str]:
        """Every commit some snapshot in the store was made at."""

    @abc.abstractmethod
    def snapshot_files(self, commit: str, name: str) -> list[Path]:
        """The records of one pipeline (by its record name) at one commit, as files to read."""

    def snapshot_files_in_any_case(self, commit: str, name: str) -> list[Path]:
        """As :meth:`snapshot_files`, and those of a record name that differs in letter case only, where a store can tell; which of them are the pipeline's is for the caller to say."""
        return self.snapshot_files(commit, name)

    @abc.abstractmethod
    def all_snapshot_files(self) -> list[Path]:
        """Every snapshot record in the store that an owner made, as files to read."""

    def pinned_snapshot_files(self) -> list[Path]:
        """Every snapshot record in the store that a pin made from a clone, as files to read."""
        return []

    def snapshot_commit_prefixes(self) -> set[str]:
        """The first 12 hex digits of the commit of every snapshot an owner made, a record that cannot be read among them: its folder's name says."""
        return {commit[:12] for commit in self.snapshot_commits()}

    def write_snapshot(self, commit: str, name: str, stamp: str, document: dict) -> Path:
        """Write one record that holds no files of its own, whole or not at all, and return its file.

        What its assets name is found by their hashes elsewhere in the
        store. A snapshot with files is written by :meth:`begin`.
        """
        return self.begin(document["root"], commit, document["made_at"], made_by=document.get("made_by", "snapshot")).write(document)

    @abc.abstractmethod
    def remove_snapshot(self, path: Path) -> bool:
        """Clear one snapshot: its record, and the files no other snapshot uses; True if it was there."""

    def held_hashes(self) -> set[str]:
        """The hash of every asset a snapshot's record says where the files of are: what goes with snapshots, not by its hash."""
        return set()

    def files_of(self, content_hash: str) -> list[tuple[str, int]]:
        """Where the store keeps an asset's files, each as a name for it in the store and its size; empty for an object no pipeline owns."""
        return []

    def files_left(self, content_hash: str, without: Iterable[Path] = ()) -> list[tuple[str, int]]:
        """Where the store would keep an asset's files once the snapshots with the records *without* were removed, as :meth:`files_of` gives them.

        For the plan of ``store gc`` in a store whose snapshots are each
        complete: a file only the removed snapshots' records name goes with
        their folders, though a snapshot that stays has the same bytes in
        its own. A store that cannot tell says what :meth:`files_of` says,
        as if every file stayed where a record names it.
        """
        return self.files_of(content_hash)

    def holes_of(self, record: Path, asked: Optional[dict] = None) -> list[str]:
        """The files that the snapshot with this record names and does not itself have, though another snapshot may have the same bytes; by their paths in the pipeline.

        Absent, or of another size, where its record says each is: one
        question of the disk for each file of that one snapshot, and
        nothing read. Only a store whose snapshots each hold their own copy
        of every file has any: where each file is kept once, what is
        missing is missing for every snapshot that names it, which
        :meth:`incomplete` says.

        :param asked: For what asks of many snapshots at once, as a
            listing does: an empty dictionary, handed to each call, in
            which the store keeps what the disk said of each file. A file
            that several snapshots name (what increments keep in the
            complete snapshot they build on) is then asked about once.
        """
        return []

    def builds_on(self, record: Path) -> Optional[Path]:
        """The record of the complete snapshot that the snapshot with this record builds on, for one kept as an increment; None for a complete snapshot.

        An increment's folder holds the files that one complete snapshot of
        its pipeline does not have, and its record names that one. Only a
        folder store of this layout keeps any; ``store gc`` keeps a complete
        snapshot while an increment that stays builds on it.
        """
        return None

    def holes_left(self, without: Iterable[Path]) -> dict[str, tuple[Path, str, int]]:
        """Of the pipelines that have a snapshot among the records *without*, which ``store gc`` would remove: each one of whose other snapshots has a hole (:meth:`holes_of`).

        By the pipeline's ID: the record of its newest snapshot that would
        stay and lacks a file of its own, the first such file, and how many
        there are. ``store gc`` removes no snapshot of such a pipeline: a
        read of the one with the hole is handed another snapshot's copy of
        the same asset, and which that is, is not for gc to work out. A
        store that keeps each file once has none.
        """
        return {}

    def check_writable(self) -> None:
        """Raise if this is a store this ChartBook reads and does not write with data; nothing otherwise.

        Asked before a command that would write or remove does anything
        else. The notes of who uses it are not data, and are written either way.

        :raises EarlierLayoutError: For a folder store laid out as ChartBook 0.5 laid one out.
        """

    def listing(
        self, content_hash: str, single: bool, pipeline: Optional[str] = None
    ) -> Optional[tuple[hashing.FileEntry, ...]]:
        """Each file of an asset, by its path in the asset, with its size and hash, as a snapshot's record gives them.

        Nothing is read but the records, whose files' hashes make the
        asset's (:func:`read_kept_record`). None when no record says: an
        object no pipeline owns, or a store that keeps no records.

        :param single: Whether the asset is one file. The hash of one file
            and the hash of a listing of several are written alike, and a
            file can hold the very listing of others (a ``SHA256SUMS`` beside
            them), so only a hold of the shape asked for is taken.
        :param pipeline: Only of that pipeline's own snapshots, which alone
            a read of its asset is handed.
        """
        return None

    def tidy(self, dry_run: bool = False, keep: Iterable[str] = ()) -> list[tuple[str, int]]:
        """Remove what no snapshot uses (a snapshot begun and never written, a sync service's copies); what was removed, or with *dry_run* would be, each with its size.

        :param keep: Names in the store not to remove.
        """
        return []

    def check_tidy(self) -> None:
        """Raise as :meth:`tidy` does before it looks at anything; nothing otherwise.

        For a plan of ``store gc`` that is made without a sweep, the line a
        snapshot ends with: a store that nothing is removed from has no
        plan either way.
        """

    def tidy_pipeline(self, pipeline: str, dry_run: bool = False) -> list[tuple[str, int]]:
        """Remove what no snapshot uses from one pipeline's folder, as :meth:`tidy` does from every one; what was removed, or with *dry_run* would be, each with its size.

        For what clears a pipeline's snapshots and not the store's, such as
        ``store move``: the files of the snapshots it cleared go, and no
        other pipeline's folder is looked in.
        """
        return []

    def delete_unowned(self, content_hash: str) -> bool:
        """Remove the object no pipeline owns with this hash, and nothing a snapshot's record names; True if there was one."""
        return self.delete(content_hash)

    @contextlib.contextmanager
    def reading(self):
        """A block in which the store may go by the records as it first read them: for what asks it many times at once."""
        yield self

    @abc.abstractmethod
    def note_origin(self, commit: str, name: str, top: str) -> None:
        """Note, beside a pipeline's records at a commit, the repository folder they came from."""

    @abc.abstractmethod
    def origins(self, commit: str, name: str) -> list[str]:
        """The repository folders a pipeline's records at a commit were made from, as noted."""

    def shown(self, name: str) -> str:
        """A file of the store by its name under the store's top (``/`` between its parts), as a message names it.

        A bucket's is its address and the name. A folder's is a path of
        the system it is on, with that system's separator all the way
        (:meth:`FolderStore.shown`).
        """
        return f"{self}/{name}"

    def __str__(self) -> str:
        return repr(self)


class PendingSnapshot(abc.ABC):
    """A snapshot being written: its files go into its own folder, and its record last.

    Got from :meth:`Store.begin`. Each :meth:`put` stores one asset, its
    files at their paths in the pipeline. In a folder store every file of
    the snapshot is in its own folder once it is written, or, for one kept
    as an increment, in its own or in the complete one it builds on. A bucket keeps
    each file once in its pipeline's folder: a file an earlier snapshot of
    the pipeline already keeps is used where it is, and only a new one is
    copied. :meth:`write` writes the record, ``_chartbook/snapshot.json``,
    last, so that a folder without one is never taken for a snapshot.
    :meth:`discard` lets go of a snapshot that is not to be written.
    """

    #: Whether the store lacked a file this snapshot was given, which was
    #: then written into its own folder: a snapshot that has one is to be
    #: written, or the file is lost again.
    placed: bool = False

    @abc.abstractmethod
    def put(self, path: Union[str, Path], place: Optional[str] = None, links: Iterable[str] = ("reflink", "copy")) -> "StoredObject":
        """Store what a declared ``path`` names, at *place* in the pipeline's folder, and return it with its hash.

        :param place: Where the asset is in the pipeline's folder, with
            ``/`` between parts: a file's own path, or the folder its files
            are listed from (a directory, or a glob's fixed prefix; ``""``
            for the top). By default, worked out from the pipeline's
            folder the pending snapshot was begun with.
        """

    @abc.abstractmethod
    def write(self, document: dict) -> Path:
        """Write the snapshot's record, whole or not at all, and return its file."""

    @abc.abstractmethod
    def discard(self) -> None:
        """Let go of a snapshot that is not to be written: what was copied into its folder goes."""

    def at_hand(self) -> set[str]:
        """The files it was given that are to stay where they are until it is written or let go, by their real paths.

        A folder store copies a file an earlier snapshot has only when the
        record is written, and takes it from the file it was given where
        that copy has gone meanwhile. Whoever staged a file for a put may
        remove it as soon as it is not among these; none, by default.
        """
        return set()


@dataclass(frozen=True)
class KeptFile:
    """One file of an asset, as a snapshot's dictionary has it.

    Attributes:
        relative: Its path inside the asset, as the asset is hashed.
        path: Its path in the pipeline's folder.
        size_bytes: Its size.
        content_hash: Its hash.
        location: Where the store keeps it.
    """

    relative: str
    path: str
    size_bytes: int
    content_hash: str
    location: Path


@dataclass(frozen=True)
class KeptAsset:
    """An asset as one snapshot's record holds it: where each of its files is kept.

    Attributes:
        content_hash: The asset's hash.
        record: The record that names it.
        at: Where the asset is in the pipeline's folder: the file's folder,
            or the folder its files are listed from.
        single: Whether it is one file, read by its name.
        files: Its files.
    """

    content_hash: str
    record: "KeptRecord"
    at: str
    single: bool
    files: tuple[KeptFile, ...]


@dataclass(frozen=True)
class KeptFiles:
    """An asset's files, as a store hands them to a reader (:meth:`Store.files`).

    Attributes:
        content_hash: The asset's hash.
        single: Whether the asset is one file, read by its name.
        files: Its files, sorted by their path inside the asset. Each is
            where the store keeps it, which in a shared snapshot may be an
            earlier snapshot's folder than the asset's own (``kept_in``).
        home: The folder the asset is listed from, in the snapshot that
            recorded it: where it is whole when every file of it sits in
            that snapshot. It need not exist, and a reader reads *files*,
            never the folder.
    """

    content_hash: str
    single: bool
    files: tuple[KeptFile, ...]
    home: Path

    @property
    def one(self) -> KeptFile:
        """The file of an asset that is one file.

        :raises StoreError: If the asset is several files.
        """
        if len(self.files) != 1:
            raise StoreError(f"{self.content_hash} is {len(self.files)} files, not one.")
        return self.files[0]

    def by_relative(self) -> dict[str, Path]:
        """Where each file is, by its path inside the asset."""
        return {file.relative: file.location for file in self.files}

    def in_place(self) -> bool:
        """Whether every file sits under *home* at its path inside the asset: the asset is whole in one folder."""
        return all(file.location == self.home.joinpath(*file.relative.split("/")) for file in self.files)


@dataclass(frozen=True)
class KeptRecord:
    """What the store reads of one snapshot's record: who made it, and what it holds where.

    Attributes:
        path: The record's file, ``<snapshot folder>/_chartbook/snapshot.json``.
        pipeline: The pipeline it is of, by its ID; empty if it cannot be read.
        commit: Its commit; empty if it cannot be read.
        subdirectory: The pipeline's folder in its repository.
        made_at: When it was made.
        made_by: ``snapshot`` for one its pipeline's owner made; ``pin`` for
            one a pin made from a clone of the pipeline's repository.
        assets: What it holds, each asset with where its files are.
        named: Every content hash it names, held here or not.
        readable: Whether it could be read; one that cannot is still a
            snapshot, for the layers above to report.
        stamp: Its file's time and size, which say whether it has changed.
        whole: Whether every part with a dictionary is one this machine
            follows. One that is not (a name another system takes and this
            one does not, a record written by hand) keeps ``store gc`` from
            removing anything in its pipeline's folder.
        mentioned: Every file its dictionary names, followed or not, by its
            path: what ``store gc`` never removes while it is there.
    """

    path: Path
    pipeline: str = ""
    commit: str = ""
    subdirectory: str = ""
    made_at: str = ""
    made_by: str = "snapshot"
    named: frozenset = frozenset()
    readable: bool = True
    stamp: tuple = ()
    #: For an increment (a snapshot under ``increments/``), the folder name of the one complete snapshot of
    #: its pipeline that keeps the rest of its files, as its record's ``stored`` says; empty for a complete one
    builds_on: str = ""
    #: Whether its folder is under ``increments/``
    increment: bool = False
    #: For an increment, what its record's ``stored`` carries beside what it builds on: the bytes of the
    #: increments made on that snapshot up to and with this one (``increments_bytes``). 0 where it says none
    increments_bytes: int = 0
    #: The repository it was made in, as its record says: its address, and its first commit; each empty where
    #: the record says none. Kept from the one reading of the record, so that telling a pipeline's
    #: repositories apart asks the store nothing more (:func:`chartbook.snapshot.repositories_under`)
    repository: str = ""
    first_commit: str = ""
    #: The bytes of the files its record says are kept in its own folder, each once: what removing the
    #: snapshot frees in a store whose snapshots each keep their own copy (:func:`_own_bytes`), told without
    #: reading where each file is
    own_bytes: int = 0
    #: How to read what it holds where (``assets``, ``whole``, ``mentioned``), the first time one of them is
    #: asked: listing a store asks only who made each snapshot, and a record may list a million files
    detail: Optional[Callable[..., tuple]] = field(default=None, compare=False, repr=False)

    def _detail(self) -> tuple:
        held = self.__dict__.get("_held_detail")
        if held is None:
            held = self.detail(self) if self.readable and self.detail is not None else ((), True, frozenset())
            object.__setattr__(self, "_held_detail", held)
            object.__setattr__(self, "_held_by_hash", None)
            object.__setattr__(self, "detail", None)  # what it was read from is no longer needed
        return held

    @property
    def assets(self) -> tuple[KeptAsset, ...]:
        """What it holds, each asset with where its files are."""
        return self._detail()[0]

    def assets_of(self, content_hash: str) -> tuple[KeptAsset, ...]:
        """Its holds of one asset (those of :attr:`assets` with this hash), reading where only that asset's files are."""
        held = self.__dict__.get("_held_detail")
        if held is not None:
            return tuple(asset for asset in held[0] if asset.content_hash == content_hash)
        if not self.readable or self.detail is None or content_hash not in self.named:
            return ()
        by_hash = self.__dict__.get("_held_by_hash")
        if by_hash is None:
            by_hash = {}
            object.__setattr__(self, "_held_by_hash", by_hash)
        if content_hash not in by_hash:
            by_hash[content_hash] = self.detail(self, content_hash)
        return by_hash[content_hash]

    @property
    def whole(self) -> bool:
        """Whether every part with a dictionary is one this machine follows (see the class)."""
        return self._detail()[1]

    @property
    def mentioned(self) -> frozenset:
        """Every file its dictionary names, followed or not, by its path (see the class)."""
        return self._detail()[2]

    @property
    def folder(self) -> Path:
        """The snapshot's folder."""
        return self.path.parent.parent

    @property
    def complete(self) -> bool:
        """Whether it is a complete snapshot by what its record is: under ``snapshots/``, with every file its record follows kept in its own folder.

        What an increment may build on. A snapshot laid out as ChartBook
        0.5 laid them out, in a pipeline's folder copied into a store of
        this layout by hand, is under ``snapshots/`` and keeps files in
        earlier snapshots' folders: it is read, and nothing builds on it.
        """
        return self.readable and not self.increment and all(
            hashing.parts_below(file.location, self.folder) is not None for asset in self.assets for file in asset.files
        )


#: Each record read, by its file, with the time and size it had then: a record is never rewritten, so one read is enough.
_read_records: dict = {}
#: Parsed JSON documents from :func:`read_kept_record`, handed off once to :func:`chartbook.snapshot._read` so each small snapshot.json is opened and parsed once without holding huge multi-MB records in memory.
_parsed_records: dict = {}
_PARSED_RECORDS_MAX = 64
_PARSED_RECORD_MAX_BYTES = 256 * 1024


def _forget_record(path: Path) -> None:
    """Forget what each reader of records remembers of one that is removed: this module's, and the reader of snapshots if it is loaded (:func:`chartbook.snapshot.forget`)."""
    key = str(path)
    _read_records.pop(key, None)
    _parsed_records.pop(key, None)
    known = _read_records_summary_file(path)
    if known is not None:
        with contextlib.suppress(OSError):
            os.remove(known)  # its summary in the cache (:func:`record_summary`), if it had one
    reader = sys.modules.get("chartbook.snapshot")
    if reader is not None:
        reader.forget(path)


def _read_records_summary_file(path: Path) -> Optional[Path]:
    """The summary in the cache of a record that has one, else None; asked only of a record being removed."""
    try:
        if os.stat(_any_length(path)).st_size <= _PARSED_RECORD_MAX_BYTES:
            return None
    except OSError:
        pass  # removed already: its summary may still be there
    file = _summary_file(path)
    return file if file is not None and os.path.isfile(file) else None  # a cache that may not be opened stops no gc halfway


def _take_parsed_record(path: Path, stamp: Optional[tuple]) -> Optional[dict]:
    """Return and remove a cached parsed snapshot document if its file stamp still matches."""
    if stamp is None:
        return None
    cached = _parsed_records.pop(str(path), None)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    return None


def _record_stamp(path: Path) -> Optional[tuple]:
    try:
        seen = os.stat(_any_length(path))
    except OSError:
        return None
    return (seen.st_mtime_ns, seen.st_size, seen.st_ino)


def _kept_files(
    stored: object, pipeline_folder: Path, own: str, increment: Optional[tuple] = None
) -> Optional[tuple[str, bool, tuple[KeptFile, ...]]]:
    """Where an asset's files are, from its ``stored`` in a record; None if it says nothing a store could follow.

    A record may come from anyone who can write to a store, and each of its
    paths becomes a path in it: only plain relative paths are followed, and
    a folder named as a snapshot's is.

    :param increment: For a record under ``increments/``: the folder name
        of the complete snapshot it builds on (empty if it names none) and
        that pipeline's folder under ``snapshots/``. Each of its files is
        then in one of two folders, its own or that one, and a file it says
        is anywhere else is not followed.
    """
    if not isinstance(stored, dict) or not isinstance(stored.get("files"), list):
        return None
    at = stored.get("at", "")
    if not isinstance(at, str) or (at and plain_parts(at) is None):
        return None
    single = stored.get("single") is True
    files = []
    folder_strs: dict[str, Optional[str]] = {}
    for entry in stored["files"]:
        if not isinstance(entry, dict):
            return None
        path, size, content_hash = entry.get("path"), entry.get("size_bytes"), entry.get("content_hash")
        kept_in, kept_as = entry.get("kept_in", own), entry.get("kept_as", path)
        if not all(isinstance(value, str) for value in (path, content_hash, kept_in, kept_as)):
            return None
        if not isinstance(size, int) or isinstance(size, bool) or not is_snapshot_folder(kept_in):
            return None
        parts, kept_parts = plain_parts(path), plain_parts(kept_as)
        if parts is None or kept_parts is None:
            return None
        relative = path[len(at) + 1:] if at else path
        if at and not path.startswith(at + "/"):
            return None
        try:
            _split_hash(content_hash)
        except ValueError:
            return None
        if kept_in not in folder_strs:
            folder = _folder_kept_in(kept_in, pipeline_folder, own, increment)
            folder_strs[kept_in] = os.fspath(folder) if folder is not None else None
        folder_str = folder_strs[kept_in]
        if folder_str is None:
            return None
        files.append(KeptFile(relative, path, size, content_hash, Path(os.path.join(folder_str, *kept_parts))))
    if not files or (single and len(files) != 1):
        return None
    return at, single, tuple(files)


def kept_listing(asset: "KeptAsset") -> tuple[hashing.FileEntry, ...]:
    """An asset's files as a record holds them, each by its path in the asset, sorted as a hash lists them."""
    return tuple(
        sorted((hashing.FileEntry(f.relative, f.size_bytes, f.content_hash) for f in asset.files), key=lambda e: e.path)
    )


def _makes(single: bool, files: tuple) -> str:
    """The hash an asset's files make, from their hashes as a record gives them: one file's, or their listing's."""
    if single:
        return files[0].content_hash
    return hashing.hash_listing(hashing.FileEntry(f.relative, f.size_bytes, f.content_hash) for f in files).content_hash


def _folder_kept_in(kept_in: str, pipeline_folder: Path, own: str, increment: Optional[tuple]) -> Optional[Path]:
    """The snapshot's folder a record's file is kept in, by the name its entry gives: for an increment, its own or the one it builds on, and no other."""
    if increment is None or kept_in == own:
        return pipeline_folder / kept_in
    builds_on, complete = increment
    return complete / kept_in if builds_on and kept_in == builds_on else None


def _mentioned(stored: object, pipeline_folder: Path, own: str, increment: Optional[tuple] = None) -> set[str]:
    """Every file a part's dictionary names, as a path, whether this machine follows it or not.

    A name another system takes (a ``:`` on Windows) is still a file that
    machine's snapshot holds, which nothing here may remove.
    """
    found: set[str] = set()
    if not isinstance(stored, dict) or not isinstance(stored.get("files"), list):
        return found
    folder_strs: dict[str, Optional[str]] = {}
    for entry in stored["files"]:
        if not isinstance(entry, dict):
            continue
        kept_in, kept_as = entry.get("kept_in", own), entry.get("kept_as", entry.get("path"))
        if not isinstance(kept_in, str) or not is_snapshot_folder(kept_in) or not isinstance(kept_as, str):
            continue
        parts = kept_as.split("/")
        if any(part in ("", ".", "..") or "\0" in part for part in parts):
            continue
        if kept_in not in folder_strs:
            folder = _folder_kept_in(kept_in, pipeline_folder, own, increment)
            folder_strs[kept_in] = os.fspath(folder) if folder is not None else None
        folder_str = folder_strs[kept_in]
        if folder_str is not None:
            found.add(os.path.join(folder_str, *parts))
    return found


def _increment_of(folder: Path, document: dict) -> Optional[tuple]:
    """For a snapshot's folder under ``increments/``: the folder name of the complete snapshot its record says it builds on (empty if it names none), and that pipeline's folder under ``snapshots/``; None for any other folder.

    What it builds on is said where the record says how the store keeps
    the snapshot (``stored``, at the top of the record), and not among
    what the snapshot is: the same snapshot kept complete in another store
    has the same record less ``stored``.
    """
    tree = folder.parent.parent
    if tree.name != INCREMENTS_DIR:
        return None
    kept = document.get("stored") if isinstance(document.get("stored"), dict) else {}
    builds_on = kept.get("builds_on")
    # One that says it builds on its own name names no other folder: every file it keeps "there" is a hole
    named = builds_on if isinstance(builds_on, str) and is_snapshot_folder(builds_on) and builds_on != folder.name else ""
    return named, tree.parent / V3_LAYOUT.pipelines / folder.parent.name


def _increments_bytes_of(document: dict) -> int:
    """What an increment's record carries beside what it builds on (``stored.increments_bytes``, at the top of the record): the bytes of the increments made on that snapshot up to and with this one. 0 where it says none, or says what is no count: a record may be anyone's."""
    kept = document.get("stored") if isinstance(document.get("stored"), dict) else {}
    count = kept.get("increments_bytes")
    return count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0


#: What a snapshot's record says at its top (:func:`chartbook.jsonfile.record`)
RECORD_KEYS = frozenset({
    "schema", "root", "repository", "first_commit", "commit", "code", "made_at", "made_by", "built_with", "inputs", "records", "index",
    "documents", "stored", "tags", "labels",
})

#: The snapshot versions whose records the store follows. v3 (ChartBook 0.7) adds companions to a record
#: (:data:`COMPANIONS`): a 0.6 store reads a v3 record as one of another version, and so never sweeps a companion's files.
SNAPSHOT_SCHEMAS = ("chartbook/snapshot/v1", "chartbook/snapshot/v2", "chartbook/snapshot/v3")

#: The parts a ``chartbook/snapshot/v3`` record keeps beside its asset's own object: a structured
#: ``[tables.*]``'s display file and its preview, each ``{"path", "content_hash", "size_bytes", "stored"}``.
#: A lockfile's record of a pinned structured table names them too, without ``stored``: beside its
#: ``content_hash``, never in it.
COMPANIONS = ("display", "preview")


def record_companions(record: dict) -> list[tuple[str, dict]]:
    """The companions a record carries (:data:`COMPANIONS`), each ``(its name, its part)``."""
    if not isinstance(record, dict):
        return []
    return [(name, record[name]) for name in COMPANIONS if isinstance(record.get(name), dict)]


def without_companions(record: dict) -> dict:
    """A record of its asset's own object alone: what a read of the asset's data opens, whatever has become of its display file and preview."""
    return {name: value for name, value in record.items() if name not in COMPANIONS}


def snapshot_parts(document: dict) -> list[dict]:
    """Every part of a snapshot's record that names an object the store keeps: each asset's record, each record's companions, the index and the documents.

    The one walk of a record's parts: what the store keeps, verifies, moves,
    copies and sweeps is what this gives. The parts are the document's own
    dictionaries, so a caller may change them in place (pop ``stored``).
    """
    parts: list[dict] = []
    records = document.get("records") if isinstance(document, dict) else None
    for record in records if isinstance(records, list) else ():
        if isinstance(record, dict):
            parts.append(record)
            parts.extend(part for _, part in record_companions(record))
    for name in ("index", "documents"):
        if isinstance(document, dict) and isinstance(document.get(name), dict):
            parts.append(document[name])
    return parts


def _by_named(records: Iterable[KeptRecord]) -> dict[str, list[KeptRecord]]:
    """Each readable record by every hash it names, in the order given."""
    index: dict[str, list[KeptRecord]] = {}
    for record in records:
        if record.readable:
            for content_hash in record.named:
                index.setdefault(content_hash, []).append(record)
    return index


def _is_content_hash(content_hash: str) -> bool:
    try:
        _split_hash(content_hash)
    except ValueError:
        return False
    return True


#: A part of a record listing at most this many files is held from the record's first reading, by its hash; a
#: larger one (a folder of thousands of files) is read again from the record when asked
_HELD_PART_FILES = 256
#: And all the parts held of one record list at most this many files: a summary stays small whatever the record
_HELD_FILES = 4096


def _record_detail(
    parts: Optional[list], held: dict, increment: Optional[tuple], record: "KeptRecord", content_hash: Optional[str] = None,
) -> tuple:
    """What a record holds where: its assets with where each file is, whether it is whole, and every file it mentions.

    With *content_hash*, only its holds of that asset (the assets alone).

    *parts* are the record's parts as first read, or None to read the file
    again; *held* the small parts by their hash, enough for an asset none
    of whose parts is large. A record whose file is gone or has changed
    since is not whole and holds nothing: ``store gc`` then removes nothing
    in its pipeline's folder.
    """
    path = record.path
    whole = True
    if content_hash is not None and content_hash in held:
        parts = held[content_hash]
    elif parts is None:
        try:
            # A store never rewrites a record: one whose file changed since (a sync service's copy made again) is
            # read as it is now, and is not whole, which keeps `store gc` from its pipeline's folder
            whole = _record_stamp(path) == record.stamp
            with open(_any_length(path), encoding="utf-8", opener=jsonfile.small) as f:
                document = jsonfile.record(f.read(), RECORD_KEYS)
            if document.get("schema") not in SNAPSHOT_SCHEMAS:
                raise ValueError("a record of another version")
            parts = snapshot_parts(document)
        except (OSError, ValueError, TypeError, AttributeError):
            return () if content_hash is not None else ((), False, frozenset())
    folder = path.parent.parent
    assets, mentioned = [], set()
    for part in parts:
        part_hash = part.get("content_hash")
        if not isinstance(part_hash, str) or (content_hash is not None and part_hash != content_hash):
            continue
        if not _is_content_hash(part_hash) or part.get("stored") is None:
            continue
        if content_hash is None:
            mentioned |= _mentioned(part.get("stored"), folder.parent, folder.name, increment)
        kept = _kept_files(part.get("stored"), folder.parent, folder.name, increment)
        if kept is not None and _makes(kept[1], kept[2]) == part_hash:
            # Only files whose hashes make the asset's: a record may be anyone's, and a
            # dictionary of other files under a hash would hand a reader other bytes
            at, single, files = kept
            assets.append(KeptAsset(part_hash, record, at, single, files))
        else:
            whole = False
    if content_hash is not None:
        return tuple(assets)
    return tuple(assets), whole, frozenset(mentioned)


def read_kept_record(path: Path) -> KeptRecord:
    """What the store reads of one snapshot's record (:class:`KeptRecord`), once while it is unchanged.

    A large record (past :data:`_PARSED_RECORD_MAX_BYTES`, one listing
    thousands of files) is read from its summary in the cache while its file
    is unchanged (:func:`record_summary`), and where it keeps each file is
    read from the record itself only when asked.
    """
    stamp = _record_stamp(path)
    known = _read_records.get(str(path))
    if known is not None and known.stamp == stamp:
        return known
    summary = record_summary(path, stamp)
    if summary is not None:
        try:
            found = _kept_from_fields(path, stamp, summary["kept"], None)
        except (KeyError, TypeError, IndexError, ValueError):
            found = None  # a summary that is not whole is no summary: the record is read
        if found is not None:
            _read_records[str(path)] = found
            return found
    try:
        with open(_any_length(path), encoding="utf-8", opener=jsonfile.small) as f:
            document = jsonfile.record(f.read(), RECORD_KEYS)
    except (OSError, ValueError):
        document = None
    small = stamp is not None and stamp[1] <= _PARSED_RECORD_MAX_BYTES
    if small and isinstance(document, dict):
        _parsed_records[str(path)] = (stamp, document)
        if len(_parsed_records) > _PARSED_RECORDS_MAX:
            _parsed_records.pop(next(iter(_parsed_records)), None)
    fields = _kept_fields(path, document)
    if fields is None:
        found = KeptRecord(path, readable=False, stamp=stamp or ())
    else:
        found = _kept_from_fields(path, stamp, fields, snapshot_parts(document) if small else None)
        if not small:
            _write_summary(path, stamp, fields, document)
    _read_records[str(path)] = found
    return found


def _kept_fields(path: Path, document: object) -> Optional[dict]:
    """What a record says of itself that :class:`KeptRecord` keeps, as plain data; None for one that cannot be read."""
    try:
        if document.get("schema") not in SNAPSHOT_SCHEMAS:
            raise ValueError("a record of another version")  # its dictionary is not this version's to follow
        code = document["code"]
        commit = code["commit"]
        if not isinstance(commit, str) or not _FULL_COMMIT.match(commit):
            raise ValueError("no commit")
        pipeline = document["root"]
        made_at = document["made_at"]
        subdirectory = code.get("subdirectory", "")
        if not all(isinstance(value, str) for value in (pipeline, made_at, subdirectory)):
            raise ValueError("not a record")
        made_by = document.get("made_by", "snapshot")
        parts = snapshot_parts(document)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    # An increment, by the folder it is in: each of its files is in its own folder or in the one complete
    # snapshot of its pipeline that its record's own `stored` names, under snapshots/
    increment = _increment_of(path.parent.parent, document)
    named, held, large, listed = [], {}, set(), 0
    for part in parts:
        content_hash = part.get("content_hash")
        if isinstance(content_hash, str) and _is_content_hash(content_hash):
            named.append(content_hash)
            stored = part.get("stored")
            files = stored.get("files") if isinstance(stored, dict) else None
            count = len(files) if isinstance(files, list) else 0
            if count > _HELD_PART_FILES or listed + count > _HELD_FILES:
                large.add(content_hash)
            else:
                listed += count
                held.setdefault(content_hash, []).append(part)
    for content_hash in large:
        held.pop(content_hash, None)  # an asset is read whole or not at all: one large part of it reads the record again
    return {
        "pipeline": pipeline, "commit": commit, "subdirectory": subdirectory, "made_at": made_at,
        "made_by": made_by if made_by in ("snapshot", "pin") else "snapshot",
        "named": sorted(set(named)), "held": held,
        "increment": [increment[0], str(increment[1])] if increment else None,
        "increments_bytes": _increments_bytes_of(document) if increment else 0,
        "repository": document.get("repository") if isinstance(document.get("repository"), str) else "",
        "first_commit": document.get("first_commit") if isinstance(document.get("first_commit"), str) else "",
        "own_bytes": _own_bytes(parts, path.parent.parent.name, increment),
    }


def _own_bytes(parts: list, own: str, increment: Optional[tuple] = None) -> int:
    """The bytes of the files the parts of a record say are kept in its own folder (*own*), each counted once.

    Of the parts the store follows, as :func:`_record_detail` follows them
    (:func:`_kept_files`, and files that make the part's hash), told by
    plain strings: no path is made of any file. A file kept in the
    complete snapshot an increment builds on is that one's.
    """
    sizes: dict = {}
    for part in parts:
        part_hash = part.get("content_hash")
        if not isinstance(part_hash, str) or not _is_content_hash(part_hash):
            continue
        found = _own_files_of(part.get("stored"), own, increment, part_hash)
        if found:
            sizes.update(found)
    return sum(sizes.values())


def _own_files_of(stored: object, own: str, increment: Optional[tuple], part_hash: str) -> Optional[dict]:
    """Of one part the store follows, each file kept in its own folder by where it is there, with its size; None for a part it does not follow.

    The checks :func:`_kept_files` makes, in the same order, and the hash
    :func:`_makes`: a part one of them refuses is no part of the record's.
    """
    if not isinstance(stored, dict) or not isinstance(stored.get("files"), list):
        return None
    at = stored.get("at", "")
    if not isinstance(at, str) or (at and plain_parts(at) is None):
        return None
    single = stored.get("single") is True
    listed, mine = [], {}
    for entry in stored["files"]:
        if not isinstance(entry, dict):
            return None
        path, size, content_hash = entry.get("path"), entry.get("size_bytes"), entry.get("content_hash")
        kept_in, kept_as = entry.get("kept_in", own), entry.get("kept_as", path)
        if not all(isinstance(value, str) for value in (path, content_hash, kept_in, kept_as)):
            return None
        if not isinstance(size, int) or isinstance(size, bool) or not is_snapshot_folder(kept_in):
            return None
        if plain_parts(path) is None or plain_parts(kept_as) is None:
            return None
        if at and not path.startswith(at + "/"):
            return None
        try:
            _split_hash(content_hash)
        except ValueError:
            return None
        if increment is not None and kept_in != own and not (increment[0] and kept_in == increment[0]):
            return None  # an increment's file is in its own folder or in the one it builds on (_folder_kept_in)
        listed.append(hashing.FileEntry(path[len(at) + 1:] if at else path, size, content_hash))
        if kept_in == own:
            mine[kept_as] = size
    if not listed or (single and len(listed) != 1):
        return None
    made = listed[0].content_hash if single else hashing.hash_listing(listed).content_hash
    return mine if made == part_hash else None


def _kept_from_fields(path: Path, stamp: Optional[tuple], fields: dict, parts: Optional[list]) -> KeptRecord:
    """The :class:`KeptRecord` of a record from what :func:`_kept_fields` gave; *parts* are its parts, or None to read them again when asked."""
    increment = (fields["increment"][0], Path(fields["increment"][1])) if fields["increment"] else None
    return KeptRecord(
        path, fields["pipeline"], fields["commit"], fields["subdirectory"], fields["made_at"], fields["made_by"],
        named=frozenset(fields["named"]), stamp=stamp or (),
        builds_on=increment[0] if increment else "", increment=increment is not None,
        increments_bytes=fields["increments_bytes"], repository=fields["repository"], first_commit=fields["first_commit"],
        own_bytes=fields["own_bytes"],
        # Where each file is kept is read when first asked: a small record's parts are held for it, a large
        # one is read again then (a store never rewrites a record, and one that changed is not followed)
        detail=functools.partial(_record_detail, parts, fields["held"], increment),
    )


#: The form of a record's summary in the cache (:func:`record_summary`); a summary of another form is not read.
#: Two lines: what the store keeps of the record (:class:`KeptRecord`), then what a snapshot read holds, so that a
#: listing of a store reads the first, a few kilobytes, and not the second, which lists each asset's files
_SUMMARY_VERSION = 3

#: How often a command that writes a summary also clears the summaries of records gone from their stores
#: (:func:`prune_summaries`); ``store gc`` clears them every time
_PRUNE_EVERY_SECONDS = 24 * 60 * 60
_PRUNED_NOTE = ".pruned"


def _summary_file(path: Path) -> Optional[Path]:
    """Where the cache keeps the summary of a record, by its absolute path: ``<cache>/records/<hash>.json``."""
    root = _summaries_dir()
    if root is None:
        return None
    key = hashlib.sha256(os.path.abspath(path).encode("utf-8", "surrogatepass")).hexdigest()[:40]
    return root / f"{key}.json"


def _summaries_dir() -> Optional[Path]:
    """The folder of the cache that keeps records' summaries; None where there is no cache to be had."""
    try:
        from chartbook.config import get_cache_path

        return get_cache_path() / "records"
    except (OSError, ValueError, KeyError, TypeError):
        return None


def record_summary(path: Path, stamp: Optional[tuple], snapshot: bool = False) -> Optional[dict]:
    """The summary of a large record kept in the cache, if it is of the record's file as it is now; else None.

    A record that lists thousands of files takes most of a second to parse,
    and a listing of a store needs none of them: what the store keeps of the
    record (:class:`KeptRecord`) and what a snapshot read holds beside where
    its files are (:func:`chartbook.snapshot.read`) are kept apart in the
    cache, by the record's path, with its file's time, size and inode. A
    store never rewrites a record; one whose file changed is read again.
    Everything in it can be removed: it is made again from the record.

    :param snapshot: Read what a snapshot read holds too, under
        ``"snapshot"``: by default only the first line, what the store
        keeps, is read.
    """
    if stamp is None or stamp[1] <= _PARSED_RECORD_MAX_BYTES:
        return None
    file = _summary_file(path)
    if file is None:
        return None
    try:
        with open(file, "rb", opener=jsonfile.small) as f:
            summary = jsonfile.loads(f.readline())
            if snapshot and isinstance(summary, dict):
                summary["snapshot"] = jsonfile.loads(f.readline()).get("snapshot")
    except (OSError, ValueError, AttributeError):
        return None
    if not _summary_is_this_versions(summary) or summary.get("path") != str(path) or summary.get("stamp") != list(stamp):
        # Another version's summary is that version's: a record of a schema this one does not read is
        # unreadable here, and keeps `store gc` from its pipeline, whatever another version made of it
        return None
    return summary


def _summary_is_this_versions(summary: object) -> bool:
    """Whether a summary's first line is of the form, the ChartBook and a schema this version reads."""
    return (
        isinstance(summary, dict) and summary.get("version") == _SUMMARY_VERSION
        and summary.get("chartbook") == _chartbook_version()
        and summary.get("schema") in SNAPSHOT_SCHEMAS
        and isinstance(summary.get("kept"), dict)
    )


def _chartbook_version() -> str:
    from chartbook.__about__ import __version__

    return __version__


def _write_summary(path: Path, stamp: Optional[tuple], fields: dict, document: dict) -> None:
    """Keep the summary of a large record in the cache (:func:`record_summary`); a cache that cannot be written is left alone."""
    if stamp is None or stamp[1] <= _PARSED_RECORD_MAX_BYTES:
        return
    file = _summary_file(path)
    if file is None:
        return
    from chartbook.snapshot import summary_of

    head = {
        "version": _SUMMARY_VERSION, "chartbook": _chartbook_version(), "schema": document.get("schema"),
        "path": str(path), "stamp": list(stamp), "kept": fields,
    }
    partial = file.with_name(f"{file.stem}.{uuid.uuid4().hex}.part")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        with open(partial, "w", encoding="utf-8", newline="\n") as f:
            # JSON written without indent is one line: a newline in a string is written as \n
            jsonfile.dump(head, f)
            f.write("\n")
            jsonfile.dump({"snapshot": summary_of(path, document)}, f)
            f.write("\n")
        os.replace(partial, file)
    except (OSError, TypeError, ValueError):
        with contextlib.suppress(OSError):
            os.remove(partial)
        return
    parents = Path(os.path.abspath(path)).parents
    if len(parents) >= 5:
        _prune_now_and_then(file.parent, parents[4])


def summarize_record(path: Path, stamp: Optional[tuple], document: object) -> None:
    """Keep the summary of a large record just parsed or written elsewhere (:func:`chartbook.snapshot.read`, a snapshot's writing), if it is one the store reads."""
    if stamp is None or stamp[1] <= _PARSED_RECORD_MAX_BYTES:
        return
    fields = _kept_fields(path, document)
    if fields is not None:
        _write_summary(path, stamp, fields, document)


def _prune_now_and_then(folder: Path, store_root: Path) -> None:
    """Clear the summaries of records gone from the store just read (:func:`prune_summaries`), once a day at most.

    Only that store's records are looked for: it is there, and another
    store this machine once read may be a network share that has dropped,
    where each look would wait for the network to give up.
    """
    note = folder / _PRUNED_NOTE
    try:
        if time.time() - os.stat(note).st_mtime < _PRUNE_EVERY_SECONDS:
            return
    except OSError:
        pass  # never pruned here: now
    try:
        note.touch()
    except OSError:
        return  # a cache that cannot be written is left alone
    prune_summaries(store_root)


def prune_summaries(store_root: Optional[Path] = None) -> int:
    """Remove the summaries in the cache that no record will be read from again; return how many went.

    :param store_root: Look for the records of this store alone; a
        summary of another store's record is left as it is. Every store's,
        by default.

    A summary is kept by its record's path. One goes when its record is
    gone from a store whose folder is there: removed by `store gc` on
    another machine sharing a synced store, say. A store that is not there
    at all (a drive not mounted, a sync paused) keeps its summaries: its
    records may well come back. One of another form or another ChartBook,
    which this version never reads, goes too, and what a writer cut short
    left (a ``.part`` file an hour old).
    """
    folder = _summaries_dir()
    if folder is None:
        return 0
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return 0
    gone = 0
    now = time.time()
    within = None if store_root is None else os.path.join(os.path.abspath(store_root), "")
    for entry in entries:
        name = entry.name
        try:
            if name.endswith(".part"):
                if now - entry.stat().st_mtime > 3600:
                    os.remove(entry.path)
                    gone += 1
                continue
            if not name.endswith(".json"):
                continue
            with open(entry.path, "rb", opener=jsonfile.small) as f:
                try:
                    head = jsonfile.loads(f.readline())
                except ValueError:
                    head = None
            if _summary_is_this_versions(head) and isinstance(head.get("path"), str):
                if within is not None and not os.path.abspath(head["path"]).startswith(within):
                    continue  # another store's: not looked at
                if not _record_gone(Path(head["path"])):
                    continue
            os.remove(entry.path)
            gone += 1
        except OSError:
            continue  # a summary that cannot be read or removed now is looked at next time
    return gone


def _record_gone(record: Path) -> bool:
    """Whether a record is gone from a store that is there: ``<store>/<snapshots|increments>/<pipeline>/<name>/_chartbook/snapshot.json``."""
    if os.path.exists(_any_length(record)):
        return False
    parents = record.parents
    if len(parents) < 5:
        return True  # no record of a store's
    return os.path.isdir(_any_length(parents[4]))


class FolderStore(Store):
    """A store in a directory on this machine.

    :param root: The store's directory. It need not exist: it is made when
        something is first put in it.
    """

    def __init__(self, root: Union[str, Path]):
        self.root = Path(os.path.abspath(Path(root).expanduser()))
        self._layout_checked = False
        self._layout: Optional[Layout] = None
        self._memo: Optional[tuple] = None
        #: Of each folder of snapshots that was listed for its records: the names in it whose snapshot was passed over
        self._passed_over: dict[Path, list[str]] = {}
        self._pipeline_memo: dict[str, dict[str, list[KeptRecord]]] = {}
        self._reading = 0
        #: The run of ``store gc`` whose folder in the trash what is removed goes to, while one is open (:meth:`trashing`)
        self._trash: Optional[TrashRun] = None

    def __repr__(self) -> str:
        return f"FolderStore({str(self)!r})"

    # The trash: what `store gc` removes, for `store gc --undo` to put back

    def trash_path(self) -> Path:
        """The folder of the store's trash, ``_chartbook/trash/``: one folder in it for each run of ``store gc`` that moved something."""
        return self.root / TRASH_DIR

    @contextlib.contextmanager
    def trashing(self, command: str = "chartbook store gc", gc: str = ""):
        """Move what is removed into one run's folder of the trash, until the block ends, instead of removing it for good.

        What ``store gc`` removes goes through here: a snapshot's record and
        files, an object no pipeline owns, a note, what a
        writer that died left. A block inside another is the same run.
        Nothing is made in the trash until something is moved.

        :returns: The run (:class:`TrashRun`).
        """
        if self._trash is not None:
            yield self._trash
            return
        # Checked before anything moves: a trash that is a file would fail each removal with a message about who owns it
        trash = self.trash_path()
        for part in (trash.parent, trash):
            if os.path.lexists(_any_length(part)) and (not os.path.isdir(_any_length(part)) or os.path.islink(_any_length(part))):
                raise StoreError(
                    f"The store's trash at {self._shown(trash)} cannot be used: {self._shown(part)} is not a folder. "
                    f"Nothing was removed. Move it aside (out of the store, so nothing is lost), and run {command} again."
                )
        run = TrashRun(self, command, gc)
        self._trash = run
        try:
            yield run
        finally:
            self._trash = None
            run.close()

    def _discard(self, path: Union[str, Path], tree: bool = False, own: bool = False) -> None:
        """Remove a file (with *tree*, a folder) of the store: into the open trash run, where there is one (:meth:`trashing`), and for good otherwise.

        :raises OSError: What the system said, where it could not be.
        """
        if self._trash is not None:
            self._trash.take(path)
        elif tree:
            _remove_tree(Path(path), own=own)
        else:
            _remove_file(Path(path))

    def trash_runs(self) -> list[TrashRunFound]:
        """The runs of ``store gc`` in the trash, oldest first; a folder there not named as a run's is not one, and is left alone."""
        folder = self.trash_path()
        try:
            names = os.listdir(_any_length(folder))
        except (FileNotFoundError, NotADirectoryError):
            return []
        found = []
        for name in names:
            ran_at = trash_run_time(name)
            path = folder / name
            if ran_at is None or not os.path.isdir(_any_length(path)) or os.path.islink(_any_length(path)):
                continue
            try:
                with open(_any_length(path / TRASH_RECORD), encoding="utf-8", opener=jsonfile.small) as f:
                    record = jsonfile.load(f)
                record = record if isinstance(record, dict) else {}
            except (OSError, ValueError):
                record = {}  # cut short before its record was written, or half synced: the folder says what moved
            found.append(TrashRunFound(name, path, ran_at, record))
        return sorted(found, key=lambda run: (run.ran_at, run.name))

    def in_trash(self, pipeline: str, commit: str) -> bool:
        """Whether a snapshot of *pipeline* at *commit* is in the trash, by the name of its folder: ``<time>_<commit, 12 digits>``."""
        named, commit = pipeline_folder(pipeline), (commit or "")[:12]
        if len(commit) < 7:
            return False
        return any(
            "_chartbook" not in found.parts[-3:] and found.parent.name == named
            for run in self.trash_runs() for found in run.folder.glob(f"*/*/*_{commit}*")
        )

    def empty_trash(self, dry_run: bool = False, days: Optional[float] = None, now: Optional[float] = None) -> list[tuple[TrashRunFound, int, int]]:
        """Remove for good the trash runs older than *days* (:data:`chartbook.snapshot.TRASH_DAYS`), each with how many files and bytes it held.

        A run is as old as its folder's name says: when it ran, on the clock
        of the machine it ran on, which a sync does not change. One whose
        name says a time to come is not old.

        :param dry_run: Say what would be removed, and remove nothing.
        :raises OSError: What the system said of a run that could not be
            removed, once the others are.
        """
        if days is None:
            from chartbook.snapshot import TRASH_DAYS

            days = TRASH_DAYS
        now = _trash_clock() if now is None else now
        emptied = []
        failed: Optional[OSError] = None
        for run in self.trash_runs():
            if now - run.ran_at < days * 86400:
                continue
            count, size = run.size()
            if not dry_run:
                try:
                    _remove_tree(Path(_any_length(run.folder)), own=True)
                except OSError as error:
                    failed = failed or error
                    continue
            emptied.append((run, count, size))
        if not dry_run:
            with contextlib.suppress(OSError):
                os.rmdir(_any_length(self.trash_path()))  # only where it is empty
        if failed is not None:
            raise failed
        return emptied

    def _runs_to_undo(self, mine: str) -> list[TrashRunFound]:
        """The runs in the trash in the order ``--undo`` takes them, the next one last.

        This machine's runs first, the newest first: a clock behind on one machine would otherwise put back
        another machine's older run before the one just made here.
        """
        return sorted(self.trash_runs(), key=lambda found: (bool(mine) and found.record.get("machine") == mine, found.ran_at, found.name))

    def next_undo(self) -> Optional[tuple[bool, TrashRunFound]]:
        """The run ``--undo`` would put back next, and whether this machine made it; None where the trash holds none."""
        from chartbook.config import get_machine_id

        try:
            mine = get_machine_id(create=False)
        except (OSError, RuntimeError, ValueError):
            mine = ""
        for run in reversed(self._runs_to_undo(mine)):
            if any(True for _ in self._moves_of(run)):
                return bool(mine) and run.record.get("machine") == mine, run
        return None

    def undo_trash(self, dry_run: bool = False) -> Optional[PutBack]:
        """Put back the newest run of ``store gc`` in the trash: each thing renamed back to where it was; None where the trash holds no run.

        What the run's folder holds is what moved, whatever its record says
        (a run cut short may have none). A ``CLEARED.txt`` that the run
        wrote, beside a snapshot's record it moved, is not put back, and
        one still beside a record put back goes: the snapshot is as it was
        before the run. A file at its place already with the same bytes (a
        pipeline's ``README.txt`` written again by a later snapshot) is
        taken for the one put back. A note of a lockfile that a pin has
        written again since is what that lockfile pins now, and stays; a
        note of the folders a pipeline's snapshots at a commit were made
        from, written again by a snapshot since, gets the run's lines that
        it lacks. Then the run's folder goes, and a
        second call puts back the run before it.

        :param dry_run: Say what would be put back, and move nothing.
        :raises TrashTakenError: Where a path the run would put back is
            taken again, naming it; nothing is then put back.
        :raises EarlierLayoutError: In a store laid out as ChartBook 0.5 laid one out.
        """
        self.check_tidy()
        import filecmp

        from chartbook.config import get_machine_id

        try:
            mine = get_machine_id(create=False)
        except (OSError, RuntimeError, ValueError):
            mine = ""
        runs = self._runs_to_undo(mine)
        run, moves = None, []
        while runs:
            candidate = runs.pop()
            self._check_not_busy(candidate)
            moves = list(self._moves_of(candidate))
            if moves:
                run = candidate
                break
            if not dry_run:
                # Cut short before it moved anything: nothing to put back, and nothing of it to keep
                with contextlib.suppress(OSError):
                    self._clear_run(candidate, set())
        if run is None:
            return None
        # An increment put back without the snapshot it builds on lacks its files: where another run holds that
        # snapshot (another machine's gc, newer by the clock than this machine's run), that run goes back first
        key = lambda found: (bool(mine) and found.record.get("machine") == mine, found.ran_at, found.name)  # noqa: E731
        for _ in range(len(runs)):
            holder = self._run_holding_a_base(moves, runs)
            if holder is None:
                break
            self._check_not_busy(holder)
            runs.remove(holder)
            runs.append(run)
            runs.sort(key=key)
            run, moves = holder, list(self._moves_of(holder))
        # A later-named run of another machine that was cut short before it moved anything goes too, as it would have
        # had it been taken in order (and a dry run counts the earlier runs as the real one leaves them)
        for later in [found for found in runs if found.ran_at > run.ran_at]:
            with contextlib.suppress(StoreError, OSError):
                self._check_not_busy(later)
                if not any(True for _ in self._moves_of(later)):
                    if not dry_run:
                        self._clear_run(later, set())
                    runs.remove(later)
        restored_records = {target for _, target in moves if target.name == RECORD_FILE and target.parent.name == OWN_DIR}
        cleared_by_run = {target.parent.parent for target in restored_records}
        done = PutBack(run, before=len(runs), lacking=sorted({pipeline for pipeline, _ in self._bases_not_there(moves)}))
        to_move = []
        taken = []
        #: Notes of the folders snapshots were made from that a snapshot since wrote again: their lines go into that one
        merged: list[tuple[Path, Path]] = []
        #: What of the run is not put back, as already there or the run's own: it goes with the run's folder
        passed_over: set[Path] = set()
        for source, target in moves:
            if target.name == CLEARED_FILE and target.parent.parent in cleared_by_run:
                passed_over.add(source)
                continue  # the run wrote it, as it cleared that record: the record put back is the snapshot
            on_disk = _any_length(target)
            if os.path.lexists(on_disk):
                if os.path.isdir(_any_length(source)) and not os.path.islink(_any_length(source)) and os.path.isdir(on_disk):
                    passed_over.add(source)
                    continue  # an empty folder of the run where a folder is: what it stood for is there
                if (
                    os.path.isfile(on_disk) and not os.path.islink(on_disk)
                    and os.path.isfile(_any_length(source)) and not os.path.islink(_any_length(source))
                    and filecmp.cmp(_any_length(source), on_disk, shallow=False)
                ):
                    passed_over.add(source)
                    continue  # the same bytes at the same place: what was there is there
                if os.path.isfile(on_disk) and not os.path.islink(on_disk) and os.path.isfile(_any_length(source)):
                    note_of = "/".join(target.relative_to(self.root).parts[:-1])
                    if note_of == V3_LAYOUT.roots:
                        # A note of the same lockfile, written by a pin since: what that lockfile pins now. The one
                        # gc forgot is older, and is not put back over it
                        passed_over.add(source)
                        continue
                    if note_of.rsplit("/", 1)[0] == V3_LAYOUT.origins:
                        # The folders a pipeline's snapshots at a commit were made from, noted again by a snapshot
                        # since (from another clone, say): one list of folders, each line once
                        merged.append((source, target))
                        passed_over.add(source)
                        continue
                taken.append(target)
                continue
            parent = target.parent
            while parent != self.root and not os.path.lexists(_any_length(parent)):
                parent = parent.parent
            if parent != self.root and not os.path.isdir(_any_length(parent)):
                taken.append(parent)
                continue
            if parent != self.root and not self._in_a_tree(parent) and not Path(os.path.realpath(parent)).is_relative_to(os.path.realpath(self.root)):
                raise StoreError(
                    f"The gc run of {_trash_when(run.ran_at)} in the trash of the store at {self} is not put back: {self._shown(parent)} "
                    f"is a link, or under one, that leads out of the store. Nothing was put back. Take the link out of the store first."
                )
            to_move.append((source, target))
        if taken:
            more = f" (and {len(taken) - 1} more)" if len(taken) > 1 else ""
            raise TrashTakenError(
                f"The gc run of {_trash_when(run.ran_at)} in the trash of the store at {self} is not put back: "
                f"{self._shown(taken[0])}{more} is taken again, by something made since. Nothing was put back. Move what is "
                f"there aside (out of the store, so that nothing is lost), and run `chartbook store gc --undo` again; the "
                f"run's files are under {self._shown(run.folder)} meanwhile."
            )
        objects = set()
        for source, target in to_move:
            count, size = _size_on_disk(source)
            done.files += count
            done.size_bytes += size
            parts = target.relative_to(self.root).parts
            if target in restored_records:
                done.snapshots += 1
            elif "/".join(parts[:2]) == V3_LAYOUT.unowned and len(parts) >= 3:
                objects.add(parts[2])  # an object is a folder named by its hash, of one file or several
            elif "/".join(parts[:-1]) == V3_LAYOUT.roots:
                done.notes += 1
        done.objects = len(objects)
        # Each file is renamed back on its own, which its folder in the trash must let it be (gc moved a read-only
        # snapshot folder whole, which asked only its parent): checked first, so that nothing is half put back
        locked = sorted({Path(_any_length(source)).parent for source, _ in to_move if not os.access(Path(_any_length(source)).parent, os.W_OK)})
        if locked:
            from chartbook.missing import _quoted

            more = f" (and {len(locked) - 1} more)" if len(locked) > 1 else ""
            raise TrashLockedError(
                f"The gc run of {_trash_when(run.ran_at)} in the trash of the store at {self} is not put back: "
                f"{self._shown(locked[0])}{more} is read-only, and its files cannot be moved out of it. Nothing was put "
                f"back. Make the run's folder writable (chmod -R u+w {_quoted(str(run.folder))}), and run "
                f"`chartbook store gc --undo` again."
            )
        # And the folder each goes back into in the store, or the nearest one there is above it, where it is to be made
        closed = set()
        for _, target in to_move:
            place = target.parent
            while not os.path.isdir(_any_length(place)) and place != self.root and place.parent != place:
                place = place.parent
            if not os.access(_any_length(place), os.W_OK):
                closed.add(place)
        if closed:
            closed = sorted(closed)
            more = f" (and {len(closed) - 1} more)" if len(closed) > 1 else ""
            raise TrashLockedError(
                f"The gc run of {_trash_when(run.ran_at)} in the trash of the store at {self} is not put back: "
                f"{self._shown(closed[0])}{more} in the store is read-only, and what the run holds cannot be moved back "
                f"into it. Nothing was put back. Make it writable, and run `chartbook store gc --undo` again."
            )
        if dry_run:
            return done
        self._forget()
        # A snapshot's record goes back last, as one is written last, and an increment's after the one it builds on:
        # stopped half-way, the store has no record of files that are still in the trash
        to_move.sort(key=lambda moved: (moved[1] in restored_records, "increments" in moved[1].relative_to(self.root).parts[:1]))
        for source, target in to_move:
            os.makedirs(_any_length(target.parent), exist_ok=True)
            if not replace_when_free(_any_length(source), _any_length(target)):
                raise TrashTakenError(
                    f"{self._shown(target)} was taken while the gc run of {_trash_when(run.ran_at)} was put back: what was "
                    f"put back before it stays put back, and the rest is still under {self._shown(run.folder)}. Move what is "
                    f"at {self._shown(target)} aside, and run `chartbook store gc --undo` again."
                )
            if target in restored_records:
                _forget_record(target)
                # The run's own mark beside it, where the run was cut short before the folder went
                with contextlib.suppress(OSError):
                    cleared = target.parent / CLEARED_FILE
                    if os.path.isfile(_any_length(cleared)):
                        _remove_file(Path(_any_length(cleared)))
        for source, target in merged:
            with open(_any_length(source), encoding="utf-8", opener=jsonfile.small) as f:
                theirs = [line for line in f.read().splitlines() if line]
            with open(_any_length(target), encoding="utf-8", opener=jsonfile.small) as f:
                known = set(f.read().splitlines())
            more = [line for line in dict.fromkeys(theirs) if line not in known]
            if more:
                with open(_any_length(target), "rb", opener=jsonfile.small) as f:
                    ends = f.read().endswith(b"\n") or os.path.getsize(_any_length(target)) == 0
                with open(_any_length(target), "a", encoding="utf-8", newline="\n") as f:
                    f.write(("" if ends else "\n") + "".join(line + "\n" for line in more))
        _found_whole.difference_update({seen for seen in _found_whole if seen[0] == str(self.root)})
        self._forget()
        # Only what this undo saw goes: a thing moved in since (a gc still running elsewhere) stays in the run
        self._clear_run(run, passed_over)
        with contextlib.suppress(OSError):
            os.rmdir(_any_length(self.trash_path()))
        return done

    def _check_not_busy(self, run: TrashRunFound) -> None:
        """Refuse a run that has not said it finished and changed lately: a gc on another machine, or in another terminal, may still be moving things in.

        :raises TrashBusyError: Naming the run, and when to try again.
        """
        if run.record.get("finished") is True:
            return
        now = time.time()
        newest = 0.0
        for folder, _, files in os.walk(_long_form(run.folder)):
            for path in [folder] + [os.path.join(folder, name) for name in files]:
                with contextlib.suppress(OSError):
                    changed = os.lstat(path).st_mtime
                    if changed <= now + 60:  # a time to come is another machine's clock, kept by the rename: not a change here
                        # a little ahead is as new as now: a file system's clock (Windows') can be a moment past time.time()
                        newest = max(newest, min(changed, now))
        if now - newest >= TRASH_BUSY_SECONDS:
            return  # cut short a while ago: what is in its folder is what moved
        where = f" on {run.host}" if run.host else ""
        raise TrashBusyError(
            f"The gc run of {_trash_when(run.ran_at)}{where} in the trash of the store at {self} has not finished: a "
            f"`chartbook store gc` may still be moving things into it. Nothing was put back. Run `chartbook store gc "
            f"--undo` again once that gc is done (or in {TRASH_BUSY_SECONDS // 60} minutes, if it was stopped)."
        )

    def _clear_run(self, run: TrashRunFound, passed_over: set[Path]) -> None:
        """Remove a run's folder after an undo: the files it passed over and the run's record, then each folder left empty, deepest first.

        Anything else still in it (moved in after the undo looked) stays, and
        so does the folder: a next ``--undo`` puts it back.
        """
        for source in passed_over:
            with contextlib.suppress(OSError):
                if os.path.isfile(_any_length(source)) or os.path.islink(_any_length(source)):
                    _remove_file(Path(_any_length(source)))
        for folder, _, _ in sorted(os.walk(_long_form(run.folder)), key=lambda walked: len(walked[0]), reverse=True):
            with contextlib.suppress(OSError):
                os.rmdir(folder)  # only where it is empty
        # Its record last: a run without one is taken for a gc still under way, and the next --undo refuses for a while
        with contextlib.suppress(OSError):
            for name in os.listdir(_any_length(run.folder)):
                if name == TRASH_RECORD or name.startswith(TRASH_RECORD + "."):
                    _remove_file(Path(_any_length(run.folder / name)))
            os.rmdir(_any_length(run.folder))

    def _run_holding_a_base(self, moves: list, runs: list) -> Optional["TrashRunFound"]:
        """Of *runs*, one that holds the record of a complete snapshot an increment in *moves* builds on, which neither the store nor *moves* has; None if none does."""
        for _, base in self._bases_not_there(moves):
            for other in runs:
                with contextlib.suppress(StoreError, OSError):
                    if any(held == base for _, held in self._moves_of(other)):
                        return other
        return None

    def _bases_not_there(self, moves: list) -> Iterator[tuple[str, Path]]:
        """For each increment in *moves* that builds on a complete snapshot neither the store nor *moves* has: its pipeline, and where that snapshot's record would be."""
        targets = {target for _, target in moves}
        for source, target in moves:
            if target.name != RECORD_FILE or target.parent.name != OWN_DIR:
                continue
            try:
                document = jsonfile.loads(jsonfile.read_text(_any_length(source)))
            except (OSError, ValueError):
                continue
            found = _increment_of(target.parent.parent, document) if isinstance(document, dict) else None
            if not found or not found[0]:
                continue
            base = found[1] / found[0] / OWN_DIR / RECORD_FILE
            if base not in targets and not os.path.lexists(_any_length(base)):
                yield str(document.get("root") or found[1].name), base

    def _moves_of(self, run: TrashRunFound) -> Iterator[tuple[Path, Path]]:
        """Each file in a trash run's folder, and an empty folder, with where it was in the store: the folder is a picture of what moved."""
        # In the form Windows takes whatever its length, from the top down: os.walk goes into each folder by the
        # path it was given joined with the name, and one past the limit would be passed over without a word
        top = _long_form(run.folder)
        for folder, names, files in os.walk(top):
            here = Path(folder)
            relative = _plain_path(here).relative_to(_plain_path(top))
            for name in files:
                if relative == Path(".") and (name == TRASH_RECORD or name.startswith(TRASH_RECORD + ".")):
                    continue  # the run's own record, and one being written when it was cut short
                yield _plain_path(here / name), self.root / relative / name
            for name in list(names):
                if os.path.islink(os.path.join(folder, name)):
                    names.remove(name)
                    yield _plain_path(here / name), self.root / relative / name  # a link: moved as itself
            if not names and not files and relative != Path("."):
                yield _plain_path(here), self.root / relative

    def __str__(self) -> str:
        from chartbook.config import shown_store_url

        return shown_store_url(str(self.root))  # a //host path may carry a password

    # Where each thing is

    def _places(self) -> Layout:
        """The layout this store has on disk, which says where each thing in it is (:class:`Layout`).

        What its ``store.json`` names. A folder with none is laid out as a
        new store is made, unless it holds what a store of ChartBook 0.5
        held (:func:`holds_v2`): then its ``store.json`` has not arrived,
        and it is read as the store of 0.5 it is.

        :raises StoreError: If the layout is one this version does not read,
            as :meth:`_check_layout` says it.
        """
        self._check_layout()
        if self._layout is not None:
            return self._layout
        # No store.json, so nothing is remembered: one may arrive, or the store be made, at any moment
        return V2_LAYOUT if holds_v2(self.root) else V3_LAYOUT

    def earlier_layout(self) -> bool:
        """Whether this store is laid out as ChartBook 0.5 laid one out: read as it is, and not written with data."""
        return not self._places().writes

    def check_writable(self) -> None:
        """Refuse to write data to, or remove anything from, a store laid out as ChartBook 0.5 laid one out.

        :raises EarlierLayoutError: Saying so, and which command moves it.
        :raises StoreError: For a folder with no ``store.json`` that is
            taken for such a store by what it holds (:func:`of_0_5`),
            saying what was found and the way out. Nothing moves that one:
            its ``store.json`` arrives, or what was found is removed.
        """
        if self._places().writes:
            return
        if self._layout is not None:
            raise EarlierLayoutError(self)
        found = of_0_5(self.root)
        if not found:
            return  # removed since it was asked a moment ago: the way out, taken
        named = " and ".join(f"{name}/" for name in found)
        holds = " and ".join(
            f"a {name}/ folder with {'snapshots or objects' if name == PIPELINES_DIR else 'notes'} in it" for name in found
        )
        raise StoreError(
            f"The store at {self} has no store.json, and holds {holds}: what a store of ChartBook 0.5 holds, whose "
            f"store.json may not have arrived yet (a sync that has not finished). Until it has, the folder is read "
            f"as that store, and no data is written to it or removed from it. If it is no store of ChartBook 0.5 "
            f"any more, remove {named} from it and try again. If it is one whose store.json is lost for good, put "
            f"one back that holds {jsonfile.dumps({'schema': SCHEMA})}."
        )

    def roots_path(self) -> Path:
        """The folder of the store's notes."""
        return self.root / self._places().roots

    # The pipelines and their snapshots

    def pipelines_path(self) -> Path:
        """The folder of the pipelines' folders: ``snapshots/`` (``pipelines/`` in a store of 0.5)."""
        return self.root / self._places().pipelines

    def pipeline_path(self, pipeline: str) -> Path:
        """The folder of one pipeline's snapshots."""
        return self.pipelines_path() / pipeline_folder(pipeline)

    def increments_path(self) -> Optional[Path]:
        """The folder of the pipelines' folders for snapshots kept as increments; None in a layout that has none."""
        places = self._places()
        return self.root / places.increments if places.increments else None

    def _trees(self) -> list[Path]:
        """The folders that hold snapshots' folders: ``snapshots/``, and ``increments/`` where the layout has it. An increment's files are in both."""
        increments = self.increments_path()
        return [self.pipelines_path()] + ([increments] if increments is not None else [])

    def _in_a_tree(self, path: Path) -> bool:
        """Whether a path, followed through any link, is inside one of the folders that hold snapshots (:meth:`_trees`)."""
        real = Path(os.path.realpath(path))
        return any(real.is_relative_to(Path(os.path.realpath(tree))) for tree in self._trees())

    def records(self) -> list[KeptRecord]:
        """Every snapshot's record in the store, made by an owner or by a pin, complete or an increment, oldest folder first in each pipeline.

        A record whose pipeline is not its folder's, or whose commit is not
        its folder's, is one that cannot be read: a folder is named for
        people, and a record in another pipeline's folder is not that
        pipeline's, nor is it read as its own. An increment is a snapshot
        of its pipeline like any other, found here among them whichever
        folder it is in (:meth:`records_in`).
        """
        self._check_layout()
        if self._memo is not None and self._reading:
            return list(self._memo[1])
        names: set = set()
        for tree in self._trees():
            try:
                names.update(os.listdir(_any_length(tree)))
            except (FileNotFoundError, NotADirectoryError):
                continue
        found = []
        for name in sorted(names - {UNOWNED_DIR}):
            found.extend(self.records_in(self.pipelines_path() / name))
        # The index of what each record holds is made when first asked (:meth:`_memo_index`): listing asks none of it
        self._memo = (time.monotonic(), found, None)
        return list(found)

    def _memo_index(self) -> dict:
        """Every remembered record by each hash it names (:attr:`KeptRecord.named`), made once from :meth:`records`' memo.

        By what each names, which its first reading gives: where a record
        keeps each file is read only for the records that name the asset asked.
        """
        when, found, index = self._memo
        if index is None:
            index = _by_named(found)
            self._memo = (when, found, index)
        return index

    def records_in(self, pipeline_path: Path) -> list[KeptRecord]:
        """The records of one pipeline, by its folder under ``snapshots/``, read as they are now: its complete snapshots and its increments, in the order of their folders' names.

        The same snapshot (pipeline, commit and time, in a folder of the
        same name) is never in both folders. Where a store has both, the
        complete one is the snapshot, and the other is not listed: ``store
        verify`` names it (:meth:`doubled_in`). Two snapshots made at one
        instant are two: the second has the next second's name, in
        whichever folder it is kept, and both are listed.
        """
        return self._records_and_doubled(pipeline_path)[0]

    def doubled_in(self, pipeline_path: Path) -> list[KeptRecord]:
        """The increments of one pipeline that are of a snapshot the pipeline also has complete, and so are not read."""
        return self._records_and_doubled(pipeline_path)[1]

    def _records_and_doubled(self, pipeline_path: Path) -> tuple[list, list]:
        complete = self._records_in_folder(pipeline_path)
        increments = self.increments_path()
        beside = self._records_in_folder(increments / pipeline_path.name) if increments is not None and pipeline_path.parent == self.pipelines_path() else []

        def moment(record: KeptRecord) -> tuple:
            # With its folder's name: a second snapshot made at the very instant of another is not that one kept twice
            return (record.pipeline, record.commit, record.made_at, record.folder.name)

        moments = {moment(record) for record in complete if record.readable}
        doubled = [record for record in beside if record.readable and moment(record) in moments]
        kept = complete + [record for record in beside if not any(record is other for other in doubled)]
        return sorted(kept, key=lambda record: record.folder.name), doubled

    def _records_in_folder(self, pipeline_path: Path) -> list[KeptRecord]:
        """The records in one folder of snapshots' folders, as they are now."""
        name = pipeline_path.name
        try:
            names = sorted(os.listdir(_any_length(pipeline_path)))
        except (FileNotFoundError, NotADirectoryError):
            self._passed_over.pop(pipeline_path, None)
            return []
        snapshots = [n for n in names if is_snapshot_folder(n)]
        # In a pipeline's folder of a sync's second name nothing is read, whatever has its record there
        elsewhere = name != _own_pipeline_name(name)
        passed_over = self._passed_over[pipeline_path] = [n for n in names if _own_name(n) and (elsewhere or n not in snapshots)]
        found = []
        for snapshot_name in snapshots:
            path = pipeline_path / snapshot_name / OWN_DIR / RECORD_FILE
            if not _is_there(path):  # a record past Windows' limit is there, not being made
                if not elsewhere:
                    passed_over.append(snapshot_name)
                continue  # being made, or cleared
            kept = read_kept_record(path)
            if kept.readable and (pipeline_folder(kept.pipeline) != name or not snapshot_name.endswith("_" + kept.commit[:12])):
                # In another pipeline's folder, or another commit's: not read, and said so where it is met
                kept = KeptRecord(path, readable=False, stamp=kept.stamp)
            found.append(kept)
        return found

    def waiting(self, pipeline: str, wanted: Callable[[str], bool] = lambda name: True) -> list[WaitingSnapshot]:
        """The snapshots of a pipeline that have files here and are not read (:class:`WaitingSnapshot`), newest first, by a list of its folders as they are now.

        :param wanted: Asked of the name of a snapshot's folder.
        """
        return self.waiting_among(snapshot_folders(self.root, [tree.name for tree in self._trees()], pipeline_folder(pipeline), wanted))

    def awaiting(self, made_now: bool = False) -> list[WaitingSnapshot]:
        """Those of every pipeline, but, without *made_now*, for one being made now, which is no snapshot yet: for ``store verify``, ``store ls`` and a catalog.

        Told by what the last reading of the records (:meth:`records`) passed
        over: no folder is listed again.
        """
        return [one for one in self.waiting_among([
            (place / name, place.parent / _own_pipeline_name(place.name) / _own_name(name))
            for place, names in self._passed_over.items() for name in names
        ]) if made_now or not one.made_now]

    def waiting_among(self, folders: Iterable[tuple[Path, Path]]) -> list[WaitingSnapshot]:
        """Of folders of snapshots, each with the path a store keeps its snapshot at (:func:`snapshot_folders`), the snapshots that have files and are not read."""
        if self.increments_path() is None:
            return []  # in a store of 0.5 a folder with no record may hold, for good, files that a later record names
        of_each: dict = {}
        for folder, own in folders:
            of_each.setdefault(own, []).append(folder)
        trees, found = self._trees(), []
        for own, places in of_each.items():
            # Its own place first: nearly every one has its record there, and nothing more is asked of it
            if any(_is_there(tree / own.parent.name / own.name / OWN_DIR / RECORD_FILE) for tree in sorted(trees, key=lambda tree: tree != own.parent.parent)):
                continue
            if any(_was_cleared(place) for place in places):
                continue
            holding = tuple(sorted((place for place in places if _holds_files(place)), key=lambda place: (place != own, str(place))))
            if holding:
                found.append(WaitingSnapshot(own, holding))
        if not found:
            return []
        # A note is let go with the record written, and counts for a day. One that outlives its snapshot, or that a sync
        # brings late or clears late, costs no data: gc leaves the folder, a restore stops, and `--update` moves a new pin
        stopped: set = set()
        try:
            noted, _ = self._notes(stopped)
        except OSError:
            noted = set()  # who may only read the store need not see what is being written there: a gc stops at it (sweep)
        found = [
            dataclasses.replace(
                one, made_now=any(str(place) in noted for place in one.folders),
                # Its own folder alone, and with no record under any name: a sync never brought it
                stopped=str(one.own) in stopped and one.folders == (one.own,) and str(one.own) not in noted,
            )
            for one in found
        ]
        return sorted(found, key=lambda one: (one.own.name, str(one.own)), reverse=True)

    def until_it_is_read(self, one: WaitingSnapshot) -> str:
        """What to do about one of :meth:`waiting`, with no full stop at the end. Never to remove a folder: it may be all there is of a snapshot."""
        if one.unlisted:
            return "If its permissions keep you out, ask the store's owner"
        if one.renamed:
            return f"If a sync is still at work, wait for it to finish; if not, move what is in {' and '.join(map(str, one.renamed))} into {one.own}, and replace no file that is there already"
        if one.record_renamed:
            return f"If a sync is still at work, wait for it to finish; if not, give {one.own / OWN_DIR / one.record_renamed} its name back, {RECORD_FILE}"
        building = {record.builds_on for record in self.records_in(self.pipelines_path() / one.own.parent.name) if record.readable}
        if one.own.name in building or any(one.own.name == _base_noted_in(other.folder) for other in self.waiting_beside(one)):
            return "If a sync is still bringing its record, wait for that to finish. Leave the folder where it is: other snapshots keep files in it"
        if one.stopped and not one.recorded:
            return "The store's owner clears it with `chartbook store gc`, a day after its last change"
        said = "Wait for that to finish" if one.made_now else "If a sync is still bringing it, wait for that to finish"
        return f"{said}; if making it was stopped, the store's owner clears it with `chartbook store gc`, a day after its last change"

    def waiting_beside(self, one: WaitingSnapshot) -> list[WaitingSnapshot]:
        """The other snapshots of its pipeline that are not read."""
        folders = snapshot_folders(self.root, [tree.name for tree in self._trees()], one.own.parent.name)
        return [other for other in self.waiting_among(folders) if other.own != one.own]

    def held_for(self) -> dict[str, WaitingSnapshot]:
        """For each pipeline that ``store gc`` is to leave as it is, by the name of its folder: a snapshot not read that it is left for.

        Only its record says for sure which complete snapshot it builds on.
        One that has its record under a name of a sync's has all its files,
        most likely, and is held for however old it is; any other until it
        is a leftover (:attr:`WaitingSnapshot.left`).
        """
        self.records()  # what it passes over is what `awaiting` tells these by
        return {one.own.parent.name: one for one in self.awaiting(made_now=True) if one.made_now or one.recorded or not one.left}

    def _forget(self) -> None:
        """Read the records again next time: this process has just written or removed one."""
        self._memo = None
        self._pipeline_memo.clear()

    @contextlib.contextmanager
    def reading(self):
        """Go by the records as they were first read, until the block ends, but for what this store writes meanwhile.

        For what asks the store many times over at once, ``store gc``'s plan:
        outside such a block every question reads the records as they are.
        """
        if not self._reading:
            self._memo = None  # what was read before the block may be old by now
            self._pipeline_memo.clear()
        self._reading += 1
        try:
            yield self
        finally:
            self._reading -= 1
            if not self._reading:
                self._memo = None
                self._pipeline_memo.clear()

    def _held(self, content_hash: str, pipeline: Optional[str] = None) -> list[KeptAsset]:
        """Every record's hold of an asset, newest first; with *pipeline*, that pipeline's own records' alone.

        An asset of a pipeline is found in that pipeline's own snapshots
        and nowhere else, whatever bytes another pipeline holds: so a read
        is handed a copy ``store gc`` keeps for it, and gc keeps the copy a
        read is handed.
        """
        if self._memo is not None and self._reading:
            naming = self._memo_index().get(content_hash, ())
        elif pipeline is not None:
            self._check_layout()
            folder_name = pipeline_folder(pipeline)
            index = self._pipeline_memo.get(folder_name) if self._reading else None
            if index is None:
                index = _by_named(self.records_in(self.pipelines_path() / folder_name))
                if self._reading:
                    self._pipeline_memo[folder_name] = index
            naming = index.get(content_hash, ())
        else:
            self.records()
            naming = self._memo_index().get(content_hash, ()) if self._memo is not None else ()
        held = [
            asset for record in naming if pipeline is None or record.pipeline == pipeline
            for asset in record.assets_of(content_hash)
        ]
        held.sort(key=lambda asset: (asset.record.made_at, asset.record.folder.name), reverse=True)
        return held

    def unowned_path(self, content_hash: str) -> Path:
        """Where an object no pipeline owns is, or would be: ``_chartbook/unowned/<hex>`` (``pipelines/+unowned/<hex>`` in a store of 0.5).

        :raises ValueError: If *content_hash* is not a content hash.
        """
        _, digest = _split_hash(content_hash)
        return self.root / self._places().unowned / digest

    def object_path(self, content_hash: str) -> Path:
        """Where an object no pipeline owns is, or would be (:meth:`unowned_path`)."""
        return self.unowned_path(content_hash)

    def snapshot_commits(self) -> set[str]:
        return {record.commit for record in self.records() if record.readable and record.made_by == "snapshot"}

    def snapshot_commit_prefixes(self) -> set[str]:
        return {
            record.folder.name.rpartition("_")[2] for record in self.records()
            if not record.readable or record.made_by == "snapshot"
        }

    def snapshot_files(self, commit: str, name: str) -> list[Path]:
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        return self._snapshot_files(commit, lambda own: own == name)

    def snapshot_files_in_any_case(self, commit: str, name: str) -> list[Path]:
        # The hash that some names end in is of the name as it is written
        wanted = name.partition("~")[0].casefold()
        return self._snapshot_files(commit, lambda own: own == name or own.partition("~")[0].casefold() == wanted)

    def _snapshot_files(self, commit: str, named: Callable[[str], bool]) -> list[Path]:
        from chartbook.snapshot import record_name

        return sorted(
            record.path for record in self._records_at(commit)
            if record.folder.name.endswith("_" + commit[:12])
            and (not record.readable or (record.made_by == "snapshot" and record.commit == commit and named(record_name(record.subdirectory))))
        )

    def _records_at(self, commit: str) -> list[KeptRecord]:
        """The records of each pipeline that has a snapshot of a commit: by the names of the snapshots' folders, which end in it.

        ``store gc`` asks after each snapshot it clears. Read whole each
        time, a store of a thousand snapshots was looked at a million times.
        """
        if self._memo is not None and self._reading:
            return self.records()
        self._check_layout()
        holding: set = set()
        for tree in self._trees():
            try:
                names = os.listdir(_any_length(tree))
            except (FileNotFoundError, NotADirectoryError):
                continue
            for name in names:
                try:
                    folders = os.listdir(_any_length(tree / name))
                except (FileNotFoundError, NotADirectoryError):
                    continue
                if name != UNOWNED_DIR and any(
                    folder.endswith("_" + commit[:12]) and _is_there(tree / name / folder / OWN_DIR / RECORD_FILE) for folder in folders
                ):
                    holding.add(name)
        return [record for name in sorted(holding) for record in self.records_in(self.pipelines_path() / name)]

    def all_snapshot_files(self) -> list[Path]:
        return sorted(record.path for record in self.records() if not record.readable or record.made_by == "snapshot")

    def pinned_snapshot_files(self) -> list[Path]:
        return sorted(record.path for record in self.records() if record.readable and record.made_by == "pin")

    def begin(
        self, pipeline: str, commit: str, made_at: str, base: Optional[Union[str, Path]] = None, made_by: str = "snapshot",
        builds_on: Optional[str] = None, undecided: bool = False,
    ) -> "PendingSnapshot":
        """Begin a snapshot (:meth:`Store.begin`); with *builds_on*, the folder name of a complete snapshot of the pipeline here, one kept as an increment on it.

        A copy of a pipeline from another store passes *builds_on*, so that
        it keeps its form (``store move``, ``store import``, ``store
        export``). A copy carries no count of what the increments on that
        snapshot have added up to: the count is of what snapshots made in
        this store copied, and the next one made here counts from what this
        store's own increments carry (:func:`chartbook.snapshot.to_be_kept`).

        :param undecided: Begin one whose kind is said once every file of
            it has been put, and before it is written: an increment
            (:meth:`_FolderPending.keep_as_increment`), or, with nothing
            said, complete. Which it is depends on the sizes of all its
            files (:func:`chartbook.snapshot.to_be_kept`), so no folder is
            claimed for it until its record is written: a file the store
            lacks is written aside meanwhile, once, and moved in then. For
            a snapshot its pipeline's owner makes (``chartbook snapshot``).
        """
        self._check_layout(create=True)
        self.check_writable()
        self._forget()
        return _FolderPending(self, pipeline, commit, made_at, base, made_by, builds_on, undecided)

    def remove_snapshot(self, path: Path) -> bool:
        """Clear one snapshot: its record goes, and ``_chartbook/CLEARED.txt`` says so until its folder has gone.

        Its files go with the :meth:`tidy` that follows, as ``store gc``
        and ``store move`` call it: every file of its folder that no other
        snapshot's record names, which is all of them where each snapshot
        is complete, and the folder with them. A folder left with
        ``CLEARED.txt`` in it is one whose removal was cut short, or one a
        snapshot being made is copying a file from, which the next
        :meth:`tidy` takes; or one in which a snapshot laid out as
        ChartBook 0.5 laid them out, copied into this store by hand, keeps
        a file, which stays for as long as that snapshot does.

        :raises EarlierLayoutError: In a store laid out as ChartBook 0.5
            laid one out, from which nothing is removed.
        :raises StoreError: If it could not be removed, naming it and what
            to do (see :meth:`delete`).
        """
        self.check_writable()
        path = Path(path)
        on_disk = Path(_any_length(path))
        if not on_disk.is_file():
            return False
        folder = path.parent.parent
        self._forget()
        places = self._places()
        if folder.is_symlink() or folder.parent.is_symlink() or not self._in_a_tree(path):
            raise StoreError(
                f"The snapshot record {self._shown(path)} is in a folder that is a link to another place: it is not "
                f"cleared from this store. Clear it where its folder is."
            )
        kept = read_kept_record(path)
        try:
            self._discard(on_disk)  # read-only, as the store keeps its files: Windows removes no such file as it is
        except OSError as error:
            if self._gone_meanwhile(on_disk):
                return False  # gone meanwhile: another `store gc`, in another terminal or on another machine, took it
            raise StoreError(
                f"Cannot remove the snapshot record {self._shown(path)}: {error.strerror or error}. "
                f"{self._not_this_users_remedy()}"
            ) from None
        _forget_record(path)
        _found_whole.difference_update({
            seen for seen in _found_whole
            if seen[0] == str(self.root) and (not kept.readable or seen[1] in kept.named)
        })
        cleared = (
            f"Cleared by `chartbook store gc` on {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC.\n"
            f"{places.cleared}"
        )
        try:
            _write_cleared(on_disk.parent / CLEARED_FILE, cleared)
        except OSError:
            pass
        except KeyboardInterrupt:
            # With neither a record nor this note the folder passes for a snapshot being made, which nothing clears
            with contextlib.suppress(OSError):
                _write_cleared(on_disk.parent / CLEARED_FILE, cleared)
            raise
        if kept.readable and kept.made_by == "snapshot":
            from chartbook.snapshot import record_name

            name = record_name(kept.subdirectory)
            if not self.snapshot_files(kept.commit, name):
                # The last of this pipeline at this commit: its note of origins goes too
                try:
                    self._discard(self.origins_file(kept.commit, name))
                    self.origins_file(kept.commit, name).parent.rmdir()
                except OSError:
                    pass
        return True

    def _notes(self, stopped: Optional[set] = None) -> tuple[set, set]:
        """What the notes of snapshots being made keep, while each is younger than :data:`PENDING_FOLDER_SECONDS`: the folders they name, their own and those of the earlier snapshots they take files from, and the files they name one by one.

        A note whose name says that a process of this machine wrote it, which
        is gone (:func:`_note_of_the_dead`), keeps nothing: the snapshot it
        was of was stopped, by a kill or the power, and will never have its
        record.

        :param stopped: A set that the folders such a note names are added to.
        :raises OSError: If the folder of the notes is there and cannot be
            listed: what they keep is then in doubt, and nothing may go.
        """
        folders: set = set()
        files: set = set()
        tmp = self.root / self._places().tmp
        now = time.time()
        try:
            names = [name for name in os.listdir(_any_length(tmp)) if name.endswith(PENDING_SUFFIX)]
        except (FileNotFoundError, NotADirectoryError):
            names = []
        for note in (tmp / name for name in names):
            try:
                if now - note.stat().st_mtime > PENDING_FOLDER_SECONDS:
                    continue
                dead = _note_of_the_dead(note.name)
                # A last line cut in the middle of a letter is of no use, and the ones before it are
                for line in jsonfile.read_text(note, errors="replace").splitlines():
                    if line.startswith(FOLDER_MARK):
                        (folders if not dead else stopped if stopped is not None else set()).add(str(self.root / line[len(FOLDER_MARK):]))
                    elif line and not dead:
                        files.add(str(self.root / line))
            except FileNotFoundError:
                continue  # its snapshot is made, or let go
        return folders, files

    def sweep(
        self,
        pipeline_path: Path,
        older_than: float = PENDING_SECONDS,
        only: Optional[str] = None,
        keep: Iterable[str] = (),
        dry_run: bool = False,
    ) -> tuple[list[tuple[Path, int]], list[tuple[Path, str]]]:
        """Remove what no snapshot of a pipeline uses from its folder.

        A file is used when a record in the pipeline's folder names it,
        followed by this machine or not, or a snapshot being made has noted
        it (for :data:`PENDING_SECONDS`), or it is one of *keep* (names in the
        store). Files are told apart by what the disk says they are, not by
        how their names are written, so a name a sync wrote in another of
        Unicode's forms, or another letter case, is the file its record
        names. What is not used goes:

        - from a snapshot's folder that has no record, one begun and never
          written, once nothing in it has changed for
          :data:`PENDING_FOLDER_SECONDS`, no snapshot being made has noted
          it, and none on its way may need it (:meth:`held_for`); at once if
          ``store gc`` cleared it;
        - from one that has a record, once the file is *older_than* that
          many seconds: a sync service's copy (``snapshot (1).json``,
          ``part-0 (1).parquet``), which no reader reads.

        Nothing is removed from a pipeline's folder while one of its records
        cannot be read, or names files this machine cannot follow. Nothing
        is removed from a snapshot's folder that a snapshot being made has
        noted, whatever has become of its record: the folder of the one
        being made, and that of each earlier one it takes files from
        (:meth:`_FolderPending._note_folder_of`). The notes
        are read again just before anything goes, for a snapshot that began
        meanwhile. Each file is removed by itself, and a folder left empty goes.

        :param only: The one snapshot's folder to look in; every one by default.
        :param dry_run: Say what would be removed, and remove nothing.
        :returns: What was removed (or would be), each with its size; and what
            could not be, each with why.
        :raises EarlierLayoutError: In a store laid out as ChartBook 0.5
            laid one out, from which nothing is removed.
        """
        self.check_writable()
        if pipeline_path.is_symlink():
            return [], []  # another place's snapshots, shared by a link: cleared there
        if pipeline_path.name != _own_pipeline_name(pipeline_path.name):
            return [], []  # under a sync's second name: nothing in it is read, and it may be all there is of a snapshot
        # The notes first, then the records as they are now: a snapshot that is written between the
        # two is in the records, and one that is still being made is in the notes
        folders, noted = self._notes()
        self._forget()
        # With the pipeline's increments, where this is its folder of complete snapshots: each keeps files in one of them
        # An increment by the folder it is in: one whose record cannot be read says nothing of what it is
        increments = self.increments_path()
        # This pipeline's alone: `store gc` sweeps each pipeline, and would read every other's again for each
        here = [
            record for record in self.records_in(self.pipelines_path() / pipeline_path.name)
            if record.path.parent.parent.parent == pipeline_path
            or (record.path.parent.parent.parent.parent == increments and pipeline_path == self.pipelines_path() / record.path.parent.parent.parent.name)
        ]
        # And the increments of a snapshot the pipeline also has complete, which are not read: their files count as used,
        # and nothing of them is removed. If the complete one has a hole, such a folder may hold the last copy
        here += self.doubled_in(self.pipelines_path() / pipeline_path.name)
        doubt = next((record for record in here if not record.readable or not record.whole), None)
        if doubt is not None:
            import warnings

            warnings.warn(
                f"Nothing in {self._shown(pipeline_path)} is removed: its record {self._shown(doubt.path)} cannot be "
                f"read, or names files this machine does not follow (a sync that has not finished, or names another "
                f"system takes and this one does not). `chartbook store verify` says more.",
                stacklevel=2,
            )
            return [], []
        used = {path for record in here for path in record.mentioned}
        used |= noted | {str(self.root / name) for name in keep}
        used_ids = {identity for identity in map(_identity, used) if identity is not None}
        read = {str(record.path) for record in here}
        # As a disk that tells neither letter case nor Unicode's two forms apart reads them: another
        # machine syncing this store may have one, where these names are the same file
        used_folded = {_folded(path) for path in used}
        now = time.time()
        found: list = []
        held: Optional[bool] = None  # whether one on its way may need a folder with no record: asked where there is one
        try:
            names = sorted(os.listdir(_any_length(pipeline_path)))
        except (FileNotFoundError, NotADirectoryError):
            return [], []
        for name in names:
            folder = pipeline_path / name
            if (only is not None and name != only) or not is_snapshot_folder(name):
                continue
            if not folder.is_dir() or folder.is_symlink():
                continue
            recorded = _is_there(folder / OWN_DIR / RECORD_FILE)
            if recorded and str(folder / OWN_DIR / RECORD_FILE) not in read:
                continue  # its record came after the records were read (a sync's): what it names is not known
            cleared = os.path.isfile(_any_length(folder / OWN_DIR / CLEARED_FILE))
            if not recorded and not cleared:
                if held is None:
                    held = pipeline_path.name in self.held_for()
                if (older_than and held) or str(folder) in folders or (older_than and now - _newest_in(folder) < PENDING_FOLDER_SECONDS):
                    continue  # a snapshot being made, most likely
            # Everything ChartBook writes in a snapshot's _chartbook/. An increment's line for a person is its own while
            # the folder has a record, and goes with the folder once it has none
            own = {folder / OWN_DIR / RECORD_FILE, folder / OWN_DIR / CLEARED_FILE}
            if recorded:
                own.add(folder / OWN_DIR / INCREMENT_FILE)
            for directory, _, files in os.walk(folder):
                for file_name in files:
                    file = Path(directory) / file_name
                    if file in own or str(file) in used or _identity(file) in used_ids or _folded(str(file)) in used_folded:
                        continue
                    try:
                        seen = os.lstat(_any_length(file))
                    except OSError:
                        continue
                    if recorded and older_than and now - max(seen.st_mtime, seen.st_ctime) < older_than:
                        continue  # beside a snapshot's files: a copy of a sync's, an hour on
                    found.append((file, seen.st_size, folder))
        # A snapshot that began meanwhile may have noted one of these: the notes once more
        folders, noted = self._notes()
        noted_ids = {identity for identity in map(_identity, noted) if identity is not None}
        found = [
            (file, size, folder) for file, size, folder in found
            if str(folder) not in folders and str(file) not in noted and _identity(file) not in noted_ids
        ]
        if dry_run:
            return [(file, size) for file, size, _ in found], []
        removed: list = []
        failed: list = []
        for file, size, _ in found:
            try:
                self._discard(Path(_any_length(file)))
            except OSError as error:
                if os.path.lexists(_any_length(file)):
                    failed.append((file, error.strerror or str(error)))
                continue
            removed.append((file, size))
        # Folders this emptied, whose times say only that: not a snapshot's just made
        emptied = {str(file.parent) for file, _ in removed}
        for name in names:
            folder = pipeline_path / name
            if (only is not None and name != only) or not is_snapshot_folder(name) or not folder.is_dir() or folder.is_symlink() or str(folder) in folders:
                continue
            cleared = folder / OWN_DIR / CLEARED_FILE
            has_cleared = os.path.isfile(_any_length(cleared))
            has_record = _is_there(folder / OWN_DIR / RECORD_FILE)
            if not has_record and not has_cleared and older_than and now - _newest_in(folder) < PENDING_FOLDER_SECONDS:
                continue  # an unrecorded, uncleared snapshot folder still within its pending window
            if has_cleared and not has_record and not any(
                Path(directory) / file_name != cleared for directory, _, files in os.walk(folder) for file_name in files
            ):
                try:
                    if self._trash is not None and self._trash.moved_record_of(folder):
                        _remove_file(Path(_any_length(cleared)))  # this run wrote it, as it moved the record: no part of the store before
                    else:
                        self._discard(Path(_any_length(cleared)))
                    emptied.add(str(cleared.parent))
                except OSError:
                    pass
            for directory, _, _ in sorted(os.walk(folder), key=lambda walked: -len(walked[0])):
                try:
                    if directory not in emptied and older_than and now - os.stat(_any_length(directory)).st_mtime < older_than:
                        continue  # made just now: a snapshot about to write into it
                    os.rmdir(_any_length(directory))
                    emptied.add(os.path.dirname(directory))
                except OSError:
                    pass
        if not dry_run and not any(
            is_snapshot_folder(name) and _is_there(pipeline_path / name / OWN_DIR / RECORD_FILE)
            for name in (os.listdir(_any_length(pipeline_path)) if pipeline_path.is_dir() else [])
        ):
            # The last snapshot gone, the note for a person who finds the folder goes with it
            note = pipeline_path / README_FILE
            try:
                if note.is_file() and not note.is_symlink():
                    self._discard(note)
            except OSError:
                pass
        try:
            if not older_than or now - os.stat(pipeline_path).st_mtime >= older_than:
                pipeline_path.rmdir()
        except OSError:
            pass
        self._forget()
        return removed, failed

    def note_origin(self, commit: str, name: str, top: str) -> None:
        """Note a repository folder that a pipeline's snapshots at a commit were made from (:meth:`Store.note_origin`).

        :raises EarlierLayoutError: In a store laid out as ChartBook 0.5
            laid one out, where no snapshot is made: nothing is noted there.
        """
        self.check_writable()
        self._refuse_where_seen()
        note = self.origins_file(commit, name)
        _check_length(note)
        note.parent.mkdir(parents=True, exist_ok=True)
        try:
            known = jsonfile.read_text(note, errors="replace").splitlines()
        except FileNotFoundError:
            known = []
        if top not in known:
            with open(note, "a", encoding="utf-8", newline="\n") as f:
                f.write(top + "\n")

    def origins(self, commit: str, name: str) -> list[str]:
        try:
            return [line for line in jsonfile.read_text(self.origins_file(commit, name), errors="replace").splitlines() if line]
        except FileNotFoundError:
            return []

    def origins_file(self, commit: str, name: str) -> Path:
        """Where the store notes the repository folders a pipeline's snapshots at a commit were made from."""
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        return self.root / self._places().origins / commit / f"{name}.txt"

    # Assets, by their hash

    def has(self, content_hash: str, pipeline: Optional[str] = None) -> bool:
        """Whether the store holds an asset with this hash: a snapshot's record says where, or no pipeline owns it.

        :param pipeline: The pipeline it is of: only that pipeline's own
            snapshots are asked (:meth:`_held`), and the objects no
            pipeline owns.
        :raises StoreError: If the store has a layout this version does not
            read, as :meth:`get` does: what it holds cannot be said.
        """
        self._check_layout()
        # As an object of ChartBook 0.2 was there once its folder was: an
        # asset is once any of its files is, and one with only some of them
        # is not whole yet (:meth:`incomplete`), a sync to wait for. One none
        # of whose files is there is not in the store, as an object whose
        # folder had not come yet was not, and the message says a sync may
        # explain it
        held = self._held(content_hash, pipeline)
        return any(
            _exists(_on_disk_where_kept(file, asset.record.folder.parent))
            for asset in held for file in asset.files
        ) or (
            # False, and no error, where that folder may not be opened: the snapshots of the store can still be read,
            # and an error here has the whole store passed over (:meth:`chartbook.multi_store.Stores._holding`)
            os.path.isdir(self.unowned_path(content_hash))
        )

    def files(
        self, content_hash: str, pipeline: Optional[str] = None, name: Optional[str] = None,
        snapshot: Optional[tuple[Optional[str], Optional[str]]] = None,
    ) -> KeptFiles:
        """The asset with this hash as its files, each where the store keeps it (:meth:`Store.files`).

        In a store of 0.5, a file of a later snapshot that an earlier one
        keeps is read in the earlier one's folder: nothing is copied or
        gathered. They are there to be read, not written.

        :param pipeline: The pipeline the asset is of: it is read from that
            pipeline's own snapshots alone.
        :param name: For an asset that is one file, the name it is read by:
            the same bytes may be two assets', each under its own name, and
            kept once.
        :param snapshot: The snapshot it is read from, as ``(commit, made
            at)``: that one's own copy is handed out where it is in the
            store and holds the asset whole; where the entry names a commit
            and no time (``(commit, None)``), the newest of that commit that
            does. Otherwise, and with None, the newest that does, which is
            the one ``store gc`` keeps.
        :raises ObjectNotFoundError: If the store has no such asset.
        :raises StoreError: If a file of it is missing, not synced yet, or
            leads out of the store: a store a team shares holds what anyone
            put there, and a reader must not be handed a file of its own.
        """
        self._check_layout()
        held = _of_shape(self._held(content_hash, pipeline), single=bool(name))
        if snapshot is not None and snapshot[0]:
            # Every snapshot has its own copy. The one the read names first (of an entry that names a
            # commit and no time, the newest of that commit); then the newest, as they are ordered
            commit, made_at = snapshot
            held.sort(key=lambda asset: not (
                asset.record.commit == commit and (made_at is None or asset.record.made_at == made_at)
            ))
        if name:
            # The one under that name first; another's bytes under that name else
            held.sort(key=lambda asset: not (asset.single and asset.files[0].relative == name))
            held = [
                asset if not asset.single or asset.files[0].relative == name
                else dataclasses.replace(asset, files=(dataclasses.replace(asset.files[0], relative=name),))
                for asset in held
            ]
        missing = None
        places = self._places()
        checked: dict = {}
        for asset in held:
            # A link first, there or not: what it leads to is never read, nor taken for a sync to wait for
            for file in asset.files:
                location = _on_disk_where_kept(file, asset.record.folder.parent)
                tree = next((tree for tree in self._trees() if location.is_relative_to(tree)), self.root / places.pipelines)
                if _is_or_under_a_link(location, tree, checked) or not self._in_a_tree(location):
                    raise StoreError(
                        f"The file {file.path} of {content_hash} in the store at {self} is a link, or leads out of the "
                        f"store, or is under a link; it is not read. `chartbook store verify` checks a store."
                    )
            for file in asset.files:
                _check_length(_on_disk_where_kept(file, asset.record.folder.parent))  # written by a machine that takes longer paths than this one
            missing = _unsynced_file(asset)
            if missing is not None:
                continue  # the one `incomplete` judges whole is the one read
            return handed(asset)
        if missing is not None and not looking.is_dir(self.unowned_path(content_hash)):
            raise StoreError(
                f"The store at {self} {missing} of {content_hash}, though a snapshot's record names it: it is not "
                f"fully synced yet, most likely. Wait for the sync to finish, and run this again (if it stays so, "
                f"`chartbook store verify` says more)."
            )
        path = self.unowned_path(content_hash)
        if not looking.is_dir(path):
            raise ObjectNotFoundError(f"The store at {self} has no object {content_hash}.")
        unowned = Path(os.path.realpath(self.root / places.unowned))
        if path.is_symlink() or not Path(os.path.realpath(path)).is_relative_to(unowned):
            raise StoreError(
                f"The object {content_hash} in the store at {self} is a link, or leads out of "
                f"the store; it is not read. `chartbook store verify` checks a store."
            )
        return unowned_files(content_hash, path, name)

    def put(self, path: Union[str, Path], links: Iterable[str] = LINKS) -> StoredObject:
        """Store what a declared ``path`` names as an object no pipeline owns, and return its hash.

        What a snapshot holds is put by :meth:`begin` instead, into the
        pipeline's folder. An object put here is in
        ``_chartbook/unowned/<hex>/``, its files under their own names, until
        ``store gc`` finds nothing names it.

        *path* is a file, a directory, or a glob, as in a manifest. It is
        left exactly where it is. The object is made beside it, by the
        first of *links* that the disk allows, and then hashed, so the name
        an object gets is the hash of what the store actually holds.

        Storing the same content twice makes one object. Storing a file
        whose bytes are already there under another name adds the name.

        :param path: An absolute path, which may contain glob characters.
        :param links: The kinds of link to try, in order; see :data:`LINKS`.
            Pass ``("reflink", "copy")`` for an object that must not change
            when the original does. If the store already holds this content
            as a link to a file outside it, the object is then replaced by
            one that is the store's own.
        :returns: The stored object.
        :raises FileNotFoundError: If nothing is at *path*.
        :raises EarlierLayoutError: In a store laid out as ChartBook 0.5
            laid one out, into which no object is put.
        :raises StoreError: If no kind of link works, or the store's layout
            is one this version does not know.
        :raises ValueError: If *links* names an unknown kind.
        """
        links = tuple(links)
        unknown = [kind for kind in links if kind not in LINKS]
        if unknown or not links:
            raise ValueError(
                f"Unknown link {'kind' if len(unknown) == 1 else 'kinds'} {unknown}. The kinds are: {', '.join(LINKS)}."
            )
        found = hashing.find_files(path)
        if found is None or not found.files:
            raise FileNotFoundError(f"Nothing at {path} to put in the store.")

        self._check_layout(create=True)
        self.check_writable()
        # The longest it could be, before anything is written: under its hash, its own names
        root_of_files = os.path.abspath(found.root)
        for file in found.files:
            relative = os.path.relpath(os.path.abspath(file), root_of_files)
            _check_length(self.unowned_path(hashing.format_hash("0" * 64)) / (
                declared_name(relative) or relative if found.single else relative
            ))
        staging = self.root / self._places().tmp / uuid.uuid4().hex[:12]
        staging.mkdir(parents=True)
        try:
            used = set()
            root = os.path.abspath(found.root)
            for file in found.files:
                relative = os.path.relpath(os.path.abspath(file), root)
                if found.single:
                    # Under the one name every system reads it by (declared_name)
                    relative = declared_name(relative) or relative
                destination = staging / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                # The real file, so the store never holds a link to a link
                used.add(_link(os.path.realpath(file), str(destination), links))

            if found.single:
                content = hashing.hash_file(staging / (declared_name(found.files[0].name) or found.files[0].name))
            else:
                content = hashing.hash_directory(staging)
            final = self.unowned_path(content.content_hash)
            for file in hashing.directory_files(staging):
                _check_length(final / file.relative_to(staging))
            created = self._move_into_place(
                staging,
                final,
                single=found.single,
                frozen=set(links) <= FROZEN_LINKS,
            )
        finally:
            if staging.exists():
                _remove_tree(staging)

        return StoredObject(
            content_hash=content.content_hash,
            size_bytes=content.size_bytes,
            path=final,
            files=tuple(
                sorted(
                    file.relative_to(final).as_posix()
                    for file in hashing.directory_files(final)
                )
            ),
            links=tuple(kind for kind in LINKS if kind in used) if created else (),
            created=created,
            entries=content.files,
        )

    def _refuse_where_seen(self) -> None:
        """Refuse to make the store's folder where it is missing and this machine has seen a store there: its drive is not mounted, and a store made now would be a new one at that path, which hides from every other command that the store is away.

        :raises StoreUnreachableError: Saying so, and to mount it or make the
            folder (:func:`chartbook.multi_store.seen_and_missing_said`).
        """
        from chartbook.multi_store import seen_and_missing, seen_and_missing_said

        if seen_and_missing(self):
            raise StoreUnreachableError(seen_and_missing_said(getattr(self, "catalog_name", None), self))

    def is_made(self) -> bool:
        """Whether there is a store in the folder, all of it come or not."""
        return marker_there(self.root) or self.has_no_marker_yet()

    def has_no_marker_yet(self) -> bool:
        """Whether the folder holds some of what a store of this layout does, and no ``store.json``: a sync is bringing it, or it was removed."""
        if marker_there(self.root):
            return False
        for tree in (V3_LAYOUT.pipelines, INCREMENTS_DIR):
            # The folder of a pipeline comes before what is in it: `acme+rates`, which no folder of another make is named as
            with contextlib.suppress(OSError):
                if any("+" in entry.name.strip("+") and entry.is_dir() for entry in os.scandir(_any_length(self.root / tree))):
                    return True
        return (
            any(_snapshot_folder_in(self.root, V3_LAYOUT, tree) is not None for tree in (None, INCREMENTS_DIR))
            or next(_files_in(self.root / OWN_DIR), None) is not None
        )

    def layout(self) -> Optional[str]:
        """The layout the store's marker names; None if it has none yet."""
        try:
            return _read_marker(self.root / MARKER_FILE)
        except FileNotFoundError:
            return None

    def _check_layout(self, create: bool = False) -> None:
        """Check that the store on disk has a layout this class reads, and remember which.

        A store says which layout it has in :data:`MARKER_FILE`. One this
        ChartBook made says :data:`FOLDER_SCHEMA`. One of ChartBook 0.5
        (:data:`SCHEMA`) is read as it is, and :meth:`check_writable`
        refuses the rest. One laid out otherwise is refused instead of
        being misread: one of 0.2 is moved by ``chartbook store migrate``.

        A folder with no ``store.json`` that holds what a store of 0.5 held
        (:func:`holds_v2`) is a store of 0.5 whose ``store.json`` has not
        arrived, or was removed: no store is made over it, it is read as
        one, its notes go where 0.5 wrote them, and
        :meth:`check_writable` refuses the rest. And one whose ``store.json``
        says one of the two layouts while it holds folders of the other
        (what 0.5 keeps at the top under this version's; ``snapshots/`` or
        ``increments/`` under 0.5's) is refused whole: those would be passed
        over without a word. It is a move that was cut short or is still
        arriving, so the way out it names is ``chartbook store migrate``,
        and never to take a folder out of the store.

        :param create: If True, a store that does not exist yet is made:
            its ``store.json``, and the note for whoever opens the folder.
        :raises StoreError: If the layout is not one this version reads; or,
            with *create*, if the folder has no ``store.json`` and holds the
            folders of a store of 0.2, whose ``store.json`` may be on its way.
        """
        if self._layout_checked:
            return
        # A move to this layout that was cut short, or is running: the store is neither layout until it has finished
        if os.path.isfile(self.root / OWN_DIR / "move-to-v3.jsonl"):
            from chartbook.migrate_0_5 import cut_short_said

            raise StoreError(cut_short_said(self.root, migrate_command(self)))
        marker = self.root / MARKER_FILE
        try:
            schema = _read_marker(marker)
        except FileNotFoundError:
            v2_found = _snapshot_folder_in(self.root, V2_LAYOUT) or (
                self.root / ROOTS_DIR if ROOTS_DIR in of_0_5(self.root) else None
            )
            v3_found = _snapshot_folder_in(self.root, V3_LAYOUT) or _snapshot_folder_in(
                self.root, V3_LAYOUT, INCREMENTS_DIR
            )
            both = [_snapshot_folder_in(self.root, layout) for layout in (V2_LAYOUT, V3_LAYOUT)]
            if all(both):
                # Read as either, the other's snapshots would be passed over without a word
                raise StoreError(
                    f"The store at {self} has no store.json, and holds snapshots of both layouts: laid out as "
                    f"ChartBook 0.5 laid them out under {V2_LAYOUT.pipelines}/ ({self._shown(both[0])}), and as this "
                    f"version lays them out under {V3_LAYOUT.pipelines}/ ({self._shown(both[1])}). It is neither read nor "
                    f"written as it is. If the store, or a move of it to this version's layout, may still be arriving by a "
                    f"sync, wait for the sync to finish. If its store.json is lost for good, put one back that holds "
                    f"{jsonfile.dumps({'schema': SCHEMA})}. Then run `{migrate_command(self)}`, which goes on from the folders "
                    f"as they are."
                )
            if v2_found is not None and v3_found is not None:
                raise StoreError(
                    f"The store at {self} has no store.json, and holds snapshots of both layouts: laid out as "
                    f"ChartBook 0.5 laid them out under {V2_LAYOUT.pipelines}/ ({self._shown(v2_found)}), and as this "
                    f"version lays them out under {V3_LAYOUT.pipelines}/ ({self._shown(v3_found)}). It is neither read nor "
                    f"written as it is. If the store, or a move of it to this version's layout, may still be arriving by a "
                    f"sync, wait for the sync to finish. If its store.json is lost for good, put one back that holds "
                    f"{jsonfile.dumps({'schema': SCHEMA})}. Then run `{migrate_command(self)}`, which goes on from the folders "
                    f"as they are."
                )
            if not create:
                return  # nothing here yet; nothing to misread
            self._refuse_where_seen()
            if holds_v1(self.root):
                raise StoreError(
                    f"The store at {self} has no store.json, and holds the folders of a store of ChartBook 0.2 "
                    f"(objects/, snapshots/): its store.json has not arrived (a sync that has not finished), or was "
                    f"removed. Nothing is written to it. Wait for the sync; if store.json is gone, run "
                    f"`{migrate_command(self)}` once every machine that uses it has ChartBook 0.3."
                )
            if holds_v2(self.root):
                # A store of 0.5 whose store.json has not arrived, or was removed: no store is made over
                # it, and nothing is remembered, since its store.json may arrive at any moment
                return
            if self.has_no_marker_yet():
                return  # likewise one of this layout: a store.json written now would name another owner, and be synced over it
            # A store in too long a folder is said as such, where Windows would say only that the path is not there
            _check_length(marker)
            self.root.mkdir(parents=True, exist_ok=True)
            # Written whole or not at all, for another process reading it
            temporary = marker.with_name(f"{MARKER_FILE}.{uuid.uuid4().hex[:12]}.tmp")
            try:
                with open(temporary, "w", encoding="utf-8", newline="\n") as f:
                    jsonfile.dump(_new_marker(), f)
                    f.write("\n")
                replace_when_let(temporary, marker)
            except BaseException as error:
                # On an error and on Ctrl-C nothing of it is left. And Windows does not replace a file that another
                # thread or process has open: another made it first, and is reading it
                with contextlib.suppress(OSError):
                    os.remove(temporary)
                if not isinstance(error, PermissionError) or not marker_there(self.root):
                    raise
                return self._check_layout()
            for empty_name in (V2_LAYOUT.pipelines, V2_LAYOUT.roots, V2_LAYOUT.origins, V2_LAYOUT.tmp):
                empty_dir = self.root / empty_name
                if empty_dir.is_dir() and next(_files_in(empty_dir), None) is None:
                    with contextlib.suppress(OSError):
                        _remove_tree(empty_dir)
            self._layout, self._layout_checked = V3_LAYOUT, True
            write_readme(self.root, STORE_README)  # once, when the store is made
            return
        except (OSError, ValueError, AttributeError) as error:
            raise StoreError(f"Cannot read {self._shown(marker)}: {unreadable_detail(marker, error)}") from None
        if schema == V1_SCHEMA:
            raise StoreError(
                f"The store at {self} has the layout of ChartBook 0.2 ({V1_SCHEMA!r}), and this version reads "
                f"{SCHEMA!r}. Once every machine that uses this store has ChartBook 0.3, run `chartbook store "
                f"migrate` on one of them; until then, use ChartBook 0.2 with it."
            )
        layout = {V2_LAYOUT.schema: V2_LAYOUT, V3_LAYOUT.schema: V3_LAYOUT}.get(schema) if isinstance(schema, str) else None
        if layout is None:
            from chartbook.manifest import later_form_said

            raise StoreError(
                later_form_said(f"The store at {self}", schema, FOLDER_SCHEMA) or
                f"The store at {self} has the layout {schema!r}, and this "
                f"version of ChartBook reads {FOLDER_SCHEMA!r}. Use a newer ChartBook, "
                f"or point CHARTBOOK_STORE at another directory."
            )
        if layout is V3_LAYOUT:
            # What ChartBook 0.5 keeps at the top of a store, beside a store of this layout: a machine that had not been
            # brought the move wrote there, and `chartbook store migrate`, run again, moves it in
            old = [name for name in (V2_LAYOUT.pipelines, V2_LAYOUT.roots, V2_LAYOUT.origins, V2_LAYOUT.tmp) if (self.root / name).is_dir()]
            if old:
                raise StoreError(
                    f"The store at {self} has this version's layout, and at its top what ChartBook 0.5 keeps there "
                    f"({', '.join(name + '/' for name in old)}): a machine that had not been brought the move wrote it, or "
                    f"a move on another machine is still arriving by a sync. It is neither read nor written as it is. If "
                    f"a move may still be arriving, wait for the sync to finish. Then run `{migrate_command(self)}`, "
                    f"which moves it in."
                )
        # A store.json of 0.5 over this layout's own trees, which it would have passed over without a word: a move
        # cut short whose journal is gone, or one that a sync is still bringing. What a move renamed is under those
        # trees and nowhere else, so nothing here says to take them out of the store
        found = None
        if layout is V2_LAYOUT:
            found = _snapshot_folder_in(self.root, V3_LAYOUT) or _snapshot_folder_in(self.root, V3_LAYOUT, INCREMENTS_DIR)
        if found is not None:
            raise StoreError(
                f"The store at {self} has a store.json that says {SCHEMA!r}, the layout of ChartBook 0.5, and folders "
                f"laid out as this version lays them out ({self._shown(found)}): a move to this version's layout that was "
                f"cut short, or one on another machine that a sync is still bringing. It is neither read nor written as "
                f"it is. If a move may still be arriving by a sync, wait for the sync to finish. Then run "
                f"`{migrate_command(self)}`, which goes on from the folders as they are."
            )
        self._layout, self._layout_checked = layout, True

    @staticmethod
    def _move_into_place(
        staging: Path, final: Path, single: bool, frozen: bool = False
    ) -> bool:
        """Move a finished object to its name. Returns False if it was there.

        The move is one rename, so another process sees the whole object or
        none of it. If two processes store the same content at once, one
        rename wins and the other finds the object already there.

        :param frozen: True if the caller asked for an object that cannot
            change. One that is already there as a link to a file outside
            the store is then replaced by the one just made, which is not.
        """
        final.parent.mkdir(parents=True, exist_ok=True)
        if frozen and final.is_dir() and not _is_frozen(final):
            if single:
                # The same bytes may be there under other names, from other
                # pipelines. They come along, as copies of the new frozen
                # file, so that no pin loses the name it resolves by.
                (frozen_file,) = list(staging.iterdir())
                for other in final.iterdir():
                    if other.name != frozen_file.name and other.is_file():
                        shutil.copyfile(frozen_file, staging / other.name)
                        os.chmod(staging / other.name, _READ_ONLY)
            aside = staging.with_name(staging.name + ".linked")
            rename_when_let(final, aside)
            try:
                rename_when_let(staging, final)
            except OSError:
                if not final.is_dir():
                    rename_when_let(aside, final)
                    raise
            _remove_tree(aside)
            return True
        if not final.is_dir():
            try:
                rename_when_let(staging, final)
                return True
            except OSError:
                if not final.is_dir():
                    raise
        if single:
            # The same bytes under a name the object does not have yet
            for file in staging.iterdir():
                if not os.path.lexists(final / file.name):
                    rename_when_let(file, final / file.name)
        try:
            # Stored again just now: an object someone is in the middle of
            # pinning must not look old enough to be cleared away
            os.utime(final, None)
        except OSError:
            pass
        return False

    def put_root(self, root: Root) -> None:
        for content_hash in root.hashes:
            _split_hash(content_hash)
        self._check_layout(create=True)
        note = self.roots_path() / root.note
        note.parent.mkdir(parents=True, exist_ok=True)
        text = jsonfile.dumps(root_document(root), indent=1) + "\n"
        with contextlib.suppress(OSError, ValueError):
            if jsonfile.read_text(note) == text:
                return  # a note says the day, and each run writes it: in a synced folder every write is sent to everyone
        _write_whole(note, text)

    def note_named(self, name: str) -> Optional[Root]:
        return _read_note(self.roots_path() / name)

    def root_unread(self, lockfile: Union[str, Path], machine: Optional[str] = None) -> str:
        note = self.roots_path() / root_name(lockfile, this_machine(create=False) if machine is None else machine)
        try:
            with open(note, encoding="utf-8", opener=jsonfile.small) as f:
                read_root(jsonfile.record(f.read()), note.name)
        except FileNotFoundError:
            return ""
        except (OSError, ValueError, KeyError, TypeError) as error:
            return self._unread_said(note, error)
        return ""

    def _unread_said(self, note: Path, error: Exception) -> str:
        """That a note cannot be read, and what to do about it."""
        return (
            f"Cannot read {self._shown(note)}: {unreadable_detail(note, error)}."
            f"{_unreadable_note_remedy(note.name, error, self._places().roots)}"
        )

    def remove_note(self, name: str) -> bool:
        note = self.roots_path() / name
        if not note.is_file():
            return False
        try:
            self._discard(note)
        except OSError:
            if self._gone_meanwhile(note):
                return False  # gone meanwhile: another command removed it
            raise
        return True

    def owner(self) -> str:
        self._check_layout()
        try:
            said = _read_marker_document(self.root / MARKER_FILE).get("owner")
        except FileNotFoundError:
            return ""
        except (OSError, ValueError, AttributeError) as error:
            raise StoreError(f"Cannot read {self._shown(self.root / MARKER_FILE)}: {error}") from None
        return said.strip() if isinstance(said, str) else ""

    def set_owner(self, person: str) -> None:
        self.check_writable()
        marker = self.root / MARKER_FILE
        try:
            document = _read_marker_document(marker)
        except FileNotFoundError:
            raise StoreError(f"There is no store at {self} yet: the first `chartbook snapshot` into it makes it.") from None
        document.pop("owner", None)
        try:
            _write_whole(marker, jsonfile.dumps({**document, **({"owner": person} if person else {})}) + "\n")
        except OSError as error:
            raise StoreError(f"Cannot write {self._shown(marker)}: {error.strerror or error}. Its owner is as it was.") from None

    def is_users_own(self) -> bool:
        """Whether this is this user's own store: a folder under ``~/.chartbook``, as the default store is.

        There, a note from before notes named their machine can only be this
        machine's: ``~/.chartbook`` is never to be shared or synced.
        """
        from chartbook.config import get_global_config_dir

        try:
            home = Path(os.path.realpath(get_global_config_dir()))
        except (RuntimeError, KeyError, OSError):
            return False  # no home folder
        return Path(os.path.realpath(self.root)).is_relative_to(home)

    def _gone_meanwhile(self, path) -> bool:
        """Whether *path* went because another `store gc` took it: it is gone and the store itself is still here.

        A share or a synced folder that went away (unmounted) takes the store
        with it; that is a failure to say, not something already removed.
        """
        if os.path.lexists(path):
            return False
        try:
            # the snapshots' folder, which a gc never removes (its run folder makes `_chartbook` again)
            return os.path.isdir(_any_length(self.root / self._places().pipelines))
        except (OSError, StoreError):
            return False

    def roots(self) -> list[Root]:
        """Every note the store has, by person and project.

        A sync service's copy of a note, a ``.json`` file among the notes under
        another name than a note's, is read too (:attr:`Root.copy`): it may
        hold what the note held before the conflict, and a note only ever
        adds to what is kept.

        :raises StoreError: If a note, or a copy of one, cannot be read,
            naming the file. Nothing should be removed from a store that
            cannot say what it is keeping.
        """
        self._check_layout()
        directory = self.roots_path()
        # Only a folder that is not there is one with no notes: one that cannot be listed (its permissions, a
        # network share that does not answer) may hold any, and what they keep is then in doubt
        try:
            names = sorted(name for name in os.listdir(_any_length(directory)) if name.endswith(".json"))
        except FileNotFoundError:
            return []
        except OSError as error:
            raise StoreError(f"Cannot read the notes in {self._shown(directory)}: {error.strerror or error}.") from None
        found = []
        for note in (directory / name for name in names):
            try:
                with open(_any_length(note), encoding="utf-8", opener=jsonfile.small) as f:
                    found.append(read_root(jsonfile.record(f.read()), note.name))
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise StoreError(self._unread_said(note, error)) from None
        return sorted(found, key=lambda root: (root.person.casefold(), root.project, root.lockfile, root.note))

    def _shown(self, path: Path) -> str:
        """A file of the store, as a message names it: under the store as :meth:`__str__` shows it, which carries no password.

        The two are joined as this system joins a path (:data:`_join`), so
        the whole has one kind of separator: what a record, a note or a
        lockfile stores of a path is another matter, and is posix everywhere.
        """
        try:
            return _join(str(self), *path.relative_to(self.root).parts)
        except ValueError:
            return str(path)

    def shown(self, name: str) -> str:
        """A file of the store by its name under the store's top, as a message names it: a path of this system (:meth:`_shown`)."""
        return self._shown(self.root.joinpath(*name.split("/")))


    def lacks(self, content_hash: str, names: Iterable[str], single: bool = True) -> bool:
        """Whether an object no pipeline owns, of one file, lacks it under this name: a put of the same bytes adds a name to such an object only (:meth:`_move_into_place`).

        What a snapshot holds lacks nothing: its record names each file.
        """
        names = list(names)
        if not single or len(names) != 1:
            return False
        parts = plain_parts(names[0])
        path = self.unowned_path(content_hash)
        if parts is None or len(parts) != 1 or not path.is_dir() or path.is_symlink():
            return False
        if not os.access(path, os.W_OK):
            return False  # a name it could not add: a store this user cannot write
        return not os.path.lexists(on_disk(path, parts))

    def incomplete(
        self, content_hash: str, size_bytes: Optional[int], files: Optional[dict] = None, every: bool = False,
        pipeline: Optional[str] = None,
    ) -> Optional[str]:
        """Why an asset is not whole as its record has it, by the sizes of its files; None if it is.

        A folder that a sync service keeps can have a snapshot's record before
        its files, or a file before its bytes. Each file's size is in the
        record, and is compared with the file's, which reads nothing. It is
        whole where one snapshot (of *pipeline*, if one is named) holds
        every file of it, which is the one a read is handed. An object no
        pipeline owns is judged as *size_bytes* and *files* say
        (:func:`unsynced_part`).
        """
        # Of the record's shape: one file it is read by, or several (a directory, a glob)
        held = _of_shape(self._held(content_hash, pipeline), single=bool(files) and len(files) == 1 and not every)
        if held:
            seen = (str(self.root), content_hash, bool(files) and len(files) == 1 and not every, pipeline)
            if seen in _found_whole:
                return None
            what = None
            for asset in held:
                what = _unsynced_file(asset)
                if what is None:
                    _found_whole.add(seen)
                    return None
            return (
                f"its file in the store at {self} {what}: it is not fully synced yet. Wait for "
                f"the sync to finish, and run this again (if it stays so, `chartbook store verify` says more)"
            )
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool):
            return None
        # An object is named by its content and does not change: one found
        # whole as a record has it is not looked at again in this process
        seen = (str(self.root), content_hash, size_bytes, tuple(sorted((files or {}).items())), every)
        if seen in _found_whole:
            return None
        path = self.unowned_path(content_hash)
        if not path.is_dir() or path.is_symlink():
            return None  # not there at all, which `has` says; or a link, which `get` refuses
        # A folder pinned by its hash alone, and no record here that lists its files: sizes that add up say
        # nothing of a file renamed, or of two swapped, so it is hashed, once a process
        wrong = (
            _not_the_folder(path, size_bytes, content_hash) if every and not files
            else unsynced_part(path, size_bytes, files, every, content_hash)
        )
        if wrong is None:
            _found_whole.add(seen)
            return None
        what, waiting = wrong
        if what == NOT_AS_PINNED:
            return (
                f"its folder {self._shown(path)} {what}: one was added, removed, renamed or changed since. Put them "
                f"back as they were, or have the pipeline's owner make a snapshot (`chartbook snapshot` there) and "
                f"pin that one (`chartbook lock inputs --update` here)"
            )
        if not waiting:
            return f"its object in the store at {self} {what}; `chartbook store verify` checks the rest"
        return (
            f"its object in the store at {self} {what}: it is not fully synced yet. Wait for "
            f"the sync to finish, and run this again (if it stays so, `chartbook store verify` says more)"
        )

    def size_of(self, content_hash: str) -> int:
        """The total size in bytes of an asset's files; 0 if it has none."""
        held = self._held(content_hash)
        if held:
            return sum(file.size_bytes for file in held[0].files)
        total = 0
        for file in hashing.directory_files(self.unowned_path(content_hash)):
            try:
                total += file.stat().st_size
            except OSError:
                pass  # a link whose file has gone
        return total

    def age_of(self, content_hash: str, now: Optional[float] = None) -> float:
        """How many seconds ago an asset was put in the store: its newest record's, or its object's.

        :raises ObjectNotFoundError: If the store has no such asset: one
            removed since it was listed, by another ``gc``.
        """
        # A sync service may give a file the time it had on the machine it
        # came from; when it came to this one is its status change (its
        # creation, on Windows), so an asset that arrived just now is not
        # taken for an old one
        paths = [asset.record.path for asset in self._held(content_hash)] + [self.unowned_path(content_hash)]
        times = []
        for path in paths:
            try:
                held = os.stat(_any_length(path))
            except FileNotFoundError:
                continue
            times.append(max(held.st_mtime, held.st_ctime))
        if not times:
            raise ObjectNotFoundError(f"The store at {self} has no object {content_hash}.")
        return (time.time() if now is None else now) - max(times)

    def delete(self, content_hash: str) -> bool:
        """Remove the asset with this hash: its files, and its object if no pipeline owns it.

        ``store gc`` clears whole snapshots (:meth:`remove_snapshot`); this
        removes one asset's bytes, which its records then name without
        holding, as a store that lost them would. A file another asset has
        too goes with it.

        :returns: True if there was one to remove.
        :raises EarlierLayoutError: In a store laid out as ChartBook 0.5
            laid one out, from which nothing is removed.
        :raises StoreError: If it could not be removed, naming it and what
            to do: in a store users share, another user's object is in a
            folder of theirs this user may not write.
        """
        self.check_writable()
        removed = False
        for asset in self._held(content_hash):
            for file in asset.files:
                try:
                    location = on_disk(self.root, list(file.location.relative_to(self.root).parts))
                except ValueError:
                    location = file.location
                disk_path = _any_length(location)
                if not os.path.lexists(disk_path):
                    continue
                if os.path.islink(disk_path) or not self._in_a_tree(location):
                    raise StoreError(
                        f"{file.path} of {content_hash} in the store at {self} is a link, or leads out of the store: "
                        f"it is not removed. `chartbook store verify` checks a store."
                    )
                try:
                    _remove_file(str(disk_path))
                except OSError as error:
                    raise StoreError(
                        f"Cannot remove {file.path} of {content_hash} at {self._shown(location)}: "
                        f"{error.strerror or error}. {self._not_this_users_remedy()}"
                    ) from None
                removed = True
        if removed:
            _found_whole.difference_update({seen for seen in _found_whole if seen[:2] == (str(self.root), content_hash)})
        path = self.unowned_path(content_hash)
        if not path.is_dir():
            return removed
        try:
            _remove_tree(path)
        except OSError as error:
            raise StoreError(
                f"Cannot remove the object {content_hash} at {self._shown(path)}: {error.strerror or error}. "
                f"{self._not_this_users_remedy()}"
            ) from None
        _found_whole.difference_update({seen for seen in _found_whole if seen[:2] == (str(self.root), content_hash)})
        return True

    def delete_unowned(self, content_hash: str) -> bool:
        """Remove the object no pipeline owns with this hash, and nothing a snapshot's record names; True if there was one."""
        self.check_writable()
        path = self.unowned_path(content_hash)
        if not path.is_dir() or path.is_symlink():
            return False
        try:
            self._discard(path, tree=True)
        except OSError as error:
            if self._gone_meanwhile(path):
                return False  # gone meanwhile: another `store gc` took it
            raise StoreError(
                f"Cannot remove the object {content_hash} at {self._shown(path)}: {error.strerror or error}. "
                f"{self._not_this_users_remedy()}"
            ) from None
        _found_whole.difference_update({seen for seen in _found_whole if seen[:2] == (str(self.root), content_hash)})
        return True

    @staticmethod
    def _not_this_users_remedy() -> str:
        """What to do about a file of the store this user may not remove."""
        return (
            "It is another user's, most likely, in a store users share: its owner removes it (`chartbook store gc` "
            "there, or by hand), or gives you write permission on it and on the folder holding it, and you run "
            "`chartbook store gc` again."
        )

    def held_hashes(self) -> set[str]:
        return {asset.content_hash for record in self.records() if record.readable for asset in record.assets}

    def files_of(self, content_hash: str) -> list[tuple[str, int]]:
        return self.files_left(content_hash)

    def files_left(self, content_hash: str, without: Iterable[Path] = ()) -> list[tuple[str, int]]:
        """Where the records name an asset's files, but for the records *without* (:meth:`Store.files_left`): each snapshot's folder holds its own copy, which goes with it."""
        gone = {str(path) for path in without}
        found: dict = {}
        for asset in self._held(content_hash):
            if str(asset.record.path) in gone:
                continue
            for file in asset.files:
                found.setdefault(file.location.relative_to(self.root).as_posix(), file.size_bytes)
        return sorted(found.items())

    def holes_of(self, record: Path, asked: Optional[dict] = None) -> list[str]:
        """The files one snapshot's record names that are not where it says, or are there at another size, by their paths in the pipeline (:meth:`Store.holes_of`)."""
        return _holes(read_kept_record(Path(record)), asked=asked)

    def holds_whole(
        self, pipeline: str, content_hashes: Iterable[str], commit: Optional[str] = None, made_by: Optional[str] = None
    ) -> bool:
        """Whether one recorded snapshot of the pipeline holds every one of these assets whole (:meth:`Store.holds_whole`): one snapshot, not a file from each."""
        wanted = set(content_hashes)
        for record in self.records():
            if (
                record.readable and record.pipeline == pipeline and (commit is None or record.commit == commit)
                and (made_by is None or record.made_by == made_by)
            ):
                held = [asset for asset in record.assets if asset.content_hash in wanted]
                if wanted <= {asset.content_hash for asset in held} and all(
                    _is_whole(file, record.folder.parent) for asset in held for file in asset.files
                ):
                    return True
        return not wanted

    def verify_snapshot(
        self, record: Path, content_hashes: Iterable[str] = (), only: bool = False, read: Optional[dict] = None
    ) -> list[StoreProblem]:
        """Every file of one snapshot that is missing or has other bytes, read where its record says it is (:meth:`Store.verify_snapshot`).

        Each of *content_hashes* must be an asset the record says where to
        find, and so must every hash the record names (:func:`_not_followed`):
        a record that names what it gives no place for is not whole. With
        *only*, no other asset's files are read. With *read*, a dictionary
        the caller keeps, a file read for one snapshot is not read again
        for another that names it where it is.
        """
        kept = read_kept_record(Path(record))
        wanted = set(content_hashes)
        if not kept.readable:
            return [StoreProblem(content_hash, kept.folder, "its record cannot be read") for content_hash in sorted(wanted) or [""]]
        followed = {asset.content_hash for asset in kept.assets}
        problems = [
            StoreProblem(content_hash, kept.folder, f"its record does not say where {content_hash[:19]}… is")
            for content_hash in sorted((wanted if only else wanted | kept.named) - followed)
        ]
        return problems + [
            StoreProblem(asset.content_hash, kept.folder, said)
            for asset in kept.assets if not only or asset.content_hash in wanted
            for _, said in what_is_wrong_in(asset, read)
        ]

    def builds_on(self, record: Path) -> Optional[Path]:
        """The record of the complete snapshot that the snapshot with this record builds on, where it is kept as an increment (:meth:`Store.builds_on`)."""
        kept = read_kept_record(Path(record))
        if not (kept.readable and kept.increment and kept.builds_on):
            return None
        return self.pipelines_path() / kept.folder.parent.name / kept.builds_on / OWN_DIR / RECORD_FILE

    def holes_left(self, without: Iterable[Path]) -> dict[str, tuple[Path, str, int]]:
        """Each pipeline with a snapshot among the records *without* one of whose other snapshots has a hole (:meth:`Store.holes_left`)."""
        gone = {str(path) for path in without}
        records = [record for record in self.records() if record.readable]
        asked = {record.pipeline for record in records if str(record.path) in gone}
        found: dict = {}
        its_own: set = set()  # the pipelines of which the one said lacks a file from its own folder
        for record in records:  # oldest first in each pipeline: the newest with a hole is the one said
            if record.pipeline in asked and str(record.path) not in gone:
                holes = _holes(record)
                # The one said is the one whose folder the file is missing from, as `store verify` names it: a
                # snapshot kept as an increment, whose file is missing from the complete one it builds on, is
                # said only where no snapshot that stays lacks a file of its own
                own = _holes(record, own=True)
                if own:
                    found[record.pipeline] = (record.path, own[0], len(own))
                    its_own.add(record.pipeline)
                elif holes and record.pipeline not in its_own:
                    found[record.pipeline] = (record.path, holes[0], len(holes))
        return found

    def listing(
        self, content_hash: str, single: bool, pipeline: Optional[str] = None
    ) -> Optional[tuple[hashing.FileEntry, ...]]:
        held = [asset for asset in self._held(content_hash, pipeline) if asset.single == single]
        return kept_listing(held[0]) if held else None

    def tidy(self, dry_run: bool = False, keep: Iterable[str] = ()) -> list[tuple[str, int]]:
        """Remove what no snapshot uses from every pipeline's folder (:meth:`sweep`); what was removed, each with its size.

        :param dry_run: Say what would be removed, and remove nothing.
        :param keep: Names in the store not to remove: what ``store gc``
            spares for being new.
        :raises EarlierLayoutError: In a store laid out as ChartBook 0.5
            laid one out, from which nothing is removed: a plan of what
            would be is not made of one either.
        :raises TidyError: Once the rest is removed, if some of it could not
            be, naming each with what the system said and what to do.
        """
        self.check_tidy()
        if not dry_run:
            self._tidy_tmp()
        names: set = set()
        for tree in self._trees():
            try:
                names.update(os.listdir(_any_length(tree)))
            except (FileNotFoundError, NotADirectoryError):
                continue
        return self._tidy_folders(sorted(names), list(keep), dry_run)

    def tidy_pipeline(self, pipeline: str, dry_run: bool = False) -> list[tuple[str, int]]:
        """Remove what no snapshot uses from one pipeline's folder (:meth:`sweep`); what was removed, each with its size.

        :raises EarlierLayoutError: As :meth:`tidy` does.
        :raises TidyError: As :meth:`tidy` does.
        """
        self.check_tidy()
        return self._tidy_folders([pipeline_folder(pipeline)], [], dry_run)

    def check_tidy(self) -> None:
        """Refuse a store nothing is removed from, as :meth:`tidy` does before it looks at anything (:meth:`Store.check_tidy`).

        :raises StoreError: For a store a migrate has not finished moving (:meth:`_check_migrated`).
        :raises EarlierLayoutError: For one laid out as ChartBook 0.5 laid one out (:meth:`check_writable`).
        """
        self._check_migrated()
        self.check_writable()

    def _tidy_folders(self, names: list[str], keep: list[str], dry_run: bool) -> list[tuple[str, int]]:
        """Sweep the pipelines' folders of these names; raise :class:`TidyError` once all are swept, if some of it could not be removed."""
        removed, failed = [], []
        for name in names:
            for tree in self._trees():  # a pipeline's complete snapshots, and its increments
                folder = tree / name
                if name != UNOWNED_DIR and folder.is_dir() and not folder.is_symlink():
                    gone, stuck = self.sweep(folder, keep=keep, dry_run=dry_run)
                    removed += [(path.relative_to(self.root).as_posix(), size) for path, size in gone]
                    failed += [(path.relative_to(self.root).as_posix(), why) for path, why in stuck]
        if failed and not dry_run:
            name, why = failed[0]
            more = f" (and {len(failed) - 1} more)" if len(failed) > 1 else ""
            raise TidyError(
                f"Cannot remove {self.shown(name)}{more}, which no snapshot uses: {why}. {self._not_this_users_remedy()}",
                removed,
                [(name, f"{why}. {self._not_this_users_remedy()}") for name, why in failed],
            )
        return removed

    def _check_migrated(self) -> None:
        """Refuse to remove anything from a store a migrate has not finished moving: what it moved may have no record yet.

        The move from 0.2 keeps its journal where a store of 0.5 keeps what
        is being written (:data:`TMP_DIR`), whatever ``store.json`` says meanwhile.

        A store whose ``store.json`` says this version's layout is not
        asked whether it holds the folders of 0.2: its ``snapshots/`` holds
        the pipelines' folders, and a pipeline may be named as a commit is,
        by forty hex digits, which is what a commit's folder of 0.2 looked like.
        """
        try:
            made_so = self.layout() == FOLDER_SCHEMA
        except (OSError, ValueError, AttributeError):
            made_so = False  # a store.json that cannot be read says nothing
        if looking.exists(self.root / TMP_DIR / MIGRATE_JOURNAL) or (not made_so and holds_v1(self.root)):
            raise StoreError(
                f"The store at {self} has not finished moving to the layout of ChartBook 0.3: it holds the folders "
                f"of a store of 0.2 (objects/, snapshots/), or the journal of a migrate cut short ({TMP_DIR}/"
                f"{MIGRATE_JOURNAL}). Nothing is removed from it until it has. Run `{migrate_command(self)}`; if "
                f"another machine moved it, wait for the sync to bring the rest."
            )

    def _tidy_tmp(self) -> None:
        """Remove what a writer that died left where the store keeps what is being written: its notes, a file half written, a staging folder; two days on."""
        tmp = self.root / self._places().tmp
        now = time.time()
        try:
            entries = [tmp / name for name in os.listdir(_any_length(tmp))]
        except OSError:
            return
        for entry in entries:
            if entry.name == MIGRATE_JOURNAL:
                continue  # a migrate's journal, which only a migrate removes
            try:
                # By the later of its times: a clone keeps its source's, and a writer at work touches its note
                seen = entry.lstat()
                if now - max(seen.st_mtime, seen.st_ctime) < 2 * PENDING_FOLDER_SECONDS:
                    continue
                if entry.is_dir() and not entry.is_symlink():
                    self._discard(entry, tree=True, own=True)
                else:
                    self._discard(entry)
            except OSError:
                continue

    def longest_paths(self) -> tuple[int, int]:
        """How long the store's paths are, in characters: the longest of a file it holds, and the longest a new snapshot of one of its pipelines would make.

        A new snapshot's folder is named by the second it is made, so its
        files' paths are the ones the pipeline's last snapshot has, under
        a folder name of the same length.
        """
        longest = made = 0
        for record in self.records():
            for asset in record.assets:
                for file in asset.files:
                    longest = max(longest, len(str(file.location)))
                    made = max(made, len(str(record.folder.joinpath(*file.path.split("/")))))
        return longest, made

    def unowned_hashes(self) -> list[str]:
        """The hash of every object no pipeline owns, in order."""
        self._check_layout()
        unowned = self.root / self._places().unowned
        try:
            names = sorted(os.listdir(_any_length(unowned)))
        except (FileNotFoundError, NotADirectoryError):
            return []
        return [hashing.format_hash(name) for name in names if _HEX.match(name) and (unowned / name).is_dir()]

    def hashes(self) -> Iterator[str]:
        """The hash of every asset in the store, in order: what its records hold, and the objects no pipeline owns."""
        yield from sorted(self.held_hashes() | set(self.unowned_hashes()))

    def verify(
        self, content_hashes: Optional[Iterable[str]] = None, pipeline: Optional[str] = None
    ) -> list[StoreProblem]:
        """Hash assets again, and report each that is not what its record says.

        This reads every byte. It is how a change made from outside is
        found: a file edited or replaced in the store by hand, one a sync
        cut short or has not brought, or a record whose files do not make
        its hash.

        With no hashes named, every snapshot is checked for itself: each
        file of each record is read where that record says it is, and every
        file that is missing, or holds other bytes, is reported with its
        snapshot's folder, though another snapshot has the same bytes
        whole; a snapshot's files come together. A file two records name,
        as a store of ChartBook 0.5 keeps each file once, is read once and
        said once.

        With hashes named, whether the store has each of those assets
        intact in some snapshot, of *pipeline* where one is named: what a
        read of it is handed.

        :param content_hashes: The assets to check; by default, every
            snapshot's own files, and every object no pipeline owns.
        :returns: The problems found; empty when everything is intact.
        """
        if content_hashes is None:
            return self._verify_every_snapshot()
        problems = []
        for content_hash in content_hashes:
            held = self._held(content_hash, pipeline)
            if held:
                message = None
                for asset in held:
                    message = what_is_wrong_with(asset)
                    if message is None:
                        break
                if message is not None:
                    problems.append(StoreProblem(content_hash, held[0].record.folder, message))
                continue
            path = self.unowned_path(content_hash)
            if not path.is_dir():
                problems.append(StoreProblem(content_hash, path, "not in the store"))
                continue
            message = what_is_wrong(content_hash, path)
            if message is not None:
                problems.append(StoreProblem(content_hash, path, message))
        return problems

    def _verify_every_snapshot(self) -> list[StoreProblem]:
        """Every snapshot's own files, and every object no pipeline owns, hashed again (:meth:`verify` with no hashes named)."""
        problems = []
        unread = []
        read: dict = {}
        said: dict = {}
        held: set = set()
        #: For each place whose file is wrong, the snapshots kept as increments that keep it in the complete one they build on
        kept_there: dict = {}
        #: For each place whose file is wrong, every snapshot whose record keeps a file there: when it was made, and its folder's name
        keepers: dict = {}
        records = self.records()
        with_record = {record.folder for record in records}  # a snapshot's folder: one whose record is there, read or not
        for record in records:
            if not record.readable:
                # Not passed over: nothing of this snapshot is checked, and what sends a person here (a move that
                # could not follow the record) is told which record, and why
                why = why_not_read(record.path)
                if "\nUpgrade: " not in why:  # which names the snapshot itself
                    why = f"The snapshot record {self._shown(record.path)} cannot be read: {why}"
                unread.append(StoreProblem("", record.folder, and_also(why, "Nothing of its snapshot is checked."), of_record=True))
                continue
            # What it names and gives no place for: a hole for a run, for gc and for a move, which send a person here
            for content_hash in _not_followed(record):
                problems.append(StoreProblem(
                    content_hash, record.folder,
                    f"its record does not say where {content_hash[:19]}… is (the snapshot {record.folder.name})",
                    of_snapshot=True,
                ))
            for asset in record.assets:
                held.add(asset.content_hash)
                named = {file.location: file.path for file in asset.files}  # what this record calls each of its files
                for place, message in what_is_wrong_in(asset, read):
                    # The snapshot's folder the file is in, or is missing from: the record's own; for an
                    # increment, perhaps the one it builds on; in a store of 0.5, perhaps an earlier snapshot's
                    where = record.folder
                    for tree in _trees_beside(record.folder.parent.parent):
                        of_pipeline = tree / record.folder.parent.name
                        try:
                            where = of_pipeline / place.relative_to(of_pipeline).parts[0]
                            break
                        except (ValueError, IndexError):
                            continue
                    wrong = (place, message)  # what is wrong with a record itself is that record's
                    if place in named:
                        # A wrong file is one place in the store, whatever name each record that keeps it there
                        # has for it: said once, under the name it has in the folder it is in or missing from
                        wrong = place
                        if place.is_relative_to(where) and message.startswith(named[place] + " "):
                            message = place.relative_to(where).as_posix() + message[len(named[place]):]
                    if record.increment and where != record.folder and where.name == record.builds_on:
                        kept_there.setdefault(wrong, set()).add(record.folder)
                    said.setdefault(wrong, (asset.content_hash, where, message))
                    keepers.setdefault(wrong, set()).add((record.made_at, record.folder.name))
        for wrong, (content_hash, where, message) in said.items():
            # And how many snapshots lack it with that one: those kept as increments on it, which keep the file there
            count = len(kept_there.get(wrong, ()))
            also = "" if not count else (
                f", and {count} snapshots kept as increments on it keep it there" if count > 1
                else ", and 1 snapshot kept as an increment on it keeps it there"
            )
            # The folder is a snapshot's where it has a record. One that has none is said as that: the snapshots that
            # lack the file are those whose records name it there, and `store ls` names them
            no_record = where not in with_record
            named = f"the folder {where.name}, which has no record" if no_record else f"the snapshot {where.name}"
            # And whose its files are, for the line that counts them: the records that keep the file there, newest first
            kept_by = tuple(name for _, name in sorted(keepers[wrong], reverse=True)) if no_record else ()
            problems.append(StoreProblem(
                content_hash, where, f"{message} ({named}){also}", of_snapshot=True, no_record=no_record, kept_by=kept_by
            ))
        # A snapshot that has files and is not read, where no line above names its folder. It is said once: what puts it
        # right is more than what is wrong with a record of it under a sync's second name
        named = {problem.path for problem in problems}
        waiting = self.awaiting()
        unread = [problem for problem in unread if not any(problem.path in one.folders for one in waiting)]
        for one in waiting:
            if one.folder != one.own and one.left and not one.recorded:
                # Beside the store's own folders, with no record in it: a leftover, and nothing of a snapshot is wrong
                import warnings

                warnings.warn(f"{self._shown(one.folder)} {one.why}, and nothing reads it. {self.until_it_is_read(one)}.", stacklevel=2)
            elif one.folder not in named:
                problems.append(StoreProblem("", one.folder, f"{self._shown(one.folder)} {one.why}, so it is not read. {self.until_it_is_read(one)}.", no_record=True))
        # A snapshot's files together, in the order of their paths
        problems.sort(key=lambda problem: (str(problem.path), problem.message))
        # Ahead of them, each record that could not be read, in the order of their paths
        problems = sorted(unread, key=lambda problem: str(problem.path)) + problems
        # The same snapshot in both folders: the complete one is the snapshot, and the other is named
        increments = self.increments_path()
        if increments is not None and increments.is_dir():
            for name in sorted(os.listdir(_any_length(increments))):
                for record in self.doubled_in(self.pipelines_path() / name):
                    problems.append(StoreProblem(
                        "", record.folder,
                        f"{INCREMENTS_DIR}/{name}/{record.folder.name} is of a snapshot that {V3_LAYOUT.pipelines}/{name}/ "
                        f"keeps complete: the complete one is the snapshot, and this folder is not read",
                    ))
        for content_hash in self.unowned_hashes():
            if content_hash in held:
                continue  # what a snapshot holds is read where its record says
            path = self.unowned_path(content_hash)
            message = what_is_wrong(content_hash, path)
            if message is not None:
                problems.append(StoreProblem(content_hash, path, message))
        return problems


def _of_shape(held: list, single: bool) -> list:
    """The holds of an asset of the shape asked for, one file or several, where any is; else all, in their order.

    A file's bytes may be another asset's listing (a ``SHA256SUMS`` of a
    folder has that folder's hash): a hold of the other shape is never read
    in place of one of this shape that is there but not whole yet.
    """
    shaped = [asset for asset in held if asset.single == single]
    return shaped or list(held)


def _unsynced_file(asset: KeptAsset) -> Optional[str]:
    """What of an asset's files is not there as its record has it, in a few words; None when all are.

    A file that is a link is no sync's doing, and is not judged here:
    :meth:`FolderStore.get` refuses it, and :meth:`FolderStore.verify` says so.
    """
    trees = [Path(os.path.realpath(tree)) for tree in _trees_beside(asset.record.folder.parent.parent)]
    for file in asset.files:
        location = _on_disk_where_kept(file, asset.record.folder.parent)
        disk_path = _any_length(location)
        if os.path.islink(disk_path) or not any(Path(os.path.realpath(location)).is_relative_to(tree) for tree in trees):
            continue
        try:
            size = os.stat(disk_path).st_size
        except OSError:
            return f"does not have {file.path} yet"
        if size != file.size_bytes:
            return f"has {size:,} bytes of {file.path} where its record says {file.size_bytes:,}"
    return None


def _trees_beside(tree: Path) -> list[Path]:
    """The folders of one store that hold snapshots' folders, given one of them: ``snapshots/`` and ``increments/`` are one store's, and an increment's files are in both."""
    if tree.name in (V3_LAYOUT.pipelines, INCREMENTS_DIR):
        return [tree.parent / V3_LAYOUT.pipelines, tree.parent / INCREMENTS_DIR]
    return [tree]


def _on_disk_where_kept(file: KeptFile, pipeline_folder: Path) -> Path:
    """A record's file as the disk names it (:func:`on_disk`), under the pipeline's folder that keeps it: its record's own, or, for an increment's file kept in the snapshot it builds on, that pipeline's folder under ``snapshots/``.

    Or the pipeline's folder under ``increments/``, for a file of an
    increment's own that is asked about from the pipeline's folder of
    complete snapshots: what a snapshot being made finds an earlier one to
    have (:meth:`_FolderPending._held_whole`).
    """
    beside = [tree / pipeline_folder.name for tree in _trees_beside(pipeline_folder.parent)]
    for folder in (pipeline_folder, pipeline_folder.parent.parent / V3_LAYOUT.pipelines / pipeline_folder.name, *beside):
        parts = hashing.parts_below(file.location, folder)
        if parts is not None:
            return on_disk(folder, list(parts))
    return file.location


def _is_whole(file: KeptFile, pipeline_folder: Path) -> bool:
    """Whether a file a record names is where its record says, at the size it says: one question of the disk, and nothing read.

    A name a sync wrote in the other of Unicode's forms is the file
    (:func:`on_disk`). A link, a file of another size (a sync that has
    brought part of it) and one that cannot be asked about are not it.
    """
    try:
        disk_path = _any_length(file.location)
        try:
            st = os.lstat(disk_path)
        except FileNotFoundError:
            # A name with non-ASCII characters may sit on disk in the other Unicode normalization form
            if str(file.location).isascii():
                return False
            location = _on_disk_where_kept(file, pipeline_folder)
            if location == file.location:
                return False
            st = os.lstat(_any_length(location))
        return not stat.S_ISLNK(st.st_mode) and st.st_size == file.size_bytes
    except (OSError, ValueError):
        return False


def _not_followed(record: KeptRecord) -> list[str]:
    """The hashes a record names and gives no place this machine follows: no dictionary (another version's record, one written by hand), or one whose files do not make the hash."""
    return sorted(record.named - {asset.content_hash for asset in record.assets})


def _holes(record: KeptRecord, own: bool = False, asked: Optional[dict] = None) -> list[str]:
    """The files a snapshot's record names that are not whole where it says (:func:`_is_whole`), by their paths in the pipeline, each asked about once.

    And what it names without saying where it is (:func:`_not_followed`),
    by its hash: a snapshot is not whole by what its record passes over.

    :param own: Only those its own folder is to hold: not a file that an
        increment keeps in the complete snapshot it builds on, which is
        missing from that one's folder.
    :param asked: What the disk has said of each file so far, by where it
        is and the size it is to have, for a caller that asks of many
        snapshots at once (:meth:`Store.holes_of`): a file that another
        snapshot's record named before is not asked about again.
    """
    whole = {
        file.location: file for asset in record.assets for file in asset.files
        if not own or hashing.parts_below(file.location, record.folder) is not None
    }

    def is_whole(file: KeptFile) -> bool:
        if asked is None:
            return _is_whole(file, record.folder.parent)
        key = (str(file.location), file.size_bytes)
        if key not in asked:
            asked[key] = _is_whole(file, record.folder.parent)
        return asked[key]

    return sorted({file.path for file in whole.values() if not is_whole(file)}) + [
        f"{content_hash[:19]}… (its record does not say where it is)" for content_hash in _not_followed(record)
    ]


def what_is_wrong_in(asset: KeptAsset, read: Optional[dict] = None) -> list[tuple[Path, str]]:
    """What is wrong with one asset as a snapshot's record holds it, reading every byte: each file that is not what its record says, and what to say of it.

    Where every file is, and they still do not make the asset's hash, the
    record itself is what is wrong.

    :param read: What each file read so far hashed to, by where it is, or
        what reading it raised: a file two records name is read once.
    """
    wrong, entries = [], []
    pipeline_folder = asset.record.folder.parent
    for file in asset.files:
        location = _on_disk_where_kept(file, pipeline_folder)
        disk_path = _any_length(location)
        if os.path.islink(disk_path):
            wrong.append((file.location, f"{file.path} is a link to {link_target(disk_path)}, not a file the store keeps"))
            continue
        key = str(location)
        if read is not None and key in read:
            actual = read[key]
        else:
            try:
                actual = hashing.format_hash(hashing.HashCache().file_hex(Path(disk_path)))  # fresh, so every byte is read
            except OSError as error:
                actual = error
            if read is not None:
                read[key] = actual
        if isinstance(actual, FileNotFoundError):
            wrong.append((file.location, f"{file.path} is not in the store"))
        elif isinstance(actual, OSError):
            wrong.append((file.location, f"{file.path} cannot be read: {actual}"))
        elif actual != file.content_hash:
            wrong.append((file.location, f"{file.path} is no longer what its record says (now {actual})"))
        entries.append(hashing.FileEntry(file.relative, file.size_bytes, file.content_hash))
    if not wrong:
        made = entries[0].content_hash if asset.single else hashing.hash_listing(entries).content_hash
        if made != asset.content_hash:
            wrong.append((asset.record.path, f"its record's files make {made}, not its hash: the record is not one a store wrote"))
    return wrong


def what_is_wrong_with(asset: KeptAsset) -> Optional[str]:
    """The first thing wrong with one asset as a snapshot's record holds it, reading every byte; None if nothing is."""
    wrong = what_is_wrong_in(asset)
    return wrong[0][1] if wrong else None


def handed(asset: KeptAsset) -> KeptFiles:
    """An asset as one snapshot's record holds it, as a reader is handed it: its files, sorted, and its home.

    Each file's location is as the disk names it (:func:`on_disk`): a sync
    between systems may hand a name over in the other of Unicode's forms.
    """
    pipeline_folder = asset.record.folder.parent
    files = []
    for file in sorted(asset.files, key=lambda file: file.relative):
        try:
            location = _on_disk_where_kept(file, pipeline_folder)
        except OSError:
            location = file.location
        files.append(file if location == file.location else dataclasses.replace(file, location=location))
    at = plain_parts(asset.at) if asset.at else []
    home = asset.record.folder.joinpath(*at) if at else asset.record.folder
    return KeptFiles(asset.content_hash, asset.single, tuple(files), home)


def unowned_files(content_hash: str, folder: Path, name: Optional[str] = None) -> KeptFiles:
    """The files of an object no pipeline owns, as its folder holds them, under their own names.

    Such an object's record lists no files, so each is read from the disk,
    and its hash is not known without reading it (``content_hash`` is
    empty). With *name*, the one file read by that name; without, every
    file, and the object is one file when the folder holds one.
    """
    found = []
    for file in hashing.directory_files(folder):
        relative = file.relative_to(folder).as_posix()
        try:
            size = os.stat(file).st_size
        except OSError:
            continue
        found.append(KeptFile(relative, relative, size, "", file))
    found.sort(key=lambda file: file.relative)
    if name:
        # By the name asked for, in either of Unicode's forms (a sync between
        # systems may hand a name over in the other); the files as they are if none is
        wanted = unicodedata.normalize("NFC", name)
        named = [file for file in found if unicodedata.normalize("NFC", file.relative) == wanted]
        if named:
            return KeptFiles(content_hash, True, (dataclasses.replace(named[0], relative=name),), folder)
    return KeptFiles(content_hash, len(found) == 1, tuple(found), folder)


def _is_or_under_a_link(location: Path, pipelines: Path, checked: Optional[dict] = None) -> bool:
    """Whether a file of the store is a link, or a folder between ``pipelines/`` and it is one.

    :param checked: Folders already judged, by path, so that a dataset of
        many files in one folder costs one look at the folder.
    """
    try:
        parts = Path(os.path.abspath(location)).relative_to(Path(os.path.abspath(pipelines))).parts
    except ValueError:
        return True
    checked = checked if checked is not None else {}
    current = pipelines
    for part in parts[:-1]:
        current = current / part
        known = checked.get(current)
        if known is None:
            known = checked[current] = os.path.islink(_any_length(current))
        if known:
            return True
    return os.path.islink(_any_length(location))


#: The end of a note, under ``tmp/``, of a snapshot being made: its own folder, and the folders of the earlier
#: ones it takes files from (a file by itself, where a migrate writes the snapshot).
PENDING_SUFFIX = ".pending"

#: The name of a note that says who writes it: six hex digits of the machine, the number of the process in base 36, twelve at random
_NOTE_OF_A_PROCESS = re.compile(r"(?P<machine>[0-9a-f]{6})-(?P<process>[0-9a-z]{1,13})-[0-9a-f]{12}" + re.escape(PENDING_SUFFIX) + r"\Z")


def pending_note_name() -> str:
    """A name for the note of a snapshot that this process is making, which says whose it is: ``<machine>-<process>-<twelve at random>.pending``.

    So that a snapshot whose maker was killed is told at once from one
    that is still being made, on the machine that made it: by the same
    marks as what ``chartbook restore`` is still writing
    (:func:`chartbook.snapshot._arriving_name`). Where the machine has no
    name yet, twelve hex digits at random, which say nothing.
    """
    from chartbook.snapshot import _in_base_36, _machine_mark

    mark = _machine_mark()
    own = uuid.uuid4().hex[:12]
    return f"{mark}-{_in_base_36(os.getpid())}-{own}{PENDING_SUFFIX}" if mark else f"{own}{PENDING_SUFFIX}"


def _note_of_the_dead(name: str) -> bool:
    """Whether a note of a snapshot being made was left by a process that is gone for certain: one of this machine, by the mark in its name, whose number no process has now. Any other may be of a snapshot that is being made this moment, here or on another machine."""
    from chartbook.snapshot import _in_base_36, _machine_mark, _process_is_there

    told = _NOTE_OF_A_PROCESS.match(name)
    if told is None or told.group("machine") != _machine_mark():
        return False
    number = int(told.group("process"), 36)
    return _in_base_36(number) == told.group("process") and not _process_is_there(number)

#: How a note names a snapshot's folder that ``store gc`` is to remove nothing from: that of the snapshot being
#: made, and that of each earlier one it takes files from. A line without it names one file.
FOLDER_MARK = "folder "

#: How long a snapshot's folder that never got its record is left, nothing in it changing, before
#: ``store gc`` takes it for one given up: a day, for one uploaded slowly through a sync.
PENDING_FOLDER_SECONDS = 86400

#: How often, at most, a snapshot being made brings its note's time up to date, in seconds. The note counts for
#: :data:`PENDING_FOLDER_SECONDS` from its time, so once a minute says it as well as once a file did; and in a
#: folder a sync service keeps, setting a file's time is a question of the disk like any other, and one more
#: change of the note to send. Counted on the time of day, as the note's age is.
ALIVE_SECONDS = 60

def _identity(path) -> Optional[tuple]:
    """What the disk says a file is (its device and number), whatever form of its name it was asked by; None if it is not there."""
    try:
        seen = os.stat(path)
    except (OSError, ValueError):
        return None
    return (seen.st_dev, seen.st_ino)


#: What a desktop leaves in a folder it shows, which is nobody's data (and a sync service may not remove).
_LEFT_BY_A_DESKTOP = frozenset({"desktop.ini", "thumbs.db", "icon\r"})


def _files_in(folder: Path) -> Iterator[str]:
    """The names of the files under a folder, but for what a desktop leaves there (``.DS_Store``, ``desktop.ini``)."""
    for _, _, files in os.walk(folder):
        for name in files:
            if not name.startswith(".") and name.lower() not in _LEFT_BY_A_DESKTOP:
                yield name


def holds_v1(root: Path) -> bool:
    """Whether a folder holds what a store of ChartBook 0.2 held: a file under objects/, or under a commit's folder in snapshots/ other than the one a migrate leaves for 0.2 to refuse.

    A folder a sync left empty, or holding only what a desktop leaves, holds nothing.
    """
    if next(_files_in(root / OBJECTS_DIR), None) is not None:
        return True
    try:
        commits = [entry.path for entry in os.scandir(_any_length(root / "snapshots")) if _FULL_COMMIT.match(entry.name) and entry.name != "0" * 40]
    except OSError:
        return False
    return any(next(_files_in(Path(path)), None) is not None for path in commits)


def _snapshot_folder_in(root: Path, layout: Layout, tree: Optional[str] = None) -> Optional[Path]:
    """A folder where a store laid out as *layout* keeps a pipeline's snapshots that is named as a snapshot's is: the first found, or None.

    ``pipelines/<pipeline>/<snapshot>/`` for the layout of ChartBook 0.5,
    or an object no pipeline owns there (``pipelines/+unowned/<hex>/``);
    ``snapshots/<pipeline>/<snapshot>/`` for this version's, or under
    *tree* where one is given (``increments``). By the folders alone, a file
    in them or not: a sync brings a folder before the files in it, and a
    store whose folders have come is one already.
    """
    place = root / (tree or layout.pipelines)
    try:
        pipelines = sorted((entry for entry in os.scandir(_any_length(place)) if entry.is_dir()), key=lambda entry: entry.name)
    except OSError:
        return None
    for pipeline in pipelines:
        try:
            folders = sorted(
                entry.name for entry in os.scandir(_any_length(place / pipeline.name))
                if entry.is_dir() and (bool(_HEX.match(entry.name)) if pipeline.name == UNOWNED_DIR else is_snapshot_folder(entry.name))
            )
        except OSError:
            continue
        if folders:
            return place / pipeline.name / folders[0]
    return None


def of_0_5(root: Path) -> list[str]:
    """What a folder holds of a store of ChartBook 0.5, by the folders' names: ``pipelines`` where it has a snapshot's folder of some pipeline or an object no pipeline owns in it, ``roots`` where it has a note of a lockfile in it.

    Asked of a folder with no ``store.json``: one that holds either is no
    empty folder to make a store in, but a store of 0.5 whose ``store.json``
    has not arrived, until a person removes what is named. By the folders
    alone, a file in them or not (:func:`_snapshot_folder_in`).
    """
    found = [PIPELINES_DIR] if _snapshot_folder_in(root, V2_LAYOUT) is not None else []
    try:
        # A note, or a sync service's copy of one: either says notes were kept here
        if any(entry.name.endswith(".json") for entry in os.scandir(_any_length(root / ROOTS_DIR))):
            found.append(ROOTS_DIR)
    except OSError:
        pass
    return found


def holds_v2(root: Path) -> bool:
    """Whether a folder holds what a store of ChartBook 0.5 held (:func:`of_0_5`)."""
    return bool(of_0_5(root))


def _folded(path: str) -> str:
    """A path as a disk that tells neither letter case nor Unicode's two forms apart compares it."""
    return unicodedata.normalize("NFC", path).casefold()


def _newest_in(folder: Path) -> float:
    """When anything in a folder last changed or came, as the disk says.

    Not by a file that is no part of a snapshot (:func:`_is_no_part`), nor by
    the time of a folder that one was put in. In place of a time more than a
    day ahead, which another machine's clock gave, the time in the folder's
    name is taken.
    """
    newest = 0.0
    try:
        named = calendar.timegm(time.strptime(_own_name(folder.name)[:17], "%Y-%m-%dT%H%M%S"))
    except ValueError:
        named = 0
    ahead = time.time() + PENDING_FOLDER_SECONDS
    for directory, _, files in os.walk(_long_form(folder)):
        parts = [name for name in files if not _is_no_part(name)]
        for path in [*(os.path.join(directory, name) for name in parts), *([directory] if len(parts) == len(files) else [])]:
            try:
                seen = os.lstat(path)
            except OSError:
                continue
            newest = max([newest, *(moment if moment < ahead else named for moment in (seen.st_mtime, seen.st_ctime))])
    return newest


#: How the names begin of what a sync service or an office program keeps beside a file while it works on it.
_LEFT_BY_A_PROGRAM = (".tmp.drive", ".~lock.", "~$")


def _is_no_part(name: str) -> bool:
    """Whether a file or folder in a snapshot's folder is of the computer or of a program that is at work, and no part of the snapshot."""
    return hashing.is_ignored(name) or name.lower().startswith(_LEFT_BY_A_PROGRAM)


def _holds_files(folder: Path) -> bool:
    """Whether a snapshot's folder has files of it. One that cannot be listed may have."""
    kept_out: list = []
    for _, folders, files in os.walk(_long_form(folder), onerror=kept_out.append):
        folders[:] = [name for name in folders if not _is_no_part(name)]
        if not all(map(_is_no_part, files)):
            return True
    return any(isinstance(error, PermissionError) for error in kept_out)


def _was_cleared(folder: Path) -> bool:
    """Whether ``store gc`` cleared a snapshot's folder, by its note there, or by a sync's second copy of the note."""
    stem = CLEARED_FILE.partition(".")[0]
    try:
        return any(name.startswith(stem) for name in os.listdir(_any_length(folder / OWN_DIR)))
    except OSError:
        return False


def _base_noted_in(folder: Path) -> str:
    """The folder name of the complete snapshot that an increment builds on, by its :data:`INCREMENT_FILE`, which is there before its record; empty where it has none."""
    try:
        named = jsonfile.read_text(_any_length(folder / OWN_DIR / INCREMENT_FILE), errors="replace").strip().rpartition("/")[2]
    except OSError:
        return ""
    return named if is_snapshot_folder(named) else ""


class _FolderPending(PendingSnapshot):
    """A snapshot being written into a folder store (:meth:`FolderStore.begin`): complete, every file of it in its own folder, or an increment on one complete snapshot of its pipeline.

    A file the store lacks is written into the snapshot's folder when it is
    put, and :attr:`placed` says so. A file an earlier snapshot of the
    pipeline has whole is new to nobody: this snapshot's own copy of it is
    made when its record is about to be written (:meth:`_complete`). So a
    snapshot that turns out to say nothing new, and is not written (the same
    commit, bytes and pins as the one before; a pin of bytes the owner's
    snapshot has), copies nothing.

    One begun *undecided* is not known to be complete or an increment
    until every file of it has been put (:meth:`keep_as_increment`), so
    which folder it goes in is not known either, and none is claimed until
    the record is written. A file the store lacks is still written when it
    is put, aside, where the store keeps what is being written, and moved
    into the folder with the record; and each entry :meth:`put` hands back
    is given the folder that keeps it (``kept_in``, ``kept_as``) then.

    For one begun undecided, the store lacks a file's bytes when no record
    of the pipeline names them: the disk is not asked about an earlier
    snapshot's file for each file put, which for a table of thousands of
    small files was thousands of questions of a store that may be a folder
    a sync service keeps. It is asked as the kind is decided
    (:func:`chartbook.snapshot.to_be_kept`), and of each file an increment
    keeps where it is, once more, before its record (:meth:`_settle`).
    Bytes a record names that the store has lost are found then; the file
    given is at hand until the record is written (:meth:`at_hand`), and
    they are written from it.
    """

    def __init__(
        self, store: FolderStore, pipeline: str, commit: str, made_at: str, base, made_by: str,
        builds_on: Optional[str] = None, undecided: bool = False,
    ):
        from chartbook.identity import validate_pipeline_id

        validate_pipeline_id(pipeline)
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        if made_by not in ("snapshot", "pin"):
            raise ValueError(f"{made_by!r} is not who makes a snapshot: 'snapshot' or 'pin'.")
        if undecided and (made_by != "snapshot" or builds_on is not None):
            raise ValueError("Only a snapshot its pipeline's owner makes is begun undecided, and with nothing said of what it builds on.")
        snapshot_folder_name(made_at, commit)  # a time a snapshot writes, or ValueError
        self.store = store
        self.pipeline = pipeline
        self.commit = commit
        self.made_at = made_at
        self.made_by = made_by
        self.base = Path(os.path.abspath(base)) if base is not None else None
        self.pipeline_path = store.pipeline_path(pipeline)
        #: For an increment: the folder name of the complete snapshot of the pipeline it builds on. Its own
        #: folder is then under increments/, one character longer than under pipelines/ was, and every
        #: path in it is checked for length as it is claimed, as any snapshot's is (:func:`_check_length`)
        self.builds_on: Optional[str] = None
        #: For an increment whose maker counted them: the bytes of the increments made on that snapshot up to
        #: and with this one, which its record carries beside what it builds on (``stored.increments_bytes``)
        self.increments_bytes: Optional[int] = None
        #: Whether its kind is said once every file of it is put (:meth:`keep_as_increment`): its folder is claimed when its record is written
        self.undecided = undecided
        if builds_on is not None:
            self._build_on(builds_on)
        self.name: Optional[str] = None
        self.placed = False
        self._written = False
        self._kept: Optional[dict] = None
        #: The hash of each file this snapshot has been given, by its path in the pipeline
        self._here: dict[str, str] = {}
        #: The kept entry of each file already decided in :meth:`_keep`, so a second asset sharing the path gets the same ``kept_in`` and ``kept_as``
        self._here_entries: dict[str, dict] = {}
        #: What :meth:`_complete` copies before the record: each file's entry, where an earlier snapshot keeps its bytes, and the file it was given from
        self._later: list = []
        #: For one begun undecided: each entry handed back for a file given a second time, with the first entry of that file
        self._again: list = []
        #: For one begun undecided: each file the store lacked, as its entry and where its bytes were written aside, to be moved into its folder with the record
        self._held: list = []
        #: Every file this snapshot wrote aside, where the store keeps what is being written: each on this list before
        #: a byte of it is written, so that a snapshot let go leaves none, wherever it was stopped (:meth:`discard`)
        self._aside: list = []
        #: For an increment begun undecided, once :meth:`_settle` has looked: where the snapshot it builds on keeps each file it has, by the entry
        self._there: dict = {}
        self._note: Optional[Path] = None
        #: The folders of earlier snapshots that the note says this one takes files from, each noted once (:meth:`_note_folder_of`)
        self._noted: set = set()
        #: The folders that hold snapshots' folders in this store, asked once (:meth:`FolderStore._trees`)
        self._trees: Optional[list] = None
        #: When the note's time was last brought up to date, by a line written to it or by :meth:`_alive`, on this process's own clock
        self._alive_at = 0.0
        #: Hashes already known, by the source file's path, which are then not read again
        self.known: dict[str, str] = {}

    def _build_on(self, builds_on: str, increments_bytes: Optional[int] = None) -> None:
        """Make this an increment on the complete snapshot of its pipeline whose folder is named *builds_on*: its own folder is then under ``increments/``."""
        increments = self.store.increments_path()
        if increments is None or self.made_by != "snapshot" or not is_snapshot_folder(builds_on):
            raise StoreError(
                f"A snapshot of {self.pipeline} cannot be kept as an increment on {builds_on!r} in the store at {self.store}: an "
                f"increment is a snapshot its owner made, on one complete snapshot of its pipeline, in a folder "
                f"store of this version's layout."
            )
        if increments_bytes is not None and (not isinstance(increments_bytes, int) or isinstance(increments_bytes, bool) or increments_bytes < 0):
            raise ValueError(f"{increments_bytes!r} is not a count of bytes.")
        self.builds_on, self.increments_bytes = builds_on, increments_bytes
        self.pipeline_path = increments / pipeline_folder(self.pipeline)
        self._kept = None  # what it may name where it is kept is, from now on, what that one snapshot has

    def keep_as_increment(self, builds_on: str, increments_bytes: Optional[int] = None) -> None:
        """Say that a snapshot begun undecided is kept as an increment on one complete snapshot of its pipeline, by that one's folder name.

        Said once every file of it has been put, and before it is written.
        With nothing said, it is written complete. Its record then carries
        *increments_bytes* beside what it builds on. If that snapshot has
        gone by the time the record is to be written, or has lost a file
        this one would keep there, or a file that would be this one's own
        does not fit under ``increments/`` where it fits under
        ``snapshots/``, this one is written complete instead: every file
        of it is at hand (:meth:`write`).

        :param increments_bytes: The bytes of the increments made on that
            snapshot up to and with this one, as whoever decided counted
            them (:func:`chartbook.snapshot.to_be_kept`).
        :raises StoreError: If it was not begun undecided, or its folder is
            claimed already; or as :meth:`FolderStore.begin` refuses
            *builds_on*.
        """
        if not self.undecided or self._written or self.name is not None:
            raise StoreError("Only a snapshot begun undecided, and not yet written, can be said to be an increment.")
        self._build_on(builds_on, increments_bytes)

    def _claim(self) -> Path:
        """This snapshot's folder, made the first time it is needed: its time, the next free second if another has it, and its commit."""
        if self.name is None:
            # Its length is checked before any folder is made for it, the pipeline's among them: a snapshot that
            # does not fit under increments/ leaves no folder there. Every name it may be given is as long
            _check_length(self.pipeline_path / snapshot_folder_name(self.made_at, self.commit) / OWN_DIR / f"{'0' * 12}.tmp")
            self.pipeline_path.mkdir(parents=True, exist_ok=True)
            for later in range(86400):
                name = snapshot_folder_name(self.made_at, self.commit, later)
                # Noted first, so that `store gc` never meets the folder without its note
                self._note_line(FOLDER_MARK + (self.pipeline_path / name).relative_to(self.store.root).as_posix())
                try:
                    # A snapshot's folder name is its own in its pipeline, across snapshots/ and increments/
                    if any(os.path.lexists(tree / self.pipeline_path.name / name) for tree in self.store._trees()):
                        continue
                    os.mkdir(self.pipeline_path / name)
                except FileExistsError:
                    continue
                self.name = name
                break
            else:
                raise StoreError(f"No folder is free for a snapshot of {self.pipeline} in the store at {self.store}.")
        return self.pipeline_path / self.name

    def _kept_files(self) -> dict:
        """Every file the pipeline's snapshots keep, by its hash."""
        if self._kept is None:
            self._kept = {}
            for record in self.store.records():
                # Of the pipeline, in either folder: a copy source. For an increment, the one it builds on alone
                if not record.readable or record.folder.parent.name != self.pipeline_path.name:
                    continue
                if self.builds_on is None or (not record.increment and record.folder.name == self.builds_on):
                    for asset in record.assets:
                        for file in asset.files:
                            # An increment's file is in its own folder or in that one's own: a file that one
                            # keeps elsewhere (a record of 0.5's kind, copied in by hand) is not named there
                            if self.builds_on is None or hashing.parts_below(file.location, record.folder) is not None:
                                self._kept.setdefault(file.content_hash, []).append(file)
        return self._kept

    def _note_line(self, line: str) -> None:
        if self._note is None:
            tmp = self.store.root / self.store._places().tmp
            tmp.mkdir(parents=True, exist_ok=True)
            self._note = tmp / pending_note_name()
        with open(self._note, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
        self._alive_at = time.time()  # a line written is the note's time brought up to date

    def _note_use(self, location: Path) -> None:
        """Note, before it is used, a file of an earlier snapshot that this one uses, so that ``store gc`` keeps it meanwhile."""
        self._note_line(location.relative_to(self.store.root).as_posix())

    def _note_folder_of(self, location: Path) -> None:
        """Note, before a file of an earlier snapshot is used, the folder of the snapshot that keeps it: once for the folder, however many of its files are used.

        With the mark this snapshot notes its own folder with
        (:data:`FOLDER_MARK`), which ``store gc`` already reads: its sweep
        removes nothing from a snapshot's folder a note names
        (:meth:`FolderStore.sweep`), where a line for each file kept those
        files alone. A line a file was two a file for a table in parts,
        each an open, a write and a close of a note that a sync service
        then sends again.

        The folder is told by its path below the store, which is a
        pipeline's folder and a snapshot's, both written in plain letters
        that every system spells alike (:func:`pipeline_folder`,
        :func:`snapshot_folder_name`); so it is found by its name as the
        sweep names it. A file that is in no snapshot's folder of this
        layout is noted by itself, as before.
        """
        if self._trees is None:
            self._trees = [Path(tree) for tree in self.store._trees()]
        for tree in self._trees:
            parts = hashing.parts_below(location, tree)
            if parts is None:
                continue
            if len(parts) > 2 and is_snapshot_folder(parts[1]):
                below = hashing.parts_below(tree, self.store.root)
                folder = "/".join((*(tree.relative_to(self.store.root).parts if below is None else below), parts[0], parts[1]))
                if folder not in self._noted:
                    self._noted.add(folder)
                    self._note_line(FOLDER_MARK + folder)
                return
        self._note_use(location)

    def _alive(self) -> None:
        """Say, by the note's time, that this snapshot is still being made: a slow one is not taken for one given up.

        Asked for each file, and done once in :data:`ALIVE_SECONDS` at
        most: the note counts for a day from its time, and a line written
        to it has brought its time up to date already.

        The minute is counted on the time of day, which is the clock the
        note's age is judged by (:meth:`FolderStore._notes`), and not on
        the process's own clock, which stands still while a machine
        sleeps: a snapshot that slept for a day in the middle says so at
        its next file, where a ``store gc`` in the minute after went by
        no note. Where the time of day has been set back, the minute is
        not known to be running, and it is said again.
        """
        if self._note is None:
            return
        now = time.time()
        if not 0 <= now - self._alive_at < ALIVE_SECONDS:
            try:
                os.utime(self._note, None)
            except OSError:
                pass
            self._alive_at = now

    def _complete(self) -> None:
        """Copy into this snapshot's own folder each file an earlier snapshot of the pipeline has, now that this one is to be written.

        Each from where the earlier one keeps it, which this snapshot's note
        has kept from ``store gc`` meanwhile, checked against its hash as it
        is written; or from the file this snapshot was given it from, if that
        copy has gone, cannot be read, or is no longer what its record says.
        One origin that fails is no reason not to try the other. And before
        the snapshot stops for want of the bytes, every other copy of them
        that a record of the pipeline names is tried (:meth:`_other_copies`):
        when the file was put, the newest record that names them was gone
        by, with no look at the disk, and the store may have them whole in
        an older snapshot.

        For one begun undecided, this is where every file of it comes into
        its folder, now that its kind is known, and where each entry is
        given the folder that keeps it (:meth:`_kept_where_it_is`): the
        snapshot it builds on, for a file that one has (:meth:`_settle`);
        else its own, where a file the store lacked is moved in from where
        it was written aside, and any other is written from an earlier
        snapshot's copy or from the file it was given from.

        :raises StoreError: If neither has the bytes any more: the snapshot
            is not written.
        """
        for entry, part in self._held:
            # A file the store lacked, written aside when it was put: moved into the folder, which is known now
            self._alive()
            if self._kept_where_it_is(entry):
                _remove_file(part)
                continue
            target = self._claim().joinpath(*entry["path"].split("/"))
            _check_length(target)
            self._inside(target)
            self._moved_in(part, target, entry["content_hash"], str(part), None)
        self._held = []
        for entry, kept, source in self._later:
            self._alive()
            if self.undecided and self._kept_where_it_is(entry):
                continue
            target = self._claim().joinpath(*entry["path"].split("/"))
            failed = []
            for origin in itertools.chain((str(kept), source), self._other_copies(entry, kept)):
                if origin != source and not (os.path.islink(origin) or os.path.isfile(origin)):
                    origin = str(
                        _on_disk_where_kept(
                            KeptFile("", "", entry["size_bytes"], entry["content_hash"], Path(origin)),
                            self.pipeline_path,
                        )
                    )
                if os.path.islink(origin) or not os.path.isfile(origin):
                    continue
                try:
                    written, _ = self._write_file(origin, target, ("reflink", "copy"), expect=entry["content_hash"])
                except (OSError, StoreError) as error:
                    if os.path.lexists(target):
                        raise  # this snapshot's own folder would not take it: said as it is
                    failed.append(f"{origin}: {getattr(error, 'strerror', None) or error}")
                    continue
                if written == entry["content_hash"]:
                    break
            else:
                said = f" ({'; '.join(failed)})" if failed else ""
                raise StoreError(
                    f"{kept} went from the store, cannot be read, or is no longer what its record says, while a "
                    f"snapshot of {self.pipeline} was made, and {source} is not there to take it from, or has "
                    f"changed{said}. Run the command again."
                )
        for entry, first in self._again:
            # The same file given twice is in the snapshot once: each entry of it says the one place
            entry.pop("kept_as", None)
            entry.update({key: first[key] for key in ("kept_in", "kept_as") if key in first})
        self._later, self._again, self._there = [], [], {}

    def _other_copies(self, entry: dict, kept: Path):
        """Each other place a record of the pipeline says a file of an entry's bytes is, at its size, the newest first: what is tried once the copy gone by and the file given have both failed.

        Of every record of the pipeline, in either folder, whatever this
        snapshot builds on: these are read, not named in its record. The
        folder of each is noted before it is handed out
        (:meth:`_note_folder_of`). Nothing is asked of the records or of
        the disk until the first is asked for, which is seldom.
        """
        tried = {str(kept)}
        for record in reversed(list(self.store.records())):
            if not record.readable or record.folder.parent.name != self.pipeline_path.name:
                continue
            for asset in record.assets:
                for file in asset.files:
                    place = str(file.location)
                    if file.content_hash == entry["content_hash"] and file.size_bytes == entry["size_bytes"] and place not in tried:
                        tried.add(place)
                        self._note_folder_of(file.location)
                        yield place

    def _kept_where_it_is(self, entry: dict) -> bool:
        """Give an entry of a snapshot begun undecided the folder that keeps its file, now that the kind is known; whether that is the snapshot it builds on, where nothing is written for it.

        Otherwise its own folder, which is claimed here if it was not.
        """
        entry.pop("kept_as", None)
        there = self._there.get(id(entry))
        if there is None:
            entry["kept_in"] = self._claim().name
            return False
        # Kept where it is, in the complete snapshot this one builds on: named there, and not copied
        entry["kept_in"] = self.builds_on
        if there != entry["path"]:
            entry["kept_as"] = there
        return True

    def _settle(self) -> None:
        """For an increment begun undecided: find which of its files the complete snapshot it builds on keeps, before anything of this one is written.

        A file that one has whole, by its bytes and its size, whatever its
        name there, is kept there. Its use is noted as it is looked at, so
        that ``store gc`` on this machine keeps it meanwhile. This is the
        last look at each file the increment keeps there, a moment after
        the look that decided its kind
        (:func:`chartbook.snapshot.to_be_kept`), and it is what finds a
        file lost between the two. When the file was put, the records
        alone said whether the store has its bytes
        (:meth:`_keep_for_later`).

        :raises BuiltOnGoneError: If that snapshot's record names a file of
            these bytes and the file is not there whole: it has lost it
            since this one was said to build on it, which counted it there.
        :raises PathTooLongError: If a file that would be this one's own
            does not fit under ``increments/``, which is one letter longer
            than ``snapshots/`` (Windows without long paths): it fits in a
            complete snapshot, as was checked when it was put.
        """
        self._there = {}
        on = self.store.pipeline_path(self.pipeline) / self.builds_on
        own = self.pipeline_path / snapshot_folder_name(self.made_at, self.commit)
        for entry in [*(entry for entry, _ in self._held), *(entry for entry, _, _ in self._later)]:
            kept = self._held_whole(entry["content_hash"], entry["size_bytes"])
            if kept is not None:
                self._there[id(entry)] = "/".join(hashing.parts_below(kept, on) or kept.relative_to(on).parts)
            elif any(file.size_bytes == entry["size_bytes"] for file in self._kept_files().get(entry["content_hash"], [])):
                raise BuiltOnGoneError(
                    f"The snapshot {self.store._shown(on)}, which this one builds on, has lost a file of the bytes of {entry['path']}."
                )
            else:
                _check_length(own.joinpath(*entry["path"].split("/")))

    def at_hand(self) -> set[str]:
        """The files given whose copy waits for the record (:meth:`PendingSnapshot.at_hand`): the second origin of each."""
        return {source for _, _, source in self._later}

    def _before_record(self) -> None:
        """What is done just before the record is written, once the snapshot's folder is claimed: its files made whole."""
        self._complete()

    def _after_record(self) -> None:
        """What is done just after the record is written: nothing, for a snapshot whose files are all its own."""

    def _drop_note(self) -> None:
        if self._note is not None:
            try:
                self._note.unlink()
            except OSError:
                pass
            self._note = None
            self._noted = set()

    def _write_file(self, source: str, target: Path, links: tuple, expect: Optional[str] = None) -> tuple[str, str]:
        """Write one file into the store at *target*, its own bytes, and return its hash and how it was made.

        :param expect: The hash the file must have to go at *target* (a copy
            of a file an earlier snapshot has, made when the record is): bytes
            that are not it are not written there, and the hash returned says so.
        """
        _check_length(target)
        self._inside(target)
        temporary, content_hash, kind = self._written_aside(source, links)
        try:
            if expect is not None and content_hash != expect:
                return content_hash, kind
            self._moved_in(temporary, target, content_hash, source, expect)
        finally:
            if os.path.lexists(temporary):
                _remove_file(temporary)  # read-only already, which Windows will not remove as it is
        return content_hash, kind

    def _written_aside(self, source: str, links: tuple) -> tuple[Path, str, str]:
        """Write one file into the store's folder for what is being written, its own bytes; where it is, its hash, and how it was made.

        Whoever asks moves it into place (:meth:`_moved_in`) or removes it.
        It is on this snapshot's list before anything else is done with
        it, so that one stopped between its writing and its use (an
        interrupt) removes it when it is let go (:meth:`discard`).
        """
        tmp = self.store.root / self.store._places().tmp
        tmp.mkdir(parents=True, exist_ok=True)
        temporary = tmp / f"{uuid.uuid4().hex[:12]}.part"
        self._aside.append(temporary)
        try:
            kind = _link(source, str(temporary), links)
            return temporary, hashing.format_hash(hashing._file_hex(temporary)), kind
        except BaseException:
            if os.path.lexists(temporary):
                _remove_file(temporary)
            raise

    def _moved_in(self, temporary: Path, target: Path, content_hash: str, source: str, expect: Optional[str]) -> None:
        """Move a file written aside (:meth:`_written_aside`) to *target*, where nothing is.

        With *expect*, a file there already with these bytes is the one: a
        write tried a second time. The file written aside is then left for
        whoever asked to remove.
        """
        for attempt in range(3):
            target.parent.mkdir(parents=True, exist_ok=True)
            self._inside(target)
            if os.path.lexists(target):
                if expect is not None and _hash_once(target) == content_hash:
                    return  # there already: a write tried a second time
                spelled = self._spelled_apart(target)
                if spelled:
                    raise StoreError(
                        f"Two paths of this snapshot differ only in the case of their letters, and the disk the store is on takes them "
                        f"for one file: {spelled[0]} and {spelled[1]}. If they are one file, spell its path one way in chartbook.toml; "
                        f"if they are two, rename one. No snapshot was made."
                    )
                raise StoreError(f"{target} is in the store already, with other bytes than {source}.")
            try:
                rename_when_let(temporary, target)
                break
            except FileNotFoundError:
                if attempt == 2 or not os.path.exists(temporary):
                    raise  # the folder went again and again (a `store gc` elsewhere): said as it is
        self.store._forget()

    def _spelled_apart(self, target: Path) -> list[str]:
        """The paths of this snapshot that are *target* but for the case of their letters, if there are two."""
        folded, by_path = target.as_posix().casefold(), {}
        for path in self._here:
            if folded.endswith("/" + path.casefold()):
                by_path.setdefault(path.casefold(), []).append(path)
        spelled = sorted(by_path[max(by_path, key=len)]) if by_path else []
        return spelled if len(spelled) > 1 else []

    def _inside(self, target: Path) -> None:
        """Refuse to write where a link leads: a record or a folder of the store may be anyone's."""
        if os.path.islink(_any_length(target)) or not self.store._in_a_tree(target.parent):
            raise StoreError(
                f"{target} is a link, or under one that leads out of the store: nothing is written there. "
                f"`chartbook store verify` checks a store."
            )

    def _keep(self, source: str, path: str, links: tuple, used: set) -> dict:
        """Keep one file at *path* in this snapshot's own folder, whatever another snapshot holds; its entry in the record.

        Written now if the store lacks its bytes, which :attr:`placed` then
        says. If an earlier snapshot of the pipeline has them whole, this
        snapshot's copy is made when its record is about to be written
        (:meth:`_complete`). Two files of one snapshot with the same bytes
        are two files in its folder.
        """
        self._alive()
        content_hash = self.known.get(source) or hashing.format_hash(hashing._file_hex(Path(source)))
        size = os.stat(source).st_size
        if self.undecided:
            return self._keep_for_later(source, path, content_hash, size, links, used)
        # Before a folder is claimed, and before anything of it is written, now or with the record
        _check_length(self.pipeline_path.joinpath(snapshot_folder_name(self.made_at, self.commit), *path.split("/")))
        target = self._claim().joinpath(*path.split("/"))
        if self._here.get(path) == content_hash:
            # The same file given twice, as one that is of two assets: it is in the folder once (or kept in builds_on)
            return dict(self._here_entries[path])
        if path in self._here:
            raise StoreError(f"{target} is in the store already, with other bytes than {source}.")
        kept = self._held_whole(content_hash, size)
        if kept is not None and self.builds_on is not None:
            # Kept where it is, in the complete snapshot this one builds on: named there, and not copied
            there = kept.relative_to(self.store.pipeline_path(self.pipeline) / self.builds_on).as_posix()
            entry = {
                "path": path, "content_hash": content_hash, "size_bytes": size, "kept_in": self.builds_on,
                **({"kept_as": there} if there != path else {}),
            }
            self._here[path] = content_hash
            self._here_entries[path] = entry
            return dict(entry)
        if kept is not None:
            entry = {"path": path, "content_hash": content_hash, "size_bytes": size, "kept_in": self.name}
            self._here[path] = content_hash
            self._here_entries[path] = entry
            self._later.append((entry, kept, source))
            return entry
        written, kind = self._write_file(source, target, links)
        used.add(kind)
        self.placed = True
        entry = {"path": path, "content_hash": written, "size_bytes": os.stat(target).st_size, "kept_in": self.name}
        self._here[path] = written
        self._here_entries[path] = entry
        return dict(entry)

    def _keep_for_later(self, source: str, path: str, content_hash: str, size: int, links: tuple, used: set) -> dict:
        """Take one file of a snapshot begun undecided, to come into its folder when its record is written (:meth:`_complete`); its entry, which says where it is kept only then.

        Which folder it goes in waits for the snapshot's kind, so no folder
        is claimed. If the store lacks its bytes, its own copy of them is
        written now all the same, aside, where the store keeps what is
        being written, and :attr:`placed` says so: the file it was given
        from need not stay for it, so a table written out for the snapshot
        makes room for the next. If an earlier snapshot of the pipeline
        has them, nothing is written until the record is.

        Whether the store has its bytes is told here by the records alone
        (:meth:`_named_by_a_record`): the disk is not asked about a file
        for each file put. It is asked when the snapshot's kind is
        decided, and before its record (:meth:`_settle`), and until then
        the file given stays at hand (:meth:`at_hand`): bytes a record
        names and the store has lost are found then, and written from the
        file given (:meth:`_complete`). The folder of the snapshot that
        keeps them is noted now, so that ``store gc`` removes nothing
        from it meanwhile.
        """
        # At the length it has in a complete snapshot, before anything of it is written; an increment's, one longer, as it is written
        nominal = self.pipeline_path.joinpath(snapshot_folder_name(self.made_at, self.commit), *path.split("/"))
        _check_length(nominal)
        if self._here.get(path) == content_hash:
            # The same file given twice, as one that is of two assets: it is in the folder once
            entry = {"path": path, "content_hash": content_hash, "size_bytes": size}
            self._again.append((entry, self._here_entries[path]))
            return entry
        if path in self._here:
            raise StoreError(f"{path} is in this snapshot already, with other bytes than {source}.")
        kept = self._named_by_a_record(content_hash, size)
        if kept is None:
            aside, written, kind = self._written_aside(source, links)
            used.add(kind)
            self.placed = True
            entry = {"path": path, "content_hash": written, "size_bytes": os.stat(aside).st_size}
            self._here[path] = written
            self._here_entries[path] = entry
            self._held.append((entry, aside))
            return entry
        entry = {"path": path, "content_hash": content_hash, "size_bytes": size}
        self._here[path] = content_hash
        self._here_entries[path] = entry
        self._later.append((entry, kept, source))
        return entry

    def _named_by_a_record(self, content_hash: str, size: int) -> Optional[Path]:
        """Where the newest snapshot of the pipeline that names a file of these bytes, at this size, says it is; None if none names one.

        By the records alone: nothing is asked of the disk. The folder of
        the snapshot that keeps the file is noted
        (:meth:`_note_folder_of`), once a folder, so that ``store gc``
        removes nothing from it until this snapshot is written or let go.
        Whether the file is there, whole, is asked before the record
        (:meth:`_held_whole`), and found as it is copied (:meth:`_complete`).
        """
        for file in reversed(self._kept_files().get(content_hash, [])):
            if file.size_bytes == size:
                self._note_folder_of(file.location)
                return file.location
        return None

    def _held_whole(self, content_hash: str, size: int) -> Optional[Path]:
        """Where an earlier snapshot of the pipeline keeps a file of these bytes, whole by its size; None if none does.

        The newest first: ``store gc`` never removes the newest snapshot of
        a pipeline. Its use is noted before it is looked at, by the folder
        of the snapshot that keeps it (:meth:`_note_folder_of`), so that
        ``store gc`` removes nothing from that folder until this snapshot
        is written or let go. Nothing is written: a snapshot's folder is
        not changed once its record is written, and one that has lost a
        file stays as it is.
        """
        for file in reversed(self._kept_files().get(content_hash, [])):
            if file.size_bytes != size:
                continue
            self._note_folder_of(file.location)
            if _is_whole(file, self.pipeline_path):
                return file.location
        return None

    def put(self, path: Union[str, Path], place: Optional[str] = None, links: Iterable[str] = ("reflink", "copy")) -> StoredObject:
        if self._written:
            raise StoreError("This snapshot is written; nothing more goes into it.")
        # The store keeps only its own bytes: a clone or a copy, never a link to a file outside it
        links = tuple(kind for kind in links if kind in FROZEN_LINKS) or ("copy",)
        found = hashing.find_files(path)
        if found is None or not found.files:
            raise FileNotFoundError(f"Nothing at {path} to put in the store.")
        derived = place is None
        if derived:
            if self.base is None:
                raise ValueError("Where it goes in the pipeline's folder is not known: give its place.")
            named = found.files[0] if found.single else found.root
            try:
                place = os.path.relpath(os.path.abspath(named), self.base)
            except ValueError:  # on another drive (Windows): not inside the pipeline's folder, and refused below
                place = os.path.abspath(named)
        place = "" if place in (".", "") else str(place).replace("\\", "/") if os.name == "nt" else str(place)
        parts = plain_parts(place) if place else []
        if parts is None or (derived and parts and parts[0] == OWN_DIR):
            raise StoreError(
                f"{path} is not a plain path inside the pipeline's folder ({place!r}), or is under {OWN_DIR}/, "
                f"the name a snapshot's folder keeps for ChartBook; it is not put in the store."
            )
        root = os.path.abspath(found.root)
        if found.single:
            listed = [(declared_name(place.rpartition("/")[2]) or place.rpartition("/")[2], os.path.realpath(found.files[0]))]
        else:
            folders: dict = {}
            listed = [
                (relative, hashing.real_path(file, folders))
                for file in sorted(found.files)
                for relative in [Path(os.path.relpath(os.path.abspath(file), root)).as_posix()]
                if not hashing.is_ignored(relative)
            ]
        return self.put_listed(listed, place, found.single, links)

    def put_listed(self, listed: list, place: str, single: bool, links: Iterable[str] = ("reflink", "copy")) -> StoredObject:
        """Store an asset given as its files, each ``(its path in the asset, the file to take it from)``, at *place*.

        What :meth:`put` does once it has found the files; for a caller that
        knows them otherwise, as ``store migrate`` does.

        :param place: For one file (*single*), its path in the pipeline;
            else the folder the files' paths are under.
        """
        links = tuple(kind for kind in links if kind in FROZEN_LINKS) or ("copy",)
        used: set = set()
        if single:
            ((name, source),) = listed
            at = place.rpartition("/")[0]
            entry = self._keep(source, f"{at}/{name}" if at else name, links, used)
            stored = {"at": at, "single": True, "files": [entry]}
            content_hash, size_bytes, entries, files = entry["content_hash"], entry["size_bytes"], (), (name,)
        else:
            kept = []
            for relative, source in listed:
                entry = self._keep(source, f"{place}/{relative}" if place else relative, links, used)
                kept.append((relative, entry))
            stored = {"at": place, "files": [entry for _, entry in kept]}
            content = hashing.hash_listing(
                hashing.FileEntry(relative, entry["size_bytes"], entry["content_hash"]) for relative, entry in kept
            )
            content_hash, size_bytes, entries = content.content_hash, content.size_bytes, content.files
            files = tuple(sorted(relative for relative, _ in kept))
        return StoredObject(
            content_hash=content_hash,
            size_bytes=size_bytes,
            path=self.pipeline_path / (self.name or "") / place,
            files=files,
            links=tuple(kind for kind in LINKS if kind in used),
            created=bool(used),
            entries=entries,
            stored=stored,
        )

    def write(self, document: dict) -> Path:
        if self._written:
            raise StoreError("This snapshot is written already.")
        if self.made_by != "snapshot" and "made_by" not in document:
            # Said just after when it was made, for a person reading it
            written = {}
            for name, value in document.items():
                written[name] = value
                if name == "made_at":
                    written["made_by"] = self.made_by
            written.setdefault("made_by", self.made_by)
            document = written
        # How the store keeps the snapshot is the store's to say: what another store said of it is not kept
        document = {name: value for name, value in document.items() if name != "stored"}
        try:
            return self._write_record(document)
        except BuiltOnGoneError:
            if not self.undecided:
                raise  # whoever copies it writes it complete (transfer.copy_snapshot, sharing.copy_snapshots)
        except PathTooLongError:
            if not self.undecided or self.builds_on is None or self.name is not None:
                raise  # too long for a complete snapshot too, or found once a folder was claimed: said as it is
        # What it was to build on has gone, or has lost a file, since its kind was said; or a file of its own does
        # not fit under increments/, one letter longer than snapshots/, where it does fit: written complete, every
        # file of it being at hand. Each is found before a folder is claimed for it, so nothing of it is in one
        self.builds_on, self.increments_bytes = None, None
        self.pipeline_path = self.store.pipeline_path(self.pipeline)
        self._kept, self._there = None, {}
        return self._write_record(document)

    def _write_record(self, document: dict) -> Path:
        """Bring the snapshot's files that waited for it into its folder, and then write its record (:meth:`write`).

        :raises BuiltOnGoneError: For an increment, if the complete
            snapshot it builds on is not in the store, or, for one begun
            undecided, has lost a file this one would keep there. Said
            before this snapshot has claimed a folder.
        :raises StoreError: For an increment, if the snapshot it builds on
            went from the store once this one's files were in its folder:
            its record is not written, and whoever lets it go leaves
            nothing of it (:meth:`discard`).
        """
        on = None if self.builds_on is None else self.store.pipeline_path(self.pipeline) / self.builds_on
        its_record = None if on is None else _any_length(on / OWN_DIR / RECORD_FILE)
        if on is not None and its_record is not None:
            # An increment's record is written only while the record of what it builds on is there. Looked for
            # here, again once this one has looked at what that one has, and a last time just before the record
            gone = BuiltOnGoneError(f"The snapshot {self.store._shown(on)}, which this one builds on, has gone from the store.")
            if not os.path.isfile(its_record):
                raise gone
            if self.undecided:
                self._settle()
                if not os.path.isfile(its_record):
                    raise gone  # it went while this one looked at what it has (a `store gc`)
            kept = {"builds_on": self.builds_on}
            if self.increments_bytes is not None:
                kept["increments_bytes"] = self.increments_bytes
            document = {**document, "stored": kept}
        own = self._claim() / OWN_DIR
        _check_length(own / f"{'0' * 12}.tmp")
        self._alive()
        self._before_record()
        own.mkdir(exist_ok=True)
        if self.builds_on is not None and on is not None and its_record is not None:
            # One line for a person: where the rest of this snapshot's files are. Before the record, as every file
            # of a snapshot is: nothing is written into a snapshot's folder once its record is
            (own / INCREMENT_FILE).write_text(increment_note(self.pipeline_path.name, self.builds_on), encoding="utf-8", newline="\n")
            if not os.path.isfile(its_record):
                # Its files are in its folder, so there is no writing it complete from here: said plainly, and
                # whoever lets go of it leaves nothing of it. Run again (a snapshot, or a copy from another store), it is
                # decided on what is there then
                raise StoreError(
                    f"The snapshot {self.store._shown(on)}, which this one builds on, went from the store as this "
                    f"snapshot was being written. Run the command again."
                )
        record = own / RECORD_FILE
        temporary = own / f"{uuid.uuid4().hex[:12]}.tmp"
        try:
            try:
                text = jsonfile.dumps(document, indent=2, ensure_ascii=False)
                text.encode("utf-8")
            except UnicodeEncodeError:
                text = jsonfile.dumps(document, indent=2, ensure_ascii=True)
            with open(temporary, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
                f.write("\n")
            replace_when_let(temporary, record)
        finally:
            if temporary.exists():
                temporary.unlink()
        self._written = True
        self.store._forget()
        if len(text.encode("utf-8")) >= _PARSED_RECORD_MAX_BYTES:
            # A large record's summary is made now, from what was written, so that the first listing after a
            # snapshot is as quick as the next (:func:`record_summary`). The record is written: nothing of the
            # cache's undoes that, or fails the snapshot
            with contextlib.suppress(Exception):
                summarize_record(record, _record_stamp(record), jsonfile.loads(text))
        self._after_record()
        self._drop_note()
        write_readme(self.pipeline_path, INCREMENTS_README if self.builds_on is not None else self.store._places().readme)
        return record

    def discard(self) -> None:
        if self._written:
            return
        if self.name is not None and os.path.isfile(_any_length(self.pipeline_path / self.name / OWN_DIR / RECORD_FILE)):
            # Written, though what wrote it was cut short before it could say so: kept
            self._written = True
            self._drop_note()
            return
        if self.name is not None:
            try:
                _remove_tree(self.pipeline_path / self.name, own=True)
            except OSError:
                pass  # `store gc` clears a folder that has no record
            self.name = None
            try:
                self.pipeline_path.rmdir()
            except OSError:
                pass
        for aside in self._aside:
            # What was written aside for it, and has not been moved into its folder
            try:
                if os.path.lexists(aside):
                    _remove_file(aside)
            except OSError:
                pass  # `store gc` clears what a writer left where the store keeps what is being written
        self.placed = False
        self._here, self._here_entries, self._later, self._again, self._held, self._there, self._aside = {}, {}, [], [], [], {}, []
        self._drop_note()


#: A snapshot's folder: when it was made, to the second in UTC, and the first 12 hex digits of its commit.
_SNAPSHOT_FOLDER = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}Z_[0-9a-f]{12}\Z")

#: Names Windows keeps for devices, with or without an extension.
from chartbook.identity import RESERVED_ON_WINDOWS as _RESERVED_ON_WINDOWS  # noqa: E402


def is_snapshot_folder(name: str) -> bool:
    """Whether a folder is named as a store names a snapshot's: ``2026-10-26T182205Z_9b1e22d7a0c4``."""
    return isinstance(name, str) and bool(_SNAPSHOT_FOLDER.match(name))


#: What a sync service adds to the name of the second of two it holds under one name, once or more: ``x (1)``, ``x 2``,
#: ``x (conflicted copy 2026-12-01)``, ``x (Case Conflict)``. Any other name is a person's: a snapshot put aside by hand.
_ADDED_BY_A_SYNC = r"(?: \([0-9]{1,3}\)| [0-9]{1,3}| \([^()]*conflicted copy[^()]*\)| \(Case Conflict[^()]*\))+"
_SECOND_NAME = re.compile(_ADDED_BY_A_SYNC + r"\Z", re.IGNORECASE)


def _own_name(name: str) -> str:
    """The name a store gives a snapshot's folder, by the one it has now, which a sync may have added to; empty for any other folder."""
    own = _SECOND_NAME.sub("", name)
    return own if is_snapshot_folder(own) else ""


def _own_pipeline_name(name: str) -> str:
    """The same of a pipeline's folder."""
    return _SECOND_NAME.sub("", name)


@dataclass(frozen=True)
class WaitingSnapshot:
    """A snapshot that has files in a store, and is not read for want of its record or of its own name: being made, on its way in a sync, or left where making it was stopped (:meth:`FolderStore.waiting`)."""

    own: Path  #: the folder a store keeps it in, and reads it from
    folders: tuple  #: those that have files of it: its own first, where that has some, and each that a sync gave a second name
    made_now: bool = False  #: whether the note of a snapshot being made names it
    stopped: bool = False  #: whether the note that names it was left by a process of this machine that is gone: it was being made, and never will be

    @property
    def folder(self) -> Path:
        return self.folders[0]

    @property
    def renamed(self) -> tuple:
        """Those under a name that a sync gave them, or gave the pipeline's folder: nothing is read there."""
        return tuple(folder for folder in self.folders if folder != self.own)

    @property
    def record_renamed(self) -> str:
        """The name a sync gave the record in its own folder, ``snapshot (1).json``; empty where there is none."""
        stem, dot, ending = RECORD_FILE.partition(".")
        try:
            names = os.listdir(_any_length(self.own / OWN_DIR))
        except OSError:
            return ""
        return next((name for name in sorted(names) if re.fullmatch(re.escape(stem) + _ADDED_BY_A_SYNC + re.escape(dot + ending), name, re.IGNORECASE)), "")

    @property
    def recorded(self) -> bool:
        """Whether it has its record, under a name of a sync's or in a folder with one."""
        return bool(self.record_renamed) or any(_is_there(folder / OWN_DIR / RECORD_FILE) for folder in self.renamed)

    @property
    def unlisted(self) -> bool:
        """Whether what is in it cannot be seen."""
        try:
            os.listdir(_any_length(self.folder))
        except PermissionError:
            return True
        except OSError:
            pass
        return False

    @property
    def left(self) -> bool:
        """Whether it is taken for a leftover: nothing in it has changed for a day, as :meth:`FolderStore.sweep` takes it; or the process of this machine that was making it is gone, which is known at once."""
        if self.stopped and not self.recorded:
            return not self.unlisted
        return not self.unlisted and all(time.time() - _newest_in(folder) >= PENDING_FOLDER_SECONDS for folder in self.folders)

    @property
    def why(self) -> str:
        """Why it is not read, to go after the name of :attr:`folder`."""
        if self.made_now:
            return "is being made now"
        if self.unlisted:
            return "cannot be listed"
        if self.stopped and not self.recorded:
            return "was left by a `chartbook snapshot` that was stopped on this machine"
        if self.record_renamed:
            return "has its record under a name that a sync gave it"
        return "is under a name that a sync gave it" if self.folder != self.own else "has files and no record yet"


def snapshot_folders(root: Path, trees: Iterable[str], pipeline: str, wanted: Callable[[str], bool] = lambda name: True) -> list[tuple[Path, Path]]:
    """The folders of a pipeline's snapshots in a store, newest first, each with the path the store keeps its snapshot at, by a list of its folders alone: no file is looked at.

    With those that a sync gave a second name (``acme+rates (1)/``,
    ``2026-10-26T182205Z_9b1e22d7a0c4 2/``), which no reader reads.

    :param pipeline: The name of the pipeline's folder.
    :param wanted: Asked of the name a snapshot's folder has, or had before a sync gave it another.
    """
    def names_in(place: Path) -> list:
        try:
            return os.listdir(_any_length(place))
        except (FileNotFoundError, NotADirectoryError):
            return []

    found = []
    for tree in trees:
        own = root / tree / pipeline
        # Its own folder by any name the disk takes for it, and a sync's second ones
        held = [name for name in names_in(root / tree) if _folded(_own_pipeline_name(name)) == _folded(pipeline)]
        copies = [name for name in held if name != pipeline and _own_pipeline_name(name) == pipeline]
        for place in [*([own] if len(held) > len(copies) else []), *(root / tree / name for name in copies)]:
            for name in names_in(place):
                snapshot = _own_name(name)
                if snapshot and wanted(snapshot):
                    found.append((place / name, own / snapshot))
    return sorted(found, key=lambda one: (one[1].name, one[0] == one[1], str(one[0])), reverse=True)


def snapshot_folder_name(made_at: str, commit: str, later: int = 0) -> str:
    """The name of a snapshot's folder: when it was made, to the second, ``_``, and the first 12 hex digits of its commit.

    The time first, so that a sort of the folders is by when they were
    made; neither part has a ``_``, so the name splits in two at it.

    :param later: How many seconds later than *made_at* to name it: the
        next free second, when another snapshot of the commit has the name.
    :raises ValueError: If *made_at* is not a time as a snapshot writes one.
    """
    from datetime import datetime, timedelta

    when = datetime.strptime(made_at[:19], "%Y-%m-%dT%H:%M:%S") + timedelta(seconds=later)
    return f"{when:%Y-%m-%dT%H%M%S}Z_{commit[:12]}"


def pipeline_folder(pipeline: str) -> str:
    """The name of a pipeline's folder in a store: its ID with ``/`` written as ``+``.

    ``+`` is in no ID, so no two IDs share a name. The disks of macOS and
    Windows do not tell letter case apart, so an ID with a capital letter,
    and one that Windows would not take as a name (``con``, or one ending
    in ``.``), also gets ``~`` and eight hex digits of a hash of the ID: a
    name no other ID's folder can have, as no ID has a ``~``.
    """
    name = pipeline.replace("/", "+")
    lowered = name.lower()
    if lowered == name and lowered.split(".")[0] not in _RESERVED_ON_WINDOWS and not lowered.endswith((".", " ")):
        return name
    stem, dot, _ = lowered.partition(".")
    safe = f"_{lowered}" if dot and stem in _RESERVED_ON_WINDOWS else lowered
    return f"{safe}~{hashlib.sha256(pipeline.encode('utf-8')).hexdigest()[:8]}"


def what_is_wrong(content_hash: str, path: Path) -> Optional[str]:
    """What is wrong with one object, laid out as a folder; None if nothing is.

    *path* is the object's folder, with its files under their own names,
    in any store that keeps or caches objects on a disk.
    """
    files = sorted(hashing.directory_files(path))
    if not files:
        return "the object is empty"
    for file in files:
        if file.is_symlink() and not file.exists():
            return (
                f"{file.relative_to(path).as_posix()} is a link to "
                f"{link_target(file)}, which is no longer there"
            )

    cache = hashing.HashCache()  # fresh, so every byte is read
    try:
        # An asset that is one file is named by the hash of that file.
        # Its object may hold the same bytes under more than one name.
        flat = all(file.parent == path for file in files)
        if flat and all(
            hashing.hash_file(file, cache).content_hash == content_hash
            for file in files
        ):
            return None
        # An asset of several files is named by the hash of their listing
        actual = hashing.hash_files(files, path, cache).content_hash
    except OSError as error:
        return f"cannot be read: {error}"
    if actual == content_hash:
        return None
    if len(files) == 1:
        actual = hashing.hash_file(files[0], cache).content_hash

    outside = ""
    linked = [f for f in files if f.is_symlink() or f.stat().st_nlink > 1]
    if linked:
        name = linked[0].relative_to(path).as_posix()
        where = (
            f"a link to {link_target(linked[0])}"
            if linked[0].is_symlink()
            else "a hard link to a file outside the store"
        )
        outside = f". {name} is {where}, which has been rewritten"
    return f"its content is no longer what its name says (now {actual}){outside}"


#: The entry-point group a kind of store is found in, by its URL's scheme.
STORE_PLUGIN_GROUP = "chartbook.stores"


def other_store_said(one: bool = True) -> str:
    """How a store that has what this computer's stores lack comes to be read: ``CHARTBOOK_STORE`` takes the place of every store of the catalog, so it is named only where it is set."""
    those = "it" if one else "them"
    if os.environ.get("CHARTBOOK_STORE", "").strip():
        return f"point CHARTBOOK_STORE at the one that has {those}"
    return f"add the one that has {those} to your catalog with `chartbook store add NAME FOLDER`"


def where_said(store: Store) -> str:
    """Where a pin was looked for: ``in the store at ~/.chartbook/store``, or ``in your stores (default, team)``."""
    from chartbook.missing import _near_home

    entries = getattr(store, "entries", None) or ()
    if len(entries) > 1:
        return f"in your stores ({', '.join(entry.name for entry in entries)})"
    return f"in the store at {_near_home(str(entries[0].store if entries else store))}"


def store_for_url(url: str) -> Store:
    """The store a URL names: a folder, or a kind a plugin provides.

    A bare path or ``file:///`` is a :class:`FolderStore`. Another scheme is
    looked up in the entry-point group ``chartbook.stores``: an entry named
    by the scheme, whose value is a class taking the URL.

    :raises ValueError: If the URL names a kind of store nothing provides;
        the message names the scheme.
    """
    from chartbook.config import folder_of_store_url, shown_store_url, store_kind

    kind = store_kind(url)
    if kind == "s3":
        # Withdrawn in 0.6: a bucket still has the layout of 0.5, which this version reads in a folder and does not
        # write. Refused here, the one place a URL becomes a store, before anything of it is loaded or contacted
        raise StoreNotAvailableError(
            f"The store {shown_store_url(url)} is in a bucket, which is not available in ChartBook 0.6 or later.\n"
            f"Use a store in a folder: one on a network drive or in a synced folder is shared between machines. Name it in "
            f"[store] url of your settings, or in CHARTBOOK_STORE; in a catalog, in that store's url.\n"
            f"Nothing is lost: the bucket is as it was, and ChartBook 0.5 still reads and writes it."
        )
    if kind == "folder":
        return FolderStore(folder_of_store_url(url))
    plugin = _plugin_store_class(kind)
    if plugin is None:
        raise ValueError(
            f"The store {shown_store_url(url)!r} is a {kind}:// store, and nothing provides one: only a folder "
            f"store is built in, and no installed package has a `{STORE_PLUGIN_GROUP}` entry "
            f"point named {kind!r}; see the design page on stores and backends."
        )
    lacks = sorted(getattr(plugin, "__abstractmethods__", ()))
    if lacks:
        raise ValueError(
            f"The store {shown_store_url(url)!r} is a {kind}:// store, and the package that provides it was made for an "
            f"earlier ChartBook: it lacks {', '.join(lacks)}. Update that package."
        )
    return plugin(url)


@functools.lru_cache(maxsize=None)
def _plugin_store_class(kind: str):
    """The class a plugin provides for a kind of store, or None.

    Looked up once per process: the entry points are read from installed
    packages, which do not change while ChartBook runs. The first entry
    with the name wins; a package that installs two is its own problem.

    :raises ValueError: If the plugin is there and cannot be loaded, naming it.
    """
    from importlib.metadata import entry_points

    for entry in entry_points(group=STORE_PLUGIN_GROUP):
        if entry.name == kind:
            try:
                return entry.load()
            except Exception as error:  # noqa: BLE001 - whatever the plugin's import raised
                raise ValueError(
                    f"The store plugin {entry.value!r} for {kind}:// stores cannot be loaded: {error}"
                ) from None
    return None


def default_store() -> Store:
    """The store this machine's ChartBook uses.

    ``CHARTBOOK_STORE`` if it is set; otherwise ``[store] url`` in the
    user's ``~/.chartbook/settings.toml``, then in the organization's
    settings file; otherwise ``~/.chartbook/store``. A folder, or a kind a
    plugin provides; see :func:`chartbook.config.get_store_url`.
    """

    from chartbook.multi_store import Stores, selected_store

    selected = selected_store.get()
    if selected is not None:
        return selected
    stores = Stores.configured()
    if len(stores.entries) != 1 or stores.catalog is not None:
        return stores
    only = stores.default()
    only.missing_catalog = stores.missing_catalog
    return only


def __getattr__(name):
    if name == "Stores":
        from chartbook.multi_store import Stores
        return Stores
    raise AttributeError(name)
