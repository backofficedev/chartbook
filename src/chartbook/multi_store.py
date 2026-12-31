"""Machine catalogs and federation above the unchanged Store plugin contract."""
from __future__ import annotations

import contextlib
import contextvars
import itertools
import os
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from chartbook import hashing, jsonfile, looking, tomlfile
from chartbook.store import (FolderStore, NoWritableStoreError, ObjectNotFoundError, ReadOnlyStoreError, StoreError, StoreNotAvailableError,
                            StoreUnreachableError, store_for_url)


#: What ``[stores.NAME]`` of a ``catalog.toml`` may say
STORE_KEYS = ("url", "read_only", "pipelines")

settings_warnings = set()

selected_store = contextvars.ContextVar("chartbook_selected_store", default=None)


@dataclass(frozen=True)
class OwnStore:
    """A store of one's own that is not in the catalog yet: the name it would have there, and its folder as it would be written."""

    name: str
    url: str

    def typed(self) -> str:
        """The folder as a command has it: from ``~`` where it is in the user's home, which `chartbook store add` reads on every system."""
        from chartbook.missing import _quoted

        folder = os.path.expanduser(self.url)
        try:
            inside = os.path.relpath(folder, Path.home())
        except (RuntimeError, ValueError):  # no home, or another drive
            return _quoted(self.url)
        if not os.path.isabs(folder) or inside == os.curdir or inside.split(os.sep)[0] == os.pardir:
            return _quoted(self.url)
        return f"~/{_quoted(Path(inside).as_posix())}" if os.name != "nt" else _quoted(f"~/{Path(inside).as_posix()}")


def _is_the_folder(entry, store) -> bool:
    """Whether a store listed is in the folder of another, by whichever link each is reached."""
    one, other = getattr(entry.store, "root", None), getattr(store, "root", None)
    if one is None or other is None:
        return False
    with contextlib.suppress(OSError):  # by the folder itself, where it is there: a disk may ignore letter case
        return os.path.samefile(one, other)
    return os.path.realpath(one) == os.path.realpath(other)


def may_write(store) -> bool:
    """Whether the system lets this user write to a store that is there, asked without a try: False is certain, and True may be wrong (on Windows, on a network share)."""
    from chartbook.store import OWN_DIR

    if not isinstance(store, FolderStore) or not os.path.isdir(store.root):
        return True
    held = store.root / OWN_DIR  # each snapshot is written there first
    return os.access(held if held.is_dir() else store.root, os.W_OK)


def somebody_elses(store) -> str:
    """Whose a store is, where it says that it is another person's; empty where it is this user's, or says nobody's."""
    from chartbook._answer_results import is_you, owner_of

    owner = owner_of(store) if isinstance(store, FolderStore) else None
    return owner if owner and not is_you(owner) else ""


@dataclass
class NamedStore:
    name: str
    url: str
    store: object
    read_only: bool = False
    pipelines: tuple[str, ...] = ()
    create: bool = False
    unavailable: bool = False

    @property
    def reachable(self):
        from chartbook.store import MARKER_FILE, _any_length, marker_there

        if self.unavailable:
            return False
        # Its marker is asked for first, and alone where a store is there: a list of versions asks for each pipeline
        if not isinstance(self.store, FolderStore) or marker_there(self.store.root):
            return True
        try:
            there = looking.is_dir(self.store.root)
            if there:
                looking.exists(_any_length(os.path.join(self.store.root, MARKER_FILE)))
        except OSError:  # its folder or one above it may not be opened, or its share does not answer: away, as a drive that is not mounted is
            return False
        if there:
            return not emptied(self.store)
        return self.create and not self.read_only

    @property
    def away(self) -> bool:
        """Whether the store cannot be read now though it is, or may well be, a store that has been made: asked by what must not go on without it (an update that would move a pin back, a move of a pipeline, a note of a lockfile).

        A store that is unreachable is away. And so may the catalog's
        default store be (the first that is not read-only), which is "reachable" with no folder because its
        folder is made when it is first written to. Its folder being
        missing is a store yet to be made, on a new machine, or one on a
        drive that is not mounted, and three things tell the second: this
        machine has seen the store there before (:func:`_remember`), the
        catalog sends pipelines to it, or the folder it is in is missing
        too. A folder that is there and empty, as a mount point with
        nothing mounted is, cannot be told from a new store, and is one.
        """
        if not self.reachable:
            return True
        if not self.create or not isinstance(self.store, FolderStore) or looking.is_dir(self.store.root):
            return False
        return bool(self.pipelines) or not looking.is_dir(self.store.root.parent) or _seen_here(self.store.root)

    @property
    def gone_from_here(self) -> bool:
        """Whether nothing may be written to the store now: it is unreachable, or it is the catalog's default store, the first that is not read-only, its folder is missing, and this machine has seen a store there (:func:`seen_and_missing`).

        Asked by what would make the store's folder: a snapshot, a move into
        it. The other signs that the default store is away (:attr:`away`)
        are not asked here: a new user's own store, in a folder whose
        parent is not made yet, or one a catalog from a colleague routes a
        pipeline to, is made by the first snapshot written to it.
        """
        if self.create and not self.read_only and not self.unavailable:
            if seen_and_missing(self.store):  # its marker is asked for once, where a store is there
                return True
            return isinstance(self.store, FolderStore) and bool(why_not_looked_at(self.store))
        return not self.reachable or (self.create and seen_and_missing(self.store))


def why_not_looked_at(store) -> str:
    """What the system says where it cannot be told whether a store is there (its folder or one above it that may not be opened, a share that does not answer); empty where it can."""
    from chartbook.store import MARKER_FILE, _any_length, marker_there

    if not isinstance(store, FolderStore) or marker_there(store.root):
        return ""
    try:
        looking.exists(_any_length(os.path.join(store.root, MARKER_FILE)))
    except OSError as error:
        return error.strerror or str(error)
    return ""


def why_unread(entry, alone: bool = False) -> str:
    """Why the notes of a store of the catalog cannot be read now, for what must not go on without them (``store gc``); empty where they can, or it is a store yet to be made.

    A folder with no ``store.json`` is what a drive that is not mounted
    leaves of a store, or a sync that has not finished: one where this
    machine has seen a store, or that holds some of a store's folders. And
    a store yet to be made is taken to be away where there is any doubt
    (:attr:`NamedStore.away`), but where it is the only one (*alone*):
    there is then nothing its notes could keep.

    :raises StoreError: If it is laid out in two ways at once, or a move of
        it was cut short: saying so, and what to do.
    """
    if entry.unavailable:
        return "it does not answer"
    store = entry.store
    if not isinstance(store, FolderStore):
        return ""
    from chartbook.config import without_credentials

    named = without_credentials(str(store))
    closed = why_not_looked_at(store)
    if closed:
        return f"{named} cannot be opened ({closed})"
    if not looking.is_dir(store.root):
        return f"{named} is not there" if (entry.gone_from_here if alone else entry.away) else ""
    from chartbook.store import MARKER_FILE, OWN_DIR, V2_LAYOUT, V3_LAYOUT, _any_length, holds_v2

    try:
        holds = {name.casefold() for name in os.listdir(_any_length(store.root))}
    except OSError as error:
        return f"{named} cannot be opened ({error.strerror or error})"
    if MARKER_FILE in holds:
        return ""
    if holds & {V3_LAYOUT.pipelines, "increments", V2_LAYOUT.pipelines, V2_LAYOUT.roots, OWN_DIR}:
        store._check_layout()
        # The layout its folders have: under another's, its snapshots would be passed over
        schema = (V2_LAYOUT if holds_v2(store.root) else V3_LAYOUT).schema
        return (
            f"{named} has no {MARKER_FILE}, which a sync may still be bringing. If it is lost for good, put one there "
            f"that holds {jsonfile.dumps({'schema': schema})}"
        )
    return f"{named} has no store in it, and had one" if not alone and _seen_here(store.root) else ""


def refuse_a_missing_catalog(store) -> None:
    """Stop where a store stands in for a catalog that the settings name and that is not there (``missing_catalog``), before it is asked which snapshots there are.

    What a pin names is found by its hash, and is the same bytes in any
    store: that is read as ever. Which snapshot is the newest, or what there
    is, only the stores that the catalog lists can say.

    :raises CatalogNotThereError: Naming the catalog and what to do.
    """
    missing = getattr(store, "missing_catalog", None)
    if missing is None:
        return
    from chartbook.config import catalog_not_there_said
    from chartbook.store import CatalogNotThereError

    raise CatalogNotThereError(catalog_not_there_said(missing))


def seen_and_missing(store) -> bool:
    """Whether a store's folder is missing where this machine has seen a store (:func:`_remember`): its drive is not mounted, or its sync has not started, and a write would make it anew at that path."""
    return isinstance(store, FolderStore) and _nothing_of_a_store_in(store.root) and _seen_here(store.root)


def closed_and_not_known(store, first: bool = False) -> str:
    """Why a store that may not be opened cannot be told from one that holds what is looked for: what the system says of it; empty where it can be opened, or where nothing tells that this machine ever had a store there.

    :param first: Whether it is the store that is written to, the first of the
        catalog, or the only one. A folder that is there and closed is then
        never taken for a store yet to be made.
    """
    why = why_not_looked_at(store)
    return why if why and (first or _seen_here(store.root)) else ""


def emptied(store) -> bool:
    """Whether a store's folder is there with nothing of a store in it, where this machine has seen one: a mount point, or a folder that somebody emptied."""
    return isinstance(store, FolderStore) and os.path.isdir(store.root) and seen_and_missing(store)


def _nothing_of_a_store_in(root: Path) -> bool:
    """Whether a folder is missing, or is there with nothing of a store in it: what a mount point is while its drive is not mounted."""
    from chartbook.store import MARKER_FILE, OWN_DIR, V2_LAYOUT, V3_LAYOUT, _any_length, marker_there

    if marker_there(root):  # a folder that may not be opened says no here
        return False
    try:
        held = {name.casefold() for name in os.listdir(_any_length(root))}
    except FileNotFoundError:
        return True
    except OSError:
        return not os.path.isdir(root)  # one that may not be opened is there; a drive that is not ready, or a dead mount, is not
    return not held & {MARKER_FILE, V3_LAYOUT.pipelines, "increments", V2_LAYOUT.pipelines, V2_LAYOUT.roots, OWN_DIR}


def stores_away_said(store, pipeline: str = "", what: str = "whether a snapshot holds it", folder: Optional[Path] = None) -> str:
    """Why what a store does not hold cannot be told, as it, or one of a catalog's, is away: it does not answer, or its folder is missing where this machine has seen it, or where the catalog sends *pipeline* to it. Empty otherwise.

    With its drive not mounted, or its folder closed to this person, a store reads as one that holds nothing:
    a costly output it has was made again, with no word. One that a
    catalog lists for others and this machine never had (a coauthor's drive) says
    nothing: it would stop every first build of such an output.

    The one store that is written to, which ``CHARTBOOK_STORE``, the settings or the
    catalog names, listed first or first of those not read-only, says so also where this machine has never
    seen it (:func:`named_and_not_there`). And so does a store that stands in
    for the catalog that the settings name, where that is not there.

    And so does a store whose folder is there with nothing of a store in
    it, where a snapshot of the pipeline in *folder* went to it from this
    machine (:func:`note_where_a_snapshot_went`): the place a drive is
    mounted at, while the drive is away. Whoever names that store:
    ``CHARTBOOK_STORE`` too, which this machine notes no store of.

    :param what: What cannot be told, as the sentence begins.
    :param folder: The folder of the pipeline that asks, where it is known.
    :returns: The sentence, with what to type about it
        (:class:`chartbook.snapshot.CannotTell`); or an empty text.
    """
    from chartbook.config import without_credentials
    from chartbook.snapshot import WITHOUT_THE_STORES_ANSWER, CannotTell

    missing = getattr(store, "missing_catalog", None)
    if missing is not None:
        return (
            f"{what} cannot be told, as {missing}, the catalog your settings name, is not there (a drive that "
            f"is not mounted, a sync not started), so the stores it lists are not known"
        )
    entries = getattr(store, "entries", None)
    # The one listed first, though it be read-only (a coauthor's, whose drive is not mounted, may hold it), and the one
    # that is written to
    looked_in = [] if entries is None else [entries[0], *(entry for entry in entries if not entry.read_only)][:2]
    asked = [(str(store), store, True, False)] if entries is None else [
        (f"{entry.name!r} ({entry.store})", entry.store, any(entry is one for one in looked_in), entry.unavailable or (pipeline in entry.pipelines and not entry.reachable))
        for entry in entries
    ]
    away = [said for said, one, first, known in asked if known or seen_and_missing(one) or closed_and_not_known(one, first)]
    if not away:
        entry = next((one for one in ([None] if entries is None else looked_in) if named_and_not_there(store if one is None else one.store)), False)
        if entry is False:
            emptied_since = went_to_and_is_empty(store, folder) if folder is not None else None
            if emptied_since is None:
                return ""
            return CannotTell(
                f"{what} cannot be told. The store at `{without_credentials(str(emptied_since))}` has nothing in it, and a "
                f"snapshot of this folder went there before: its drive may not be mounted",
                remake=WITHOUT_THE_STORES_ANSWER,
            )
        first = store if entry is None else entry.store
        place = without_credentials(os.path.abspath(first.root))
        if os.path.isfile(first.root):
            return f"{what} cannot be told, as {place} is a file, and not the folder of a store"
        from chartbook.missing import _quoted, make_folder_line

        ways = [("If a new store is to be there, make its folder first:", make_folder_line(place))]
        if entry is not None and entry.read_only:  # nobody here makes that one
            ways = [("If that store is gone for good, take it out of your catalog:", f"chartbook store remove {_quoted(entry.name)}")]
        said_in = "CHARTBOOK_STORE names" if os.environ.get("CHARTBOOK_STORE", "").strip() else "your catalog names" if getattr(store, "catalog", None) else "your settings name"
        return CannotTell(
            f"{what} cannot be told. No store is at `{place}`, which {said_in}: its drive may not be mounted, or the name may have a slip in it",
            ways=ways,
            remake=WITHOUT_THE_STORES_ANSWER,
        )

    named = f"store{'s' if len(away) > 1 else ''} {' and '.join(without_credentials(one) for one in away)}"
    why = {why_not_looked_at(one) or "a drive that is not mounted, a sync not started" for said, one, _, _ in asked if said in away}
    return f"{what} cannot be told while the {named} cannot be reached ({'; '.join(sorted(why))})"


def newest_may_be_away(store, pipeline: str) -> tuple:
    """Whether the newest version of what a pipeline made may be in a store that is away: why it cannot be told, or an empty text, and whether that stops a restore of the newest one at hand.

    It does where the catalog sends the pipeline to that store, and one it
    sends it elsewhere from is not asked. Where the catalog sends it nowhere,
    ``--store`` may have put a snapshot in any: that is said, and no more.
    """
    sent = [entry for entry in getattr(store, "entries", None) or () if pipeline in entry.pipelines]
    if not sent:
        return stores_away_said(store, pipeline, "There may be a newer version: which one is the newest"), False
    # Not only one that is not reachable: the store that is written to is, with no folder, as it may be yet to be made
    away = [entry for entry in sent if entry.away or seen_and_missing(entry.store)]
    said = stores_away_said(store, pipeline, "which version is the newest") if away else ""
    return said, bool(said)


def named_and_not_there(store) -> bool:
    """Whether a store's folder is not there, and is not ChartBook's own place for a store (``~/.chartbook/store``), so that somebody named it.

    A name with a slip in it and a drive that is not mounted look like a
    store yet to be made. A person who starts one has a folder to make; one
    who was told nothing had a costly output made again. Nobody has to name
    ChartBook's own place: with nothing at all there, no snapshot was made.
    A link there that leads nowhere is somebody's, to a store that is away.
    """
    from chartbook.config import get_global_config_dir

    if not isinstance(store, FolderStore) or looking.is_dir(store.root):
        return False
    own = get_global_config_dir() / "store"
    # By the folders themselves: a catalog's store is by its real path, also where the home folder is a link or a short name
    return os.path.lexists(own) or os.path.normcase(os.path.realpath(store.root)) != os.path.normcase(os.path.realpath(own))


def away_said(entry) -> str:
    """A store that is away (:attr:`NamedStore.away`), as a warning or a refusal says it: that it cannot be reached, and, for the catalog's default store whose folder is missing, that the folder is not there."""
    if emptied(entry.store):
        return (
            f"The store {entry.name} cannot be reached: nothing of a store is in its folder, {entry.store} (a drive that is not "
            f"mounted, a sync not started)"
        )
    if not entry.reachable:
        closed = why_not_looked_at(entry.store)
        return f"The store {entry.name} cannot be reached: {entry.store}" + (f" ({closed})" if closed else "")
    return (
        f"The store {entry.name} cannot be reached: its folder, {entry.store}, is not there (a drive that is not "
        f"mounted, a sync not started)"
    )


def seen_and_missing_said(name, store) -> str:
    """Why nothing is written to a store whose folder is missing where this machine has seen one (:func:`seen_and_missing`), and what to do."""
    from chartbook.missing import _quoted

    named = f"The store {name} cannot be reached" if name else "Your store cannot be reached"
    there = emptied(store)
    return (
        f"{named}: {f'nothing of a store is in its folder, {store}' if there else f'its folder, {store}, is not there'}, though this machine has seen a store there before.\n"
        "Its drive may not be mounted, or its sync not started. Nothing was written, since a write would make the store anew in that place.\n"
        f"Mount it and try again. Or, to start the store again from nothing, take it out of your catalog{'' if there else ', make its folder'} and add it again:\n"
        f"  chartbook store remove {_quoted(name) if name else 'NAME'}\n"
        f"  chartbook store add {_quoted(name) if name else 'NAME'} {_quoted(store)}"
    )


def _seen_file(root: Path) -> Path:
    """Where this machine notes that it has seen a store in a folder: in its cache, by a hash of the folder's path."""
    import hashlib

    from chartbook.config import get_cache_path

    return get_cache_path() / "stores-seen" / hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()[:24]


def _seen_here(root: Path) -> bool:
    """Whether this machine has seen a store in this folder (:func:`_remember`)."""
    try:
        return _seen_file(root).is_file()
    except (OSError, ValueError):
        return False


def _remember(root: Path) -> None:
    """Note, once, that a store of the catalog is there, a folder with its ``store.json``.

    What tells that store away from one yet to be made when its folder is
    missing later (:attr:`NamedStore.away`): nothing else on this machine
    says a store was ever there, since all it keeps is in the store. The
    note is in the cache, which may be cleared: the catalog's routing and
    the folder the store is in are then what is gone by. Never an error.
    """
    from chartbook.store import marker_there

    try:
        note = _seen_file(root)
        if note.is_file() or not marker_there(root):
            return
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f"{root}\n", encoding="utf-8", newline="\n")
    except (OSError, ValueError):
        pass


#: The file, in the cache, of where the snapshots of each pipeline folder of this machine went
WENT_TO_FILE = "snapshots-went-to.json"
#: The most stores it names for one folder: the newest
MOST_WENT_TO = 8


def _as_noted(path) -> str:
    """A folder as the note of where snapshots went has it: by its own path, in the letter case the disk compares by."""
    return os.path.normcase(os.path.realpath(path))


def _went_to() -> dict:
    """What the note of where snapshots went says: for each pipeline folder, the stores' folders; empty where there is none, or it cannot be read."""
    from chartbook.config import get_cache_path

    try:
        with open(get_cache_path() / WENT_TO_FILE, encoding="utf-8", opener=jsonfile.small) as file:
            noted = jsonfile.load(file)
    except (OSError, ValueError):
        return {}
    folders = noted.get("folders") if isinstance(noted, dict) else None
    return {
        str(folder): [str(root) for root in roots if isinstance(root, str)]
        for folder, roots in (folders.items() if isinstance(folders, dict) else ()) if isinstance(roots, list)
    }


def note_where_a_snapshot_went(directory, root) -> None:
    """Note, once, that a snapshot of the pipeline in a folder is in a store's folder, *root*.

    What tells a store that is away from a new one, where its folder is
    there and empty: the place a drive is mounted at stays when the drive
    goes, and a costly output that the store has was made again without a
    word. A store that the catalog or the settings name is told by the
    note of the store itself (:func:`_remember`). One that only
    ``CHARTBOOK_STORE`` names has no such note, as a scratch store named
    once would then be taken for one that is away whenever its folder is
    made anew, for every project. This note is of the project: a new,
    empty store stops nothing for a project that made no snapshot there.

    In the cache, which may be cleared: the folder is then taken for a new
    store, as before. A folder that is gone is forgotten when the note is
    next written. Never an error.
    """
    import uuid

    from chartbook.config import get_cache_path
    from chartbook.replacing import replace_when_let

    try:
        root, folder, noted = _as_noted(root), _as_noted(directory), _went_to()
        if root in noted.get(folder, ()):
            return
        noted[folder] = [root, *noted.get(folder, [])][:MOST_WENT_TO]
        # A project folder that is gone, in a folder that exists: not one on a drive that is away
        noted = {one: roots for one, roots in noted.items() if os.path.lexists(one) or not os.path.isdir(os.path.dirname(one) or os.sep)}
        path = get_cache_path() / WENT_TO_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        beside = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(beside, "w", encoding="utf-8", newline="\n") as file:
                jsonfile.dump({"folders": noted}, file, indent=1, sort_keys=True)
            replace_when_let(beside, path)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(beside)
    except (OSError, ValueError):
        pass


def went_to_and_is_empty(store, directory) -> Optional[Path]:
    """Of a store's folders, or a catalog's stores', one that is there with nothing of a store in it and that a snapshot of the pipeline in *directory* went to (:func:`note_where_a_snapshot_went`); None where there is none.

    The note is read only where such a folder is: a store with its
    ``store.json`` costs one look at that file, as it does already.
    """
    own = [one for one in (store.in_order() if hasattr(store, "in_order") else [store]) if isinstance(one, FolderStore)]
    try:
        bare = [one.root for one in own if looking.is_dir(one.root) and _nothing_of_a_store_in(one.root)]
        if not bare:
            return None
        went = _went_to().get(_as_noted(directory), ())
        return next((root for root in bare if _as_noted(root) in went), None)
    except (OSError, ValueError):
        return None


def forget_seen(root: Path) -> None:
    """Forget that a store was seen in a folder (:func:`_remember`): one added to the catalog again may be started from nothing.

    By the folder's own path too, where *root* goes through a link: a
    catalog's stores are noted by it (:meth:`Stores.configured`).
    """
    for path in (root, Path(os.path.realpath(root))):
        with contextlib.suppress(OSError, ValueError):
            _seen_file(path).unlink(missing_ok=True)


def shows_a_pin(store, hashes, snapshots) -> bool:
    """Whether a store shows one of these pins now: it holds one of the objects, or a snapshot at one of the commits.

    By the records it can read now. A record that cannot be read (a sync
    that has not finished, a file held open), or one that has not arrived,
    shows nothing: so "shows none of them" never says that the store holds
    none of them.
    """
    from chartbook.store import _snapshot_triple

    if any(store.has(content_hash) for content_hash in hashes):
        return True
    commits = {_snapshot_triple(item)[1] for item in snapshots}
    return bool(commits) and bool(commits & set(store.snapshot_commits()))


def every_pin_is_shown(among, hashes, snapshots) -> bool:
    """Whether each of these pins is shown now by a store that can be read: each object held, and each snapshot there by its commit and its time.

    Asked of the stores a lockfile's pins are read from (one, or all of a
    catalog's). A pin that is shown nowhere is in a store that cannot say
    so just now (a record a sync has brought part of, or has not brought:
    a lockfile that ``git pull`` brought ahead of the store's sync), and
    which store that is cannot be told.

    Only the stores a note of the lockfile is or can be written to count:
    a pin that a store which may only be read shows is kept there by no
    note of this lockfile, and the writable store whose copy has not
    arrived yet would let its note go, and ``store gc`` there remove that
    copy.
    """
    from chartbook import snapshot
    from chartbook.store import StoreError, _snapshot_triple

    if isinstance(among, Stores):
        writable = [entry for entry in among.entries if not entry.read_only]
        if not writable:
            return False
        among = Stores(writable, among.catalog)
    try:
        if not all(among.has(content_hash) for content_hash in hashes):
            return False
        wanted = {_snapshot_triple(item)[1:] for item in snapshots}
        if not wanted:
            return True
        found, _ = snapshot.readable_snapshots(among)
        return wanted <= {(taken.commit, taken.made_at) for taken in found}
    except (StoreError, snapshot.SnapshotError, OSError, ValueError):
        return False  # stores that are away or cannot say show nothing


def lets_go_of_note(store, before, hashes, snapshots, among=None) -> bool:
    """Whether the note a store holds of a lockfile may be removed, now that the store shows none of what the lockfile pins.

    Only where nothing is in doubt, which is three things at once:

    - the store shows why the note was there, and that it is so no more:
      it holds an object, or a snapshot, that the note names and the
      lockfile pins no longer (a dependency taken out, a pin moved to a
      snapshot in another store);
    - every record of the store can be read: one that cannot (a sync that
      has not finished, a file held open) may be of a snapshot the
      lockfile pins;
    - every pin the lockfile holds now is shown by some store that can be
      read (:func:`every_pin_is_shown`). One that is shown nowhere may be
      in this store, in a record that has not arrived: a lockfile ``git
      pull`` brought, whose pin moved to a snapshot the store's sync has
      not brought yet, beside the one it moved from, which the store does
      show.

    Otherwise the note stays, with what the lockfile pins now: ``store
    gc`` there keeps what a note names, and would remove a pinned snapshot
    once its note had gone.

    :param before: The note the store holds (:class:`chartbook.store.Root`).
    :param hashes: The objects the lockfile pins now.
    :param snapshots: The snapshots it pins now.
    :param among: The stores the lockfile's pins are read from: a catalog's
        (:class:`Stores`); the store itself by default.
    """
    from chartbook import snapshot
    from chartbook.store import StoreError, _snapshot_triple

    held = {_snapshot_triple(item)[1:] for item in snapshots}
    gone_hashes = set(before.hashes) - set(hashes)
    gone_snapshots = [item for item in (before.snapshots or ()) if _snapshot_triple(item)[1:] not in held]
    if not gone_hashes and not gone_snapshots:
        return False
    try:
        if not shows_a_pin(store, gone_hashes, gone_snapshots):
            return False
        if snapshot.readable_snapshots(store)[1]:
            return False
    except (StoreError, snapshot.SnapshotError, OSError, ValueError):
        return False  # a store that is away or cannot say is in doubt
    return every_pin_is_shown(store if among is None else among, hashes, snapshots)


def only_shown_by_read_only(store, hashes) -> list:
    """The read-only stores of a catalog that hold an object of *hashes* which no store that may be written holds: whose owners no note tells.

    A store that cannot be read just now is passed over: this is for a line that nothing depends on.
    """
    if not isinstance(store, Stores):
        return []
    reached = [entry for entry in store.entries if not entry.away]
    read_only = [entry.store for entry in reached if entry.read_only]
    if not read_only:
        return []
    try:
        writable = [entry.store for entry in reached if not entry.read_only]
        left = [content_hash for content_hash in hashes if not any(one.has(content_hash) for one in writable)]
        return [one for one in read_only if any(one.has(content_hash) for content_hash in left)]
    except (StoreError, OSError):
        return []


class Stores:
    """Ordered stores; reads fan in, writes use explicit catalog routing.

    This is an adapter, not a new plugin contract. Destructive maintenance
    must select an individual store, whose retention notes remain independent.
    """
    def __init__(self, entries, catalog=None):
        self.entries = list(entries)
        self.catalog = catalog
        self.missing_catalog = None
        self.from_settings = False  #: whether no catalog lists it: the one store the settings, or CHARTBOOK_STORE, name
        self._warned = set()
        self._looked_in = False
        if not self.entries:
            raise ValueError("At least one store is required")

    @classmethod
    def configured(cls, catalog=None, named=None, *, ignore_env: bool = False):
        """The stores a catalog lists, or the one the settings name.

        :param named: The catalog's path as a message names it, where
            *catalog* is a staged copy of it that is being checked.
        :param ignore_env: When True, ignore ``CHARTBOOK_STORE`` so *catalog*
            itself is validated (used when editing ``catalog.toml``).
        """
        from chartbook.config import (get_default_catalog_path, get_store_setting,
                                      store_kind)
        override = "" if ignore_env else os.environ.get("CHARTBOOK_STORE", "").strip()
        if override:
            return cls([NamedStore("default", override, store_for_url(override), create=True)])
        path = Path(catalog) if catalog else get_default_catalog_path()
        if path and path.is_dir():
            path /= "catalog.toml"
        raw = {}
        # Named by the settings, and not there (a synced or network folder not mounted): what a pin names is read from
        # the settings' store, by its hash, and all else stops (:func:`refuse_a_missing_catalog`)
        try:
            there = bool(path) and jsonfile.is_file(path, "the catalog")
        except jsonfile.NoFileError as error:
            from chartbook.config import no_catalog_said

            raise ValueError(no_catalog_said(error)) from None
        missing = path if path and not catalog and not there else None
        if there:
            try:
                raw = tomlfile.read(path)
            except tomlfile.TOMLDecodeError as error:
                raise ValueError(f"{named or path} is not valid TOML: {error}") from None
        if path and path.name == "chartbook.toml" and (raw.get("project", {}).get("type") == "catalog" or "pipelines" in raw):
            raise ValueError(f"{path} is an old catalog. Run `chartbook catalog migrate`.")
        definitions = raw.get("stores", {})
        where = named or path
        if not isinstance(definitions, dict):
            raise ValueError(f"{where}: [stores] must be a table")
        entries, seen = [], {}
        for name, spec in definitions.items():
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in (".", ".."):
                raise ValueError(f"{where}: Invalid store name {name!r}")
            if not isinstance(spec, dict):
                raise ValueError(
                    f"{where}: [stores.{name}] must be a table, e.g. [stores.{name}] on a line of its own, then url = \"…\""
                )
            unknown = sorted(set(spec) - set(STORE_KEYS))
            if unknown:
                raise ValueError(
                    f"{where}: [stores.{name}] has {', '.join(map(repr, unknown))}; a store accepts url, read_only and pipelines"
                )
            url = spec.get("url")
            if isinstance(url, dict):
                if set(url) - {"unix", "windows"} or not all(isinstance(v, str) and v.strip() for v in url.values()):
                    raise ValueError(f"{where}: [stores.{name}] platform URLs must be nonempty unix/windows strings")
                platform_key = "windows" if os.name == "nt" else "unix"
                if platform_key not in url:
                    raise ValueError(f"{where}: [stores.{name}] has no URL for this platform ({platform_key})")
                url = url[platform_key]
            if not isinstance(url, str) or not url.strip():
                raise ValueError(
                    f"{where}: [stores.{name}] needs a url, the store's folder or URL"
                    + (f"; it is {url!r}, not a string" if url is not None and not isinstance(url, str) else "")
                )
            if "\0" in url:
                raise ValueError(f"{where}: [stores.{name}] url {url!r} can name no folder: it has a NUL character in it")
            if store_kind(url) == "folder":
                from chartbook.config import _absolute_if_folder
                url = str(Path(_absolute_if_folder(url, path)).resolve())
            identity = url.rstrip("/")
            if store_kind(url) == "folder":
                # By the folder itself, where it is there: a disk that ignores letter case (macOS, Windows) takes
                # `…/Store` and `…/store` for one folder, which as text are two
                try:
                    found = os.stat(url)
                    identity = ("folder", found.st_dev, found.st_ino) if found.st_ino else identity
                except OSError:
                    pass
            if identity in seen:
                raise ValueError(f"{where}: store {name!r} names a store already listed, as {seen[identity]!r}; list a store once")
            seen[identity] = name
            read_only = spec.get("read_only", False)
            pipelines = spec.get("pipelines", [])
            if not isinstance(read_only, bool):
                raise ValueError(f"{where}: [stores.{name}] read_only must be a boolean")
            if not isinstance(pipelines, list) or not all(isinstance(p, str) for p in pipelines):
                raise ValueError(f"{where}: [stores.{name}] pipelines must be an array of IDs")
            from chartbook.identity import validate_pipeline_id
            for pipeline in pipelines:
                validate_pipeline_id(pipeline)
            try:
                opened = store_for_url(url)
            except StoreNotAvailableError as error:
                # Every command stops with the line, and says which store of the catalog it is and how to take it out
                raise StoreNotAvailableError(
                    f"{error} It is the store {name!r} of the catalog {named or path}: `chartbook store remove {name}` takes it out "
                    f"of the catalog, and leaves the bucket as it is."
                ) from None
            entries.append(NamedStore(name, url, opened, read_only, tuple(pipelines)))
        # The one that takes what the catalog sends nowhere by name is made by the first snapshot written to it, so its
        # folder may be missing: where the catalog lists it first, or it is the one ChartBook makes by itself. Another
        # that is missing is away. A new computer reads the class's older versions as the newest otherwise, with no word
        first = next((entry for entry in entries if not entry.read_only), None)
        if first is not None:
            from chartbook.catalog_config import made_by_itself

            first.create = first is entries[0]
            for entry in entries:
                entry.create |= not entry.read_only and isinstance(entry.store, FolderStore) and made_by_itself(entry.store.root)
        if len(entries) > 1:
            # A command a message prints for one of them names it: among several, the bare command cannot tell which
            for entry in entries:
                with contextlib.suppress(AttributeError):
                    entry.store.catalog_name = entry.name
        if entries:
            setting, origin = get_store_setting()
            plain = str(Path(setting).resolve()) if store_kind(setting) == "folder" else setting.rstrip("/")
            listed = any(entry.url.rstrip("/") == plain for entry in entries)
            if origin in ("user", "system") and not listed and str(path) not in settings_warnings:
                settings_warnings.add(str(path))
                warnings.warn("[store] url in settings is ignored because the catalog defines [stores].", stacklevel=2)
            for entry in entries:
                if isinstance(entry.store, FolderStore):
                    _remember(entry.store.root)
            return cls(entries, path)
        url, origin = get_store_setting(ignore_env=ignore_env)
        stores = cls([NamedStore("default", url, store_for_url(url), create=True)], path)
        stores.missing_catalog = missing
        stores.from_settings = True
        if origin in ("user", "system") and isinstance(stores.entries[0].store, FolderStore):
            _remember(stores.entries[0].store.root)
        return stores

    def refuse_a_missing_catalog(self) -> None:
        """Stop where the settings name a catalog that is not there: what is written, or listed, would be another store's.

        :raises CatalogNotThereError: Naming the catalog and what to do.
        """
        refuse_a_missing_catalog(self)

    def find(self, commit, subdirectory=""):
        from chartbook.snapshot import find
        return find(self, commit, subdirectory)

    def snapshots(self, pipeline=None):
        from chartbook.snapshot import readable_snapshots
        found, _ = readable_snapshots(self)
        return [t for t in found if pipeline is None or t.pipeline == pipeline]

    def snapshot_commit_prefixes(self):
        return set(self._collect("snapshot_commit_prefixes"))

    def goes(self):
        """Which store a snapshot goes to (:class:`chartbook.catalog_config.Goes`)."""
        from chartbook.catalog_config import Goes

        return Goes.by((entry.name, entry.read_only, entry.pipelines, entry.store) for entry in self.entries)

    def default_entry(self):
        """The store that takes what the catalog sends nowhere by name: the first that is not read-only; None where every one is."""
        return next((entry for entry in self.entries if not entry.read_only), None)

    def default(self):
        entry = self.default_entry()
        return (entry if entry is not None else self.entries[0]).store

    def passed_over(self, pipeline) -> list:
        """The names of the read-only stores listed before the one a pipeline's snapshots go to; empty where the catalog sends it to a store by name."""
        if any(pipeline in entry.pipelines for entry in self.entries):
            return []
        names = []
        for entry in self.entries:
            if not entry.read_only:
                return names
            names.append(entry.name)
        return []

    def shared_in(self, pipeline, names) -> list:
        """Which of these stores of the catalog hold a snapshot of a pipeline: of a project that is in two stores, one that is only read and one of one's own."""
        from chartbook.snapshot import readable_snapshots

        found = []
        for entry in self.entries:
            if entry.name in names and not entry.away:
                with contextlib.suppress(StoreError, OSError):
                    if any(taken.pipeline == pipeline for taken in readable_snapshots(entry.store)[0]):
                        found.append(entry.name)
        return found

    def in_order(self):
        return [entry.store for entry in self.entries]

    def named(self, name):
        for entry in self.entries:
            if entry.name == name:
                return entry
        self.refuse_a_missing_catalog()  # which may well list it
        if self.from_settings and self.catalog is not None:
            from chartbook.missing import _quoted

            # A catalog that is there and lists none: the one store is the settings' own, under the name every store has there
            raise ValueError(
                f"No store is named {name!r}. {self.catalog} lists no store, so the only one is the store of your settings, "
                f"{self.entries[0].name!r}.\nTo list one in the catalog:\n  chartbook store add {_quoted(name)} FOLDER"
            )
        raise ValueError(f"No store is named {name!r}. You have: {', '.join(e.name for e in self.entries)}.")

    def for_writing(self, pipeline, names=None):
        self.refuse_a_missing_catalog()
        chosen = [self.named(name) for name in names] if names else [e for e in self.entries if pipeline in e.pipelines]
        if not chosen:
            default = self.default_entry()
            if default is None:
                raise self._none_of_yours(pipeline)
            chosen = [default]
        # Before any is asked whether it is there: a run looks for this before it builds, and leaves the rest to the snapshot
        for entry in chosen:
            if entry.read_only:
                raise ReadOnlyStoreError(self._read_only_said(entry, pipeline, bool(names)))
        for entry in chosen:
            if not entry.reachable:
                other = next((e.name for e in self.entries if e is not entry and e.reachable and not e.read_only and not e.gone_from_here), None)
                # An empty folder is plain to see at that path: why it is no store, and how to make one there, is said
                said = seen_and_missing_said(entry.name, entry.store) if emptied(entry.store) else away_said(entry)
                if named_and_not_there(entry.store) and not os.path.lexists(entry.store.root) and not _seen_here(entry.store.root):
                    from chartbook.missing import make_folder_line

                    # Never seen from here: on a drive that is away, or new, which nothing but its owner can tell
                    said += (
                        ". Its drive may not be mounted, or its sync not started.\n"
                        f"If it is a new store, make its folder first:\n  {make_folder_line(entry.store.root)}"
                    )
                raise StoreUnreachableError(
                    said
                    + (f"\nUntil it is back, to put a snapshot in another store, in the pipeline's folder:\n  chartbook snapshot --store {other}" if other else "")
                )
            if entry.gone_from_here:
                raise StoreUnreachableError(seen_and_missing_said(entry.name, entry.store))
            if pipeline and self.catalog and not self.from_settings and not may_write(entry.store):
                raise ReadOnlyStoreError(self._cannot_write_said(entry, pipeline, bool(names)))
        return [e.store for e in chosen]

    def _cannot_write_said(self, entry, pipeline: str, named: bool) -> str:
        """Why no snapshot goes into a store that the catalog does not mark read-only, and that the system does not let this user write to; and the two ways on.

        :param named: Whether ``--store``, or `chartbook store move`, named it.
        """
        from chartbook._say import near, printable
        from chartbook.catalog_config import mark_said
        from chartbook.missing import _quoted

        said = f"You cannot write to {printable(entry.name)}, so no snapshot goes into it."
        if named:
            return said
        other = next((e.name for e in self.entries if not e.read_only and not e.gone_from_here and may_write(e.store)), None)
        if other:
            said += f"\nTo send this one to {printable(other)}:\n  chartbook snapshot --store {_quoted(other)}"
        else:
            offered = self.own_to_open()
            said += "\nAsk its owner to let you, or open a store of your own:\n" + (
                f"  chartbook store add {_quoted(offered.name)} {offered.typed()}" if offered else f"  chartbook store add {_quoted(self.free_name())} FOLDER"
            )
        if pipeline in entry.pipelines:
            return f"{said}\nYour catalog sends {pipeline} there: to end that, take it out of `pipelines` under [stores.{entry.name}] in {near(self.catalog)}."
        return f"{said}\n{mark_said(entry.name, self.catalog)}"

    def own_to_open(self):
        """The store to offer where every one listed is read-only (:class:`OwnStore`), or None.

        The one the settings name, where snapshots go with no catalog at
        all, if its folder is there; else the folder ChartBook makes by
        itself. Never one whose owner is somebody else. Named as a catalog that ChartBook made names it, so that
        one catalog reads as another.
        """
        from chartbook.config import get_global_config_dir, get_store_setting, store_kind, store_url_for_a_catalog

        own = str(get_global_config_dir() / "store")
        for url in dict.fromkeys([get_store_setting(ignore_env=True)[0], own]):
            if store_kind(url) != "folder":
                continue
            store = store_for_url(url)
            if any(_is_the_folder(entry, store) for entry in self.entries) or not may_write(store):
                continue
            if not os.path.isdir(store.root) and (url != own or os.path.lexists(store.root)):
                continue  # a file, a link to a folder that is away, a drive that is not mounted: nothing is made in its place
            if seen_and_missing(store) and url != own or somebody_elses(store):
                continue
            return OwnStore(self.free_name("default"), store_url_for_a_catalog(url))
        return None

    def free_name(self, wanted: str = "mine") -> str:
        """A name for a store that no store listed has: the one wanted, or ``mine``, ``mine-2`` and so on; for another person's, ``shared`` and so on."""
        taken = {entry.name for entry in self.entries}
        other = "shared" if wanted == "shared" else "mine"
        names = itertools.chain([wanted, other], (f"{other}-{number}" for number in itertools.count(2)))
        return next(name for name in names if name not in taken)

    def _none_of_yours(self, pipeline: str = ""):
        """What is raised where no store of the catalog takes a snapshot of a pipeline, or, with none named, the files of a git dependency."""
        from chartbook._say import near, printable
        from chartbook.catalog_config import cannot_change
        from chartbook.missing import _quoted

        why = "Every store in your catalog" if len(self.entries) > 1 else printable(self.entries[0].name)
        why += " is read-only, so your snapshots need a store of your own." if pipeline else (
            " is read-only. The files of a git dependency are kept in a store, so you need one of your own."
        )
        closed = cannot_change(self.catalog) if self.catalog else ""
        if closed:
            return NoWritableStoreError(why, closed)
        offered = self.own_to_open()
        if offered is not None:
            return NoWritableStoreError(why, f"To open a store:\n  chartbook store add {_quoted(offered.name)} {offered.typed()}", offered)
        from chartbook.config import get_global_config_dir

        own = store_for_url(str(get_global_config_dir() / "store"))
        name = next((entry.name for entry in self.entries if _is_the_folder(entry, own)), None)
        if name is None:
            return NoWritableStoreError(why, f"Add a folder that you can write to: `chartbook store add {_quoted(self.free_name())} FOLDER`.")
        # The one ChartBook makes by itself is listed, and marked: it is a word in the catalog that is to go
        return NoWritableStoreError(
            f"{printable(name)}, your own store, is read-only in your catalog.",
            f"To write to it again, take out `read_only = true` under [stores.{name}] in {near(self.catalog)}.",
        )

    def _read_only_said(self, entry, pipeline, named: bool) -> str:
        """Why no snapshot goes into a store the catalog marks read-only, and where they go: *named* where ``--store`` named it, else the catalog sends the pipeline there."""
        from chartbook._say import near, printable

        why = f"{printable(entry.name)} is read-only, so no snapshot goes into it."
        if not named:
            return f"{why}\nYour catalog sends {pipeline} there: take it out of `pipelines` under [stores.{entry.name}] in {near(self.catalog)}."
        goes = next((e for e in self.entries if pipeline in e.pipelines), self.default_entry())
        if goes is None:
            way = self._none_of_yours(pipeline).way
            return f"{why}\n{way}" if way else why
        if goes.read_only:
            return why
        return f"{why}\nWithout --store, yours go to {printable(goes.name)}:\n  chartbook snapshot"

    def _available(self):
        # A store that is away is not read as empty: the catalog's default store with its folder missing where this
        # machine has seen a store (a drive that is not mounted) is warned of and passed over as an unreachable one
        # is. Only so: a default store not made yet, its folder's parent missing too or the catalog sending it
        # pipelines, is a new user's, and is read as the empty store it is
        for entry in self.entries:
            if not entry.gone_from_here:
                yield entry
            elif entry.name not in self._warned:
                self._warned.add(entry.name)
                warnings.warn(away_said(entry), stacklevel=3)

    def not_reached(self):
        """The names of the catalog's stores that are away now (:attr:`NamedStore.away`): a folder that is not there (a drive that is not mounted), the default store's among them where it is no store yet to be made, or a store that failed when it was last asked."""
        return [entry.name for entry in self.entries if entry.away]

    def name_of(self, path):
        path = Path(path)
        norm_path = os.path.normcase(os.path.abspath(path))
        for entry in self._available():
            root = getattr(entry.store, "root", None) or getattr(entry.store, "_root", None)
            if isinstance(root, Path):
                norm_root = os.path.normcase(os.path.abspath(root))
                if norm_path == norm_root or norm_path.startswith(norm_root + os.sep):
                    return entry.name
                continue
            try:
                if path in entry.store.all_snapshot_files():
                    return entry.name
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
        return None

    def _unreachable(self, entry, error):
        entry.unavailable = True
        if entry.name not in self._warned:
            warnings.warn(f"The store {entry.name} cannot be reached: {error}", stacklevel=3)
            self._warned.add(entry.name)

    def _collect(self, method, *args):
        found = []
        for entry in self._available():
            try:
                found.extend(getattr(entry.store, method)(*args))
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
        return found

    @staticmethod
    def _deduplicated(paths):
        # Physical listings differ after a cross-store copy. Identity is the
        # logical record and hashes, never a path to bytes in another store.
        from chartbook.store import _any_length
        # The same record names the same pipeline and commit, and so is in a folder of the same pipeline whose
        # name ends in the same commit: only records that share both are read and compared
        paths = list(paths)
        groups: dict = {}
        for path in paths:
            groups.setdefault(Stores._dedup_group(Path(path)), []).append(path)
        alone = {id(group[0]) for key, group in groups.items() if key is not None and len(group) == 1}
        found, seen = [], set()
        for path in paths:
            if id(path) in alone:
                found.append(path)
                continue
            try:
                with open(_any_length(path), "rb", opener=jsonfile.small) as f:
                    content = f.read()
                try:
                    document = jsonfile.loads(content)
                    if isinstance(document, dict):
                        from chartbook.store import snapshot_parts

                        document.pop("stored", None)
                        for part in snapshot_parts(document):
                            part.pop("stored", None)
                    content = jsonfile.dumps(document, sort_keys=True).encode()
                except (ValueError, TypeError, AttributeError):
                    pass
            except OSError:
                content = str(path).encode()
            if content not in seen:
                found.append(path)
                seen.add(content)
        return found

    @staticmethod
    def _dedup_group(path: Path):
        """Records that may be one: a ``snapshot.json`` by its pipeline's folder and its commit's start; None for any other file."""
        if path.name != "snapshot.json":
            return None
        folder = path.parent.parent
        return folder.parent.name, folder.name.rpartition("_")[2]

    def _collect_dedup(self, method, *args):
        """Collect snapshot file paths across available stores, deduplicating only when >1 store contributed."""
        found = []
        sources = 0
        for entry in self._available():
            try:
                items = getattr(entry.store, method)(*args)
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
                continue
            if items:
                found.extend(items)
                sources += 1
        return self._deduplicated(found) if sources > 1 else found

    def all_snapshot_files(self):
        return self._collect_dedup("all_snapshot_files")

    def snapshot_files(self, commit, name):
        return self._collect_dedup("snapshot_files", commit, name)

    def snapshot_files_in_any_case(self, commit, name):
        return self._collect_dedup("snapshot_files_in_any_case", commit, name)

    def snapshot_commits(self):
        return set(self._collect("snapshot_commits"))

    def pinned_snapshot_files(self):
        return self._collect_dedup("pinned_snapshot_files")

    def has(self, content_hash, pipeline=None):
        if next(self._holding(content_hash, pipeline), None) is not None:
            return True
        self._say_what_was_not_looked_in()
        return False

    def _say_what_was_not_looked_in(self) -> None:
        """Warn, once, of each store whose snapshots can be read and whose folder of what no snapshot holds may not be opened (:meth:`chartbook.store.FolderStore.has` says False there): what no store seems to have may be in it."""
        if self._looked_in:
            return
        self._looked_in = True
        for entry in self._available():
            if not isinstance(entry.store, FolderStore):
                continue
            unowned = entry.store.unowned_path(hashing.format_hash("0" * 64))
            try:
                looking.is_dir(unowned)
            except OSError as error:
                warnings.warn(
                    f"Store {entry.name!r} was read in part: {unowned.parent} cannot be opened ({error.strerror or error}), and what "
                    f"no snapshot holds is kept there", stacklevel=3,
                )

    def _holding(self, content_hash, pipeline=None):
        for entry in self._available():
            try:
                if entry.store.has(content_hash, pipeline):
                    yield entry.store
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)

    def _in_turn(self, content_hash, pipeline):
        """Each store that has an asset, as a read takes them, with whether it is one of several that have the bytes and no record of them.

        A store whose own snapshot lists the asset comes first: it is judged
        by each file's size and hash. Of bytes with no record there is less
        to go by, for a glob their total size alone, which does not say
        which of two stores has the good ones: a folder and a glob are then
        hashed. A store that cannot be reached and has the asset in its
        cache counts as one with no record.
        """
        unlisted = []
        for entry in self._available():
            try:
                if not entry.store.has(content_hash, pipeline):
                    continue
                try:
                    listed = any(entry.store.listing(content_hash, single, pipeline=pipeline) is not None for single in (False, True))
                except StoreUnreachableError:
                    # Offline, and read before: the store has it in its cache, and only its records are out of reach
                    listed = False
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
                continue
            if listed:
                yield entry, False
            else:
                unlisted.append(entry)
        for entry in unlisted:
            yield entry, len(unlisted) > 1

    def files(self, content_hash, pipeline=None, name=None, snapshot=None, wrong=None):
        """An asset's files, from the first store that has it whole.

        :param wrong: Asked of each store before it is read, and whether it is
            one of several with no record of the bytes: why the asset is not
            whole there, or None (:func:`chartbook.snapshot.files_where_whole`).
            One store having it whole says nothing of another's copy.
        """
        failures = []
        for entry, one_of_several in self._in_turn(content_hash, pipeline):
            try:
                why = wrong(entry.store, one_of_several) if wrong is not None else None
                if why is None:
                    return entry.store.files(content_hash, pipeline, name, snapshot=snapshot)
                failures.append(StoreError(why))
            except (StoreError, OSError) as error:
                failures.append(error)
        if failures:
            raise failures[0]
        raise ObjectNotFoundError(f"No reachable store holds {content_hash}")

    def incomplete(self, content_hash, size_bytes, files=None, every=False, pipeline=None):
        # In the stores that have it for that pipeline, as a read of it looks for it
        problems = []
        for entry, one_of_several in self._in_turn(content_hash, pipeline):
            try:
                problem = entry.store.incomplete(
                    content_hash, size_bytes, files, every or (not files and one_of_several), pipeline=pipeline
                )
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
                continue
            if problem is None:
                return None
            problems.append(problem)
        return problems[0] if problems else None

    def hashes(self):
        return iter(sorted(set(self._collect("hashes"))))

    def held_hashes(self):
        return set(self._collect("held_hashes"))

    def origins(self, commit, name):
        found = []
        for entry in self._available():
            try:
                found.extend(entry.store.origins(commit, name))
            except PermissionError:
                continue  # its own note of the folders may not be opened: its snapshots can be read, and it is not away
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
        return found

    def listing(self, content_hash, single, pipeline=None):
        for entry in self._available():
            try:
                if not entry.store.has(content_hash, pipeline):
                    continue
                listing = entry.store.listing(content_hash, single, pipeline=pipeline)
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
                continue
            if listing is not None:
                return listing
        return None

    def files_of(self, content_hash):
        return self._collect("files_of", content_hash)

    def size_of(self, content_hash):
        for entry in self._available():
            try:
                if not entry.store.has(content_hash):
                    continue
                return entry.store.size_of(content_hash)
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
        raise ObjectNotFoundError(f"No reachable store holds {content_hash}")

    def age_of(self, content_hash, now=None):
        ages = []
        for entry in self._available():
            try:
                if not entry.store.has(content_hash):
                    continue
                ages.append(entry.store.age_of(content_hash, now))
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
        if not ages:
            raise ObjectNotFoundError(f"No reachable store holds {content_hash}")
        return min(ages)

    def roots(self):
        return self._collect("roots")

    def verify(self, content_hashes=None, pipeline=None):
        if content_hashes is None:
            problems = []
            for entry in self._available():
                try:
                    problems.extend(entry.store.verify())
                except (StoreUnreachableError, OSError) as error:
                    self._unreachable(entry, error)
            return problems
        # Each store is asked of the objects it holds: one another store
        # holds is not missing from it. One that no store holds is said
        # missing once, as the first reachable store says it
        wanted = list(dict.fromkeys(content_hashes))
        problems, unheld, first = [], set(wanted), None
        for entry in self._available():
            try:
                held = [content_hash for content_hash in wanted if entry.store.has(content_hash, pipeline)]
                if held:
                    found_problems = entry.store.verify(held) if pipeline is None else entry.store.verify(held, pipeline)
                else:
                    found_problems = []
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
                continue
            first = first or entry.store
            unheld.difference_update(held)
            if found_problems:
                problems.extend(found_problems)
        if unheld:
            missing = [content_hash for content_hash in wanted if content_hash in unheld]
            if first is not None:
                problems.extend(first.verify(missing) if pipeline is None else first.verify(missing, pipeline))
            else:
                from chartbook.store import StoreProblem
                problems.extend(
                    StoreProblem(content_hash, Path(str(self)), f"No configured store is reachable to verify {content_hash}")
                    for content_hash in missing
                )
        return problems

    def begin(self, *args, **kwargs):
        self.for_writing("")
        return self.default().begin(*args, **kwargs)

    def put(self, *args, **kwargs):
        self.for_writing("")
        return self.default().put(*args, **kwargs)

    def _root_entries(self, hashes, snapshots):
        targets = []
        default = self.default_entry()
        for entry in self._available():
            if entry.read_only:
                continue
            if entry is default:
                # Not while it is away: the note would make its folder anew where its drive is not mounted. A default
                # store that is not there for any reason the update takes for away (NamedStore.away) holds nothing a
                # note would keep, and is not made by one: a new user's is made by the first snapshot
                if not entry.away:
                    targets.append(entry)
                continue
            try:
                if shows_a_pin(entry.store, hashes, snapshots):
                    targets.append(entry)
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
        return targets

    def writable_stores(self):
        """Every writable store a note may be written to."""
        return [entry.store for entry in self._available() if not entry.read_only]

    def note_targets(self, hashes, snapshots=()):
        """The writable stores a note of these pins is written to: the default, and any that already hold the objects or the commits.

        A store that shows none of them and holds a note of the lockfile
        already keeps it unless it shows why the note may go
        (:func:`lets_go_of_note`): whoever writes the note asks that of
        each such store (:func:`chartbook.lock._put_note`).
        """
        return [
            entry.store
            for entry in self._root_entries(hashes, () if snapshots is None else snapshots)
        ]

    @contextlib.contextmanager
    def reading(self):
        with contextlib.ExitStack() as stack:
            for entry in self._available():
                try:
                    stack.enter_context(entry.store.reading())
                except (StoreUnreachableError, OSError) as error:
                    self._unreachable(entry, error)
            yield self

    def __getattr__(self, name):
        if name in {"delete", "delete_unowned", "remove_snapshot", "tidy", "tidy_pipeline", "check_tidy", "add_root", "put_root",
                    "remove_root", "remove_note", "root_of", "note_named", "owner", "set_owner"}:
            raise ValueError("Several stores are read as one here: this is asked of one of them")
        return getattr(self.default(), name)

    def __str__(self):
        return ", ".join(f"{entry.name}: {entry.store}" for entry in self.entries)


def with_dependencies(folder, store=None):
    """Add portable dependency publishing locations as read-only sources."""
    from chartbook.config import store_kind
    folder = Path(folder)
    if os.environ.get("CHARTBOOK_STORE", "").strip():
        # The process override is deliberately stronger than a project's URLs.
        from chartbook.store import default_store
        return store if store is not None else default_store()
    base = store if store is not None else Stores.configured()
    from chartbook.manifest import _parse_toml_file

    raw = _parse_toml_file(folder / "chartbook.toml")  # a syntax error names the file
    deps = raw.get("dependencies")
    if not isinstance(deps, dict):
        return base
    urls = []
    for key, entry in deps.items():
        if isinstance(entry, dict) and entry.get("store"):
            url = entry["store"]
            if not isinstance(url, str) or not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url) or store_kind(url) == "folder":
                raise ValueError(f"Dependency {key!r}: store must be a portable store URL, never a folder")
            urls.append((key, url))
    if not urls:
        return base
    entries = list(base.entries) if isinstance(base, Stores) else [NamedStore("default", str(base), base, create=True)]
    seen = {entry.url for entry in entries}
    for key, url in urls:
        if url not in seen:
            try:
                opened = store_for_url(url)
            except StoreNotAvailableError as error:
                # The line's own ways out are the settings and a catalog, and this URL is in neither: say where it is
                raise StoreNotAvailableError(
                    f"{error} It is the store that the dependency {key!r} names, `[dependencies.\"{key}\"] store` in "
                    f"{folder / 'chartbook.toml'}: take that line out, and the dependency is read from the stores this "
                    f"machine is set to use."
                ) from None
            entries.append(NamedStore(f"dependency-{len(entries)}", url, opened, read_only=True))
            seen.add(url)
    listed = Stores(entries, getattr(base, "catalog", None))
    listed.missing_catalog = getattr(base, "missing_catalog", None)
    return listed
