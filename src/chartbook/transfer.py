"""Verified copying between Store implementations, without shared physical references."""
from __future__ import annotations
import os
from pathlib import Path
from typing import NamedTuple
from chartbook import _say, jsonfile, snapshot
from chartbook.store import BuiltOnGoneError, PathTooLongError, StoreError, _any_length, pipeline_folder, snapshot_parts


class NotWholeThere(StoreError):
    """A snapshot that the store it was to be copied to has already, and not whole: a file of its own there is missing, or has other bytes.

    Nothing is written over it, since a snapshot's folder is not changed
    once its record is written. Whoever was copying says what that means
    for them (``store move``, ``store import``, a snapshot sent to several
    stores). ``str()`` says which store, which snapshot and which file.

    Attributes:
        taken: The snapshot that was to be copied.
        store: The store that has it already.
        record: Its record there.
        problems: What is wrong with its own files there, as ``store verify`` says it.
    """

    def __init__(self, taken, store, record, problems: list):
        self.taken, self.store, self.record, self.problems = taken, store, Path(record), problems
        more = f" (and {len(problems) - 1} more of its files)" if len(problems) > 1 else ""
        super().__init__(
            f"The store at {store} has the snapshot of {taken.pipeline} made {taken.made_at} already, in "
            f"{self.record.parent.parent.name}, and not whole: {problems[0].message}{more}"
        )


def _complete_first(taken_and_where):
    """A sort key for snapshots of one store: each complete one, then the increments, so that what an increment builds on is there before it; oldest first in each."""
    taken, source = taken_and_where
    asked = getattr(source, "builds_on", None)
    return (asked is not None and asked(taken.path) is not None, taken.made_at)


def _builds_on_there(taken, source, target, whole):
    """The folder name, in the target, of the complete snapshot that a snapshot kept as an increment in the source builds on; None where the target has none, or keeps no increments, and it is written complete there."""
    asked = getattr(source, "builds_on", None)
    complete = asked(taken.path) if asked is not None else None
    if complete is None or getattr(target, "increments_path", lambda: None)() is None:
        return None
    try:
        on = snapshot.read(complete)
    except (snapshot.SnapshotError, OSError):
        return None  # gone from the source: every file of the increment that is left is copied, complete
    for record in target.records():
        # A complete one by what its record is: not one that keeps files in other folders (0.5's kind, copied in by hand)
        if record.complete and (record.pipeline, record.commit, record.made_at) == (on.pipeline, on.commit, on.made_at):
            # Only on a complete one written in this run, or read and hashed in it: never on files taken on trust
            if str(record.path) not in whole and not target.verify_snapshot(record.path):
                whole.add(str(record.path))
            if str(record.path) not in whole:
                return None
            return record.folder.name
    return None


def _readable_snapshots(store) -> list:
    """Read every readable snapshot record in *store*, skipping unreadable records."""
    found = []
    for p in store.all_snapshot_files() + store.pinned_snapshot_files():
        try:
            found.append(snapshot.read(p))
        except snapshot.SnapshotError:
            continue
    return found


def _unread_of(store, pipeline: str) -> list:
    """The records in a pipeline's folders of a store that cannot be read: a sync that has not finished, or a later ChartBook's."""
    found = []
    for path in store.all_snapshot_files() + store.pinned_snapshot_files():
        if path.parent.parent.parent.name == pipeline_folder(pipeline):
            try:
                snapshot.read(path)
            except snapshot.SnapshotError as error:
                found.append((path, error))
    return found


def copy_snapshot(taken, source, target, complete=False, whole=None, decides=False):
    """Copy one snapshot into another store, each file checked by its hash as it is written; its record there.

    One the target has already is left as it is, and is there only if its
    own files are whole, read and hashed (:class:`NotWholeThere` otherwise).

    :param complete: Write it complete, whatever it is in the source.
    :param decides: For a snapshot that is being made and sent to several
        stores (:func:`chartbook.snapshot.make`): the target decides for
        itself whether it keeps it complete or as an increment, from its
        own snapshots, by the one rule
        (:func:`chartbook.snapshot.to_be_kept`). Without it a copy keeps
        the form it has in the source (``store move``).
    """
    whole = whole if whole is not None else set()  # the complete snapshots in the target that this run wrote, or read and hashed
    existing = _readable_snapshots(target)
    for held in existing:
        if (held.pipeline, held.commit, held.made_at) == (taken.pipeline, taken.commit, taken.made_at):
            def logical(value):
                raw = value.to_document()
                for part in snapshot_parts(raw):
                    part.pop("stored", None)
                return raw
            if logical(held) != logical(taken):
                raise StoreError(f"Conflicting snapshot in target: {taken.pipeline} at {taken.commit}")
            # There only if the target's own snapshot of that moment is whole, each of its own files read
            # and hashed where its record says it is: another snapshot's copy of the same bytes, or a
            # file of the right size and other bytes, does not make it so
            problems = target.verify_snapshot(held.path, taken.hashes())
            if problems:
                raise NotWholeThere(taken, target, held.path, problems)
            whole.add(str(held.path))
            return held.path
    document = jsonfile.loads(jsonfile.read_text(_any_length(taken.path)))
    # Where the target decides, its kind is said once every file of it is put, as for the store it was made in
    by_rule = (
        decides and not complete and document.get("made_by", "snapshot") == "snapshot"
        and getattr(target, "increments_path", lambda: None)() is not None
    )
    # Otherwise it keeps its form: an increment in the source is one in the target, on the same complete snapshot,
    # where the target has that one; where it has not, it is written complete, every file being at hand
    on = None if complete or by_rule else _builds_on_there(taken, source, target, whole)
    # It carries no count of what the increments on that snapshot have added up to: that is of what snapshots
    # made in the target copied, and the next one made there counts from what the target's own increments carry
    pending = target.begin(
        taken.pipeline, taken.commit, taken.made_at, made_by=document.get("made_by", "snapshot"),
        **({"builds_on": on} if on is not None else {}), **({"undecided": True} if by_rule else {}),
    )
    try:
        for part in snapshot_parts(document):
            if not part.get("content_hash"):
                continue
            stored = part.get("stored")
            if not isinstance(stored, dict):
                raise StoreError("Snapshot has no physical file listing; migrate its source store first")
            single = stored.get("single", False)
            files = stored.get("files", [])
            if not files:
                raise StoreError("Snapshot has an empty file listing")
            name = Path(files[0]["path"]).name if single else None
            # From the snapshot's own copy, where it has it whole
            kept = source.files(part["content_hash"], taken.pipeline, name=name, snapshot=(taken.commit, taken.made_at))
            place = files[0]["path"] if single else stored.get("at", "")
            # Each file from where the source keeps it, by its path inside the asset: no folder is gathered
            result = pending.put_listed([(file.relative, str(file.location)) for file in kept.files], place, single)
            if result.content_hash != part["content_hash"]:
                raise StoreError(f"Copy of {part.get('id', 'documents')} failed hash verification")
            part["stored"] = result.stored
        if by_rule:
            decided = snapshot.to_be_kept(target, taken)
            if decided.increment:
                pending.keep_as_increment(decided.builds_on, decided.increments_bytes)
        try:
            path = pending.write(document)
        except BuiltOnGoneError:
            # What it builds on went from the target meanwhile: written complete
            pending.discard()
            return copy_snapshot(taken, source, target, complete=True, whole=whole)
        for origin in source.origins(taken.commit, snapshot.record_name(taken.subdirectory)):
            target.note_origin(taken.commit, snapshot.record_name(taken.subdirectory), origin)
        if getattr(pending, "builds_on", None) is None:
            whole.add(str(path))
        return path
    except PathTooLongError:
        was_increment = on is not None or getattr(pending, "builds_on", None) is not None
        pending.discard()
        if not was_increment:
            raise  # it does not fit complete either
        # A file of its own does not fit under increments/, one letter longer than snapshots/: written complete
        return copy_snapshot(taken, source, target, complete=True, whole=whole)
    except BaseException:
        pending.discard()
        raise


def _same_place(a, b):
    """Whether two stores are one: two names for a folder (letter case, a link) or for a bucket."""
    if getattr(a, "bucket", None) is not None and getattr(b, "bucket", None) is not None:
        def place(store):
            options = getattr(store, "options", None) or {}
            endpoint = str(options.get("endpoint") or "").rstrip("/")  # none is AWS
            return store.bucket, str(getattr(store, "prefix", "") or "").strip("/"), endpoint
        return place(a) == place(b)
    first, second = getattr(a, "root", None), getattr(b, "root", None)
    if isinstance(first, Path) and isinstance(second, Path):
        try:
            return os.path.samefile(first, second)
        except OSError:
            return False
    return str(a) == str(b)


def _check_writable(store):
    """Stop before anything is copied if a store is one this ChartBook reads and does not write (a folder store of 0.5)."""
    check = getattr(store, "check_writable", None)
    if check is not None:
        check()


def sends_to(stores, pipeline):
    """The names of the stores a pipeline's next snapshots are written to, as the catalog routes them."""
    default = stores.default_entry()
    return [entry.name for entry in stores.entries if pipeline in entry.pipelines] or ([default.name] if default is not None else [])


def _one_note(one, other):
    """Two stores' notes of the same project as one: what either names is kept, and who and when is as the one used last says."""
    import dataclasses

    # A note of this version says a day, and one from before says none: the newer kind is the later
    first, last = sorted((other, one), key=lambda root: root.last_used)
    snapshots = set(first.snapshots or ()) | set(last.snapshots or ())
    # A note with no snapshot list keeps the newest holder of each object: listed pins on either side are kept beside that rule
    keep_newest = first.keeps_newest() or last.keeps_newest()
    return dataclasses.replace(
        last,
        hashes=tuple(set(first.hashes) | set(last.hashes)),
        snapshots=None if keep_newest and not snapshots else tuple(snapshots),
        labelled=tuple(set(first.labelled or ()) | set(last.labelled or ())),
        commits=tuple(set(first.commits) | set(last.commits)),
        keep_newest=keep_newest and bool(snapshots),
    )


class LeftIn(NamedTuple):
    """A store that holds a pipeline too and that a move left as it is, since it is not this user's: its name, whose it is (``which you only read``), and how many snapshots of the pipeline it has."""

    store: str
    whose: str
    snapshot_count: int


class Moved(NamedTuple):
    """What a move took, or would take: how many snapshots, their bytes, and the stores it left as they are."""

    snapshot_count: int
    size_bytes: int
    left: tuple[LeftIn, ...] = ()


def _whose(entry, keep: bool) -> str:
    """Why nothing is to be taken out of a store, where it is not this user's: read-only in the catalog, or another person's by its label; empty where it is theirs, or says nobody's.

    As for ``store gc``: what is in a store is its owner's to take out.
    """
    from chartbook.config import get_person, same_person
    from chartbook.multi_store import why_unread

    if entry.read_only:
        return "which you only read"
    try:
        unread = why_unread(entry)  # its store.json, which says whose it is, may not be there yet
        if unread:
            raise StoreError(f"Whose store {entry.name!r} is cannot be told: {unread}. Nothing was moved; `--keep` copies.")
        owner = entry.store.owner()
    except StoreError:
        if keep:
            return ""  # nothing is taken out of it
        raise
    return f"which is {owner}'s" if owner and not same_person(owner, get_person()) else ""


def _nothing_of_yours(entry, pipeline, to, route) -> StoreError:
    """What is said where only a store that is not this user's holds the pipeline, and it was to be moved out of there."""
    from chartbook.missing import _quoted

    if entry.read_only:
        copy = f"chartbook store move {_quoted(pipeline)} --to {_quoted(to)} --keep"
        return StoreError(
            f"{entry.name} is read-only for you, so nothing was moved out of it. To copy {pipeline} to {to}, and leave it in {entry.name} too:\n"
            + (f"  {copy}" if route else f"  {copy} --no-route")
        )
    return StoreError(
        f"The store {entry.name!r} is {entry.store.owner()}'s, and only its owner takes anything out of it: nothing was moved. "
        f"`--keep` copies {pipeline} to {to!r} and leaves it there too. If the store is yours now, "
        f"`chartbook store own {entry.name}` first."
    )


def _refuse_unread(entry, pipeline, unread) -> None:
    if unread:
        # Moved without it, it would be left there, and the files it shares with the others removed. In the
        # store moved to, it may be one of those that are to be copied
        raise StoreError(
            f"A snapshot of {pipeline} in {entry.name!r} cannot be read, so nothing was moved: {str(unread[0][1]).rstrip('.')}. "
            f"If a sync is still bringing it, move again once it has finished; `chartbook store verify` says more."
        )


def move(pipeline, stores, to, *, keep=False, dry_run=False, route=True) -> Moved:
    """Copy a pipeline's snapshots to the store *to*, and take them out of the others that are this user's, unless *keep*.

    A store that is somebody else's is left as it is, and stays in the
    catalog, where it goes on serving what it has. Where no store of this
    user's but *to* holds the pipeline, *keep* copies it from there.
    """
    from chartbook.identity import validate_pipeline_id
    validate_pipeline_id(pipeline)
    target_entry = stores.named(to)
    if target_entry.read_only:
        raise StoreError(f"{to} is read-only for you, so nothing is moved into it.")
    stores.for_writing(pipeline, [to])
    if route and stores.catalog:
        # The catalog is rewritten once the copies are made: found out now that it can be read, edited and
        # written, before anything is copied, in a dry run too
        from chartbook.catalog_config import check_route
        try:
            check_route(pipeline, [to], stores.catalog)
        except (OSError, ValueError) as error:
            raise StoreError(
                f"{str(error).rstrip('.')}. `chartbook store move` rewrites the catalog to send {pipeline} to {to!r}, "
                f"so nothing was moved. Put the file right and move again, or move with --no-route and leave the "
                f"catalog as it is."
            ) from None
    target = target_entry.store
    _check_writable(target)
    # A store that is away may hold snapshots of the pipeline, its newest among them: a move that passed it over
    # would say it had moved the pipeline, and send its next snapshots elsewhere, with those left behind. And a
    # move into one would make its folder anew where its drive is not mounted. The catalog's default store is away
    # too where its folder is missing and it is no store yet to be made (NamedStore.away). Said before anything
    # is copied, routed or counted, in a dry run too. The store moved into is away only where this machine has
    # seen it (NamedStore.gone_from_here), as for a snapshot: a new store, in a folder whose parent is not made
    # yet, is made by the move as by the first snapshot written to it
    away = [entry for entry in stores.entries if (entry.gone_from_here if entry is target_entry else entry.away)]
    if away:
        from chartbook.lock import once_it_is_there
        from chartbook.missing import _quoted

        one = len(away) == 1
        with_options = "".join(option for option, given in ((" --keep", keep), (" --no-route", not route), (" --dry-run", dry_run)) if given)
        first = next((entry for entry in away if entry.reachable), None)  # the default store, whose folder is missing
        raise StoreError("\n".join([
            f"The store{'' if one else 's'} {', '.join(entry.name for entry in away)} cannot be reached"
            + (
                f", and may hold snapshots of {pipeline}" if target_entry not in away
                else f", and {pipeline} is to be moved there" if one
                else f", and may hold snapshots of {pipeline}, or {'is' if target_entry in away else 'are'} where it is to be moved"
            )
            + ". Nothing was moved.",
            *once_it_is_there([entry.name for entry in away], f"chartbook store move {_quoted(pipeline)} --to {_quoted(target_entry.name)}{with_options}"),
            *([f"If {first.name} is a new store that has never been made, make its folder: {first.store}"] if first is not None else []),
        ]))
    sources, not_yours = [], []
    for entry in stores.entries:
        unread = _unread_of(entry.store, pipeline)
        if entry is target_entry:
            _refuse_unread(entry, pipeline, unread)
            continue
        waiting = entry.store.waiting(pipeline) if not keep and hasattr(entry.store, "waiting") else []
        chosen = [t for t in _readable_snapshots(entry.store) if t.pipeline == pipeline]
        if not (unread or waiting or chosen):
            continue
        if chosen and _same_place(entry.store, target):
            # Its records would be taken for the copies, then removed with their files
            raise StoreError(f"Stores {entry.name!r} and {to!r} are one store under two names; nothing was moved")
        whose = _whose(entry, keep)
        if whose:
            if chosen or unread:
                not_yours.append((entry, chosen, whose, unread))
            continue
        _refuse_unread(entry, pipeline, unread)
        if waiting:
            raise StoreError(
                f"A snapshot of {pipeline} in {entry.name!r} {waiting[0].why}, so nothing was moved: {waiting[0].folder}. "
                f"{entry.store.until_it_is_read(waiting[0])}. Then move again; or copy the others now, with --keep."
            )
        if not keep:
            _check_writable(entry.store)  # nothing is removed from a store of 0.5: found out before anything is copied
        sources.append((entry, chosen))
    if keep and not sources:
        for entry, chosen, _, unread in not_yours:
            _refuse_unread(entry, pipeline, unread)
            sources.append((entry, chosen))
        not_yours = []
    left = tuple(
        LeftIn(entry.name, whose, len({(t.commit, t.made_at) for t in chosen}) + len(unread)) for entry, chosen, whose, unread in not_yours
    )
    # Each snapshot once, and each object's bytes once, however many of the stores hold a copy of it
    moments: set = set()
    sizes: dict = {}
    for entry, chosen in sources:
        moments.update((t.commit, t.made_at) for t in chosen)
        for content_hash in set().union(*(t.hashes() for t in chosen)):
            if content_hash not in sizes:
                sizes[content_hash] = entry.store.size_of(content_hash)
    count, total = len(moments), sum(sizes.values())
    if not sources:
        held = _readable_snapshots(target)
        if not any(t.pipeline == pipeline for t in held):
            if not_yours:
                raise _nothing_of_yours(not_yours[0][0], pipeline, to, route)
            raise StoreError(f"No store has a snapshot of {pipeline}.")
        # Every snapshot of this user's is in the target already. The catalog is rewritten only where it sends the
        # pipeline's next snapshots somewhere else: a move with nothing to move, to where they go, changes nothing
        if sends_to(stores, pipeline) == [to]:
            return Moved(0, 0, left)
    if dry_run:
        return Moved(count, total, left)
    # Copy and verify every snapshot and note before removing anything.
    whole: set = set()
    for entry, chosen in sources:
        for taken in sorted(chosen, key=lambda taken: _complete_first((taken, entry.store))):
            try:
                copy_snapshot(taken, entry.store, target, whole=whole)
            except NotWholeThere as error:
                raise StoreError(
                    f"{error}. Nothing was removed from where it came from. If a sync is still bringing it, wait "
                    f"for the sync to finish and move again; `chartbook store verify` there lists everything "
                    f"missing or damaged."
                ) from None
            for origin in entry.store.origins(taken.commit, snapshot.record_name(taken.subdirectory)):
                target.note_origin(taken.commit, snapshot.record_name(taken.subdirectory), origin)
        from chartbook.store import _snapshot_triple

        moments = {(t.commit, t.made_at) for t in chosen}
        hashes = set().union(*(t.hashes() for t in chosen))
        # Every note there is read first: one that cannot be (half synced) stops the move, and is not written over
        there = {note.note: note for note in target.roots()}
        for root in entry.store.roots():
            noted = {_snapshot_triple(item)[1:] for item in (root.snapshots or ())}
            if hashes.intersection(root.hashes) or moments.intersection(noted):
                # The same file's name there: a note is of one project on one computer, whichever store it is in
                previous = there.get(root.note)
                target.put_root(root if previous is None else _one_note(root, previous))
        # Each snapshot was verified where it is: one written just now by each file's hash as it was written,
        # one that was there already by reading its own files (copy_snapshot). And now every asset of them,
        # by its hash, as a read of this pipeline finds it in the target: nothing is removed from the source
        # for an asset the target's records name and do not hold
        problems = target.verify(sorted(hashes), pipeline)
        if problems:
            raise StoreError(
                f"The store at {target} does not hold {pipeline} whole after the copy: {problems[0].content_hash[:19]}… "
                f"{problems[0].message}. Nothing was removed from where it came from."
            )
    if route and stores.catalog:
        # Before anything is removed: a catalog that cannot be rewritten after all (it was seen to be one
        # that can, before the copies) then leaves every snapshot where it was, and in the target too,
        # which a second move finds there. Routed after the removal, a failure left the pipeline moved
        # and its next snapshot sent to the store it had left
        from chartbook.catalog_config import route as set_route
        try:
            set_route(pipeline, [to], stores.catalog)
        except (OSError, ValueError) as error:
            raise StoreError(
                f"{_say.count(count, 'snapshot')} of {pipeline} {'is' if count == 1 else 'are'} copied to {to!r}, and the catalog could not be rewritten to "
                f"send it there ({str(error).rstrip('.')}). Nothing was removed from where they came from, and the "
                f"catalog's routing is as it was: put {stores.catalog} right and move again."
            ) from None
    if not keep:
        for entry, chosen in sources:
            # Oldest first lets a store that keeps each file once (a bucket) preserve files referenced by remaining snapshots.
            # Increments first: what one builds on is there for as long as it is
            for taken in sorted(chosen, key=lambda t: (not _complete_first((t, entry.store))[0], t.made_at)):
                entry.store.remove_snapshot(taken.path)
    stuck = []
    if not keep and sources:
        # Clearing a record leaves its files for a tidy: this pipeline's go now, and no other's,
        # once the target is seen to hold every record still
        try:
            held = {(t.commit, t.made_at) for t in _readable_snapshots(target)
                    if t.pipeline == pipeline}
        except (snapshot.SnapshotError, ValueError, StoreError, OSError) as error:
            raise StoreError(f"Moved {_say.count(count, 'snapshot')} of {pipeline}, but {to!r} could not be read again ({error}); "
                             f"the sources' files are left as they are") from None
        missing = [t for _, chosen in sources for t in chosen if (t.commit, t.made_at) not in held]
        if missing:
            raise StoreError(f"Moved {_say.count(count, 'snapshot')} of {pipeline}, but {to!r} no longer lists one made {missing[0].made_at}; "
                             f"the sources' files are left as they are")
        for entry, _ in sources:
            try:
                entry.store.tidy_pipeline(pipeline)
            except (StoreError, OSError) as error:
                stuck.append(f"{entry.name}: {error}")
    if stuck:
        raise StoreError(f"Moved {_say.count(count, 'snapshot')} of {pipeline} to {to}, but some of their files are left behind. {' '.join(stuck)}")
    return Moved(count, total, left)
