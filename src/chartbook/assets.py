"""Assets: everything a pipeline declares, addressed one way.

An asset is something ``chartbook.toml`` declares: a dataframe, a chart, a
notebook, a note, a model or a files asset. Each is addressed by a
*reference*. Within the pipeline you are in, that is the asset's name, with
its kind in front::

    from chartbook import assets

    assets.path("dataframe/treasury_rates") # [dataframes.treasury_rates]
    assets.path("chart/yield_curve")     # [charts.yield_curve]
    assets.path("notebook/analysis")     # [notebooks.analysis]
    assets.path("note/methodology")      # [notes.methodology]
    assets.path("model/rate_forecaster") # [models.rate_forecaster]
    assets.path("file/filings")          # [files.filings]

An asset's path may be a folder or a glob. :func:`files` gives the files
themselves, sorted, and :func:`index` a table of them, with their sizes and
hashes, to choose from before opening any::

    assets.files("file/filings")         # [Path(".../2024/10-K.htm"), ...]
    assets.index("file/filings")         # a LazyFrame: path, size_bytes, sha256

The kind may be given as an argument instead, which reads better when the
name is in a variable. It says what you expect: a reference that names no
kind takes it, and one that names a different kind is an error::

    assets.path("yield_curve", kind="chart")       # the same chart
    assets.path("chart/yield_curve", kind="chart") # the same chart
    assets.path("yield_curve")                     # refused: name the kind, dataframe/yield_curve

Data is the common case, so it gets its own
front door: :func:`chartbook.data.path` is this function for dataframes
only, and :func:`chartbook.models.path` is this function for models only.

A reference can also be built and passed as an object, :class:`AssetRef`,
which is what :func:`parse` returns and what ChartBook carries internally::

    ref = assets.parse("chart/yield_curve")
    ref.kind, ref.name                   # ("chart", "yield_curve")
    assets.path(ref)

An asset of another pipeline has that pipeline's name in front::

    assets.path("fed_yield_curve:dataframe/treasury_rates")
    assets.path("fed_yield_curve:chart/curve_today")

The pipeline must be one that ``[dependencies]`` declares, and the path is
that of the copy ``chartbook.lock`` pins, in the store. It is not the other
pipeline's working directory, so what it holds does not change until you
run ``chartbook lock inputs --update``. Read it; do not write to it.

The full grammar, ``[registry/][scope/]pipeline:[kind/]name[#part][@rev]``,
is specified in ``docs_src/design/references.md``. A part, a revision and a
registry parse, and are refused as not yet supported.
"""

import difflib
import hashlib
import os
import sys
import warnings
from pathlib import Path
from typing import Optional, Sequence, Union

from chartbook.refs import (
    DEFAULT_KIND,
    KINDS,
    AssetRef,
    KindMismatchError,
)
from chartbook.refs import parse_asset_ref as parse
from chartbook.resolve import FileLocation, caller_start_dirs, require_single_path, resolve

__all__ = [
    "DEFAULT_KIND",
    "KINDS",
    "AssetRef",
    "KindMismatchError",
    "files",
    "gathered",
    "get_docs",
    "get_docs_page",
    "get_docs_path",
    "index",
    "parse",
    "path",
]

#: The columns of :func:`index` that every row has; a ``key=value`` folder's key with one of these names is left out.
INDEX_COLUMNS = ("path", "size_bytes", "sha256")


def _path(ref: Union[str, AssetRef], kind: Optional[str], start_dirs: list) -> Path:
    """Resolve a reference to a file path, from given starting points.

    The public functions are thin shells over this one, because each must
    read *its own* caller's stack frame to find the calling file.
    """
    from chartbook.resolve import TableBundleLocation

    asset = parse(ref, kind=kind, require_kind=True)
    location = resolve(asset, start_dirs=start_dirs)
    if isinstance(location, TableBundleLocation) and location.content_hash is not None and location.tier == 3:
        # Another pipeline's Tier 3 table: its display file, as this pipeline's own `table/x` gives its display and
        # as tables.path() gives it; never the data file in its bundle (tables.data_path() is that)
        from chartbook.tables import pinned_display

        return pinned_display(asset, start_dirs)
    # Several files read from the store have no one path (require_single_path)
    path = require_single_path(location, f"The {asset.kind} {asset.name!r}", ref if isinstance(ref, str) else str(asset), asset.kind)
    _say_newer_rows(asset, location)
    if asset.is_local and not getattr(location, "content_hash", None):
        _make_room(path, start_dirs)  # this pipeline's own, where its build writes: the folder is there for the first write
    return path


#: The dataframes whose file a read has said holds rows the pin does not, in this process.
_said_newer: set = set()


def _say_newer_rows(asset: AssetRef, location) -> None:
    """Say, once a process for each dataframe, that the file handed over holds rows after the pin's last date.

    Where the store does not have a pinned dataframe's file and a build of
    yours stands in for it, ``data.load()`` and ``data.sql()`` leave out
    the rows after the pin's last date. A path is the file as it is, newer
    rows and all: whoever reads it themselves is told, and told where the
    pinned rows end (``docs_src/design/pins-and-rebuilds.md``, "Reads").
    """
    import sys

    newer = getattr(location, "newer", 0)
    if not getattr(location, "stands_in", False) or not getattr(location, "date_col", None) or not newer:
        return
    said = (str(asset), location.as_of, str(location.path))
    if said in _said_newer:
        return
    _said_newer.add(said)
    if location.as_of:
        through = f"after {location.as_of}, the last date chartbook.lock pins"
        yours = f"keeps the rows up to data.as_of({str(asset)!r})"
    else:
        # A pin of rows with no date alone: it has no last date, and data.as_of() gives None
        through = "that the pin does not: it pins no dated row"
        yours = f"keeps the rows with no {location.date_col}"
    sys.stderr.write(
        f"{asset}: this file is your own build's, and has {newer:,} row{'' if newer == 1 else 's'} {through}. "
        f"data.load() and data.sql() leave them out; a reader of your own {yours}.\n"
    )


def _make_room(path: Path, start_dirs: list) -> None:
    """Make the folder a file of this pipeline's own is written into, so that the first write does not fail for want of it.

    The file's parent folder: a folder dataset's own folder is made by
    polars when it writes with ``partition_by``, and a path with no ending
    may be a file. A glob's is the folder its pattern starts in, judged by
    the path inside the pipeline, so a pipeline whose own folder is named
    with a ``[`` is not taken for a glob. Only inside the pipeline's folder:
    a declared path that climbs out of it makes nothing. Nothing is made for
    another pipeline's asset, read where the store keeps it or, linked,
    in its own folder. A folder that cannot be made is left to the write
    to say so.
    """
    from chartbook import hashing
    from chartbook.resolve import find_manifest_dir

    try:
        root = Path(os.path.abspath(find_manifest_dir(*start_dirs)))
        inside = Path(os.path.abspath(path)).relative_to(root)
    except (ValueError, OSError, Exception):  # noqa: BLE001 - no manifest, or a path outside it: nothing is made
        return
    if hashing.is_pattern(inside.as_posix()):
        folder = root / hashing.glob_root(inside)
    else:
        folder = (root / inside).parent
    if not Path(os.path.abspath(folder)).is_relative_to(root):
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass


def path(
    ref: Union[str, AssetRef],
    kind: Optional[str] = None,
    project_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Get the path of an asset: this pipeline's own, or a pinned copy of another's.

    The enclosing ``chartbook.toml`` is the single source of truth for where
    an asset lives, so code can ask for the path rather than repeat it:

    >>> from chartbook import assets
    >>> fig.write_html(assets.path("chart/yield_curve"))  # doctest: +SKIP

    and a build definition can use the same call for what it reads and what
    it writes. The path is whatever ``path`` the entry declares, made
    absolute; nothing checks that the file exists, so a target can be named
    before it is built. For this pipeline's own asset the folder it is
    written into is made if it is not there yet, so the first write of a
    new pipeline does not fail for want of ``_data/``; polars makes a
    folder dataset's own folder when it writes with ``partition_by``.

    Each kind of asset has its own names: ``[dataframes.gdp]`` and
    ``[charts.gdp]`` are two assets, ``dataframe/gdp`` and ``chart/gdp``. Asking for a
    name its table does not declare raises immediately, naming the table to
    add, or saying what kind of asset the name is declared as.

    This is a convenience, never a requirement. A script that hardcodes the
    same path, in any language, works just as well; ``chartbook path`` on the
    command line gives the same answer to a shell, Make, R or Stata.

    **Another pipeline's asset** is named ``"pipeline:kind/name"``, and resolves
    differently on purpose. The pipeline must be declared in
    ``[dependencies]``, and the path returned is in the store: the copy that
    ``chartbook.lock`` pins, not the other pipeline's working directory.

    >>> assets.path("fed_yield_curve:dataframe/treasury_rates")  # doctest: +SKIP

    So it does not change while the other pipeline is being worked on, and
    moves only when you run ``chartbook lock inputs --update``. It must have been pinned
    (``chartbook lock inputs``), and is for reading: never write to it.

    **Another pipeline's folder or glob of files has no one path.** A
    store may keep each file once (a store that ChartBook
    0.5 laid out, and a snapshot kept as an increment), so a snapshot's
    files may sit in other snapshots' folders. Asking raises
    :class:`~chartbook.errors.NoSinglePathError`, whatever the folders
    happen to hold today, so that a call that works does not stop working
    when the upstream takes another snapshot. :func:`files` lists the
    files, :func:`chartbook.data.load` reads a dataframe's where they are,
    and :func:`gathered` lays them out in a temporary folder for a loader
    that needs one. Your own pipeline's folder asset is the declared folder,
    as before.

    :param ref: A reference to the asset: ``"name"`` for a dataframe,
        ``"kind/name"`` for anything else, ``"pipeline:name"`` for another
        pipeline's, or an :class:`AssetRef`.
    :type ref: Union[str, AssetRef]
    :param kind: The kind of asset expected: ``"dataframe"``, ``"chart"``,
        ``"notebook"``, ``"note"``, ``"model"`` or ``"file"``. A reference that names no kind takes
        this one. By default, a reference that names no kind is a dataframe.
    :type kind: Optional[str]
    :param project_dir: Where to look for the pipeline. The enclosing
        ``chartbook.toml`` is found by walking up from here. By default the
        search starts at the calling file's directory, then falls back to the
        current working directory.
    :type project_dir: Optional[Union[str, Path]]
    :returns: The absolute path of the asset (it may contain glob
        characters for partitioned data; :func:`files` gives the files).
    :rtype: Path
    :raises AssetNotDeclaredError: If the manifest declares no such asset.
    :raises DependencyNotDeclaredError: If the reference names a pipeline
        that ``[dependencies]`` does not declare.
    :raises AssetNotPinnedError: If another pipeline's asset has no pinned
        copy in the store.
    :raises ManifestNotFoundError: If no ``chartbook.toml`` encloses the
        starting directory.
    :raises KindMismatchError: If the reference names a kind other than *kind*.
    :raises NoSinglePathError: If the asset is another pipeline's folder or
        glob of files, which has no one path (above).
    :raises ValueError: If the reference does not follow the grammar, uses
        syntax that is reserved and not yet supported, or the entry has no
        ``path``.
    """
    return _path(ref, kind, caller_start_dirs(project_dir, sys._getframe(1)))


def _located(ref: Union[str, AssetRef], kind: Optional[str], start_dirs: list) -> tuple[AssetRef, FileLocation]:
    """A reference and where its files are; a table or a query has none."""
    from chartbook.resolve import ClaimLocation

    asset = parse(ref, kind=kind, require_kind=True)
    location = resolve(asset, start_dirs=start_dirs)
    if isinstance(location, ClaimLocation):
        if location.data_format in ("toml", "csv") and location.path is not None:
            inside = location.inside if location.inside else {}
            return asset, FileLocation(location.path, content_hash=location.content_hash, inside=inside)
        raise TypeError(
            f"The claim {asset.name!r} is {location.data_format}-backed, so it has no standalone data files. "
            f"Use chartbook.claims.load() to read it."
        )
    if not isinstance(location, FileLocation):
        raise TypeError(
            f"The {asset.kind} {asset.name!r} is {location.kind}-backed, so it has no files. "
            f"Use data.load() to read it, data.sql() to query it, or data.ref() for its name in SQL."
        )
    _say_newer_rows(asset, location)
    return asset, location


def _not_there(asset: AssetRef, location: FileLocation) -> FileNotFoundError:
    return FileNotFoundError(
        f"The {asset.kind} {str(asset)!r} has no files: no file is at {location.path}. "
        f"If it is this pipeline's own, its build makes them."
    )


def _found(asset: AssetRef, location: FileLocation) -> list[tuple[str, Path]]:
    """Each file of an asset, by its path in the asset, sorted as a hash lists them."""
    from chartbook import hashing

    inside = getattr(location, "inside", None)
    if inside:
        # From the store: the files its record lists, each where the store keeps it, and nothing else
        return sorted((relative, Path(where)) for relative, where in inside.items())
    found = hashing.find_files(location.path)
    if found is None or not found.files:
        raise _not_there(asset, location)
    if found.single:
        return [(found.files[0].name, Path(found.files[0]))]
    return sorted((Path(os.path.relpath(file, found.root)).as_posix(), Path(file)) for file in found.files)


def files(
    ref: Union[str, AssetRef],
    kind: Optional[str] = None,
    project_dir: Optional[Union[str, Path]] = None,
) -> list[Path]:
    """Get the files of an asset: the file, a folder's files, or a glob's matches, sorted.

    >>> from chartbook import assets
    >>> for path in assets.files("filings:file/earnings_releases"):  # doctest: +SKIP
    ...     records = read_one(path)

    The asset is found as :func:`path` finds it, and its files are the
    ones its content hash is made of (:mod:`chartbook.hashing`): every file
    under a folder or matched by a glob, but ``.DS_Store`` and the few
    others operating systems write by themselves. Of another pipeline's
    asset they are the files of the pinned copy, as its record lists them,
    each where the store keeps it: a store may keep each file once (a
    store that ChartBook 0.5 laid out, and a snapshot kept
    as an increment, which keeps an unchanged file in the complete
    snapshot it builds on, under the name it has there), so they may
    sit in several snapshots' folders, and this is the call to read
    them by (polars and DuckDB take a list of files; so does a ``dodo.py``
    for its ``file_dep``). They are sorted by their path inside the asset,
    so a dataset of a file a year is read in order of the years.

    It works for every asset with files: a files asset, a dataframe of
    many parts (to read one at a time), a model that is a folder.

    :param ref: A reference to the asset, as for :func:`path`.
    :param kind: The kind of asset expected, as for :func:`path`.
    :param project_dir: Where to look for the pipeline, as for :func:`path`.
    :returns: The absolute path of each file.
    :raises FileNotFoundError: If nothing is there: the asset is not built.
    :raises TypeError: If the asset is a table or a query in a source.
    :raises AssetNotDeclaredError: As for :func:`path`, and the rest of its errors.
    """
    asset, location = _located(ref, kind, caller_start_dirs(project_dir, sys._getframe(1)))
    return [file for _, file in _found(asset, location)]


class _Gathered:
    """A temporary folder an asset's files are laid out in (:func:`gathered`)."""

    def __init__(self, found: list, asset: AssetRef):
        self._found = found
        self._asset = asset
        self._temporary = None

    def __enter__(self) -> Path:
        import shutil
        import tempfile

        self._temporary = tempfile.TemporaryDirectory(prefix="chartbook-gathered-")
        root = Path(self._temporary.name)
        try:
            laid: list[tuple[str, Path]] = []
            for relative, file in self._found:
                target = root.joinpath(*relative.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                # A disk that does not tell capitals apart keeps Config.json and config.json as one file.
                # normcase does not fold capitals here, so the disk is asked: the store holds both, each
                # by its hash, and copying the second would replace the first.
                other = next((name for name, path in laid if target.exists() and os.path.samefile(path, target)), None)
                if other is not None:
                    raise OSError(
                        f"The {self._asset.kind} {str(self._asset)!r} has two files this disk cannot tell apart: "
                        f"{other} and {relative}. assets.gathered lays them into one folder, and this disk "
                        f"keeps one file under both names, so the second would replace the first. Rename one of them."
                    )
                shutil.copyfile(file, target)
                laid.append((relative, target))
        except BaseException:
            self._temporary.cleanup()
            self._temporary = None
            raise
        return root

    def __exit__(self, *exc) -> bool:
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None
        return False


def gathered(
    ref: Union[str, AssetRef],
    kind: Optional[str] = None,
    project_dir: Optional[Union[str, Path]] = None,
) -> _Gathered:
    """Lay an asset's files out together in a temporary folder, for a loader that needs one; the folder goes when the block ends.

    >>> from chartbook import assets
    >>> with assets.gathered("forecasting:model/rate_forecaster") as folder:  # doctest: +SKIP
    ...     model = AutoModel.from_pretrained(folder)

    For a model or a files asset whose loader takes a directory. The files
    are copied, so a loader may write beside them; nothing is kept once the
    block ends, and nothing is kept between runs. A dataframe needs none of
    this: :func:`chartbook.data.load` reads its files where they are, and
    :func:`files` lists them for any other reader.

    :param ref: A reference to the asset, as for :func:`path`.
    :param kind: The kind of asset expected, as for :func:`path`.
    :param project_dir: Where to look for the pipeline, as for :func:`path`.
    :returns: A context manager whose value is the folder.
    :raises FileNotFoundError: If nothing is there: the asset is not built.
    :raises TypeError: If the asset is a table or a query in a source.
    :raises AssetNotDeclaredError: As for :func:`path`, and the rest of its errors.
    :raises OSError: If two of its files are one file on this disk (``Config.json`` and ``config.json``).
    """
    asset, location = _located(ref, kind, caller_start_dirs(project_dir, sys._getframe(1)))
    return _Gathered(_found(asset, location), asset)


def _hash_cache(declared: Path):
    """The hash cache for one asset's files, kept in this machine's cache: an asset hashed again reads only what changed."""
    from chartbook import hashing
    from chartbook.config import get_cache_path

    name = hashlib.sha256(str(declared).encode("utf-8", errors="surrogateescape")).hexdigest()[:32]
    return hashing.HashCache(get_cache_path() / "hashes" / f"{name}.json")


def _rows(asset: AssetRef, location: FileLocation, start_dirs=()) -> list[tuple[Path, str, int, str]]:
    """Each file of an asset with its path in the asset, its size and its hash.

    From the store's record when the store holds what is read: nothing is
    read but the record. Otherwise the files are hashed, each read only if
    it has changed since it was last hashed.
    """
    import contextlib

    from chartbook import hashing
    from chartbook.files import listing_root
    from chartbook.store import default_store, on_disk, plain_parts

    declared = Path(location.path)
    inside = getattr(location, "inside", None)
    single = not location.listed if inside else declared.is_file()
    listed = None
    if location.content_hash:
        with contextlib.suppress(Exception):
            store = default_store()
            if start_dirs:
                with contextlib.suppress(Exception):
                    from chartbook.multi_store import with_dependencies
                    from chartbook.resolve import find_manifest_dir

                    store = with_dependencies(find_manifest_dir(*start_dirs), store)
            listed = store.listing(location.content_hash, single)
    if listed is not None and inside:
        if single:
            # One file, read by the name its asset gives it: the same bytes may be two assets'
            ((relative, where),) = inside.items()
            return [(Path(where), relative, listed[0].size_bytes, listed[0].content_hash)]
        # Each where the store keeps it, which may be another snapshot's folder
        return [(Path(inside[entry.path]), entry.path, entry.size_bytes, entry.content_hash) for entry in listed if entry.path in inside]
    if listed is not None:
        if single:
            return [(declared, declared.name, listed[0].size_bytes, listed[0].content_hash)]
        root = listing_root(declared)
        return [
            (on_disk(root, plain_parts(entry.path)), entry.path, entry.size_bytes, entry.content_hash)
            for entry in listed
            if plain_parts(entry.path)
        ]
    cache = _hash_cache(declared)
    if inside:
        rows = []
        for relative, where in inside.items():
            file_path = Path(where)
            if not file_path.is_file():
                raise _not_there(asset, location)
            try:
                content = hashing.hash_file(file_path, cache)
            except OSError as error:
                raise FileNotFoundError(f"The {asset.kind} {str(asset)!r} could not be read: {error}") from None
            rows.append((file_path, relative, content.size_bytes, content.content_hash))
        with contextlib.suppress(OSError):
            cache.save()
        return rows
    try:
        content = hashing.hash_path(declared, cache)
    except OSError as error:
        raise FileNotFoundError(f"The {asset.kind} {str(asset)!r} could not be read: {error}") from None
    if content is None:
        raise _not_there(asset, location)
    try:
        cache.save()
    except OSError:
        pass  # a cache that cannot be written is only slower
    if not content.files and not single:
        raise _not_there(asset, location)  # a folder with no file in it
    if not content.files:
        return [(declared, declared.name, content.size_bytes, content.content_hash)]
    root = listing_root(declared)
    return [(root.joinpath(*entry.path.split("/")), entry.path, entry.size_bytes, entry.content_hash) for entry in content.files]


def index(
    ref: Union[str, AssetRef],
    kind: Optional[str] = None,
    project_dir: Optional[Union[str, Path]] = None,
):
    """Get a table of an asset's files, one row per file, to choose from before opening any.

    >>> import polars as pl
    >>> from chartbook import assets
    >>> chosen = (
    ...     assets.index("filings:file/earnings_releases")
    ...     .filter(pl.col("year") >= "2020")
    ...     .collect()
    ... )  # doctest: +SKIP

    The columns are ``path`` (the file, as :func:`files` gives it),
    ``size_bytes``, ``sha256`` (the file's hash, in hex), and then the key
    of each ``key=value`` folder the files are in, as text:
    ``filings/year=2024/q=1/x.htm`` has ``year`` ``"2024"`` and ``q``
    ``"1"``. The rows are in the order :func:`files` gives.

    Of another pipeline's asset, every file's size and hash come from the
    record the store keeps of it, and nothing is read. Of this pipeline's,
    the files are hashed, and a file is read again only when it has changed
    (a hash cache in this machine's cache, ``~/.chartbook/cache/hashes``).

    :param ref: A reference to the asset, as for :func:`path`.
    :param kind: The kind of asset expected, as for :func:`path`.
    :param project_dir: Where to look for the pipeline, as for :func:`path`.
    :returns: A ``polars.LazyFrame``.
    :raises FileNotFoundError: If nothing is there: the asset is not built.
    :raises TypeError: If the asset is a table or a query in a source.
    :raises AssetNotDeclaredError: As for :func:`path`, and the rest of its errors.
    """
    import polars as pl

    from chartbook.files import partitions

    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset, location = _located(ref, kind, start_dirs)
    rows = sorted(_rows(asset, location, start_dirs), key=lambda row: row[1])
    keys: dict = {}
    for _, relative, _, _ in rows:
        for key in partitions(relative):
            if key not in INDEX_COLUMNS:
                keys.setdefault(key, None)
    columns: dict = {
        "path": [str(file) for file, _, _, _ in rows],
        "size_bytes": [size for _, _, size, _ in rows],
        "sha256": [content_hash.split(":", 1)[-1] for _, _, _, content_hash in rows],
    }
    for key in keys:
        columns[key] = [partitions(relative).get(key) for _, relative, _, _ in rows]
    schema = {"path": pl.String, "size_bytes": pl.Int64, "sha256": pl.String, **{key: pl.String for key in keys}}
    return pl.DataFrame(columns, schema=schema).lazy()


#: The kinds whose entry carries a write-up, ``docs`` or ``docs_path``. A
#: note is a write-up itself, and a notebook's page is the notebook.
WRITE_UP_KINDS = ("dataframe", "chart", "table", "model", "file", "claim")

#: The most of a write-up, a README or a stored ``chartbook.toml`` that is
#: read: anyone who can write to a shared store wrote these.
WRITE_UP_LIMIT = 8 * 1024 * 1024


def _load_catalog_for_pipeline(catalog_path: Path, pipeline: str) -> Optional[dict]:
    """Fast-path catalog load for a single named pipeline in folder stores.

    Instead of reading every snapshot of every pipeline in the store, inspects
    only the top-level pipeline folder names and reads snapshots for the single
    matching folder. Returns None on any ambiguity, URL reference, non-folder
    store, or validation edge case so the caller falls back to full
    :func:`chartbook.manifest.load_manifest`.
    """
    import os

    if not isinstance(pipeline, str) or not pipeline or "://" in pipeline or pipeline.startswith("git@"):
        return None
    try:
        from chartbook import manifest as manifest_mod
        from chartbook import snapshot
        from chartbook.identity import resolve_pipeline_ref
        from chartbook.multi_store import Stores
        from chartbook.store import FolderStore, UNOWNED_DIR, pipeline_folder

        base_dir = catalog_path.parent
        raw = manifest_mod._read_manifest_file(base_dir)
        if manifest_mod.resolve_project_type(raw, source=str(catalog_path)) != "catalog":
            return None
        if any(k in raw for k in ("auditors", "dependencies", "scripts", "sources")):
            return None
        notes = raw.get("pipelines", {})
        if not isinstance(notes, dict):
            return None
        stores = Stores.configured(base_dir / "catalog.toml")
        available = list(stores._available())
        if not available or not all(isinstance(entry.store, FolderStore) for entry in available):
            return None

        # Discover only the top-level pipeline folder names (one listdir per tree)
        folder_names: set[str] = set()
        for entry in available:
            entry.store._check_layout()
            for tree in entry.store._trees():
                try:
                    folder_names.update(os.listdir(tree))
                except (FileNotFoundError, NotADirectoryError):
                    continue
        folder_names.discard(UNOWNED_DIR)

        exact = pipeline_folder(pipeline)
        if exact in folder_names:
            candidates = [exact]
        elif "/" not in pipeline:
            needle = pipeline.lower()
            candidates = [
                name for name in folder_names
                if (base := name.split("~", 1)[0]) == needle or base.endswith("+" + needle)
            ]
        else:
            candidates = []
        if len(candidates) != 1:
            return None

        folder_name = candidates[0]
        paths: list[Path] = []
        sources = 0
        for entry in available:
            recs = entry.store.records_in(entry.store.pipelines_path() / folder_name)
            mine = sorted(r.path for r in recs if not r.readable or r.made_by == "snapshot")
            if mine:
                paths.extend(mine)
                sources += 1
        if sources > 1:
            paths = stores._deduplicated(paths)
        if not paths:
            return None

        found, unreadable = [], []
        for file in paths:
            try:
                found.append(snapshot.read(file))
            except snapshot.SnapshotError as error:
                unreadable.append((Path(file), str(error)))
        found.sort(key=lambda taken: (taken.made_at, snapshot._count(taken.path, taken.made_at)))
        store_pipelines = sorted({t.pipeline for t in found if not notes.get(t.pipeline, {}).get("disabled", False)})
        if not store_pipelines:
            return None
        resolve_pipeline_ref(store_pipelines, pipeline)
        return {
            "project": {"type": "catalog"},
            "stores": stores,
            "pipeline_notes": notes,
            "pipelines": {},
            "store_pipelines": store_pipelines,
            "_snapshots": (found, unreadable),
            "_snapshots_for": stores,
        }
    except Exception:  # noqa: BLE001 - any edge case falls back to full load_manifest
        return None


def _newest_snapshot(manifest: dict, pipeline_key: str):
    """A cataloged pipeline's newest snapshot in the catalog's stores, with the stores.

    :raises KeyError: If the stores hold no snapshot of it.
    """
    from chartbook import snapshot
    from chartbook.hubs import said_which, selected_snapshots

    stores = manifest["stores"]
    cached = manifest.get("_snapshots")
    if cached is not None and manifest.get("_snapshots_for") is stores:
        found, unreadable = cached
    else:
        found, unreadable = snapshot.readable_snapshots(stores)
    from chartbook.hubs import read_whole

    chosen = selected_snapshots(
        found, pipeline_key, **said_which(manifest.get("pipeline_notes", {}).get(pipeline_key)),
        complete=read_whole(stores, unreadable),
    )
    if not chosen:
        raise KeyError(f"{pipeline_key} has no snapshot. Run `chartbook snapshot` in its pipeline.")
    newest = max(chosen, key=lambda t: t.made_at)
    unread = snapshot.unreadable_newer(stores, pipeline_key, newest, passes=True, so="an older one is given")
    if unread:
        # A record still syncing may be of a newer one: what is given is older, and says so
        warnings.warn(f"{unread.rstrip('.')}. This is of the snapshot at {newest.commit[:7]}, made {newest.made_at}.", stacklevel=4)
    return stores, newest


def _docs_info(
    catalog_path: Path, pipeline: str, asset: Optional[Union[str, AssetRef]], manifest: Optional[dict] = None, newest=None,
    documents: Optional[dict] = None,
) -> tuple[str, str, Path]:
    """Where a cataloged pipeline's write-up of an asset is, or its README with no asset.

    *manifest* is the catalog's, loaded, and *newest* the stores and the
    pipeline's newest snapshot (:func:`_newest_snapshot`), when the caller
    has them already; each is read here if None. *documents* is as
    :func:`chartbook.snapshot.stored_document` takes its ``kept``.

    :returns: ``("path", declared, file)`` for a write-up in a file, the
        file where it is: in the pipeline's folder, or where the store keeps
        it; ``("str", text, manifest)`` for an inline ``docs``, with the
        ``chartbook.toml`` that holds it.
    :raises KeyError: If the pipeline, the asset or its write-up is not there.
    :raises ValueError: If the asset is a notebook, which has no write-up,
        or the stored ``chartbook.toml`` is not one ChartBook can read.
    :raises chartbook.store.StoreError: If the store does not have a file
        of the snapshot yet, as a synced folder still downloading.
    """
    from chartbook.manifest import load_manifest
    from chartbook.refs import KIND_TABLES
    from chartbook.resolve import locate_in_catalog

    ref = parse(asset, require_kind=True) if asset is not None else None
    if ref is not None and (ref.pipeline is not None or ref.part or ref.rev):
        raise ValueError(
            f"Reference {str(ref)!r} is more than kind/name: give the pipeline on its own, and the asset as kind/name"
        )
    if ref is not None and ref.kind not in (*WRITE_UP_KINDS, "note"):
        raise ValueError(
            f"{ref} is a {ref.kind}, which has no write-up of its own: its page on the catalog's site is the {ref.kind}"
        )
    shown = f"{ref.kind} {ref.name!r}" if ref is not None else "README"

    manifest = manifest if manifest is not None else (
        _load_catalog_for_pipeline(catalog_path, pipeline) or load_manifest(base_dir=catalog_path.parent)
    )
    pipeline_key = locate_in_catalog(manifest, pipeline)

    if manifest.get("stores") is not None:
        import tomli

        from chartbook import snapshot, tomlfile
        from chartbook.manifest import with_normal_paths

        stores, taken = newest if newest is not None else _newest_snapshot(manifest, pipeline_key)
        if not taken.documents:
            raise KeyError(f"The newest snapshot of {pipeline_key} has no stored documents")
        with stores.reading():
            kept = stores.files(taken.documents["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).by_relative()
            if documents is not None:
                documents[str(taken.path)] = kept
            manifest_file = kept.get("chartbook.toml")
            if manifest_file is None:
                raise KeyError(f"The newest snapshot of {pipeline_key} keeps no chartbook.toml among its documents")
            try:
                raw = with_normal_paths(tomlfile.loads(tomlfile.text_of(snapshot._read_regular_file(Path(manifest_file), WRITE_UP_LIMIT))))
            except (OSError, tomlfile.NotUtf8Error, tomli.TOMLDecodeError) as error:
                raise ValueError(f"The newest snapshot of {pipeline_key} keeps a chartbook.toml that cannot be read: {error}") from None

            # Merge [project] includes (or legacy [project] claims) from the snapshot's stored documents
            proj_section = raw.get("project") if isinstance(raw.get("project"), dict) else {}
            include_patterns = proj_section.get("includes") or proj_section.get("claims")
            if isinstance(include_patterns, list) and include_patterns:
                from chartbook.manifest import ENTITY_SECTIONS
                from chartbook.utils import path_matches

                merged_raw = dict(raw)
                for section_name in ENTITY_SECTIONS:
                    if isinstance(merged_raw.get(section_name), dict):
                        merged_raw[section_name] = dict(merged_raw[section_name])
                seen_inc: set[str] = set()
                for pat in include_patterns:
                    if not isinstance(pat, str) or not pat.strip():
                        continue
                    norm_pat = pat.strip().removeprefix("./")
                    for rel_doc in sorted(kept):
                        if rel_doc == "chartbook.toml" or rel_doc in seen_inc:
                            continue
                        if rel_doc == norm_pat or path_matches(rel_doc, norm_pat):
                            seen_inc.add(rel_doc)
                            try:
                                inc_data = with_normal_paths(tomlfile.loads(
                                    tomlfile.text_of(snapshot._read_regular_file(Path(kept[rel_doc]), WRITE_UP_LIMIT))
                                ))
                            except (OSError, tomlfile.NotUtf8Error, tomli.TOMLDecodeError):
                                continue
                            if not isinstance(inc_data, dict):
                                continue
                            for section_name in ENTITY_SECTIONS:
                                sec = inc_data.get(section_name)
                                if isinstance(sec, dict):
                                    target_sec = merged_raw.setdefault(section_name, {})
                                    if isinstance(target_sec, dict):
                                        for k, v in sec.items():
                                            if k not in target_sec:
                                                target_sec[k] = v
                raw = merged_raw

            def table(key):
                # A shared store's manifest was written by anyone who can write to it
                value = raw.get(key)
                if value is not None and not isinstance(value, dict):
                    raise ValueError(f"The newest snapshot of {pipeline_key} keeps a chartbook.toml whose [{key}] is not a table")
                return value or {}

            if ref is None:
                readme = table("project").get("readme")
                declared = readme.strip() if isinstance(readme, str) and readme.strip() else "README.md"
                plain = snapshot.safe_relative(declared)
                if plain is None or plain not in kept:
                    raise KeyError(f"The newest snapshot of {pipeline_key} keeps no {declared}")
                return "path", plain, Path(kept[plain])
            entry = table(KIND_TABLES[ref.kind]).get(ref.name)
            if not isinstance(entry, dict):
                has = sorted(str(name) for name in table(KIND_TABLES[ref.kind]))
                close = difflib.get_close_matches(ref.name, has, n=1)
                said = f" (did you mean {close[0]!r}?)" if close else f"; it has {', '.join(has[:10])}{', ...' if len(has) > 10 else ''}" if has else ""
                raise KeyError(f"{pipeline_key} declares no {shown} in its newest snapshot{said}")
            if ref.kind == "note":
                # A note is an asset, and a page of the documents: by its own path there, as declared
                declared = entry.get("path") if isinstance(entry.get("path"), str) else ""
                plain = snapshot.safe_relative(declared) if declared else None
                if plain is not None and plain in kept:
                    return "path", plain, Path(kept[plain])
                # Else as the store keeps the asset, its one file
                record = taken.assets.get(str(ref)) or {}
                if not record.get("content_hash"):
                    raise KeyError(f"The newest snapshot of {pipeline_key} keeps no file of {shown}")
                files = stores.files(record["content_hash"], taken.pipeline, snapshot=(taken.commit, taken.made_at)).files
                if len(files) != 1:
                    raise KeyError(f"{pipeline_key}'s {shown} is {len(files)} files, not one page")
                return "path", declared, Path(files[0].location)
            for key in ("docs_path", "docs"):
                if entry.get(key) and not isinstance(entry[key], str):
                    raise ValueError(f"{pipeline_key}'s {shown} has a {key} that is not text in its newest snapshot")
            if entry.get("docs_path"):
                plain = snapshot.safe_relative(entry["docs_path"])
                if plain is None or plain not in kept:
                    raise ValueError("The documentation path is not inside the snapshot's documents")
                return "path", plain, Path(kept[plain])
            if not entry.get("docs"):
                raise KeyError(f"{pipeline_key}'s {shown} has no write-up: neither docs nor docs_path")
            return "str", entry["docs"], Path(manifest_file)

    pipeline_manifest = manifest["pipelines"][pipeline_key]
    pipeline_base_dir = Path(pipeline_manifest["base_dir"])
    if ref is None:
        readme = (pipeline_manifest.get("project") or {}).get("readme") or "README.md"
        return "path", readme, (pipeline_base_dir / readme).resolve()
    declared = pipeline_manifest.get(KIND_TABLES[ref.kind]) or {}
    if ref.name not in declared:
        raise KeyError(f"{shown} not found in pipeline {pipeline_key!r}. Declared: {sorted(declared)}")
    entry = declared[ref.name]
    if ref.kind == "note":
        return "path", entry["path"], (pipeline_base_dir / entry["path"]).resolve()
    if entry.get("docs_path"):
        return "path", entry["docs_path"], (pipeline_base_dir / entry["docs_path"]).resolve()
    if not entry.get("docs"):
        raise KeyError(f"{pipeline_key}'s {shown} has no write-up: neither docs nor docs_path")
    return "str", entry["docs"], (pipeline_base_dir / "chartbook.toml").resolve()


def get_docs_path(
    pipeline: str,
    asset: Optional[Union[str, AssetRef]] = None,
    catalog_path: Optional[Union[str, Path]] = None,
) -> Path:
    """Get the path to the write-up of a cataloged pipeline's asset, or to its README.

    The file is the asset's ``docs_path``, or the ``chartbook.toml`` that
    holds its inline ``docs``; a note's own file; with no asset, the
    pipeline's README. It is where the store keeps it, from the pipeline's
    newest snapshot; the store keeps the same bytes once, so the file may
    be named for another of the same bytes. :func:`chartbook.data.get_docs_path` is this for a
    dataframe.

    :param pipeline: The pipeline reference: a bare name, a scoped ID or a
        repository URL.
    :param asset: The asset within the pipeline, as ``kind/name``
        (``"chart/gdp"``, ``"model/forecaster"``, ``"file/filings"``,
        ``"note/methodology"``, ``"dataframe/gdp"``); None for the
        pipeline's README.
    :param catalog_path: The catalog to look in; the default one if None.
    :raises KeyError: If the pipeline, the asset or its write-up is not there.
    :raises ValueError: If the asset is a notebook, which has no write-up.
    """
    from chartbook.resolve import resolve_catalog_path

    _, _, docs_file = _docs_info(resolve_catalog_path(catalog_path), pipeline, asset)
    return docs_file


def get_docs(
    pipeline: str,
    asset: Optional[Union[str, AssetRef]] = None,
    catalog_path: Optional[Union[str, Path]] = None,
) -> str:
    """Get the write-up of a cataloged pipeline's asset as text, or its README.

    What a person reads on the asset's page, for a program or an agent that
    reads no site: the content of its ``docs_path`` or its inline ``docs``;
    a note's own text; with no asset, the pipeline's README::

        assets.get_docs("yield_curve")                     # its README
        assets.get_docs("yield_curve", "chart/repo_rates") # a chart's write-up
        assets.get_docs("rate_forecast", "model/forecaster")

    Read from the pipeline's newest snapshot in the catalog's stores.
    :func:`chartbook.data.get_docs` is this for a dataframe.

    :param pipeline: The pipeline reference, as for :func:`get_docs_path`.
    :param asset: The asset, as for :func:`get_docs_path`.
    :param catalog_path: The catalog to look in; the default one if None.
    :raises KeyError: If the pipeline, the asset or its write-up is not there.
    :raises ValueError: If the asset is a notebook, which has no write-up.
    """
    from chartbook.resolve import resolve_catalog_path

    return _read_docs(*_docs_info(resolve_catalog_path(catalog_path), pipeline, asset))


def _read_docs(mode: str, value: str, docs_file: Path) -> str:
    """The text of a write-up, from where :func:`_docs_info` says it is."""
    from chartbook.snapshot import _read_regular_file

    if mode == "path":
        # Not a link, a device or a pipe, which a shared store's writer could leave there
        try:
            return _read_regular_file(docs_file, WRITE_UP_LIMIT).decode("utf-8")
        except FileNotFoundError:
            raise
        except (OSError, UnicodeDecodeError) as error:
            raise ValueError(f"The write-up {docs_file} cannot be read as text: {error}") from None
    return value


def get_docs_page(
    pipeline: str,
    asset: Optional[Union[str, AssetRef]] = None,
    catalog_path: Optional[Union[str, Path]] = None,
) -> str:
    """What ``chartbook get-docs`` prints: an asset's page in Markdown, or a pipeline's README.

    The page begins with what its newest snapshot's index recorded of the
    asset: its name, description, ID and tags, and the snapshot it is from;
    then comes its write-up. A dataframe's has its sources, providers and
    license too, how it is pulled, its rows and the span of its dates, and
    a table of its columns and their types; a claim's its statement and its
    values; a chart's that is written as text its dataframe, and its lines with their columns or formulas and units; a notebook's the path of its file, as it has no write-up::

        print(assets.get_docs_page("yield_curve", "dataframe/repo_public"))

    With no asset it is the README, as :func:`get_docs` gives it. An asset
    whose snapshot's index has no record of it is its write-up alone.

    :param pipeline: The pipeline reference, as for :func:`get_docs_path`.
    :param asset: The asset, as for :func:`get_docs_path`.
    :param catalog_path: The catalog to look in; the default one if None.
    :raises KeyError: If the pipeline or the asset is not there, or an
        asset with no record in the index has no write-up.
    :raises ValueError: If the asset is a notebook with no record in the
        index.
    """
    from chartbook.manifest import load_manifest
    from chartbook.resolve import locate_in_catalog, resolve_catalog_path
    from chartbook.snapshot import INDEX_NOT_READ, stored_index

    ref = parse(asset, require_kind=True) if asset is not None else None
    if ref is None or ref.pipeline is not None or ref.part or ref.rev:
        return get_docs(pipeline, asset, catalog_path)
    resolved = resolve_catalog_path(catalog_path)
    manifest = _load_catalog_for_pipeline(resolved, pipeline) or load_manifest(base_dir=resolved.parent)
    if manifest.get("stores") is None:
        return _read_docs(*_docs_info(resolved, pipeline, ref, manifest))
    newest = _newest_snapshot(manifest, locate_in_catalog(manifest, pipeline))
    stores, taken = newest
    asset_id = f"{taken.pipeline}:{ref.local_name}"
    with stores.reading():
        records, unread = stored_index(taken, stores)
        records = [r for r in records if isinstance(r, dict)]
        record = next((r for r in records if r.get("kind") == ref.kind.capitalize() and r.get("id") == asset_id), None)
        if unread == INDEX_NOT_READ:
            warnings.warn(
                f"The index of the snapshot of {taken.pipeline} at {taken.commit[:7]} cannot be read in {stores.name_of(taken.path) or 'its store'}, so this is "
                f"the write-up alone, without {'the rows, dates and columns' if ref.kind == 'dataframe' else 'its name, ID and snapshot'}. In a synced folder it may still be on its way.",
                stacklevel=2,
            )
        series = {r["column"]: r for r in records if r.get("kind") == "Series" and r.get("dataframe") == asset_id and isinstance(r.get("column"), str)}
        documents: dict = {}  # where the store has each of them, asked once: of a synced folder it takes seconds
        try:
            write_up = _read_docs(*_docs_info(resolved, pipeline, ref, manifest, newest, documents))
        except KeyError:
            if record is None:
                raise
            write_up = None  # the page is still its facts, and a dataframe's columns
        except ValueError:
            if ref.kind != "notebook" or (record is None and unread):
                raise
            if record is None:
                raise KeyError(f"{taken.pipeline} declares no notebook {ref.name!r} in its newest snapshot") from None
            write_up = None
    if record is None:
        return write_up
    return _page(record, taken, write_up, series, _reviews_to_show(records, record, manifest, taken, stores, documents))


def _reviews_to_show(records: list, record: dict, manifest: dict, taken, stores, documents: Optional[dict] = None) -> list:
    """The reviews of an asset that its snapshot holds, newest first, each judged against the asset there; none where a site would show none."""
    from chartbook import reviews

    whole = next((r for r in records if r.get("kind") == "Pipeline"), {})
    if whole.get("show_reviews") is False or not reviews.shown_on_sites(manifest):
        return []
    found = [r for r in records if r.get("kind") == "Review" and r.get("asset") == record.get("id") and isinstance(r.get("fields"), dict)]
    record = reviews.definitions_named(found, {record.get("id"): record}, taken, stores, documents).get(record.get("id"), record)
    judged = []
    for review in found:
        now = reviews.judged_again(review, record)
        # Why it is out of date, in few words: the line that records it again is for its owner, at its files
        why = None if now["current"] else now["why"]
        judged.append({**review, "current": now["current"], "status": now["status"], "why": why})
    return reviews.newest_first(judged)


def _review_said(review: dict, line) -> str:
    """One review in a line: ``- ann (lead): approved, 2026-12-28 (numbers; out of date: its scores changed since: rmse was 0.21 and is 0.3)``, or ``- codex (ai): rejected, 2026-12-28 (text): “May is a preliminary figure”``."""
    fields = review["fields"]
    from chartbook.reviews import approves, called, is_of, kind_in, reason_of, type_shown

    who = line(fields.get("reviewer")) or "A reviewer"
    beside = ", ".join(text for text in (line(fields.get("role")), line(type_shown(fields))) if text)

    about = [called(is_of(review), kind_in(review.get("asset")))]
    if not review["current"]:
        about.append("not built" if review["status"] == "unbuilt" else "out of date" + (f": {line(review['why'])}" if review["why"] else ""))
    said = ", ".join(text for text in (line(fields.get("verdict")) or "no verdict", line(fields.get("reviewed_at"))[:10]) if text)
    why = "" if approves(fields.get("verdict")) else line(reason_of(fields))  # of what was not approved, as the audit's list has it
    return f"- {who}{f' ({beside})' if beside else ''}: {said} ({'; '.join(about)})" + (f": “{why}”" if why else "")


def _page(record: dict, taken, write_up: Optional[str], series: Optional[dict] = None, reviews: Sequence[dict] = ()) -> str:
    """An asset's page in Markdown, from its record in a stored index; see :func:`get_docs_page`.

    The record is whatever its owner put in the store, so each field is
    read as one line of what can be seen, and anything not of its shape is
    left out.
    """
    from chartbook.identity import plain_line

    def line(value) -> str:
        return plain_line(value, 2000)

    def listed(value) -> str:
        return ", ".join(text for text in (line(v) for v in value) if text) if isinstance(value, list) else line(value)

    lines = [f"# {line(record.get('name')) or line(record.get('id'))}", ""]
    if line(record.get("description")):
        lines += [line(record["description"]), ""]
    facts = [
        ("ID", line(record.get("id"))),
        *_drawn_of(record, line),
        ("Sources", listed(record.get("sources")) or line(record.get("sources_line")).removeprefix("Sources: ")),
        ("Providers", listed(record.get("providers"))),
        ("Provider links", listed(record.get("provider_links"))),
        ("License", line(record.get("license"))),
        ("Pulled", line(record.get("pull_method"))),
        ("Tags", listed(record.get("tags"))),
    ]
    rows = record.get("row_count")
    if isinstance(rows, int) and not isinstance(rows, bool):
        facts.append(("Rows", f"{rows:,}"))
    span = record.get("date_range")
    if isinstance(span, dict) and line(span.get("first")) and line(span.get("last")):
        dates = f"{_day(line(span['first']))} to {_day(line(span['last']))}"
        if line(record.get("date_col")):
            dates += f", in column {line(record['date_col'])}"
        facts.append(("Dates", dates))
    made = taken.made_at.split(".")[0].removesuffix("Z") + "Z"  # to the second
    facts.append(("Snapshot", f"{taken.commit[:7]}, made {made}"))
    if record.get("kind") == "Notebook" and isinstance(record.get("location"), dict):
        facts.append(("Notebook", line(record["location"].get("path"))))
    lines += [f"- {label}: {value}" for label, value in facts if value] + [""]
    if record.get("kind") == "Claim":
        lines += claim_lines(record.get("body"), None)
    if write_up and write_up.strip():
        # A write-up often starts with the asset's name, which the page has
        first, _, rest = write_up.strip().partition("\n")
        if first.lstrip("#").strip().casefold() == line(record.get("name")).casefold() and first.startswith("# "):
            write_up = rest
        if write_up.strip():
            lines += [write_up.strip(), ""]
    lines += _lines_drawn(record)
    columns = record.get("columns") if isinstance(record.get("columns"), list) else []
    columns = [c for c in columns if isinstance(c, dict) and line(c.get("name"))]
    if columns:
        # What its owner says of a column, where anything is said of one
        said = {
            name: (one.get("unit") or one.get("units"), one.get("description"))
            for name, one in (series or {}).items() if one.get("unit") or one.get("units") or one.get("description")
        }
        said = {c.get("name"): said.get(c.get("name"), (None, None)) for c in columns} if said else {}
        more = (" Unit | Description |", "---|---|") if said else ("", "")
        lines += ["## Columns", "", f"| Column | Type |{more[0]}", f"|---|---|{more[1]}"]
        lines += [
            f"| {_cell(c.get('name'))} | {_cell(c.get('dtype'))} |"
            + (" " + " | ".join(_cell(value or "") for value in said[c.get("name")]) + " |" if said else "")
            for c in columns
        ]
    if record.get("kind") == "Claim":
        lines += claim_lines(None, record.get("values"))
    if reviews:
        lines += [*([""] if lines[-1] else []), "## Reviews", "", *(_review_said(one, line) for one in reviews)]
    return "\n".join(lines).rstrip("\n") + "\n"


def _drawn_of(record: dict, line) -> list[tuple[str, str]]:
    """Of a chart written as text, the facts of what it is drawn from: its dataframe, and the columns of a long one that make its lines; its shading."""
    if not line(record.get("drawn_from")):
        return []
    pivot = record["pivot"] if isinstance(record.get("pivot"), dict) else {}
    bands = [one for one in record["shade"] if isinstance(one, dict)] if isinstance(record.get("shade"), list) else []
    shaded = [line(one.get("label")) + (f" ({line(one['data'])})" if line(one.get("data")) else "") for one in bands]
    return [
        ("Drawn from", line(record["drawn_from"])),
        ("A line for each", f"{line(pivot.get('on'))} named below, of the numbers in {line(pivot.get('values'))}" if pivot else ""),
        ("Shaded", ", ".join(one.strip() for one in shaded if one.strip())),
    ]


def _lines_drawn(record: dict) -> list[str]:
    """Of a chart written as text, a table of its lines: what each is called, the column or the formula it draws, and its unit."""
    words = record.get("drawn_words") if isinstance(record.get("drawn_words"), dict) else {}
    called = words.get("lines") if isinstance(words.get("lines"), dict) else {}
    found = []
    for axis, side in (("y", "left"), ("y2", "right")) if isinstance(record.get("drawn_from"), str) else ():
        given = record.get(axis)
        for key, one in ({key: key for key in given if isinstance(key, str)} if isinstance(given, list) else given if isinstance(given, dict) else {}).items():
            draws = (one.get("formula") or one.get("column") or key) if isinstance(one, dict) else one
            about = called.get(key) if isinstance(called.get(key), dict) else {}
            label = one.get("label") if isinstance(one, dict) else None
            cells = (key, about.get("name") or label or "", draws, about.get("unit") or "", *([side] if "y2" in record else []))
            found.append(f"| {' | '.join(map(_cell, cells))} |")
    heads = ["Line", "Name", "Column or formula", "Unit", *(["Axis"] if "y2" in record else [])]
    return ["## Lines", "", f"| {' | '.join(heads)} |", "|" + "---|" * len(heads), *found, ""] if found else []


def claim_lines(body, values) -> list:
    """What a claim states and the values it is held to, as Markdown lines; none of what is not there."""
    lines = [body.strip(), ""] if isinstance(body, str) and body.strip() else []
    if values and isinstance(values, dict):
        lines += ["## Values", "", *_values_said(values), ""]
    return lines


def precision_said(item: dict) -> str:
    """What a value, as index.json holds it, has beside it, in brackets behind it: `` (se=0.15, ci=[4.7, 5.3], p=0.001, n=600)``; empty for none."""
    from chartbook.units import as_stored

    ci = item.get("ci")
    said = {"se": item.get("se"), "ci": as_stored(list(ci)) if ci else None, "p": item.get("p_value"), "n": item.get("n")}
    shown = ", ".join(f"{label}={as_stored(value)}" for label, value in said.items() if value is not None)
    return f" ({shown})" if shown else ""


def _values_said(values: dict, indent: str = "") -> list:
    """A claim's values as index.json holds them, as Markdown list lines: ``- peak = 4.98 pct``."""
    from chartbook.units import as_stored

    lines = []
    for key in sorted(values):
        item = values[key]
        if isinstance(item, dict) and "value" in item:
            unit = f" {item['unit']}" if item.get("unit") else ""
            lines.append(f"{indent}- {key} = {as_stored(item['value'])}{unit}{precision_said(item)}")
        elif isinstance(item, dict) and "values" in item:
            unit = f" [{item['unit']}]" if item.get("unit") else ""
            lines.append(f"{indent}- {key}{unit} = {as_stored(item['values'])}")
        elif isinstance(item, dict):
            lines.append(f"{indent}- {key}:")
            lines.extend(_values_said(item, indent + "  "))
        else:
            lines.append(f"{indent}- {key} = {as_stored(item)}")
    return lines


def _day(text: str) -> str:
    """An ISO 8601 date or time as written, but a midnight as its day alone."""
    return text.removesuffix("T00:00:00")


def _cell(value) -> str:
    """Text as one cell of a Markdown table: one line, its bars escaped."""
    from chartbook.identity import plain_line

    return plain_line(value, 200).replace("|", "\\|")
