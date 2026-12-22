"""Machine catalogs and federation above the unchanged Store plugin contract."""
from __future__ import annotations

import contextlib
import contextvars
import os
import re
import warnings
from dataclasses import dataclass
from pathlib import Path

from chartbook import tomlfile
from chartbook.store import (FolderStore, ObjectNotFoundError, ReadOnlyStoreError, StoreError, StoreNotAvailableError,
                            StoreUnreachableError, store_for_url)


settings_warnings = set()

selected_store = contextvars.ContextVar("chartbook_selected_store", default=None)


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
        return not self.unavailable and (not isinstance(self.store, FolderStore) or self.store.root.is_dir() or (self.create and not self.read_only))

    @property
    def away(self) -> bool:
        """Whether the store cannot be read now though it is, or may well be, a store that has been made: asked by what must not go on without it (an update that would move a pin back, a move of a pipeline, a note of a lockfile).

        A store that is unreachable is away. And so may the catalog's
        first store be, which is "reachable" with no folder because its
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
        if not self.create or not isinstance(self.store, FolderStore) or self.store.root.is_dir():
            return False
        return bool(self.pipelines) or not self.store.root.parent.is_dir() or _seen_here(self.store.root)

    @property
    def gone_from_here(self) -> bool:
        """Whether nothing may be written to the store now: it is unreachable, or it is the catalog's first store, its folder is missing, and this machine has seen a store there (:func:`seen_and_missing`).

        Asked by what would make the store's folder: a snapshot, a move into
        it. The other signs that the first store is away (:attr:`away`)
        are not asked here: a new user's first store, in a folder whose
        parent is not made yet, or one a catalog from a colleague routes a
        pipeline to, is made by the first snapshot written to it.
        """
        if not self.reachable:
            return True
        return self.create and seen_and_missing(self.store)


def seen_and_missing(store) -> bool:
    """Whether a store's folder is missing where this machine has seen a store (:func:`_remember`): its drive is not mounted, or its sync has not started, and a write would make it anew at that path."""
    return isinstance(store, FolderStore) and not store.root.is_dir() and _seen_here(store.root)


def away_said(entry) -> str:
    """A store that is away (:attr:`NamedStore.away`), as a warning or a refusal says it: unreachable, and, for the catalog's first store whose folder is missing, that the folder is not there."""
    if not entry.reachable:
        return f"Store {entry.name!r} is unreachable: {entry.store}"
    return (
        f"Store {entry.name!r} is unreachable: its folder, {entry.store}, is not there (a drive that is not "
        f"mounted, a sync not started)"
    )


def seen_and_missing_said(name, store) -> str:
    """Why nothing is written to a store whose folder is missing where this machine has seen one (:func:`seen_and_missing`), and what to do."""
    named = f"The store {name!r} ({store})" if name else f"The store at {store}"
    return (
        f"{named} is not there, though this machine has seen a store there before: its drive may not be mounted, or "
        f"its sync not started. Nothing was written, since a write would make the store anew in that place. Mount it "
        f"and try again; if you mean to start the store again from nothing, make that folder and try again."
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
    """Note, once, that the catalog's first store is there, a folder with its ``store.json``.

    What tells that store away from one yet to be made when its folder is
    missing later (:attr:`NamedStore.away`): nothing else on this machine
    says a store was ever there, since all it keeps is in the store. The
    note is in the cache, which may be cleared: the catalog's routing and
    the folder the store is in are then what is gone by. Never an error.
    """
    from chartbook.store import MARKER_FILE

    try:
        note = _seen_file(root)
        if note.is_file() or not (root / MARKER_FILE).is_file():
            return
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f"{root}\n", encoding="utf-8", newline="\n")
    except (OSError, ValueError):
        pass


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
        return False  # stores that cannot say show nothing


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
    :param hashes, snapshots: What the lockfile pins now.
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
        return False  # a store that cannot say is in doubt
    return every_pin_is_shown(store if among is None else among, hashes, snapshots)


class Stores:
    """Ordered stores; reads fan in, writes use explicit catalog routing.

    This is an adapter, not a new plugin contract. Destructive maintenance
    must select an individual store, whose retention notes remain independent.
    """
    def __init__(self, entries, catalog=None):
        self.entries = list(entries)
        self.catalog = catalog
        self.missing_catalog = None
        self._warned = set()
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
        from chartbook.config import (get_default_catalog_path, get_store_url,
                                      folder_of_store_url, store_kind)
        from chartbook.manifest import resolve_platform_path
        override = "" if ignore_env else os.environ.get("CHARTBOOK_STORE", "").strip()
        if override:
            return cls([NamedStore("default", override, store_for_url(override), create=True)])
        path = Path(catalog) if catalog else get_default_catalog_path()
        if path and path.is_dir():
            path /= "catalog.toml"
        raw = {}
        # Named by the settings, and not there (a synced or network folder not mounted): reads go on from the
        # settings' store, and a write, or a listing of the stores, stops (:meth:`refuse_a_missing_catalog`)
        missing = path if path and not catalog and not path.is_file() else None
        if path and path.is_file():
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
                raise ValueError(f"Invalid store name {name!r}")
            if not isinstance(spec, dict):
                raise ValueError(
                    f"{where}: [stores.{name}] must be a table, e.g. [stores.{name}] on a line of its own, then url = \"…\""
                )
            unknown = sorted(set(spec) - {"url", "read_only", "pipelines"})
            if unknown:
                raise ValueError(
                    f"{where}: [stores.{name}] has {', '.join(map(repr, unknown))}; a store accepts url, read_only and pipelines"
                )
            url = spec.get("url")
            if isinstance(url, dict):
                if set(url) - {"unix", "windows"} or not all(isinstance(v, str) and v.strip() for v in url.values()):
                    raise ValueError(f"[stores.{name}] platform URLs must be nonempty unix/windows strings")
                platform_key = "windows" if os.name == "nt" else "unix"
                if platform_key not in url:
                    raise ValueError(f"[stores.{name}] has no URL for this platform ({platform_key})")
                url = url[platform_key]
            if not isinstance(url, str) or not url.strip():
                raise ValueError(
                    f"{where}: [stores.{name}] needs a url, the store's folder or URL"
                    + (f"; it is {url!r}, not a string" if url is not None and not isinstance(url, str) else "")
                )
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
                raise ValueError(f"[stores.{name}] read_only must be a boolean")
            if not isinstance(pipelines, list) or not all(isinstance(p, str) for p in pipelines):
                raise ValueError(f"[stores.{name}] pipelines must be an array of IDs")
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
            entries.append(NamedStore(name, url, opened, read_only, tuple(pipelines), not entries))
        if len(entries) > 1:
            # A command a message prints for one of them names it: among several, the bare command cannot tell which
            for entry in entries:
                with contextlib.suppress(AttributeError):
                    entry.store.catalog_name = entry.name
        if entries:
            from chartbook.config import get_store_setting
            setting, origin = get_store_setting()
            plain = str(Path(setting).resolve()) if store_kind(setting) == "folder" else setting.rstrip("/")
            listed = any(entry.url.rstrip("/") == plain for entry in entries)
            if origin in ("user", "system") and not listed and str(path) not in settings_warnings:
                settings_warnings.add(str(path))
                warnings.warn("[store] url in settings is ignored because the catalog defines [stores].", stacklevel=2)
            if isinstance(entries[0].store, FolderStore):
                _remember(entries[0].store.root)
            return cls(entries, path)
        url = get_store_url()
        stores = cls([NamedStore("default", url, store_for_url(url), create=True)], path)
        stores.missing_catalog = missing
        return stores

    def refuse_a_missing_catalog(self) -> None:
        """Stop where the settings name a catalog that is not there: what is written, or listed, would be another store's.

        :raises ValueError: Naming the catalog and what to do.
        """
        missing = self.missing_catalog
        if missing is None:
            return
        from chartbook.config import get_global_settings_path

        raise ValueError(
            f"{missing}, the catalog your settings name ([catalog] path), is not there, so the stores it lists "
            f"are not known. If it is on a synced or network folder, mount it and try again. `chartbook config` "
            f"names another catalog; to use this machine's own instead, take [catalog] path out of "
            f"{get_global_settings_path()}."
        )

    def find(self, commit, subdirectory=""):
        from chartbook.snapshot import find
        return find(self, commit, subdirectory)

    def snapshots(self, pipeline=None):
        from chartbook.snapshot import readable_snapshots
        found, _ = readable_snapshots(self)
        return [t for t in found if pipeline is None or t.pipeline == pipeline]

    def snapshot_commit_prefixes(self):
        return set(self._collect("snapshot_commit_prefixes"))

    def default(self):
        return self.entries[0].store

    def in_order(self):
        return [entry.store for entry in self.entries]

    def named(self, name):
        for entry in self.entries:
            if entry.name == name:
                return entry
        raise ValueError(f"Unknown store {name!r}; choose {', '.join(e.name for e in self.entries)}")

    def for_writing(self, pipeline, names=None):
        self.refuse_a_missing_catalog()
        chosen = ([self.named(name) for name in names] if names else
                  [e for e in self.entries if pipeline in e.pipelines] or [self.entries[0]])
        for entry in chosen:
            if entry.read_only:
                raise ReadOnlyStoreError(f"Store {entry.name!r} is read-only")
            if not entry.reachable:
                raise StoreUnreachableError(f"Store {entry.name!r} is unreachable: {entry.store}")
            if entry.gone_from_here:
                raise StoreUnreachableError(seen_and_missing_said(entry.name, entry.store))
        return [e.store for e in chosen]

    def _available(self):
        # A store that is away is not read as empty: the catalog's first store with its folder missing where this
        # machine has seen a store (a drive that is not mounted) is warned of and passed over as an unreachable one
        # is. Only so: a first store not made yet, its folder's parent missing too or the catalog sending it
        # pipelines, is a new user's, and is read as the empty store it is
        for entry in self.entries:
            if not entry.gone_from_here:
                yield entry
            elif entry.name not in self._warned:
                self._warned.add(entry.name)
                warnings.warn(away_said(entry), stacklevel=3)

    def not_reached(self):
        """The names of the catalog's stores that are away now (:attr:`NamedStore.away`): a folder that is not there (a drive that is not mounted), the first store's among them where it is no store yet to be made, or a store that failed when it was last asked."""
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
            warnings.warn(f"Store {entry.name!r} is unreachable: {error}", stacklevel=3)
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
        import json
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
                content = Path(_any_length(path)).read_bytes()
                try:
                    document = json.loads(content)
                    if isinstance(document, dict):
                        from chartbook.store import snapshot_parts

                        document.pop("stored", None)
                        for part in snapshot_parts(document):
                            part.pop("stored", None)
                    content = json.dumps(document, sort_keys=True).encode()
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

    def snapshot_commits(self):
        return set(self._collect("snapshot_commits"))

    def pinned_snapshot_files(self):
        return self._collect_dedup("pinned_snapshot_files")

    def has(self, content_hash, pipeline=None):
        return next(self._holding(content_hash, pipeline), None) is not None

    def _holding(self, content_hash, pipeline=None):
        for entry in self._available():
            try:
                if entry.store.has(content_hash, pipeline):
                    yield entry.store
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)

    def files(self, content_hash, pipeline=None, name=None, snapshot=None):
        failures = []
        for store in self._holding(content_hash, pipeline):
            try:
                return store.files(content_hash, pipeline, name, snapshot=snapshot)
            except (StoreError, OSError) as error:
                failures.append(error)
        if failures:
            raise failures[0]
        raise ObjectNotFoundError(f"No reachable store holds {content_hash}")

    def incomplete(self, content_hash, size_bytes, files=None, every=False, pipeline=None):
        # In the stores that have it for that pipeline, as a read of it looks for it
        problems = []
        for entry in self._available():
            try:
                if not entry.store.has(content_hash, pipeline):
                    continue
                problem = entry.store.incomplete(content_hash, size_bytes, files, every, pipeline=pipeline)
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
        return self._collect("origins", commit, name)

    def listing(self, content_hash, single):
        for entry in self._available():
            try:
                if not entry.store.has(content_hash):
                    continue
                listing = entry.store.listing(content_hash, single)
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
        self.for_writing("", [self.entries[0].name])
        return self.default().begin(*args, **kwargs)

    def put(self, *args, **kwargs):
        self.refuse_a_missing_catalog()
        self.for_writing("", [self.entries[0].name])
        return self.default().put(*args, **kwargs)

    def _root_entries(self, hashes, snapshots):
        targets = []
        for entry in self._available():
            if entry.read_only:
                continue
            if entry is self.entries[0]:
                # Not while it is away: the note would make its folder anew where its drive is not mounted. A first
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

    def _noted_in_doubt(self, lockfile, machine, hashes, snapshots, target_ids):
        """The writable stores that show none of these pins and hold a note of this lockfile: those whose note stays, and those whose note goes (:func:`lets_go_of_note`)."""
        stay, go = [], []
        for entry in self._available():
            if entry.read_only or id(entry) in target_ids:
                continue
            try:
                before = entry.store.root_of(lockfile, machine)
            except (StoreError, OSError):
                continue  # a note that cannot be read is left as it is
            if before is None:
                continue
            (go if lets_go_of_note(entry.store, before, hashes, snapshots, among=self) else stay).append(entry)
        return stay, go

    def writable_stores(self):
        """Every writable store a note may be written to."""
        return [entry.store for entry in self._available() if not entry.read_only]

    def note_targets(self, hashes, snapshots=()):
        """The writable stores a note of these pins is written to: the default, and any that already hold the objects or the commits.

        A store that shows none of them and holds a note of the lockfile
        already keeps it unless it shows why the note may go
        (:func:`lets_go_of_note`): whoever writes the note asks that of
        each such store (:meth:`add_root`, :func:`chartbook.lock._put_note`).
        """
        return [
            entry.store
            for entry in self._root_entries(hashes, () if snapshots is None else snapshots)
        ]

    def add_root(self, lockfile, hashes, snapshots=(), machine=None, labelled=(), *, host=None, node=None, keep_newest=False):
        hashes, labelled = list(hashes), list(labelled)
        snap_list = None if snapshots is None else list(snapshots)
        targets = self._root_entries(hashes, () if snap_list is None else snap_list)
        # A note is never taken out of a store because the store does not show the pin just now (a record a sync
        # has brought part of, a file held open): only where it shows that what the note was there for is pinned
        # no more. Any other store that holds the note keeps it, with what the lockfile pins now
        stay, go = self._noted_in_doubt(lockfile, machine, hashes, () if snap_list is None else snap_list, {id(entry) for entry in targets})
        first_error = None
        for entry in targets + stay:
            try:
                entry.store.add_root(
                    lockfile, hashes, snap_list, machine, labelled, host=host, node=node, keep_newest=keep_newest,
                )
            except (StoreError, OSError) as error:
                if first_error is None:
                    first_error = error
        for entry in go:
            with contextlib.suppress(StoreError, OSError):
                entry.store.remove_root(lockfile, machine)
        if first_error is not None:
            raise first_error

    def root_of(self, lockfile, machine=None):
        from chartbook.store import Root

        entries = [e for e in self._available() if not e.read_only]
        roots = []
        for e in entries:
            try:
                root = e.store.root_of(lockfile, machine)
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(e, error)
                continue
            if root is not None:
                roots.append(root)
        if not roots:
            return None
        if len(roots) == 1:
            return roots[0]
        first = roots[0]
        hashes = tuple(sorted(set().union(*(r.hashes for r in roots))))
        explicit = [set(r.snapshots) for r in roots if r.snapshots is not None]
        snapshots = tuple(sorted(set().union(*explicit))) if explicit else None
        # A note with no snapshot list keeps the newest holder of each object. Merging it with a list
        # keeps that rule and the listed snapshots; dropping the rule would let gc remove what it held.
        keep_newest = snapshots is not None and any(r.keeps_newest() for r in roots)
        labelled = (
            tuple(sorted(set().union(*(r.labelled for r in roots if r.labelled is not None))))
            if any(r.labelled is not None for r in roots)
            else None
        )
        return Root(
            first.lockfile, hashes, first.machine, first.host, first.note,
            snapshots, first.node, labelled, written=first.written, keep_newest=keep_newest,
        )

    def note_matches(self, lockfile, hashes, snapshots, machine, labelled, *, keep_newest=False) -> bool:
        """Whether every writable store that would receive this note already holds it identically."""
        hashes = list(hashes)
        snap_list = None if snapshots is None else list(snapshots)
        labelled_set = set(labelled or ())
        targets = self._root_entries(hashes, () if snap_list is None else snap_list)
        # A store that shows none of the pins and holds the note keeps it (add_root), and so must say the same;
        # one whose note is to go does not match
        stay, go = self._noted_in_doubt(lockfile, machine, hashes, () if snap_list is None else snap_list, {id(entry) for entry in targets})
        if go:
            return False
        wanted = set() if snap_list is None else set(snap_list)
        hashes_set = set(hashes)
        for entry in targets + stay:
            try:
                root = entry.store.root_of(lockfile, machine)
            except (StoreUnreachableError, OSError) as error:
                self._unreachable(entry, error)
                return False
            held = set() if root is None or root.snapshots is None else set(root.snapshots)
            if (
                root is None
                or set(root.hashes) != hashes_set
                or root.keeps_newest() != (snap_list is None or bool(keep_newest))
                or held != wanted
                or set(root.labelled or ()) != labelled_set
            ):
                return False
        return True

    def remove_root(self, lockfile, machine=None):
        removed = False
        first_error = None
        for entry in self._available():
            if not entry.read_only:
                try:
                    removed = entry.store.remove_root(lockfile, machine) or removed
                except (StoreError, OSError) as error:
                    if first_error is None:
                        first_error = error
        if first_error is not None:
            raise first_error
        return removed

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
        if name in {"delete", "delete_unowned", "remove_snapshot", "tidy", "tidy_pipeline", "check_tidy", "remove_root"}:
            raise ValueError("Select one store for destructive maintenance with --store NAME")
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
    raw = tomlfile.read(folder / "chartbook.toml")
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
    return Stores(entries, getattr(base, "catalog", None))
