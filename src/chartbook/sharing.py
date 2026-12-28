"""Sending one pipeline's snapshots to someone else: ``chartbook store export`` and ``store import``.

A pipeline's folder in a store (``snapshots/<pipeline>/``) is what a person
sends a collaborator, and copied by hand into another store's ``snapshots/``
it is that pipeline's snapshots there too. These two commands do the same,
checked:

- **Export** writes chosen snapshots of one pipeline into a folder laid out
  as a store, ``<to>/snapshots/<pipeline>/``: every snapshot by default, the
  newest with ``latest``, or the ones named. Each is a complete snapshot,
  every file of it in its own folder.
- **Import** copies the snapshots of such a folder, or of a pipeline's folder
  copied by hand, into this machine's store, oldest first. Every file is
  hashed as it is copied and checked against its record; a snapshot the
  store has already is not copied again, and nothing there is written over.
  A folder from a store of ChartBook 0.5 (``pipelines/<pipeline>/``, its
  files kept once) is read as it is, and each of its snapshots is written
  complete.

Only what a snapshot's record names goes: its data, its documents and its
index, never anything that runs. A snapshot a pin made from a clone is not
exported: it is the pinning machine's, not the pipeline's.
"""

from __future__ import annotations

import contextlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Union

from chartbook import _say, jsonfile
from chartbook.store import (
    snapshot_parts,
    OWN_DIR,
    RECORD_FILE,
    V2_LAYOUT,
    V3_LAYOUT,
    BuiltOnGoneError,
    EarlierLayoutError,
    FolderStore,
    KeptRecord,
    PathTooLongError,
    Store,
    StoreError,
    INCREMENTS_DIR,
    MARKER_FILE,
    README_FILE,
    _any_length,
    _increment_of,
    _not_followed,
    _on_disk_where_kept,
    _kept_files,
    is_snapshot_folder,
    pipeline_folder,
    read_kept_record,
    what_is_wrong_in,
)


class SharingError(StoreError):
    """Raised when snapshots cannot be exported or imported, saying why."""


@dataclass
class Copied:
    """What an export or an import did.

    Attributes:
        copied: Each snapshot written, as ``(pipeline, commit, made_at)``.
        there: Each that the store it went to had already.
        refused: Each that was not, with why: a file not what its record says, say.
        size_bytes: The size of the files copied; a file the store had is not counted.
    """

    copied: list = field(default_factory=list)
    there: list = field(default_factory=list)
    refused: list = field(default_factory=list)
    size_bytes: int = 0


def _folders_in(folder: Path) -> list[Path]:
    """The folders in a folder, whatever the length of its path."""
    return sorted(p for p in (folder / name for name in os.listdir(_any_length(folder))) if os.path.isdir(_any_length(p)))


def _records_in(folder: Path) -> list[KeptRecord]:
    """The snapshots' records in one pipeline's folder, oldest first, whatever the folder is named."""
    found = []
    for snapshot in (p for p in _folders_in(folder) if is_snapshot_folder(p.name)):
        path = snapshot / OWN_DIR / RECORD_FILE
        if os.path.lexists(_any_length(path)):  # a record past Windows' limit is there too; one that is no file is refused, and said
            found.append(read_kept_record(path))
    return sorted(found, key=lambda record: (record.made_at, record.folder.name))


def _pipeline_folders(source: Path) -> list[Path]:
    """The pipelines' folders a folder holds: a store's or an export's (``snapshots/*``; ``pipelines/*`` in one of ChartBook 0.5), or the one it is.

    Both names are looked under: a store of 0.5 that was moved from one of
    0.2 has a ``snapshots/`` too, with no pipeline's folder in it.
    """
    held = [source / name for name in (V3_LAYOUT.pipelines, INCREMENTS_DIR, V2_LAYOUT.pipelines) if (source / name).is_dir()]
    if held:
        return sorted(p for folder in held for p in _folders_in(folder) if not p.name.startswith("+"))
    if source.name == V3_LAYOUT.pipelines and (source.parent / INCREMENTS_DIR).is_dir():
        return _pipeline_folders(source.parent)
    if any(is_snapshot_folder(p.name) for p in _folders_in(source)):
        # One pipeline's folder in a store: the snapshots that build on these are beside it, under increments/
        increments = source.parent.parent / INCREMENTS_DIR / source.name
        return [source, increments] if source.parent.name == V3_LAYOUT.pipelines and increments.is_dir() else [source]
    return [p for p in _folders_in(source) if any(is_snapshot_folder(q.name) for q in _folders_in(p))]


def copy_snapshots(records: Iterable[KeptRecord], into: Store, echo: Callable[[str], None] = lambda line: None) -> Copied:
    """Copy snapshots, each by its record, into a store: each complete one, oldest first, then the increments on it, which keep their form and carry no count; every byte checked.

    A snapshot the store has already (its pipeline, commit and time) is not
    copied again. One whose file is not what its record says, or whose
    record is not one a store wrote, is refused and said, and the rest go.
    """
    done = Copied()
    whole: set = set()  # the complete snapshots in the store that this run wrote, or read and hashed
    # Each complete snapshot, then the increments on it, so that what an increment builds on is there before it
    for record in sorted(records, key=lambda record: (record.increment, record.made_at, record.folder.name)):
        moment = (record.pipeline, record.commit, record.made_at)
        if not record.readable:
            done.refused.append((str(record.path), "its record cannot be read"))
            continue
        if record.made_by != "snapshot":
            continue  # where a pin kept a clone's files: the pinning machine's, not the pipeline's
        what = f"{record.pipeline} at {record.commit[:7]}, made {record.made_at}"
        here = next(
            (
                kept for kept in (into.records() if hasattr(into, "records") else [])
                if kept.readable and (kept.pipeline, kept.commit, kept.made_at) == moment
            ),
            None,
        )
        if here is not None:
            try:
                here_logical = _logical_document(here.path)
                record_logical = _logical_document(record.path)
            except (OSError, ValueError) as error:
                done.refused.append((what, f"its record cannot be read: {error}"))
                continue
            if here_logical != record_logical:
                done.refused.append((what, (
                    f"the store has a different snapshot of this pipeline, commit and time already, in "
                    f"{here.folder.name}. Nothing was imported over it"
                )))
                continue
            # There only if the store's own snapshot of that moment is whole, its own files read and
            # hashed: nothing is imported over one that is not, since a snapshot's folder is not changed
            wrong = into.verify_snapshot(here.path, [asset.content_hash for asset in record.assets])
            if wrong:
                more = f" (and {len(wrong) - 1} more of its files)" if len(wrong) > 1 else ""
                # The way out is named only on what was looked at: what is being imported is read too, each
                # file of that snapshot where it is, at its size and hash
                theirs = [f"its record does not say where {gap[:19]}… is" for gap in _not_followed(record)]
                theirs += [said for asset in record.assets for _, said in what_is_wrong_in(asset)]
                if theirs:
                    way = (
                        f"What is being imported does not hold it whole either ({theirs[0]}): keep that snapshot's "
                        f"folder, {here.folder}, as it is, and import from a copy that is whole. If a sync is still "
                        f"bringing either, import again when it has"
                    )
                else:
                    way = (
                        f"If a sync is still bringing the file, import again when it has. If the file is lost, remove "
                        f"that snapshot's folder, {here.folder}, and import again: what is imported holds it whole"
                    )
                done.refused.append((what, (
                    f"the store has it already, in {here.folder.name}, and not whole: {wrong[0].message}{more}. Nothing "
                    f"was imported over it. {way}"
                )))
            else:
                done.there.append(moment)
                whole.add(str(here.path))
            continue
        why = _not_to_copy(record)
        if why is not None:
            done.refused.append((what, why))
            continue
        try:
            document = jsonfile.loads(jsonfile.read_text(_any_length(record.path)))
        except (OSError, ValueError) as error:
            done.refused.append((what, f"its record cannot be read: {error}"))
            continue
        pending = None
        counted = done.size_bytes
        try:
            on = _builds_on_there(record, into, whole)  # it keeps its form on a complete one found whole in this run
            # It carries no count of what the increments on that snapshot have added up to: that is of what snapshots
            # made in this store copied, and the next one made here counts from what its own increments carry
            pending = into.begin(record.pipeline, record.commit, record.made_at, **({"builds_on": on} if on is not None else {}))
            try:
                why = _copy_parts(document, record, pending, done)
                if why is None:
                    written = pending.write(document)
                    if on is None:
                        whole.add(str(written))  # written in this run, each file hashed as it was written
            except (BuiltOnGoneError, PathTooLongError) as error:
                if on is None:
                    raise  # it does not fit complete either
                # What it builds on went from the store meanwhile, or a file of its own does not fit under
                # increments/, one letter longer than snapshots/: written complete, every file being at hand
                pending.discard()
                pending = into.begin(record.pipeline, record.commit, record.made_at)
                done.size_bytes = counted  # what the increment had counted is counted once
                document = jsonfile.loads(jsonfile.read_text(_any_length(record.path)))
                why = _copy_parts(document, record, pending, done, allow_held=isinstance(error, PathTooLongError))
                if why is None:
                    pending.write(document)
        except (OSError, ValueError, StoreError) as error:
            why = str(error) or type(error).__name__
        except BaseException:
            if pending is not None:
                pending.discard()
            raise
        if why is not None:
            if pending is not None:
                pending.discard()
            done.size_bytes = counted
            done.refused.append((what, why))
            continue
        done.copied.append(moment)
        echo(f"{record.pipeline} at {record.commit[:7]}, made {_say.when(record.made_at)}")
    return done


def _logical_document(path: Path) -> dict:
    """A snapshot record without storage-layout fields (top-level and per-part ``stored``)."""
    raw = jsonfile.loads(jsonfile.read_text(_any_length(path)))
    if not isinstance(raw, dict):
        raise ValueError("record is not a JSON object")
    raw.pop("stored", None)
    for part in snapshot_parts(raw):
        part.pop("stored", None)
    return raw


def _builds_on_there(record: KeptRecord, into: Store, whole: set) -> Optional[str]:
    """The folder name, in the store copied into, of the complete snapshot that an increment builds on where it came from; None where it is to be written complete.

    An increment keeps its form only on a complete snapshot that was
    written in this run, or read and hashed in this run (*whole*, by its
    record's path): never on one whose files are taken on trust. Where
    what was sent holds the increment and not the complete one, the store's
    own snapshot of that name is the one, if it is whole.
    """
    if not (record.increment and record.builds_on) or getattr(into, "increments_path", lambda: None)() is None:
        return None
    source = record.folder.parent.parent.parent / V3_LAYOUT.pipelines / record.folder.parent.name / record.builds_on / OWN_DIR / RECORD_FILE
    on = read_kept_record(source) if os.path.isfile(_any_length(source)) else None
    for kept in into.records():
        # A complete one by what its record is: not one that keeps files in other folders (0.5's kind, copied in by hand)
        if not kept.complete or kept.pipeline != record.pipeline:
            continue
        same = (kept.commit, kept.made_at) == (on.commit, on.made_at) if on is not None and on.readable else kept.folder.name == record.builds_on
        if same:
            if str(kept.path) not in whole and not into.verify_snapshot(kept.path):
                whole.add(str(kept.path))
            return kept.folder.name if str(kept.path) in whole else None
    return None


def _a_link(record: KeptRecord) -> bool:
    """Whether a snapshot's record or a folder holding it is a link; for an increment, the folder of the complete snapshot it builds on, or one holding that, too. None is followed, by an import or an export."""
    folder = record.folder
    places = [record.path, record.path.parent, folder, folder.parent]
    if record.increment and record.builds_on:
        complete = folder.parent.parent.parent / V3_LAYOUT.pipelines / folder.parent.name
        places += [complete / record.builds_on, complete, complete.parent, folder.parent.parent]
    return any(place.is_symlink() for place in places)


def _not_to_copy(record: KeptRecord) -> Optional[str]:
    """Why a snapshot is not to be copied, by what a store asks of its record; None if it may be.

    Read as any record is (:func:`chartbook.snapshot.read`): its schema, its
    time, its pipeline's ID, its paths, and its folder's name, which must
    be its pipeline's and its commit's. A record or a folder that is a link
    is refused, as a reader refuses one.
    """
    from chartbook.snapshot import SnapshotError, read

    folder = record.folder
    if _a_link(record):
        return "its record, or a folder holding it or the snapshot it builds on, is a link"
    try:
        taken = read(record.path)
    except SnapshotError as error:
        return str(error)
    if folder.parent.name != pipeline_folder(taken.pipeline):
        return f"it is in the folder {folder.parent.name}, and is a snapshot of {taken.pipeline}, whose folder is {pipeline_folder(taken.pipeline)}"
    return None


def _copy_parts(document: dict, record: KeptRecord, pending, done: Copied, *, allow_held: bool = False) -> Optional[str]:
    """Put each part a record names into the snapshot being written, and give the record where each is kept now; why not, if not."""
    for part in snapshot_parts(document):
        if not isinstance(part.get("content_hash"), str):
            continue  # declared and not built
        if "stored" not in part:
            return f"its record's {part.get('id', 'part')} names {part['content_hash']}, and does not say where its files are"
        kept = _kept_files(part["stored"], record.folder.parent, record.folder.name, _increment_of(record.folder, document))
        if kept is None:
            return f"its record's {part.get('id', 'part')} says nothing a store could follow"
        at, single, files = kept
        # A folder sent by someone may hold a link to a file of this machine's: never followed
        inside = [Path(os.path.realpath(record.folder.parent))]
        if record.increment:
            # An increment's files are in two folders of what it came in: its own, and the one it builds on
            # as the folder that was given has it: a link there leads out, and is not followed
            inside.append(Path(os.path.realpath(record.folder.parent.parent.parent)) / V3_LAYOUT.pipelines / record.folder.parent.name)
        resolved = {file.location: _on_disk_where_kept(file, record.folder.parent) for file in files}
        for file in files:
            loc = resolved[file.location]
            if os.path.islink(_any_length(loc)) or not any(Path(os.path.realpath(loc)).is_relative_to(folder) for folder in inside):
                return f"{file.path} is a link, or leads out of the folder it came in"
        # A file an increment keeps in the complete one, where what was sent does not hold that one: the store's own
        # copy of it, in the complete snapshot this run found whole
        at_hand = {
            file.location: (pending._held_whole(file.content_hash, file.size_bytes) if (getattr(pending, "builds_on", None) or allow_held) and not os.path.isfile(_any_length(resolved[file.location])) else None) or resolved[file.location]
            for file in files
        }
        missing = next((file for file in files if not os.path.isfile(_any_length(at_hand[file.location]))), None)
        if missing is not None:
            return f"{missing.path} is not there"
        sources = [(file.relative, _any_length(at_hand[file.location])) for file in files]
        stored = pending.put_listed(sources, files[0].path if single else at, single)
        wrong = [
            new["path"] for new, old in zip(stored.stored["files"], files) if new["content_hash"] != old.content_hash
        ]
        if wrong or stored.content_hash != part["content_hash"]:
            return f"{(wrong or [at])[0]} is not what its record says"
        done.size_bytes += sum(
            new["size_bytes"] for new in stored.stored["files"] if new.get("kept_in") == pending.name and "kept_as" not in new
        )
        part["stored"] = stored.stored
    return None


def _is_or_is_in(path: Path, folder: Path) -> bool:
    """Whether a path is a folder or inside it, by what the disk says the folders are: the folder itself, or one the path is under, is that one.

    Not by how the two are spelled: on a disk that tells no letter case
    apart (macOS, Windows), ``STORE/sent`` is inside ``store``, and so is
    a path that reaches it through a link. A part of the path that is not
    there yet is no folder, and is passed over.
    """
    for candidate in (path, *path.parents):
        try:
            if os.path.samefile(candidate, folder):
                return True
        except OSError:
            continue
    return False


def _take_back(to: Path, before: set, made: list) -> None:
    """Remove a store that was begun in a folder and holds nothing: all of it, or none of it.

    With its ``store.json`` gone and a folder of it left, it would pass for a
    store that a sync is still bringing, and the next export would not write one.

    :param before: The names that were in the folder before.
    :param made: What goes last, in this order: files of the store's own, and
        the folders made to hold it. A folder with anything in it stays.
    """
    begun = [to / name for name in (os.listdir(to) if to.is_dir() else ()) if name not in before and name not in (MARKER_FILE, README_FILE)]
    for tree in begun:
        for folder, _, _ in os.walk(tree, topdown=False):
            with contextlib.suppress(OSError):
                os.rmdir(folder)
    if any(os.path.lexists(tree) for tree in begun):
        return
    for path in made:
        with contextlib.suppress(OSError):
            path.rmdir() if path.is_dir() else path.unlink(missing_ok=True)


def export(
    store: FolderStore,
    pipeline: str,
    to: Union[str, Path],
    which: Union[str, list, None] = None,
    echo: Callable[[str], None] = lambda line: None,
) -> Copied:
    """Write snapshots of one pipeline from a store into a folder laid out as a store: ``<to>/snapshots/<pipeline>/``.

    :param which: None for every snapshot its owner made; ``"latest"`` for
        the newest; or a list of the ones to write, each a commit (or the
        start of one) or ``commit@made_at``, the time whole or as
        `chartbook ls versions` prints it.
    :raises SharingError: If the store has no snapshot of the pipeline, or
        none of those asked for; if one that would be exported, or may be
        the newest, cannot be read; or if the folder is the store or inside
        it, holds an export of the pipeline already, or holds one laid out
        as ChartBook 0.5 laid one out.
    """
    folder = store.pipeline_path(pipeline)
    records = [r for r in store.records() if r.readable and r.made_by == "snapshot" and r.pipeline == pipeline]
    if not records:
        raise SharingError(f"The store at {store} has no snapshot of {pipeline} (its folder would be {folder.name}).")
    from chartbook.snapshot import unreadable_newer
    from chartbook.transfer import _unread_of

    if which == "latest":
        records = [max(records, key=lambda r: (r.made_at, r.folder.name))]
        newer = [folder for folder in store.unrecorded(pipeline) if folder.name > records[0].folder.name]
        if newer:
            raise SharingError(
                f"A newer snapshot of {pipeline} has files and no record yet, so nothing was exported: {newer[-1]}. If a sync is "
                f"still bringing it, or it is being made now, export again once that has finished. If making it was stopped, "
                f"remove that folder; or name the snapshot to export, with --snapshot."
            )
        unread = unreadable_newer(store, pipeline, records[0])
        if unread:
            raise SharingError(f"{unread[:1].upper()}{unread[1:]}. Nothing was exported.")
    elif which:
        chosen = []
        for asked in which:
            commit, _, made_at = str(asked).partition("@")
            # The time as a record holds it, or as it is printed (`2026-10-13 18:22 UTC`), which is the start of that one
            made_at = made_at.strip().removesuffix("UTC").strip().replace(" ", "T")
            matched = [r for r in records if r.commit.startswith(commit) and r.made_at.startswith(made_at)]
            if not matched:
                raise SharingError(f"The store at {store} has no snapshot of {pipeline} at {asked}.")
            chosen += [r for r in matched if r not in chosen]
        records = chosen
    else:
        unread = _unread_of(store, pipeline)
        if unread:
            raise SharingError(
                f"A snapshot of {pipeline} cannot be read, so nothing was exported: {str(unread[0][1]).rstrip('.')}. If a sync "
                f"is still bringing it, export again once it has finished; or name the snapshots to export, with --snapshot."
            )
    to = Path(to).expanduser().resolve()
    # Not into the store it comes from, as an import refuses the store it goes into: a second store written
    # under this one's folders is one that no command lists, checks or clears
    inside = Path(os.path.realpath(store.root))
    if to == inside or to.is_relative_to(inside) or _is_or_is_in(to, inside):
        raise SharingError(f"{to} is in the store it would be exported from, {store}: export into a folder outside it.")
    target = FolderStore(to)
    try:
        target.check_writable()
    except EarlierLayoutError:
        # An export, or a store, that ChartBook 0.5 wrote there: nothing is added to one
        raise SharingError(
            f"{to} holds a store or an export of ChartBook 0.5 ({V2_LAYOUT.pipelines}/): export into another folder."
        ) from None
    there = target.pipelines_path() / folder.name
    if there.exists() and any(there.iterdir()):
        raise SharingError(f"{there} is there already: export into another folder.")
    makes_it = target.layout() is None
    before = set(os.listdir(to)) if to.is_dir() else set()
    not_there = [path for path in (to / MARKER_FILE, to / README_FILE, to, *to.parents) if not os.path.lexists(path)]
    done = copy_snapshots(records, target, echo)
    if makes_it and not done.copied:
        _take_back(to, before, not_there)  # every one was refused: a folder with no snapshot in it is nothing to send
    if makes_it and target.layout() is not None:
        target.set_owner("")  # it is to be sent to someone: it says nothing of who made it
    return done


def import_snapshots(store: FolderStore, source: Union[str, Path], echo: Callable[[str], None] = lambda line: None) -> Copied:
    """Copy the snapshots a folder holds into a store: an export, a store, or a pipeline's folder copied by hand.

    :raises SharingError: If the folder holds no snapshot.
    :raises EarlierLayoutError: If the store is laid out as ChartBook 0.5
        laid one out: no snapshot is made in one.
    """
    source = Path(source).expanduser().resolve()
    if not source.is_dir():
        raise SharingError(f"{source} is not a folder.")
    store.check_writable()
    inside = Path(os.path.realpath(store.root))
    trees = [inside / tree.relative_to(store.root) for tree in store._trees()]
    if (
        source == inside or source.is_relative_to(inside) or any(source.is_relative_to(tree) for tree in trees)
        or any(_is_or_is_in(source, folder) for folder in (inside, *trees))  # spelled in another letter case, or through a link
    ):
        raise SharingError(f"{source} is in the store it would be imported into.")
    records = [record for folder in _pipeline_folders(source) for record in _records_in(folder)]
    if not records:
        raise SharingError(
            f"{source} holds no snapshot: a pipeline's folder from a store (its snapshots' folders, each with "
            f"_chartbook/{RECORD_FILE}), or a folder `chartbook store export` wrote."
        )
    return copy_snapshots(records, store, echo)
