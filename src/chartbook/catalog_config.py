"""Migration of working-folder catalogs to store catalogs."""
import contextlib
from dataclasses import dataclass
import os
import re
from pathlib import Path
import shutil
import tomli_w

from chartbook import tomlfile


def migrate(path=None):
    from chartbook.config import get_global_config_dir, get_store_url, read_settings, store_url_for_a_catalog
    from chartbook.manifest import _catalog_entries, resolve_platform_path, catalog_entry_dir
    from chartbook.multi_store import Stores
    from chartbook.snapshot import readable_snapshots
    configured = (read_settings().get("catalog") or {}).get("path") if path is None else None
    source = Path(path or configured).expanduser() if path or configured else get_global_config_dir() / "chartbook.toml"
    if source.is_dir():
        source /= "chartbook.toml"
    target = source.with_name("catalog.toml")
    if target.exists():
        raise ValueError(f"{target} is there already, so nothing was changed.")
    if not source.is_file():
        raise ValueError(f"There is no old catalog to migrate at {source}: `--catalog` names one (its chartbook.toml or its folder).")
    raw = tomlfile.read(source)
    project = raw.get("project")
    if project is not None and not isinstance(project, dict):
        raise ValueError(f"{source}: [project] must be a table")
    if (project or {}).get("type") != "catalog" and "pipelines" not in raw:
        raise ValueError(f"{source} is not a catalog")
    # Discover before writing: a failure never leaves a half-migrated catalog.
    entries = _catalog_entries(raw, source.parent, str(source))
    all_entries = raw.get("pipelines")
    if all_entries is not None and not isinstance(all_entries, dict):
        raise ValueError(f"{source}: [pipelines] must be a table")
    all_entries = all_entries or {}
    # Disabled entries were omitted from ordinary member discovery. Discover
    # their identities too, so hiding a legacy alias still hides its snapshot.
    import copy
    discovery = copy.deepcopy(raw)
    if isinstance(discovery.get("pipelines"), dict):
        discovery["pipelines"].pop("disabled", None)
        for entry in discovery["pipelines"].values():
            if isinstance(entry, dict):
                entry.pop("disabled", None)
    discovered = _catalog_entries(discovery, source.parent, str(source))
    stores = Stores.configured(catalog=target)
    found, _ = readable_snapshots(stores)
    held = {taken.pipeline for taken in found}
    missing = []
    for key, entry in entries.items():
        if entry.get("path") and key not in held:
            folder = catalog_entry_dir(source.parent, resolve_platform_path(entry["path"]))
            from chartbook.resolve import _own_id
            actual = _own_id(folder) or key
            if actual not in held:
                missing.append((actual, folder))
    notes = {}
    disabled = set(all_entries.get("disabled", []))
    for key, entry in discovered.items():
        original = all_entries.get(key, {})
        note = {k: original[k] for k in ("disabled", "repository") if isinstance(original, dict) and k in original}
        if key in disabled:
            note["disabled"] = True
        if note:
            translated = key
            if entry.get("path"):
                from chartbook.resolve import _own_id
                folder = catalog_entry_dir(source.parent, resolve_platform_path(entry["path"]))
                translated = _own_id(folder) or key
            notes[translated] = note
    for key in disabled - discovered.keys():
        notes.setdefault(key, {})["disabled"] = True
    result = {k: v for k, v in raw.items() if k != "pipelines"}
    result.setdefault("project", {}).pop("type", None)
    result["stores"] = {"default": {"url": store_url_for_a_catalog(get_store_url())}}
    if notes:
        result["pipelines"] = notes
    # Exclusive creation and an exact backup keep this operation recoverable.
    backup = source.with_suffix(source.suffix + ".pre-0.4.bak")
    if backup.exists():
        raise ValueError(f"There is a backup already: {backup}")
    shutil.copy2(source, backup)
    try:
        with target.open("xb") as stream:
            tomli_w.dump(result, stream)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    from chartbook.config import get_global_settings_path, read_global_settings, write_global_settings
    settings = read_global_settings()
    configured = settings.get("catalog", {}).get("path")
    if isinstance(configured, str):
        configured_path = Path(configured).expanduser()
        if not configured_path.is_absolute():
            configured_path = get_global_settings_path().parent / configured_path
        if configured_path.resolve() == source.resolve():
            settings["catalog"]["path"] = str(target.resolve())
            write_global_settings(settings)
    source.unlink()
    return target, missing


def _fallback_to_keep(name: str, spec: dict, catalog: Path):
    """The store a catalog that lists none was using, which the first store added to it (*name*) would take the place of: its name and its table in the catalog; None where there is none to keep.

    Only for this machine's own catalog: a shared one with no stores means each machine's own,
    which no one path can say. Beside a store that can be written, only where it holds something, as
    its snapshots would be out of sight. Beside one that is only read always, since snapshots go on
    going to it.
    """
    from chartbook.config import (
        get_default_catalog_path,
        get_global_catalog_path,
        get_store_setting,
        store_url_for_a_catalog,
    )
    from chartbook.multi_store import may_write, seen_and_missing, somebody_elses
    from chartbook.store import marker_there, store_for_url

    own = {str(Path(p).resolve()) for p in (get_default_catalog_path(), get_global_catalog_path()) if p}
    if str(catalog.resolve()) not in own:
        return None
    fallback, _ = get_store_setting(ignore_env=True)
    if _same_store(fallback, spec["url"], catalog):
        return None
    store = store_for_url(fallback)
    root = getattr(store, "root", None)
    if not spec.get("read_only") and root is not None and not marker_there(root) and not seen_and_missing(store):
        return None  # nothing there to hide
    kept = {"url": store_url_for_a_catalog(fallback)}
    if not may_write(store):
        kept["read_only"] = True
    return "default" if name != "default" else "previous" if somebody_elses(store) else "mine", kept


def _same_store(one: str, other: str, catalog: Path) -> bool:
    """Whether two store URLs, as a catalog at *catalog* reads them, are one store."""
    from chartbook.config import _absolute_if_folder, store_kind

    def plain(url):
        if store_kind(url) == "folder":
            return str(Path(_absolute_if_folder(url, catalog)).resolve())
        return url.rstrip("/")

    return plain(one) == plain(other)


@dataclass(frozen=True)
class Goes:
    """Which store a snapshot goes to, by a catalog: one rule, for the command that asks and for those that say it.

    A pipeline that stores name under ``pipelines`` goes to those. Any other
    goes to the one store that is not read-only. Where there are several, a
    person at a terminal is asked, once for each pipeline, and the answer is
    kept as a name under ``pipelines``; where nobody can be asked, it goes to
    the first of them.

    Where the system lets nobody write to that first one now, and the catalog
    does not say that it is read-only, it goes nowhere, and the command says
    what to do: the disk may have a fault, and a snapshot is never sent to
    another store without a word.
    """

    writable: tuple  #: the names of the stores that are not read-only, in the catalog's order
    chosen: dict  #: the pipelines that a store names, by their ID, each with the names of its stores
    closed: tuple = ()  #: those of ``writable`` that cannot be written now

    @classmethod
    def by(cls, stores) -> "Goes":
        """The rule for the stores given, each as its name, whether it is read-only, the pipelines it names, and the store itself (None where it cannot be opened)."""
        from chartbook.multi_store import may_write

        writable, chosen, closed = [], {}, []
        for name, read_only, pipelines, store in stores:
            if not read_only:
                writable.append(name)
                if store is not None and not may_write(store):
                    closed.append(name)
            for pipeline in pipelines:
                chosen.setdefault(pipeline, []).append(name)
        return cls(tuple(writable), chosen, tuple(closed))

    @classmethod
    def by_tables(cls, tables, catalog=None) -> "Goes":
        """The rule for a catalog's ``[stores]`` as its file has them.

        :param catalog: The catalog, where its stores are to be asked whether they can be written.
        """
        from chartbook.config import _absolute_if_folder
        from chartbook.store import StoreError, store_for_url

        def opened(url):
            if catalog is None or not isinstance(url, str):
                return None
            try:
                return store_for_url(_absolute_if_folder(url, Path(catalog)))
            except (ValueError, OSError, StoreError):
                return None  # one that is away, or no store: what goes there is refused by the snapshot, in that store's words

        specs = {name: spec if isinstance(spec, dict) else {} for name, spec in tables.items()}
        return cls.by((name, spec.get("read_only"), spec.get("pipelines") or (), opened(spec.get("url"))) for name, spec in specs.items())

    @property
    def stopped_by(self) -> str:
        """The first store, which a new pipeline's snapshot would go to, where it cannot be written now: nothing goes anywhere then. Empty where it can."""
        return self.writable[0] if self.writable and self.writable[0] in self.closed else ""

    def takes_new(self) -> tuple:
        """The stores that the snapshot of a pipeline which none names may go into."""
        return () if self.stopped_by else tuple(name for name in self.writable if name not in self.closed)

    def asks(self, pipeline: str = "") -> tuple:
        """The stores to choose among for a pipeline, or for a new one; empty where there is no choice."""
        among = self.takes_new()
        return among if len(among) > 1 and pipeline not in self.chosen else ()

    def next_one(self) -> str:
        """How a store is chosen where there are several to write to; empty where there is no choice. A run never stops to ask (docs_src/design/one-command.md), so where it goes is said."""
        from chartbook._say import printable

        among = self.asks()
        if not among:
            return ""
        return (
            f"The next `chartbook snapshot` of {'any other' if self.named() else 'each'} project asks which one it goes to. "
            f"`chartbook run --snapshot` does not ask: it goes to {printable(among[0])}."
        )

    def named(self) -> list:
        """The pipelines that have their store already, each with the names of its stores: those whose snapshots can go there."""
        ours = ((pipeline, [name for name in names if name in self.writable]) for pipeline, names in self.chosen.items())
        return [(pipeline, names) for pipeline, names in ours if names]


def mark_said(name: str, catalog) -> str:
    """What to write in a catalog where a store that cannot be written is one to read only."""
    from chartbook._say import near, printable

    return f"If {printable(name)} is only for reading, write this under [stores.{printable(name)}] in {near(catalog)}:\n  read_only = true"


def cannot_change(catalog, adding: bool = True) -> str:
    """Why a catalog's stores cannot be edited, where this user may not write to its file: an organization's, say. Empty where they may.

    :param adding: Whether a store is to be added: what to do about it is then said too.
    """
    from chartbook._say import near
    from chartbook.config import get_global_catalog_path, get_global_settings_path

    path = Path(catalog)
    if not path.is_file() or (os.access(path, os.W_OK) and os.access(path.parent, os.W_OK)):
        return ""
    own = get_global_catalog_path()
    if os.path.realpath(path) == os.path.realpath(own):
        return f"You cannot write to your catalog, {near(path)}. Make it and its folder writable, and try again."
    if not adding:
        return f"You cannot change your catalog, {near(path)}: it is read-only for you."
    return (
        f"You cannot change your catalog, {near(path)}. Ask its owner to add a store for you. "
        f"Or copy it to {near(own)}, and name the copy as `path` under [catalog] in {near(get_global_settings_path())}."
    )


def _in_a_project(folder: Path):
    """The pipeline's folder that a folder is in, or is; None where it is in none. What is in one is committed with it, and a store is not."""
    return next((above for above in (folder, *folder.parents) if os.path.isfile(above / "chartbook.toml")), None)


def made_by_itself(root: Path) -> bool:
    """Whether a folder is the one ChartBook makes by itself as a store, ``~/.chartbook/store``. Any other that is missing may be on a drive that is away."""
    from chartbook.config import get_global_config_dir

    return os.path.normcase(os.path.realpath(root)) == os.path.normcase(os.path.realpath(get_global_config_dir() / "store"))


@dataclass(frozen=True)
class Opened:
    """A store that was added to the catalog at the question that offers one: whether one was in its folder already, and whose it is where it is another person's."""

    name: str
    root: Path
    was_there: bool
    owner: str = ""


def _folder_as_meant(typed: str, windows: bool) -> str:
    """A folder typed at a question, without the quotes of a shell around it: a pair of either kind on Windows, where a backslash is part of the path; elsewhere as a POSIX shell reads one word."""
    import shlex

    text = typed.strip()
    if windows:
        for quote in "'\"":
            if len(text) > 1 and text[0] == text[-1] == quote:
                return text[1:-1].replace(quote * 2, quote).strip()  # PowerShell writes a quote inside a pair twice
        return text
    if any(mark in text for mark in "'\"\\"):
        try:
            words = shlex.split(text)
        except ValueError:  # a quote with no other
            return text
        if len(words) == 1:
            return words[0]
    return text


def _is_a_folder_typed(answer: str) -> bool:
    """Whether an answer is a folder, and not a word: it begins as a path from here or from home does, or has a separator in it; in quotes of either kind too."""
    return re.match(r"""['"]?[~.]""", answer) is not None or re.search(r"[/\\]", answer) is not None


def open_own_store(stores, typed: str, name: str = "") -> Opened:
    """List a store of the user's own in the catalog, its folder made where it is not there.

    :param stores: The catalog's stores (:class:`chartbook.multi_store.Stores`).
    :param typed: Its folder, as typed at the question that offers one:
        in quotes, or with the backslashes a terminal writes for a folder
        that is dragged into it, too.
    :param name: The name it gets; one that is free where none is given.
    :raises ValueError: In a short sentence, where it can be no store of theirs.
    """
    from chartbook._say import near
    from chartbook.config import store_kind
    from chartbook.multi_store import _is_the_folder, forget_seen, may_write, seen_and_missing, somebody_elses
    from chartbook.store import _LEFT_BY_A_DESKTOP, FolderStore, marker_there, store_for_url

    url = _folder_as_meant(typed, windows=os.name == "nt")
    if store_kind(url) != "folder":
        raise ValueError("A store of yours is a folder on this computer, or on a drive it has.")
    if not url.lower().startswith(("~", "file:")):
        url = os.path.abspath(url)
    store = store_for_url(url)
    root = store.root
    listed = next((entry for entry in stores.entries if _is_the_folder(entry, store)), None)
    if listed is not None:
        raise ValueError(f"That is {listed.name}, which is read-only.")
    real = Path(os.path.realpath(root))
    around = next((entry for entry in stores.entries for above in real.parents if _is_the_folder(entry, FolderStore(above))), None)
    if around is not None:
        raise ValueError(f"That is inside {around.name}, which is read-only.")
    itself = made_by_itself(root)
    project = None if itself else _in_a_project(real)
    if project is not None:
        raise ValueError(f"That is inside a project, {near(project)}. Choose a folder outside it.")
    if os.path.lexists(root) and not os.path.isdir(root):
        raise ValueError(f"{near(root)} is {'a file, not a folder' if os.path.exists(root) else 'a link to a folder that is not there'}.")
    if not itself and seen_and_missing(store):
        raise ValueError(f"The store that was at {near(root)} cannot be reached. Its drive may not be mounted.")
    there, made = marker_there(root), not os.path.isdir(root)
    if made and not os.path.isdir(root.parent) and not itself:
        raise ValueError(f"There is no folder {near(root.parent)}.")
    if not may_write(store):
        raise ValueError(f"You cannot write to {near(root)}.")
    if not made and not there and any(not one.name.startswith(".") and one.name.lower() not in _LEFT_BY_A_DESKTOP for one in root.iterdir()):
        raise ValueError(f"{near(root)} is not a store, and is not empty.")
    owner = somebody_elses(store) if there else ""
    name = name or stores.free_name("shared" if owner else "mine")
    new = [folder for folder in (root, *root.parents) if not os.path.exists(folder)]
    try:
        if made:
            try:
                root.mkdir(parents=True)
            except OSError as error:
                raise ValueError(f"{near(root)} cannot be made: {error.strerror or error}.") from None
        FolderStore(root).check_writable()
        edit_store(name, {"url": url}, stores.catalog)
    except BaseException:
        for folder in new:
            with contextlib.suppress(OSError):
                folder.rmdir()
        raise
    forget_seen(root)
    return Opened(name, root, there, owner)


def edit_store(name, spec=None, catalog=None, said=None):
    """Edit one store table, preserving all other TOML and comments; one edit of the file at a time, as two at once would each keep only their own."""
    from chartbook.config import get_default_catalog_path, get_global_catalog_path
    from chartbook.lock import _one_at_a_time
    path = Path(catalog) if catalog else (get_default_catalog_path() or get_global_catalog_path())
    if path.is_dir():
        path /= "catalog.toml"
    with _one_at_a_time(path):
        return _edit_store(name, spec, path, said)


def _edit_store(name, spec, path, said):
    import tomlkit
    from chartbook._say import near
    from chartbook.multi_store import Stores
    if not path.is_file():
        # Never a bare catalog made in a pipeline's folder or wherever --catalog pointed: the machine's own is
        # made by `chartbook catalog init` (or the first command that needs it), another by hand
        raise ValueError(
            f"There is no catalog at {path}. `chartbook catalog init` makes this machine's own; "
            f"`--catalog` names another catalog.toml (or its folder)."
        )
    if path.name != "catalog.toml":
        raise ValueError(f"{path} is not catalog.toml; run `chartbook catalog migrate` for an old catalog")
    closed = cannot_change(path, adding=spec is not None)
    if closed:
        raise ValueError(closed)
    doc = tomlfile.parse_for_edit(path)
    from collections.abc import MutableMapping
    from chartbook.config import store_url_for_a_catalog
    if spec is not None:
        spec = {**spec, "url": store_url_for_a_catalog(spec["url"])}
    listed = doc.get("stores")
    kept_fallback = None
    if spec is not None and (listed is None or (isinstance(listed, MutableMapping) and not listed)):
        kept_fallback = _fallback_to_keep(name, spec, path)
    tables = doc.setdefault("stores", tomlkit.table())
    if not isinstance(tables, MutableMapping):
        raise ValueError(f"{path}: [stores] must be a table")
    if spec is None:
        if name not in tables:
            if not tables:
                raise ValueError(f"No store is named {name!r}. {path} lists no store.")
            raise ValueError(f"No store is named {name!r}. You have: {', '.join(tables)}.")
        if said is not None and name in Goes.by_tables(tables).writable:
            said.append(name)
        del tables[name]
    else:
        if name in tables:
            raise ValueError(f"There is a store named {name!r} already.")
        if kept_fallback is not None:
            # After the one added, which takes new snapshots from now on; before one that is only read, so that they go
            # where they went
            both = [kept_fallback, (name, spec)]
            for one, table in both if spec.get("read_only") else reversed(both):
                tables[one] = table
            if said is not None:
                kept, table = kept_fallback
                marked = ", read-only: you cannot write to its folder" if table.get("read_only") else ""
                said.append(f"Also listed {kept}, the store this catalog was using, at {near(os.path.expanduser(table['url']))}{marked}.")
        else:
            tables[name] = spec
    # Validate before replacement, including canonical duplicates and URLs.
    import uuid
    from chartbook.store import StoreNotAvailableError
    staged = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        staged.write_text(tomlkit.dumps(doc), encoding="utf-8", newline="\n")
        try:
            Stores.configured(staged, named=path, ignore_env=True)
        except StoreNotAvailableError:
            # A removal is not stopped because another store, of the catalog or of the settings, is not available:
            # each is taken out or put right in its turn, as its line says
            if spec is not None:
                raise
        from chartbook.lock import _write_in_its_place
        _write_in_its_place(path, tomlkit.dumps(doc))  # with its mode, and past a link
    finally:
        staged.unlink(missing_ok=True)
    return path


def _routed(pipeline, names, catalog):
    """A catalog's text with one pipeline's write destinations set, its comments kept: the file, and the text to write. Nothing is written.

    :raises OSError: If the catalog cannot be read.
    :raises ValueError: If it is not UTF-8 text (a byte-order mark at its
        start is read past), is not TOML that can be edited, or has no
        ``[stores]`` table; the message names the file.
    """
    import tomlkit

    path = Path(catalog)
    text = tomlfile.read_text(path)
    try:
        doc = tomlfile.editable(text)
    except ValueError as error:
        raise ValueError(f"{path} is not TOML that can be edited: {error}.") from None
    stores = doc.get("stores")
    if not isinstance(stores, dict):
        raise ValueError(f"{path} has no [stores] table")
    for name, table in stores.items():
        pipelines = [p for p in table.get("pipelines", []) if p != pipeline]
        if name in names:
            pipelines.append(pipeline)
        if pipelines or "pipelines" in table:
            table["pipelines"] = pipelines
    return path, tomlkit.dumps(doc)


def check_route(pipeline, names, catalog):
    """Find out that :func:`route` can be done, and do none of it: the catalog is read, edited in memory, and seen to be one this user can write.

    For a command that routes last, after work that is not undone
    (`chartbook store move` copies, and then clears the store a pipeline
    came from): a catalog that cannot be rewritten is said before any of
    that work.

    :raises OSError: If the catalog cannot be read.
    :raises ValueError: As :func:`route` raises, or if the file, or its
        folder (the new text is written beside it and moved over it),
        cannot be written.
    """
    path, _ = _routed(pipeline, names, catalog)
    for place in (path, path.parent):
        if not os.access(place, os.W_OK):
            raise ValueError(f"{path} cannot be rewritten: {place} is read-only for you.")


def route(pipeline, names, catalog):
    """Set one pipeline's write destinations, preserving comments."""
    from chartbook.lock import _one_at_a_time, _write_in_its_place
    with _one_at_a_time(Path(catalog)):
        path, text = _routed(pipeline, names, catalog)
        _write_in_its_place(path, text)
