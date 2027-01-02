"""Name resolution: turn a reference into a typed location.

Everything that maps a name to a place — ``assets.path()``, ``data.path()``,
``data.load()``, ``data.get_data_path()``, ``chartbook path`` — calls
:func:`resolve` and gets back a :class:`Location`. What to do with a
location is the caller's business; looking the name up is not, so there is
exactly one place where names are resolved.

A reference is parsed by :mod:`chartbook.refs`, which accepts the whole
grammar. This module decides which references can be *resolved* yet, and
refuses the rest as reserved, not invalid.

Today a location is always a :class:`FileLocation`. The data-access design
(``docs_src/design/data-access.md``) adds table- and query-backed
dataframes as further kinds, which is why ``load()`` and ``path()`` each
call the resolver rather than one calling the other: a table has no path,
but it can still be loaded.

Three forms of reference resolve today:

- a **local** reference — ``name`` or ``kind/name`` — against the
  ``chartbook.toml`` enclosing the caller. It resolves *live*: to the
  ``path`` the manifest declares, which is the file you are working on.
  The raw file is read and nothing else, so this is cheap, offline, and
  does not care whether the asset has been built yet;
- a **cross-pipeline** reference — ``pipeline:name`` — to an asset of a
  pipeline that ``[dependencies]`` declares. It resolves *pinned*: through
  ``chartbook.lock`` to the copy in the store. So what a pipeline reads
  from another one does not change until it runs ``chartbook lock inputs --update``.
  Before a pin, interactively, a read pins on first use, reads the newest
  snapshot of a pipeline not declared, each with what it did said, and
  reads a working folder only through an explicit ``chartbook link``; a
  batch run refuses all but the pin, and a script in no pipeline reads the
  newest snapshot quietly (see :func:`_read_in_a_pipeline`);
- a **catalog** reference — a pipeline plus a dataframe name — read by the
  same rules; a catalog reads no working folder.

The rest of the grammar (``#part``, ``@rev``, a registry prefix) is
recognized and refused as not yet supported. See
``docs_src/design/references.md``.

Finding *a pipeline* by name is here too, in :func:`locate_pipeline`: the
one resolution chain, which asks the ``[dependencies]`` of the pipeline
that wants to know, then the catalog. ``chartbook run --check``, the index, the
catalog lookups and cross-pipeline references all go through it.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import difflib
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Iterable, Mapping, Optional, Union

from chartbook import _say, jsonfile
from chartbook.config import get_default_catalog_path, make_default_catalog, said_catalog_made
from chartbook.errors import (
    AssetNotDeclaredError,
    AssetNotPinnedError,
    DependencyNotDeclaredError,
    ManifestNoFileError,
    ManifestNotFoundError,
    VersionNotFoundError,
)
from chartbook.identity import (
    CAPITALS_COUNT,
    UnsupportedRegistryError,
    UnsupportedRevisionError,
    close_to,
    in_another_case,
    match_pipeline_ref,
)
from chartbook.refs import DEFAULT_KIND, KIND_TABLES, KINDS, PATH_EXAMPLES, AssetRef, parse_asset_ref
from chartbook.utils import and_also, because

MANIFEST_NAME = "chartbook.toml"

#: The kinds of asset a manifest can declare, and so the kinds that resolve.
RESOLVABLE_KINDS = KINDS

#: The manifest tables those kinds are declared in. Each table is its own
#: namespace: ``[dataframes.gdp]`` and ``[charts.gdp]`` are two assets,
#: ``dataframe/gdp`` and ``chart/gdp``.
ASSET_TABLES = tuple(KIND_TABLES[kind] for kind in RESOLVABLE_KINDS)



class UnsupportedReferenceError(ValueError):
    """Raised for reference syntax that is reserved but not yet supported.

    Cross-pipeline references (``pipeline:asset``) and parts
    (``asset#part``) are part of the reference grammar and will resolve
    once the asset graph is implemented.
    """


class Location:
    """Where a declared asset lives. Each subclass is one ``kind``."""

    kind: ClassVar[str]


@dataclass(frozen=True)
class FileLocation(Location):
    """An asset stored as a file, or as a glob of files.

    Attributes:
        path: Absolute path. For partitioned data it contains glob
            characters. The file need not exist: a path can be asked for
            before anything has written to it.
        files: For a folder or a glob read from the store, its parquet
            files, each where the store keeps it: each named ``.parquet``,
            and each named otherwise that begins or ends as parquet does (Hive's
            ``000000_0``), but none that is plainly not a table (a
            ``README.txt``; :data:`NOT_TABLES`) or named as an engine's
            scan passes over (``.``, ``_``). What a reader reads, and
            nothing else. Empty otherwise.
        listed: For a folder or a glob read from the store, every file of
            it, by its path inside the asset, whether or not it is read.
            Empty for a file, and for an asset read where it is.
            A folder whose files are all passed over (a folder of CSVs) has
            *listed* and no *files*: a read of it as parquet is refused
            (:func:`nothing_to_read`).
        inside: For an asset read from the store, where each of its files
            is, by its path inside the asset: the store keeps each file
            once, so a snapshot's files may sit in other snapshots'
            folders, and none need be under *path*. Readers take the files
            from here; *path* is then the folder the asset is listed from
            in the snapshot that recorded it, which need not exist, and
            ``data.path()`` refuses to hand it out
            (:class:`chartbook.errors.NoSinglePathError`). Empty for an
            asset read where it is.
        content_hash: The asset's hash when the store holds what is read
            (a pin, a version, a snapshot), so that its files' hashes can be
            taken from the store's record rather than read. None for what is
            read where it is: a local asset, another pipeline's working folder.
        format: The ``format`` its entry gives, or None: then its path's
            ending says it (:mod:`chartbook.formats`). For another
            pipeline's file, its record's, as its owner gave it.
        read_options: The ``read_options`` its entry gives, likewise.
        as_of: For another pipeline's dataframe read through a pin: the
            pin's last timestamp, as its record writes it; None where the
            pin has none (no date column, or no rows hashed).
        date_col: And the column that timestamp is of.
        stands_in: Whether what is read is a snapshot of yours standing in
            for the pinned bytes, which the store does not have
            (:mod:`chartbook.standins`): it holds the pinned rows up to
            *as_of*, and may hold newer rows after.
        newer: And how many rows it holds after *as_of*, which the pin
            does not: what ``data.load()`` leaves out, and a read of the
            file itself does not.
    """

    kind: ClassVar[str] = "file"

    path: Path
    files: tuple = dataclasses.field(default=(), compare=False)
    listed: tuple = dataclasses.field(default=(), compare=False)
    inside: Mapping = dataclasses.field(default_factory=dict, compare=False)
    content_hash: Optional[str] = dataclasses.field(default=None, compare=False)
    format: Optional[str] = dataclasses.field(default=None, compare=False)
    read_options: Mapping = dataclasses.field(default_factory=dict, compare=False)
    as_of: Optional[str] = dataclasses.field(default=None, compare=False)
    date_col: Optional[str] = dataclasses.field(default=None, compare=False)
    stands_in: bool = dataclasses.field(default=False, compare=False)
    newer: int = dataclasses.field(default=0, compare=False)


@dataclass(frozen=True)
class TableBundleLocation(FileLocation):
    """Where a ``[tables.*]`` asset is: its display file (*path*) and its structured data.

    A :class:`FileLocation` so ``assets.path("table/x")`` gives its file as
    for any exhibit. *path* is the table's own ``path``: the display file
    (Tier 1 and 3), or the CSV/TOML itself (Tier 2). For a table pinned
    from the store as a ``table_bundle``, *path* is its data file in the
    bundle, since the display file is not part of the bundle.

    Attributes:
        tier: 1, 2 or 3 (``docs_src/design/tables-and-unified-grammar-0.7.0.md`` §3.1).
        data_format: ``csv``, ``toml``, ``inline`` or ``display`` (Tier 1).
        data_path: The structured data file: locally the Tier 2 ``path`` or
            Tier 3 ``data_path``; in the store, the bundle's ``data.*``.
            None for Tier 1, and for inline data read locally.
        definition_path: ``definition.json`` in a pinned bundle; None locally.
        preview_path: A declared ``preview_path``, locally.
        entry: The manifest entry (locally) or the stored record.
        spec_hash: The hash of the bundle's definition, its checked numbers left out, when pinned.
        key_cols: The CSV key columns, ``key_col`` given as a list of one.
    """

    tier: int = dataclasses.field(default=1, compare=False)
    data_format: str = dataclasses.field(default="display", compare=False)
    data_path: Optional[Path] = dataclasses.field(default=None, compare=False)
    definition_path: Optional[Path] = dataclasses.field(default=None, compare=False)
    preview_path: Optional[Path] = dataclasses.field(default=None, compare=False)
    entry: Mapping = dataclasses.field(default_factory=dict, compare=False)
    spec_hash: Optional[str] = dataclasses.field(default=None, compare=False)
    key_cols: tuple = dataclasses.field(default=(), compare=False)


def _table_tier(data_format: str, entry: Mapping) -> int:
    if data_format == "display":
        return 1
    path = entry.get("path") if isinstance(entry.get("path"), str) else ""
    return 2 if Path(path).suffix.lower() in (".csv", ".toml") else 3


def _key_cols_of(entry: Mapping) -> tuple:
    key_cols = entry.get("key_cols")
    if key_cols is None and isinstance(entry.get("key_col"), str):
        key_cols = [entry["key_col"]]
    return tuple(str(c) for c in key_cols) if isinstance(key_cols, (list, tuple)) else ()


def nothing_to_read(location: "Location") -> Optional[str]:
    """Why a parquet read of *location* has nothing to open, or None.

    A directory pinned from another pipeline is read as the tables its
    record lists (:class:`FileLocation`); when it lists files and none is
    a table a read takes, the folder is not handed to the engine, which
    would read whatever it holds (a half-written ``_tmp/part.parquet``).
    ``data.files()`` lists its files, for a reader of what they hold.
    """
    listed = getattr(location, "listed", ())
    if not listed or getattr(location, "files", ()):
        return None
    shown = ", ".join(listed[:5]) + (", …" if len(listed) > 5 else "")
    return (
        f"The folder {Path(location.path).name!r} holds the {_say.count(len(listed), 'file')} its record lists ({shown}), "
        f"and none is a parquet table: a folder is read as parquet unless its entry's format says otherwise. "
        f"Where its files are a table in another format, its entry's format says which (format = \"csv\"); "
        f"data.files() lists them, for a reader of what they hold."
    )


@dataclass(frozen=True)
class TableLocation(Location):
    """A dataframe that is a table or view in a source.

    Attributes:
        source: The source's name in ``[sources]``.
        backend: The source's backend, ``duckdb``.
        url: The source's URL, public part only, with a relative DuckDB
            file made absolute.
        identifier: The table, as declared: one to three dot-separated parts.
    """

    kind: ClassVar[str] = "table"

    source: str
    backend: str
    url: str
    identifier: str


@dataclass(frozen=True)
class QueryLocation(Location):
    """A dataframe that is a query run in a source: a view ChartBook names.

    Attributes:
        source, backend, url: As for :class:`TableLocation`.
        sql: The query, in the source's dialect, as declared.
    """

    kind: ClassVar[str] = "query"

    source: str
    backend: str
    url: str
    sql: str


@dataclass(frozen=True)
class ClaimLocation(Location):
    """Where a declared claim lives: locally in a pipeline folder, or as a pinned store bundle.

    Attributes:
        data_format: ``"toml"``, ``"csv"``, ``"inline"``, or ``"prose"``.
        path: Path to the payload file (``data_path``/``table_path`` locally, or
            ``data.toml``/``table.csv``/``values.json`` inside the store bundle).
            None for prose-only claims or local inline-``values`` claims.
        definition_path: Path to ``definition.json`` inside a pinned store bundle;
            None for local claims.
        provenance_path: Path to optional ``provenance.toml`` if present.
        entry: Raw manifest entry (for local claims) or metadata dict.
        base_dir: Pipeline root directory (for local claims); None for store bundles.
        content_hash: Canonical bundle content hash when pinned from the store.
        spec_hash: The hash of its definition, its checked numbers left out, when known.
        inside: Mapping of bundle relative paths to concrete files when pinned.
    """

    kind: ClassVar[str] = "claim"

    data_format: str
    path: Optional[Path] = None
    definition_path: Optional[Path] = None
    provenance_path: Optional[Path] = None
    entry: Mapping = dataclasses.field(default_factory=dict, compare=False)
    base_dir: Optional[Path] = dataclasses.field(default=None, compare=False)
    content_hash: Optional[str] = dataclasses.field(default=None, compare=False)
    spec_hash: Optional[str] = dataclasses.field(default=None, compare=False)
    inside: Mapping = dataclasses.field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class PipelineLocation:
    """Where a pipeline's source is, and which step of the chain said so.

    Attributes:
        id: The name the pipeline goes by where it was found: its key in
            ``[dependencies]``, or its key in the catalog.
        found_in: ``"dependencies"`` or ``"catalog"``.
        kind: ``"path"``, a directory on this machine, ``"git"``, a
            repository that has to be fetched, or ``"store"``, a pipeline
            named by its ID alone, whose snapshots are in the store.
        path: The pipeline's directory, when *kind* is ``"path"``. Absolute;
            nothing has checked that it exists.
        url: The repository, when *kind* is ``"git"``.
        rev: The revision of it to fetch, if the manifest names one.
        pipeline: The pipeline's own ID, when *kind* is ``"store"``.
    """

    id: str
    found_in: str
    kind: str
    path: Optional[Path] = None
    url: Optional[str] = None
    rev: Optional[str] = None
    pipeline: Optional[str] = None


class PipelineNotFoundError(KeyError):
    """Raised when no step of the resolution chain knows a pipeline.

    Attributes:
        pipeline: The reference that was looked up.
        candidates: The pipelines each step that was asked does know, by
            step: ``"dependencies"`` and ``"catalog"``. A step the caller
            had nothing for is not in it.
    """

    def __init__(self, pipeline: str, candidates: dict[str, list[str]]):
        self.pipeline = pipeline
        self.candidates = candidates
        labels = {
            "dependencies": "Declared in [dependencies]",
            "catalog": "In the catalog",
        }
        known = [name for names in candidates.values() for name in names]
        other = in_another_case(known, pipeline)
        close = [other] if other else difflib.get_close_matches(pipeline, known, n=1)
        parts = [f"Pipeline {pipeline!r} not found."]
        if close:
            parts.append(f"Did you mean {close[0]!r}?")
        if other:
            parts.append("A scope derived from a remote is in lowercase.")
        parts += [
            f"{labels[step]}: {', '.join(names) or '(none)'}."
            for step, names in candidates.items()
        ]
        super().__init__(" ".join(parts))

    def __str__(self) -> str:
        # KeyError shows its message as a quoted string
        return self.args[0]


def locate_pipeline(
    pipeline: str,
    *,
    dependencies: Optional[Mapping[str, dict]] = None,
    catalog: Optional[Mapping[str, Union[str, Path]]] = None,
) -> PipelineLocation:
    """Find where a pipeline is. This is the one resolution chain.

    Each place a pipeline's location can come from is asked in turn, and
    the first that knows the name answers:

    1. ``[dependencies]`` of the pipeline that is asking: an explicit
       location, written down by the project that needs it.
    2. The local catalog.
    3. *(Reserved)* configured registries. Nothing is asked today.
    4. Otherwise an error that lists what steps 1 and 2 do know.

    At each step the name is matched as a catalog matches one
    (:func:`chartbook.identity.match_pipeline_ref`): a scoped ID exactly,
    a bare name if exactly one entry has it, a URL by the ID it reduces to.
    A bare name that fits two entries of one step is an error there; it
    does not fall through to the next step to be guessed at.

    Nothing on disk is looked at. The caller gathers the two tables, and
    what comes back is where the pipeline is said to be, whether or not it
    is there.

    :param pipeline: A reference to a pipeline: bare name, scoped ID or URL.
    :param dependencies: The asking pipeline's ``[dependencies]``, as
        :func:`chartbook.manifest.validate_dependencies` returns it.
    :param catalog: The catalog's pipelines: each key and its directory.
    :returns: Where the pipeline is.
    :raises PipelineNotFoundError: If no step knows it. A ``KeyError``.
    :raises KeyError: If a bare name is ambiguous within one step.
    :raises UnsupportedRevisionError: If the reference carries ``@rev``.
    :raises UnsupportedRegistryError: If it carries a registry prefix.
    """
    # Only the steps the caller has are asked, and only they are named in
    # the error: a catalog lookup has no [dependencies] to speak of
    asked = {
        step: sorted(table)
        for step, table in (("dependencies", dependencies), ("catalog", catalog))
        if table is not None
    }
    dependencies = dependencies or {}
    catalog = catalog or {}

    # 1. An explicit location in [dependencies]
    key = match_pipeline_ref(dependencies, pipeline, where="[dependencies]")
    if key is None:
        # Named by its ID under a shorter key: `rates = { id = "acme/rates" }`
        named = [k for k, entry in dependencies.items() if isinstance(entry, dict) and entry.get("_store") == pipeline]
        if len(named) == 1:
            key = named[0]
    if key is not None:
        entry = dependencies[key]
        if entry.get("_store"):
            return PipelineLocation(id=key, found_in="dependencies", kind="store", pipeline=entry["_store"])
        if "git" in entry:
            return PipelineLocation(
                id=key,
                found_in="dependencies",
                kind="git",
                url=entry["git"],
                rev=entry.get("rev"),
            )
        return PipelineLocation(
            id=key,
            found_in="dependencies",
            kind="path",
            path=Path(entry["_resolved_path"]),
        )

    # 2. The local catalog
    key = match_pipeline_ref(catalog, pipeline, where="the catalog")
    if key is not None:
        return PipelineLocation(
            id=key, found_in="catalog", kind="path", path=Path(catalog[key])
        )

    # 3. Configured registries. Reserved: a registry-qualified reference is
    #    refused above, and there is nothing to ask about any other.

    # 4. Nothing knows it
    raise PipelineNotFoundError(pipeline, asked)


def known_as(
    location: PipelineLocation, pipelines: Mapping[str, Union[str, Path]]
) -> str:
    """The ID a located pipeline has among the pipelines of one build.

    A dependency's key is a local name: one pipeline may call
    ``../fed_yield_curve`` ``yield_curve`` while the catalog it is built in
    calls the same directory ``ftsfr/fed_yield_curve``. Within a build the
    catalog's name is the one every record uses, so a located pipeline that
    is one of the build's own is known by the build's ID for it. One that is
    not keeps the name it was found under.

    :param location: A pipeline, from :func:`locate_pipeline`.
    :param pipelines: The pipelines of the build: each ID and its directory.
    """
    if location.path is not None:
        for pipeline_id, directory in pipelines.items():
            if _same_directory(location.path, directory):
                return pipeline_id
    if location.pipeline is not None and location.pipeline in pipelines:
        # Named by its ID alone, and that ID is one of the build's pipelines
        return location.pipeline
    return location.id


def locate_in_catalog(catalog_manifest: dict, pipeline: str) -> str:
    """Find a pipeline in a loaded catalog, and return its key there.

    For callers that name a catalog outright, as ``data.load(pipeline=...,
    dataframe=...)`` does. They enter the chain at its second step: there
    is no asking pipeline, so no ``[dependencies]`` to look in first.

    :param catalog_manifest: A catalog, from
        :func:`chartbook.manifest.load_manifest`.
    :param pipeline: A reference to a pipeline: bare name, scoped ID or URL.
    :raises KeyError: If the catalog has no such pipeline, or a bare name
        is ambiguous in it.
    """
    if catalog_manifest.get("stores") is not None:
        from chartbook.identity import resolve_pipeline_ref
        try:
            return resolve_pipeline_ref(catalog_manifest.get("store_pipelines", []), pipeline)
        except KeyError:
            from chartbook.snapshot import newest_unreadable, not_read_yet

            wanted = "+".join(pipeline.strip().split("/")[-2:]).casefold()  # as its folder in a store is named
            found, unreadable = catalog_manifest.get("_snapshots") or ((), ())
            of_it = [
                why for path, why in newest_unreadable(found, [*unreadable, *not_read_yet(catalog_manifest["stores"])])
                if path.parts[-4:-3] and wanted in (path.parts[-4].casefold(), path.parts[-4].casefold().rsplit("+", 1)[-1])
            ]
            if not of_it:
                raise
            raise KeyError(of_it[0]) from None  # which names the pipeline, and what is wrong with its newest snapshot
    pipelines = catalog_manifest.get("pipelines", {})
    catalog = {key: entry["pipeline_base_dir"] for key, entry in pipelines.items()}
    try:
        return locate_pipeline(pipeline, catalog=catalog).id
    except KeyError:
        # A pipeline the catalog names with no folder here: say so, not "no such pipeline"
        named = [
            key for key in catalog_manifest.get("store_pipelines") or []
            if pipeline in (key, key.rsplit("/", 1)[-1])
        ]
        if named:
            raise KeyError(
                f"The catalog names {named[0]!r}, but it has no folder on this machine: the "
                f"catalog only shows its snapshots in the store. Read it from a pipeline that "
                f"declares it in [dependencies] and pins it, or use `chartbook link ID FOLDER` "
                f"in that consumer to read a working copy."
            ) from None
        raise


def _same_directory(first: Union[str, Path], second: Union[str, Path]) -> bool:
    """Whether two paths are one directory; by name if either is not there."""
    try:
        return os.path.samefile(first, second)
    except OSError:
        return Path(first) == Path(second)


def resolve_catalog_path(catalog_path: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the catalog path from an explicit argument or global settings.

    Priority:
    1. Explicit *catalog_path* argument
    2. Global settings (``~/.chartbook/settings.toml``), or ``~/.chartbook/catalog.toml``
    3. A catalog made now over this machine's store, ``~/.chartbook/catalog.toml``
       (:func:`chartbook.config.make_default_catalog`), with a line on stderr
       that says so: by default a store and a catalog are one unit

    :param catalog_path: Explicit path to a catalog ``catalog.toml`` or its parent directory.
    :type catalog_path: Optional[Union[str, Path]]
    :returns: Resolved path to the catalog's ``catalog.toml``.
    :rtype: Path
    :raises ValueError: If the settings are faulty, or the catalog there is
        one of ChartBook 0.3.
    :raises CatalogNotThereError: If the settings name a catalog that is not
        there.
    """
    if catalog_path is not None:
        catalog_path = Path(catalog_path)
        if catalog_path.is_dir():
            catalog_path = catalog_path / "catalog.toml"
        return catalog_path.resolve()

    default_path = get_default_catalog_path()
    if default_path is not None:
        if not jsonfile.is_file(default_path, "the catalog your settings name ([catalog] path)"):
            from chartbook.config import catalog_not_there_said
            from chartbook.store import CatalogNotThereError

            raise CatalogNotThereError(catalog_not_there_said(default_path))
        return default_path
    # By default a store and a catalog are one unit: the first read that
    # needs the catalog makes it over this machine's store, and says so
    path, made = make_default_catalog()
    if made:
        import sys

        sys.stderr.write(said_catalog_made(path) + "\n")
    return path


def _is_a_manifest(path: Path) -> bool:
    """Whether a ``chartbook.toml`` is at *path*, looked at once; one that is there and is no file stops the search.

    :raises ManifestNoFileError: If it is a folder, or a link that leads to no file.
    """
    from stat import S_ISDIR, S_ISREG

    try:
        mode = os.stat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return False  # none here, or a link to nothing: the usual case on the way up
    except (OSError, ValueError):
        if os.path.islink(path):
            raise ManifestNoFileError(path, "a link that leads to no file") from None
        return path.is_file()  # what cannot be looked at is passed or said as it was
    if S_ISDIR(mode):
        raise ManifestNoFileError(path, "a folder")
    return S_ISREG(mode)


def find_manifest_dir(*starts: Union[str, Path]) -> Path:
    """Find the directory of the enclosing ``chartbook.toml``.

    Walks up from each starting directory in turn, the way git and cargo
    find their roots, and returns the first directory that holds a
    ``chartbook.toml``.

    :param starts: Directories to walk up from, in order of preference.
        Defaults to the current working directory.
    :returns: The absolute directory containing ``chartbook.toml``.
    :raises ManifestNotFoundError: If no starting point is enclosed by one.
    :raises ManifestNoFileError: If a ``chartbook.toml`` on the way is a
        folder, or a link that leads to no file: the place is a pipeline's,
        and is not read as one outside any.
    """
    start_dirs = [Path(s).resolve() for s in starts] or [Path.cwd().resolve()]
    for start in start_dirs:
        for directory in (start, *start.parents):
            if _is_a_manifest(directory / MANIFEST_NAME) or (directory / "catalog.toml").is_file():
                return directory
    raise ManifestNotFoundError(start_dirs)


# Parsed manifests keyed by path, with the (mtime, size) of chartbook.toml
# they were read at. A dodo.py typically
# calls path() once per target, so one file is otherwise parsed dozens of times
# in a single evaluation.
_raw_manifest_cache: dict[Path, tuple[tuple, dict]] = {}


def _file_stamp(path: Path) -> tuple[str, int, int]:
    st = path.stat()
    return (str(path), st.st_mtime_ns, st.st_size)


def _read_raw_manifest(manifest_path: Path) -> dict:
    """Parse a chartbook.toml, merging ``[project] includes`` when it has any.

    A manifest without includes is the raw TOML, cached while the file is
    unchanged, so what this reads of an old catalog or a malformed
    ``[project]`` is left for the caller to judge (an old catalog is no
    pipeline). One with includes goes through
    :func:`chartbook.manifest.read_merged_manifest`, which keeps its own
    cache and checks the included files' stamps.
    """
    stamp = _file_stamp(manifest_path)
    cached = _raw_manifest_cache.get(manifest_path)
    if cached is not None and cached[0] == stamp:
        raw = cached[1]
    else:
        from chartbook.manifest import _parse_toml_file

        raw = _parse_toml_file(manifest_path)  # a syntax error names the file
        _raw_manifest_cache[manifest_path] = (stamp, raw)
    project = raw.get("project")
    if manifest_path.name == MANIFEST_NAME and isinstance(project, dict) and (project.get("includes") or project.get("claims")):
        from chartbook.manifest import read_merged_manifest

        merged, _ = read_merged_manifest(manifest_path.parent)
        return merged
    return raw


def declared_assets(manifest_dir: Union[str, Path]) -> dict[str, list[str]]:
    """The names of the assets a pipeline declares, by manifest table.

    Read from the raw ``chartbook.toml`` and nothing else, as a local
    reference is resolved.

    :param manifest_dir: The pipeline's directory.
    :returns: The keys of each table in :data:`ASSET_TABLES`, sorted.
    :raises OSError: If there is no ``chartbook.toml`` there to read.
    :raises ValueError: If it is not valid TOML.
    """
    raw = _read_raw_manifest(Path(manifest_dir) / MANIFEST_NAME)
    return {
        table: sorted(entries) if isinstance(entries := raw.get(table), dict) else []
        for table in ASSET_TABLES
    }


def declared_kinds(name: str, pipeline: Optional[str], project_dir: Union[str, Path]) -> list[str]:
    """The kinds a name is declared as: this pipeline's own (*pipeline* None), or a dependency's.

    A dependency's are those its pins in ``chartbook.lock`` record of that
    name, else those its folder's ``chartbook.toml`` declares (a ``path``
    dependency). For a pipeline that is no dependency: this one's own where
    the name is its ID, or the end of it, and else those its newest snapshot
    in your stores has. Empty where nothing says.
    """
    try:
        manifest_dir = find_manifest_dir(project_dir)
    except ManifestNotFoundError:
        return [] if pipeline is None else _kinds_in_newest(name, pipeline)
    if pipeline is None:
        try:
            # With what [project] includes declares
            from chartbook.manifest import read_merged_manifest

            merged = read_merged_manifest(manifest_dir)[0]
        except Exception:  # noqa: BLE001 - a manifest that does not merge: its own tables, as a read takes them
            merged = _read_raw_manifest(manifest_dir / MANIFEST_NAME)
        return [kind for kind in RESOLVABLE_KINDS if isinstance(merged.get(KIND_TABLES[kind]), dict) and name in merged[KIND_TABLES[kind]]]
    from chartbook.manifest import validate_dependencies

    dependencies = validate_dependencies(_read_raw_manifest(manifest_dir / MANIFEST_NAME).get("dependencies") or {}, manifest_dir)
    try:
        dependency = locate_pipeline(pipeline, dependencies=dependencies)
    except PipelineNotFoundError:
        if _names_this_pipeline(AssetRef(kind=DEFAULT_KIND, name=name).in_pipeline(pipeline), manifest_dir) is not None:
            return declared_kinds(name, None, manifest_dir)
        return _kinds_in_newest(name, pipeline)
    locked = _read_lock(manifest_dir)
    kinds: list[str] = []
    for record in (locked.assets_of(dependency.id) if locked else {}).values():
        try:
            ref = AssetRef.from_dict(record["ref"])
        except (KeyError, TypeError, ValueError):
            continue
        if ref.name == name and ref.kind not in kinds:
            kinds.append(ref.kind)
    entry = next((e for e in locked.dependencies if e.get("id") == dependency.id), None) if locked else None
    if not kinds and entry is not None:
        # What the lockfile does not hold (a chart, a notebook) is in the snapshot it pins
        from chartbook import lock as locks
        from chartbook.multi_store import with_dependencies

        try:
            taken = locks.read_from(entry, _snapshots_in(with_dependencies(manifest_dir)), _folder_of(dependency))
        except Exception:  # noqa: BLE001 - a store that cannot be read: said by the read itself
            taken = []
        for record in (taken[0].assets if taken else {}).values():
            try:
                ref = AssetRef.from_dict(record["ref"])
            except (KeyError, TypeError, ValueError):
                continue
            if ref.name == name and ref.kind not in kinds:
                kinds.append(ref.kind)
    if not kinds and dependency.kind == "path" and dependency.path is not None:
        declared = declared_assets(dependency.path)
        kinds = [kind for kind in RESOLVABLE_KINDS if name in declared.get(KIND_TABLES[kind], [])]
    return [kind for kind in RESOLVABLE_KINDS if kind in kinds]


def _kinds_in_newest(name: str, pipeline: str) -> list[str]:
    """The kinds a name has in the newest snapshot of a pipeline that your stores hold; empty where none has it."""
    newest = _newest_snapshot_of(AssetRef(kind=DEFAULT_KIND, name=name).in_pipeline(pipeline))[2]
    named = [record.get("ref") for record in (newest.assets if newest else {}).values()]
    kinds = {ref.get("kind") for ref in named if isinstance(ref, dict) and ref.get("name") == name}
    return [kind for kind in RESOLVABLE_KINDS if kind in kinds]


def declared_files(
    manifest_dir: Union[str, Path],
) -> list[tuple[AssetRef, str, Path]]:
    """Every asset a pipeline declares with a ``path``, and where that is.

    Read from the raw ``chartbook.toml`` and nothing else. An entry with no
    ``path``, or whose key cannot be written in a reference, is left out.

    :param manifest_dir: The pipeline's directory.
    :returns: For each asset, in the order of :data:`ASSET_TABLES` and then
        by name: its local reference, its ``path`` as declared, and that
        path made absolute.
    :raises OSError: If there is no ``chartbook.toml`` there to read.
    :raises ValueError: If it is not valid TOML.
    """
    manifest_dir = Path(manifest_dir)
    raw = _read_raw_manifest(manifest_dir / MANIFEST_NAME)
    found = []
    for kind in RESOLVABLE_KINDS:
        entries = raw.get(KIND_TABLES[kind]) or {}
        if not isinstance(entries, dict):
            continue  # `[[dataframes]]`, `dataframes = "x"`: not a table of tables, which `chartbook run --check` says
        for name in sorted(entries):
            entry = entries[name]
            declared = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(declared, str) or not declared.strip():
                continue
            try:
                ref = AssetRef(kind=kind, name=name)
            except ValueError:
                continue  # a key that is not an address has no reference
            # Joined lexically, as a local reference is resolved
            absolute = Path(os.path.normpath(manifest_dir / declared))
            found.append((ref, declared, absolute))
    return found


def declared_in_source(manifest_dir: Union[str, Path]) -> list[tuple[AssetRef, dict]]:
    """Every dataframe a pipeline declares as a table or a query in a source.

    Read from the raw ``chartbook.toml`` and nothing else, as
    :func:`declared_files` is; a key that cannot be written in a reference
    is left out.
    """
    raw = _read_raw_manifest(Path(manifest_dir) / MANIFEST_NAME)
    found = []
    entries = raw.get("dataframes") or {}
    if not isinstance(entries, dict):
        return found  # not a table of tables, which `chartbook run --check` says
    for name in sorted(entries):
        entry = entries[name]
        if not isinstance(entry, dict) or not (entry.get("table") or entry.get("query")):
            continue
        try:
            found.append((AssetRef(kind="dataframe", name=name), entry))
        except ValueError:
            continue
    return found


def parse_declared_ref(
    ref: Union[str, AssetRef],
    kind: Optional[str] = None,
    resolving: bool = False,
    *,
    require_kind: bool = False,
) -> AssetRef:
    """Parse a reference of a form that is supported today.

    That is an asset of this pipeline or of another one: ``name``,
    ``kind/name``, ``pipeline:name`` or ``scope/pipeline:name``. It is what
    a manifest may state and what :func:`resolve` resolves, and the two
    differ in what else they take.

    A registry is refused as reserved either way, so the message can say
    "not yet" where the syntax is right.

    A revision resolves for a model: a version of one of this pipeline's
    own, ``model/x@7f3a9c2e41b0`` or ``model/x@champion``, or of a
    dependency's, ``other:model/x@champion``, which the lockfile pins. A
    manifest does not state one.

    A part, ``dataframe#series``, is the address of one column. In a
    manifest it would say which column something was made from, and that
    is refused as not yet supported. When *resolving*, it is refused for
    good: the address is for documenting the column, it has no file of its
    own, and ChartBook does not select columns (decided by the maintainer,
    2026-10-13; ``docs_src/design/overview.md``, step 4).

    :param ref: The reference.
    :param kind: The kind the caller expects; see
        :func:`chartbook.refs.parse_asset_ref`.
    :param resolving: Whether the reference is being resolved to where
        an asset is, as :func:`resolve` does, and not stated in a manifest.
    :returns: The parsed reference.
    :raises UnsupportedRevisionError: If the reference carries an ``@rev``
        that does not resolve.
    :raises UnsupportedRegistryError: If it carries a registry prefix.
    :raises UnsupportedReferenceError: If it names a part.
    :raises ValueError: If it does not follow the grammar, or names a kind
        other than *kind*.
    """
    asset = parse_asset_ref(ref, kind=kind, require_kind=require_kind)
    if asset.rev is not None:
        without = dataclasses.replace(asset, rev=None)
        if not resolving:
            raise UnsupportedRevisionError(
                f"Reference {str(asset)!r} pins a revision with '@rev'. Version "
                f"pinning is reserved syntax and not yet supported; use "
                f"{str(without)!r} instead."
            )
        if asset.kind != "model":
            raise UnsupportedRevisionError(
                f"Reference {str(asset)!r} names a version of a {asset.kind}. "
                f"Versions are kept for models only so far; use "
                f"{str(without)!r} instead."
            )
    if asset.part is not None:
        without = dataclasses.replace(asset, part=None)
        if not resolving:
            # Said in a manifest, a part is a statement about lineage: which
            # column, or which file. That may come; it loads nothing.
            raise UnsupportedReferenceError(
                f"Reference {str(asset)!r} addresses a part of an asset with '#'. "
                f"Parts are reserved syntax and not yet supported; use "
                f"{str(without)!r} to get the {asset.kind} that holds it."
            )
        if asset.kind == "dataframe":
            # Decided: ChartBook says where a dataframe is. It is not a
            # language for picking columns out of one.
            raise UnsupportedReferenceError(
                f"Reference {str(asset)!r} names one column of a dataframe. "
                f"That address is for documenting the column; it has no file "
                f"of its own, and ChartBook does not select columns. Use "
                f"{str(without)!r} to get the dataframe, and pick the column "
                f"with polars or SQL."
            )
        if asset.kind == "model":
            raise UnsupportedReferenceError(
                f"Reference {str(asset)!r} names a file inside a model. Use "
                f"{str(without)!r} to get the model's path, and join "
                f"{asset.part!r} to it."
            )
        if asset.kind == "file":
            raise UnsupportedReferenceError(
                f"Reference {str(asset)!r} names one file of a files asset. Use "
                f"chartbook.assets.files({str(without)!r}) for its files, or "
                f"assets.path({str(without)!r}) and join {asset.part!r} to it."
            )
        if asset.kind == "claim":
            raise UnsupportedReferenceError(
                f"Reference {str(asset)!r} addresses a data part of a claim. Use "
                f"chartbook.claims.get({str(asset)!r}) or "
                f"chartbook.claims.load({str(without)!r})[{asset.part.split('/', 1)[0]!r}]."
            )
        if asset.kind == "table":
            raise UnsupportedReferenceError(
                f"Reference {str(asset)!r} addresses a data part of a table. Use "
                f"chartbook.tables.get({str(asset)!r}) or "
                f"chartbook.tables.load({str(without)!r})[{asset.part.split('/', 1)[0]!r}]."
            )
        if asset.kind == "chart":
            raise UnsupportedReferenceError(
                f"Reference {str(asset)!r} is one point of a chart. Use "
                f"chartbook.charts.get({str(asset)!r}) for its value, or {str(without)!r} for the chart's file."
            )
        raise UnsupportedReferenceError(
            f"Reference {str(asset)!r} addresses a part of a {asset.kind} with "
            f"'#'. A {asset.kind} has no parts; use {str(without)!r}."
        )
    if asset.registry is not None:
        without = dataclasses.replace(asset, registry=None)
        raise UnsupportedRegistryError(
            f"Reference {str(asset)!r} is qualified with the registry "
            f"{asset.registry!r}. Registry prefixes are reserved syntax and "
            f"not yet supported; use {str(without)!r} instead."
        )
    if asset.kind not in RESOLVABLE_KINDS:
        raise UnsupportedReferenceError(
            f"Reference {str(asset)!r} names a {asset.kind}. Assets of that "
            f"kind are reserved syntax and not yet supported: a "
            f"{MANIFEST_NAME} cannot declare one yet. The kinds that resolve "
            f"are: {', '.join(RESOLVABLE_KINDS)}."
        )
    return asset


# Lockfiles keyed by path, with the (mtime, size) they were read at, for the
# same reason raw manifests are remembered: a dodo.py asks for many paths.
_lock_cache: dict[Path, tuple[tuple[int, int], object]] = {}


def _read_lock(manifest_dir: Path):
    """A pipeline's lockfile, reusing the last read while the file is unchanged.

    :returns: The :class:`chartbook.lock.Lock`, or None if there is no file.
        It is shared between calls and must not be changed.
    """
    from chartbook import lock

    path = manifest_dir / lock.LOCK_FILE
    try:
        stat = path.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _lock_cache.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    locked = lock.read_lock(path)
    _lock_cache[path] = (stamp, locked)
    return locked


def _of_a_dependency(asset: AssetRef, manifest_dir: Path) -> list[str]:
    """What a name this pipeline does not declare may be of the pipelines it reads, by its lockfile.

    ``data.load("yields")`` for ``data.load("rates:yields")``, or
    ``data.load("rates")``, which names the pipeline and no dataframe of it.
    Used only to make an error more useful.

    :returns: The references to type, those of the first kind if there is one.
    """
    try:
        locked = _read_lock(manifest_dir)
    except (OSError, ValueError):
        return []
    pinned = []
    for key in locked.assets if locked is not None else ():
        pipeline, _, own = key.rpartition(":")
        kind, _, name = own.rpartition("/")
        if (kind or DEFAULT_KIND) == asset.kind and "@" not in name:
            pinned.append((pipeline, name, key))
    return (
        [key for _, name, key in pinned if name == asset.name]
        or [key for pipeline, _, key in pinned if asset.name == pipeline.rpartition("/")[2]]
    )


def _catalog_hint(pipeline: str, manifest_dir: Path) -> Optional[tuple[str, Optional[str]]]:
    """Where the user's catalog says an undeclared pipeline is, if it says.

    This is the second step of the chain, used only to make an error more
    useful: a pipeline found in the catalog and not in ``[dependencies]`` is
    still not one this pipeline may read from.

    :returns: The catalog's key for it and its directory relative to
        *manifest_dir*, or None.
    """
    from chartbook.manifest import load_manifest

    try:
        found = get_default_catalog_path()  # the catalog that is there; a hint makes none
        if found is None:
            return None
        catalog = load_manifest(base_dir=found.parent)
        return locate_in_catalog(catalog, pipeline), None
    except Exception:  # noqa: BLE001 - a hint is never worth failing for
        return None


def _known_ids(manifest_dir: Path, dependencies: dict) -> dict:
    """The pipeline IDs known here besides the keys of ``[dependencies]``, to make an error more useful.

    Each with the key of the declared dependency it is the ID of
    (``rates = { id = "acme/rates" }``, a folder's own ID), or None for one
    the lockfile pins or the store has a snapshot of. A suggestion is never
    worth failing for, so whatever cannot be read is left out.
    """
    from chartbook.store import default_store

    known: dict = {}
    try:
        known.update(dict.fromkeys((taken.pipeline for taken in _snapshots_in(default_store())), None))
    except Exception:  # noqa: BLE001 - a hint is never worth failing for
        pass
    try:
        locked = _read_lock(manifest_dir)
        for entry in locked.dependencies if locked else []:
            for named in (entry.get("id"), (entry.get("location") or {}).get("pipeline")):
                if isinstance(named, str):
                    known.setdefault(named, None)
    except Exception:  # noqa: BLE001 - names to suggest, in a message about something else
        pass
    try:
        known.update((own, key) for key, own in _dependency_ids(manifest_dir, dependencies).items() if own)
    except Exception:  # noqa: BLE001 - names to suggest, in a message about something else
        pass
    return known


def _resolve_pinned(asset: AssetRef, manifest_dir: Path) -> Location:
    """Resolve a reference to another pipeline's asset, to its pinned copy.

    The pipeline must be one ``[dependencies]`` declares. The asset is then
    looked up in ``chartbook.lock``, and its content hash in the store.
    Nothing is hashed and nothing outside the manifest, the lockfile and
    the store is looked at, so this is as cheap as a local reference.
    """
    from chartbook.manifest import validate_dependencies

    manifest_path = manifest_dir / MANIFEST_NAME
    raw = _read_raw_manifest(manifest_path)
    try:
        dependencies = validate_dependencies(raw.get("dependencies") or {}, manifest_dir)
    except ValueError as error:
        raise type(error)(f"{manifest_path}: {error}") from None

    try:
        dependency = locate_pipeline(asset.pipeline_id, dependencies=dependencies)
    except PipelineNotFoundError:
        raise DependencyNotDeclaredError(
            str(asset),
            asset.pipeline_id,
            manifest_path,
            sorted(dependencies),
            found_at=_catalog_hint(asset.pipeline_id, manifest_dir),
            known=_known_ids(manifest_dir, dependencies),
        ) from None

    # By the dependency's key, however the reference spells it (yield_curve:x for acme/yield_curve): the
    # link a dependency follows is one thing, for a read and for what a run says before its build
    from chartbook.links import resolve as linked_location
    linked = linked_location(asset, manifest_dir, dependency.id)
    if linked is not None:
        return linked

    if dependency.kind == "path" and dependency.path is not None and _same_directory(dependency.path, manifest_dir):
        raise AssetNotPinnedError(
            str(asset), "no_snapshot",
            f"{dependency.id!r} is {manifest_dir}, this pipeline itself: a pipeline cannot depend on itself. "
            f"Read its own assets by their own names.",
        )

    # The lockfile knows the pipeline by its key in [dependencies]
    pinned = asset.in_pipeline(dependency.id)
    asset_id = str(pinned)
    locked = _read_lock(manifest_dir)
    of_dependency = locked.assets_of(dependency.id) if locked else {}
    from chartbook import lock as locks

    entry = next((e for e in locked.dependencies if e.get("id") == dependency.id), None) if locked else None
    declared_dep = dependencies.get(dependency.id) or {}
    results_mode = declared_dep.get("mode") == "results" or (entry or {}).get("mode") == "results"
    if results_mode and pinned.kind not in ("claim", "table"):
        raise AssetNotPinnedError(
            asset_id,
            "results_only",
            f"{asset_id!r} cannot be read from {dependency.id!r}: {results_mode_said(dependency.id, declared_dep, manifest_path)[0]}, which pins "
            f"only claims and tables (not {KIND_TABLES[pinned.kind]}). {results_mode_said(dependency.id, declared_dep, manifest_path)[1]}",
        )
    # Pinned with nothing of it in the lockfile: one whose assets are all
    # drawn anew by every build, by the snapshot its entry names; or, in a
    # lockfile of an earlier version, by the records it held of them
    by_its_entry = not of_dependency and (locks.names_a_snapshot(entry) or bool(locked and locked.earlier_of(dependency.id)))
    if (of_dependency or by_its_entry) and dependency.kind == "store":
        listed = entry or {}
        pinned_as = (listed.get("location") or {}).get("pipeline")
        if pinned_as and pinned_as != dependency.pipeline:
            # The entry names another pipeline now; its pin is still the old one's
            _warn(
                UserWarning(
                    f"{dependency.id!r} is pinned as {pinned_as}, and [dependencies] now names "
                    f"{dependency.pipeline}: reading {pinned_as}'s pinned copy until "
                    f"`chartbook lock inputs --update {dependency.id}` follows it."
                )
            )
    if not of_dependency and not by_its_entry:
        raise AssetNotPinnedError(
            asset_id,
            "no_lockfile",
            f"{asset_id!r} is not pinned: {manifest_dir / 'chartbook.lock'} "
            f"{'does not list' if locked else 'does not exist, so nothing lists'} "
            f"the dependency {dependency.id!r}. Run `chartbook lock inputs` in "
            f"{manifest_dir}. A reference to another pipeline's asset resolves "
            f"to its pinned copy, not to that pipeline's working directory.",
        )
    record = of_dependency.get(asset_id)
    if record is None and pinned.rev is not None:
        return _resolve_pinned_version(pinned, dependency, of_dependency, locked, manifest_dir)
    if record is not None and not locks.in_lockfile(record) and locks.from_a_snapshot(entry) and record.get("content_hash"):
        # A record kept of an earlier lockfile, where a store had its bytes and no
        # snapshot to read it from: a pin where the bytes are, and none where they are not
        from chartbook.multi_store import with_dependencies as _with

        if not _with(manifest_dir).has(record["content_hash"], locks.pinned_pipeline(entry)):
            record = None
    if record is None and results_mode and pinned.kind == "table":
        raise AssetNotPinnedError(
            asset_id,
            "results_only",
            f"{asset_id!r} is not pinned: {results_mode_said(dependency.id, declared_dep, manifest_path)[0]}, which "
            f"pins a table with structured data (a .csv or .toml), and a display-only table only when its owner marks "
            f"it lock = true. {results_mode_said(dependency.id, declared_dep, manifest_path)[1]}",
        )
    if record is None and not results_mode and pinned.kind not in locks.LOCKED_KINDS and locks.from_a_snapshot(entry):
        # A chart, a notebook, a note or a plain file of a dependency pinned
        # from a snapshot is in the lockfile only when its owner says
        # `lock = true`: read from the snapshot it names. (One pinned from
        # its repository is pinned whole, so there it is a name of no asset.)
        return _read_unlocked(pinned, dependency, entry, locked, manifest_dir)
    if record is None:
        in_source = pinned.kind == "dataframe" and _declared_in_source(dependency, pinned.name)
        if in_source:
            raise AssetNotPinnedError(
                asset_id,
                "in_source",
                f"{asset_id!r} is a {in_source} in a source of the pipeline "
                f"{dependency.id!r}, and the snapshot that is pinned was made before "
                f"it was declared, or before tables were written out as parquet. "
                f"`chartbook snapshot` in that pipeline's folder writes it out; then "
                f"`chartbook lock inputs --update` in {manifest_dir} pins it.",
            )
        same_kind = sorted(
            AssetRef.from_dict(other["ref"]).name
            for other in of_dependency.values()
            if other.get("ref", {}).get("kind") == pinned.kind
        )
        raise AssetNotPinnedError(
            asset_id, "not_in_lockfile", _not_when_pinned(pinned, dependency.id, same_kind, str(manifest_dir / "chartbook.lock"), manifest_dir),
        )
    content_hash = record.get("content_hash")
    if not content_hash and record.get("label"):
        from chartbook.lock import label_remedy

        remedy = label_remedy(record.get("missing"), dependency.id)
        raise AssetNotPinnedError(
            asset_id,
            "not_built",
            f"{asset_id!r} was pinned without its bytes: "
            f"{record.get('missing') or 'the store could not supply the version the label names'}. "
            f"{remedy[0].upper()}{remedy[1:]}, in {manifest_dir}.",
        )
    if not content_hash and record["location"].get("kind") in ("table", "query"):
        raise AssetNotPinnedError(
            asset_id,
            "not_built",
            f"{asset_id!r} is a {record['location']['kind']} in a source of the pipeline "
            f"{dependency.id!r} and has no pinned copy. "
            f"{locks.to_pin_a_table(dependency.id, entry, _in_its_folder(manifest_dir))}",
        )
    if not content_hash:
        raise AssetNotPinnedError(
            asset_id,
            "not_built",
            f"{asset_id!r} is not pinned: the pipeline {dependency.id!r} "
            f"declares it, and had not built it when it was pinned. Build it "
            f"there and declare the build ready (`chartbook snapshot` in its "
            f"folder; for a git repository, `chartbook run` here). Then "
            f"`chartbook lock inputs --update` in {manifest_dir} pins it.",
        )
    from chartbook.multi_store import with_dependencies
    store = with_dependencies(manifest_dir)
    listed = next((e for e in locked.dependencies if e.get("id") == dependency.id), {}) if locked else {}
    # Of that pipeline's own snapshots, and no other's: what a read is handed, and what `store gc` keeps for it. As the
    # entry itself names it: one that names none (written before 0.3.0) is asked of the whole store, as
    # `chartbook lock inputs --check` asks it, and never by a guess from the folder, whose ID may have changed since
    pipeline = locks.pinned_pipeline(listed)
    if not store.has(content_hash, pipeline) and reading_only() and locks.results_pinned_at_a_commit(listed):
        # A check writes nothing: the pinned results are read from git at their commit into a
        # scratch store of this process, and nothing is fetched
        store = _results_read_for_a_check(asset_id, content_hash, dependency, declared_dep, listed, of_dependency, manifest_dir)
    elif not store.has(content_hash, pipeline) and locks.results_from_git(listed):
        # A results pin from git needs no store of its own: its claims and tables are read from git at the commit
        # pinned, hashed, and put in the store (a fresh clone with its lockfile)
        from chartbook.identity import strip_url_credentials

        why = locks.fill_results_from_git(manifest_dir, dependency.id, declared_dep, listed, of_dependency, store)
        if why is not None and not store.has(content_hash, pipeline):
            location = listed.get("location") or {}
            raise AssetNotPinnedError(
                asset_id,
                "not_in_store",
                f"{asset_id!r} is pinned at {content_hash} from {strip_url_credentials(location.get('url') or dependency.id)} at "
                f"{str(location.get('commit'))[:7]} (mode = \"results\"), and could not be read from there: {why}. "
                f"Where the repository cannot be reached, run `chartbook lock inputs` in {manifest_dir} once it can.",
            )
    elif not store.has(content_hash, pipeline) and locks.results_from_path(listed):
        # A results pin of a folder needs no store either: read from that folder's git at the commit pinned
        why = locks.fill_results_from_path(manifest_dir, dependency.id, _folder_of(dependency), listed, of_dependency, store)
        if why is not None and not store.has(content_hash, pipeline):
            raise AssetNotPinnedError(
                asset_id, "not_in_store", _results_not_read(asset_id, dependency, listed, why, manifest_dir)
            )
    if not store.has(content_hash, pipeline):
        # A snapshot of yours of the pinned commit may hold the same rows, and stand in:
        # for the dependency whole, so one that meets this pin and not another is not read
        stood = locks.your_build(listed, of_dependency, store, lambda: _snapshots_in(store), _folder_of(dependency))
        met = stood.met.get(asset_id) if stood is not None and stood.stands_in else None
        if met is not None and met.record is not None:
            _note_the_read(manifest_dir / "chartbook.lock", locked, store)
            _say_it_stands_in(manifest_dir, dependency.id, stood.snapshot)
            return dataclasses.replace(
                _held(store, met.record, stood.snapshot.pipeline, (stood.snapshot.commit, stood.snapshot.made_at)),
                as_of=record.get("as_of"), date_col=record.get("date_col"), stands_in=True, newer=met.newer,
            )
        if stood is not None:
            raise AssetNotPinnedError(
                asset_id,
                "differs",
                f"{asset_id!r} is pinned at {content_hash}, and the store at {store} does not have it. "
                f"{_your_build_differs(asset_id, dependency.id, stood, manifest_dir)}",
            )
        from chartbook.store import where_said

        from chartbook.multi_store import refuse_a_missing_catalog

        refuse_a_missing_catalog(store)  # one of the stores it lists may have it
        binned = locks.in_trash_said(store, pipeline, str((listed.get("location") or {}).get("commit") or ""))
        away = getattr(store, "not_reached", lambda: [])()
        if away and not binned:
            several = len(away) > 1
            raise AssetNotPinnedError(
                asset_id,
                "not_in_store",
                f"{asset_id!r} is pinned at {content_hash[:19]}…, and no store that can be reached has it.\n"
                f"The store{'s' if several else ''} {', '.join(away)} cannot be reached, and may have it. "
                f"Read it again once {'they' if several else 'it'} can be (a drive to mount, a sync to start).",
            )
        raise AssetNotPinnedError(
            asset_id,
            "not_in_store",
            f"{asset_id!r} is pinned at {content_hash[:19]}…, and is not {where_said(store)}.\n" + (f"{binned}\n" if binned else "") +
            "In a shared store, it may not have arrived yet: wait for its sync, and read it again.\n"
            "To put it back if that can be done, and to see what to build if not:\n"
            f"  chartbook lock inputs{_in_its_folder(manifest_dir)}",
        )

    _note_the_read(manifest_dir / "chartbook.lock", locked, store)
    # The pinned snapshot's own copy, where the store has it whole: the path of a pin stays while it does
    held = _held(store, record, pipeline, _moment_of(listed))
    if isinstance(held, FileLocation) and isinstance(record.get("rows"), dict) and record.get("date_col"):
        # The pin's own last date, whichever file is read: what data.as_of() gives
        held = dataclasses.replace(held, as_of=record.get("as_of"), date_col=record["date_col"])
    return held


#: The dependencies a read has said are read from a build of yours, in this process.
_said_stand_ins: set = set()


def _say_it_stands_in(manifest_dir: Path, dependency: str, taken) -> None:
    """Say, once a process for each dependency, that it is read from a snapshot of yours and not from the pinned bytes."""
    import sys

    from chartbook import standins

    said = (str(manifest_dir), dependency, taken.commit, taken.made_at)
    if said in _said_stand_ins:
        return
    _said_stand_ins.add(said)
    sys.stderr.write(
        f"{dependency}: read from your own build of {standins.build_said(taken)}. The store does not have the "
        f"bytes chartbook.lock pins, and your build holds the same rows.\n"
    )


def _your_build_differs(asset_id: str, dependency: str, stood, manifest_dir: Path) -> str:
    """What a read says of a build of yours that does not meet every pin of its dependency: which pins, where, and the way on.

    A build stands in for a dependency whole, or not at all: so a read of
    an asset it does hold says which other pin it fails.
    """
    from chartbook import lock as locks
    from chartbook import standins

    own = next((unmet for unmet in stood.unmet if unmet.asset == asset_id), None)
    if own is not None:
        why = f": {own.why}"
    else:
        why = "".join(f"; {unmet.asset.split(':', 1)[-1]}: {unmet.why}" for unmet in stood.unmet).replace("; ", ": ", 1)
    with_index = [unmet.asset.split(":", 1)[-1] for unmet in stood.unmet if unmet.index_column]
    index = f". {locks.index_column_said(with_index)}" if with_index else ""
    yours = (
        f" To read your build instead: `chartbook lock inputs --update {dependency}` in {manifest_dir}."
        if locks.read_yours_said(dependency, stood) else ""
    )
    return (
        f"Your build of {dependency!r} at {standins.build_said(stood.snapshot)}, does not match the pin"
        f"{why}{index}.{yours}"
    )


def _folder_of(dependency: PipelineLocation) -> Optional[Path]:
    """The folder of a dependency named by its path, which says whose snapshots its pins came from where its entry in the lockfile does not."""
    return dependency.path if dependency.kind == "path" and dependency.path is not None else None


#: The folders of every scratch store a check made in this process and has not thrown away yet, which one
#: handler at exit removes (a check cut short): each check's own are in its state (:func:`reads_only`)
_scratch_roots: dict = {}
_scratch_roots_lock = threading.Lock()
_scratch_cleanup_registered = False


def _remove_scratch_roots() -> None:
    """At exit: remove the scratch stores no check threw away."""
    import shutil

    with _scratch_roots_lock:
        roots = list(_scratch_roots.values())
        _scratch_roots.clear()
    for root in roots:
        shutil.rmtree(root, ignore_errors=True)


def _results_read_for_a_check(asset_id, content_hash, dependency, declared_dep, listed, of_dependency, manifest_dir):
    """A scratch store holding a ``mode = "results"`` pin, read from git at its commit, for a check: nothing written, nothing fetched.

    :raises AssetNotPinnedError: Where git on this machine does not have the
        commit pinned, or what it holds there is not what is pinned.
    """
    import atexit
    import tempfile

    from chartbook import lock as locks
    from chartbook.store import FolderStore

    global _scratch_cleanup_registered
    location = listed.get("location") or {}
    folder = _folder_of(dependency)
    key = (str(folder) if locks.results_from_path(listed) else location.get("url"), location.get("commit"), dependency.id)
    # This check's own scratch stores: another check, in another thread or context, has its own
    stores = _check_state.get()
    if stores is None:
        stores = {}  # not in a check (never so: a caller asks reading_only() first): thrown away at exit
    scratch = stores.get(key)
    if scratch is None:
        root = tempfile.mkdtemp(prefix="chartbook-check-results-")
        scratch = stores[key] = FolderStore(root)
        with _scratch_roots_lock:
            _scratch_roots[id(scratch)] = root
            if not _scratch_cleanup_registered:
                atexit.register(_remove_scratch_roots)  # once: and each check removes its own when done (reads_only)
                _scratch_cleanup_registered = True
    pipeline = locks.pinned_pipeline(listed)
    if not scratch.has(content_hash, pipeline):
        if locks.results_from_path(listed):
            why = locks.fill_results_from_path(manifest_dir, dependency.id, folder, listed, of_dependency, scratch)
        else:
            why = locks.fill_results_from_git(
                manifest_dir, dependency.id, declared_dep, listed, of_dependency, scratch, fetch=False
            )
        if why is not None and not scratch.has(content_hash, pipeline):
            # A commit git on this machine lacks is not fetched by a check: not checked, with a warning, and no failure
            raise AssetNotPinnedError(
                asset_id, "not_fetched" if why == locks.COMMIT_NOT_HERE else "not_in_store",
                _results_not_read(asset_id, dependency, listed, why, manifest_dir),
            )
    return scratch


def _results_not_read(asset_id: str, dependency, listed: dict, why: str, manifest_dir: Path) -> str:
    """Why a ``mode = "results"`` pin could not be read from git at its commit, and what gets it: no store or build is asked for."""
    from chartbook import lock as locks
    from chartbook.identity import strip_url_credentials
    from chartbook.missing import _quoted

    location = listed.get("location") or {}
    commit = str(location.get("commit") or "")[:7]
    folder = _folder_of(dependency)
    if why == locks.COMMIT_NOT_HERE and locks.results_from_path(listed):
        return (
            f"{asset_id!r} is pinned from {folder} at {commit} (mode = \"results\"), and git there does not have that "
            f"commit. `git -C {_quoted(folder, batch=False)} fetch` gets it, or `chartbook lock inputs --update {dependency.id}` "
            f"pins the commit it is at."
        )
    if why == locks.COMMIT_NOT_HERE:
        shown = strip_url_credentials(location.get("url") or dependency.id)
        return (
            f"{asset_id!r} is pinned from {shown} at {commit} (mode = \"results\"), and ChartBook's clone of it on this "
            f"machine does not have that commit; a check fetches nothing. `chartbook lock inputs` fetches it, and moves no pin, "
            f"in {manifest_dir}."
        )
    source = folder if locks.results_from_path(listed) else strip_url_credentials(location.get("url") or dependency.id)
    return (
        f"{asset_id!r} is pinned from {source} at {commit} (mode = \"results\"), and could not be read from git there: "
        f"{why}. `chartbook lock inputs --update {dependency.id}` pins it again from what is committed."
    )


def _why_not_pinned(asset: AssetRef, lock_path: Path) -> str:
    """Why an asset of another pipeline is not in a lockfile, to begin what a read says when it cannot be read."""
    if asset.kind in ("chart", "notebook"):
        why = f"a {asset.kind} is drawn anew by every build"
    else:
        why = f"a {'plain file' if asset.kind == 'file' else asset.kind} is pinned only when its owner marks it lock = true"
    return f"{str(asset)!r} is not in {lock_path}: {why}"


def _in_its_folder(folder: Path) -> str:
    """:func:`chartbook.run.in_its_folder`, which is read only where a read is refused."""
    from chartbook.run import in_its_folder

    return in_its_folder(folder)


def _read_unlocked(pinned: AssetRef, dependency: PipelineLocation, entry: dict, locked, manifest_dir: Path) -> Location:
    """An asset that is not in the lockfile, read from the snapshot the lockfile names.

    A chart, a notebook, a note, or a plain file its owner does not mark
    ``lock = true``, of a dependency pinned from a snapshot, has no hash
    pinned (:func:`chartbook.lock.in_lockfile`;
    ``docs_src/design/pins-and-rebuilds.md``). It is read:

    1. from the snapshot the dependency's entry names, by its commit and
       its time, when the store has that snapshot, and from no other: a
       snapshot is taken whole, and a team that shares a store reads the
       same chart;
    2. where the store does not have that one, from the newest snapshot of
       that pipeline at that commit that the store has and that holds it:
       your own build of it, with nothing checked
       (:func:`chartbook.lock.read_from`);
    3. else, through a lockfile of an earlier version, from the bytes that
       lockfile names, while the store has them. Written again, the
       lockfile keeps that record (:func:`chartbook.lock.still_pinned`),
       so the read is the same after as before.

    :param entry: The dependency's entry in the lockfile.
    :raises AssetNotPinnedError: If the lockfile names no commit of the
        dependency, or nothing at that commit holds the asset.
    """
    from chartbook import lock as locks
    from chartbook.multi_store import with_dependencies

    asset_id = str(pinned)
    lock_path = manifest_dir / "chartbook.lock"
    location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
    commit = location.get("commit")
    made_at = entry.get("snapshot")
    not_pinned = _why_not_pinned(pinned, lock_path)
    earlier = (locked.earlier.get(asset_id) if locked is not None else None) or {}
    store = with_dependencies(manifest_dir)

    def as_it_was_pinned():
        """What a lockfile of an earlier version names of it, where the store still has it."""
        if earlier.get("content_hash") and store.has(earlier["content_hash"], locks.pinned_pipeline(entry)):
            _note_the_read(lock_path, locked, store)
            return _held(store, earlier, locks.pinned_pipeline(entry), _moment_of(entry))
        return None

    if not isinstance(commit, str) or not commit:
        kept = as_it_was_pinned()
        if kept is not None:
            return kept
        raise AssetNotPinnedError(
            asset_id, "not_in_lockfile",
            f"{not_pinned}. It is read at the commit the lockfile names, and the lockfile names none of "
            f"{dependency.id!r}: `chartbook lock inputs --update {dependency.id}` in {manifest_dir} pins one.",
        )
    # The pipeline whose snapshots these are, by its own ID: never another's of the same commit
    folder = _folder_of(dependency)
    pipeline = locks.pinned_pipeline(entry, folder)
    if not isinstance(pipeline, str) or not pipeline:
        kept = as_it_was_pinned()
        if kept is not None:
            return kept
        raise AssetNotPinnedError(
            asset_id, "not_in_lockfile",
            f"{not_pinned}. It is read from a snapshot of {dependency.id!r}, and the lockfile, written by an "
            f"earlier ChartBook, does not say which pipeline that is: `chartbook lock inputs --update {dependency.id}` in "
            f"{manifest_dir} pins it again.",
        )
    # The one the lockfile names, whatever its date, and no other where the store has
    # it; else your own builds of that commit, newest first
    every = _snapshots_in(store)
    at_commit = locks.read_from(entry, every, folder)
    named = bool(at_commit) and isinstance(made_at, str) and at_commit[0].same_moment(commit, made_at)
    if not named and at_commit and locked is not None:
        # Where a build of yours stands in for what the lockfile pins of the dependency, that
        # build is the one read, whole: a chart from the build its table is read from, not a
        # newer one. And where the dependency has pins that no build of yours meets, none is
        # read: a chart drawn from rows that are not the pinned ones is not the pinned chart
        dep_records = locked.assets_of(dependency.id)
        stood = locks.your_build(entry, dep_records, store, lambda: every, folder)
        if stood is not None and stood.stands_in:
            at_commit = [stood.snapshot]
        elif stood is not None:
            raise AssetNotPinnedError(
                asset_id, "differs",
                f"{not_pinned}. It is read from a build of yours that stands in for the snapshot the lockfile "
                f"names, which the store at {store} does not have. "
                f"{_your_build_differs(asset_id, dependency.id, stood, manifest_dir)}",
            )
        else:
            from chartbook import snapshot as snapshots
            from chartbook.store import without_companions

            pinned_pipe = locks.pinned_pipeline(entry)
            for rec in dep_records.values():
                content_hash = rec.get("content_hash")
                if not content_hash:
                    continue
                if not locks.in_lockfile(rec) and not store.has(content_hash, pinned_pipe):
                    continue
                if not store.has(content_hash, pinned_pipe):
                    from chartbook.multi_store import refuse_a_missing_catalog

                    refuse_a_missing_catalog(store)  # one of the stores it lists may have it
                    raise AssetNotPinnedError(
                        asset_id, "not_in_store",
                        f"{not_pinned}. {rec.get('id', content_hash)!r} is pinned at {content_hash}, and the store at {store} does not have it.",
                    )
                in_part = snapshots.not_whole(store, without_companions(rec), pinned_pipe)
                if in_part:
                    raise AssetNotPinnedError(
                        asset_id, "not_synced",
                        f"{not_pinned}. {rec.get('id', content_hash)!r}: {in_part}.",
                    )
    name = pinned.local_name
    not_built = lacking = ""

    def held_by(taken):
        nonlocal not_built, lacking
        record = taken.assets.get(name)
        if record is None:
            return None
        if not record.get("content_hash"):
            not_built = not_built or f"its snapshot made {taken.made_at} did not build {name}"
        elif not store.has(record["content_hash"], taken.pipeline):
            lacking = lacking or (
                f"the store does not have the bytes of {name} from its snapshot made {taken.made_at} "
                f"(`chartbook store verify` says more)"
            )
        else:
            _note_the_read(lock_path, locked, store)
            return _held(store, record, taken.pipeline, (taken.commit, taken.made_at))
        return None

    for taken in at_commit:
        found = held_by(taken)
        if found is not None:
            return found
    kept = as_it_was_pinned()
    if kept is not None:
        return kept
    if at_commit and all(taken.assets.get(name) is None for taken in at_commit):
        # No snapshot at that commit declares it: a name that is not one of its assets
        same_kind = sorted(
            {
                local.split("/", 1)[1]
                for taken in at_commit for local in taken.assets
                if local.startswith(f"{pinned.kind}/")
            }
        )
        raise AssetNotPinnedError(
            asset_id, "not_in_lockfile", _not_when_pinned(pinned, dependency.id, same_kind, f"the snapshot at {commit[:7]}", manifest_dir),
        )
    path = location.get("path") if location.get("kind") == "path" else None
    where = location.get("repository") or (locks.folder_said(path, folder) if path else None) or "its repository"
    # One with no build script commits what it declares: a snapshot is all there is to make
    make = locks.make_said(location, folder)
    build_it = f"in {'its folder, ' if location.get('kind') == 'path' else 'a clone of '}{where}, at {commit[:7]}, `{make}`"
    if not at_commit:
        from chartbook.multi_store import refuse_a_missing_catalog

        refuse_a_missing_catalog(store)  # one of the stores it lists may have it
        raise AssetNotPinnedError(
            asset_id, "not_in_store",
            f"{not_pinned}. It is read from a snapshot of {pipeline} at {commit[:7]}, the commit the lockfile "
            f"names, and the store at {store} has none. Where a store is shared, wait for its sync. Otherwise "
            f"build that commit yourself: {build_it}.",
        )
    if lacking:
        raise AssetNotPinnedError(
            asset_id, "not_in_store",
            f"{not_pinned}. It is read from a snapshot of {pipeline} at {commit[:7]}, and {lacking}. Where a "
            f"store is shared, wait for its sync. Otherwise build that commit again: {build_it}.",
        )
    if named:
        raise AssetNotPinnedError(
            asset_id, "not_built",
            f"{not_pinned}. It is read from the snapshot the lockfile names, of {pipeline} at {commit[:7]}, and "
            f"{not_built}. Build it there and make a snapshot again ({build_it}); then `chartbook lock inputs --update "
            f"{dependency.id}` in {manifest_dir} moves the pin to it.",
        )
    raise AssetNotPinnedError(
        asset_id, "not_built",
        f"{not_pinned}. It is read from a snapshot of {pipeline} at {commit[:7]}, and {not_built}. Build it "
        f"there and make the snapshot again: {build_it}.",
    )


#: The lockfiles whose note a read has seen to in this process, each as it was then.
_noted_reads: set = set()


def _note_the_read(lock_path: Path, locked, store) -> None:
    """See that the store's note of a lockfile on this machine names what it pins, once a process.

    A machine that only reads is kept this way: ``store gc`` on another
    machine keeps what a note records (:func:`chartbook.lock.note_this_machine`).
    Silent, and skipped when the store cannot be written or the note says
    it already, so that a read does not write every time. What was seen to
    is what was read (the pins), not the file as it is a moment later,
    which a pull may have changed.
    """
    from chartbook import lock

    if reading_only():
        return  # a check writes nothing in the store
    key = (str(lock_path), str(store), frozenset(locked.hashes()), frozenset(locked.snapshots()))
    if key in _noted_reads:
        return
    try:
        lock.note_this_machine(lock_path, locked, store)
    except Exception:  # noqa: BLE001 - a read never fails for its note (a plugin store of another make, say)
        return
    _noted_reads.add(key)


def _moment_of(entry: dict) -> tuple[Optional[str], Optional[str]]:
    """The snapshot a dependency's entry in a lockfile pins, as far as it names it: its commit, and when it was made.

    An entry pinned from a snapshot names both. A ``git`` dependency's
    names its commit alone, and the read is then handed the newest
    snapshot of that commit that holds the asset whole.
    """
    location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
    commit, made_at = location.get("commit"), entry.get("snapshot")
    return (commit if isinstance(commit, str) and commit else None, made_at if isinstance(made_at, str) and made_at else None)


def read_name(record: dict) -> Optional[str]:
    """The name the one file of an asset is read by, given its record; None for an asset of several files.

    The same bytes may be two assets', kept once, each under its own name:
    a read asks the store for its asset by this name
    (:meth:`chartbook.store.Store.files`).
    """
    from chartbook.snapshot import materialized_name
    from chartbook.store import declared_name as _declared_name
    from chartbook.utils import is_glob_pattern as _is_glob

    if record["location"].get("kind") in ("claim", "table_bundle"):
        return None
    if record["location"].get("kind") in ("table", "query"):
        return materialized_name(record)
    if isinstance(record.get("files"), list) or _is_glob(record["location"].get("path", "")):
        return None
    return _declared_name(record["location"].get("path", "")) or None


def _held(
    store, record: dict, pipeline: Optional[str] = None, snapshot: Optional[tuple[Optional[str], Optional[str]]] = None
) -> Location:
    """Where the store holds an asset, given its record with a content hash.

    :param pipeline: The pipeline it was pinned from, whose own snapshots
        alone it is read from: never another pipeline's copy of the same
        bytes, which ``store gc`` does not keep for it. None where nothing
        says which pipeline (a lockfile from before 0.3.0).
    :param snapshot: The snapshot it is read from, as far as the read
        knows it, its commit and when it was made: that one's own copy
        where the store has it whole, and otherwise the newest of the
        pipeline's that does (:meth:`chartbook.store.Store.files`).
    """
    from chartbook import hashing
    from chartbook.snapshot import files_where_whole, not_whole
    from chartbook.store import without_companions
    from chartbook.utils import is_glob_pattern

    # The names and sizes the record gives, against the files': a store in a
    # synced folder can have a file before the whole of it, and a bucket a
    # key before all of an object's. Nothing is read, and this comes before
    # the object is fetched, which for a bucket would copy and check it.
    # A structured table's data is read whatever has become of its display file
    bundle = (record.get("location") or {}).get("kind") == "table_bundle"
    unsynced = not_whole(store, without_companions(record) if bundle else record, pipeline)
    if unsynced:
        raise AssetNotPinnedError(record.get("id", record["content_hash"]), "not_synced", f"{record.get('id')!r}: {unsynced}.")
    from chartbook.formats import kept as kept_reading

    kept = files_where_whole(store, record, pipeline, read_name(record), snapshot)
    content_hash = record["content_hash"]
    # How its owner said to read it: the format and options its entry gave, or its declared path's ending
    said = kept_reading(record["location"])
    if record["location"].get("kind") == "claim":
        inside = {file.relative: file.location for file in kept.files}
        defn_path = inside.get("definition.json")
        prov_path = inside.get("provenance.toml")
        data_format = record["location"].get("data_format") or "prose"
        if data_format == "inline":
            payload_path = inside.get("data.json") or inside.get("values.json")
        else:
            payload_name = {"toml": "data.toml", "csv": "table.csv"}.get(data_format)
            payload_path = inside.get(payload_name) if payload_name else None
        return ClaimLocation(
            data_format=data_format,
            path=payload_path,
            definition_path=defn_path,
            provenance_path=prov_path,
            entry=record,
            base_dir=None,
            content_hash=content_hash,
            spec_hash=record.get("spec_hash"),
            inside=inside,
        )
    if record["location"].get("kind") == "table_bundle":
        from chartbook.hashing import TABLE_BUNDLE_DATA_FILES

        inside = {file.relative: file.location for file in kept.files}
        data_format = record["location"].get("data_format") or "display"
        data_file = inside.get(TABLE_BUNDLE_DATA_FILES.get(data_format, ""))
        return TableBundleLocation(
            data_file if data_file is not None else inside.get("definition.json"),
            content_hash=content_hash,
            inside=inside,
            tier=3 if record["location"].get("display_path") else 2,
            data_format=data_format,
            data_path=data_file,
            definition_path=inside.get("definition.json"),
            entry=record,
            spec_hash=record.get("spec_hash"),
            key_cols=tuple(str(c) for c in record["location"].get("key_cols") or ()),
        )
    if record["location"].get("kind") in ("table", "query"):
        # Written out as parquet when the snapshot was made
        return FileLocation(kept.one.location, content_hash=content_hash, inside={kept.one.relative: kept.one.location})
    declared_path = record["location"]["path"]
    if is_glob_pattern(declared_path):
        # The files are laid out from the glob's fixed prefix. What follows
        # the prefix must be plain: a record may come from anyone who can
        # write to a store, and a `..` after the wildcard would reach outside
        # the object (chartbook.snapshot.improper_path refuses such a record
        # when a snapshot is read; a lockfile is checked here)
        from chartbook.store import StoreError, plain_parts

        tail = Path(declared_path).relative_to(hashing.glob_root(declared_path))
        parts = plain_parts(tail.as_posix())
        if parts is None:
            raise StoreError(
                f"{record.get('id')!r}: its record's path, {declared_path!r}, is not plain after its "
                f"wildcard. The record is not one a store wrote, and is not read."
            )
        return _spread(record, kept, kept.home.joinpath(*parts), content_hash, said)
    if isinstance(record.get("files"), list) or not kept.single:
        # A directory, read as the files its record lists and nothing else
        return _spread(record, kept, kept.home, content_hash, said)
    return FileLocation(kept.one.location, content_hash=content_hash, inside={kept.one.relative: kept.one.location}, **said)


def _spread(record: dict, kept, path: Path, content_hash: str, said: dict) -> "FileLocation":
    """A folder or a glob read from the store, as its files where the store keeps them.

    The tables among them are read (:attr:`FileLocation.files`): as an
    engine's scan of a folder does, none under a name starting "." or "_"
    (Spark's _SUCCESS, Hadoop's .crc files), nor one that is plainly not a
    table (a README.txt, a schema.json). A file named otherwise than
    .parquet is read if it begins or ends as parquet does (Hive's 000000_0,
    a .pq), and passed over if not (a schema.avsc, a plot.png, an Iceberg
    snap-1.avro), as DuckDB's read of the folder took only its parquet: no
    table is left out, not even one half written, and no file breaks the
    read. Every file is listed, and where each is said, for a reader of
    files that are not tables (:func:`chartbook.assets.files`).
    """
    from chartbook.store import StoreError, file_parts

    inside = {}
    read = []
    for file in kept.files:
        parts = file_parts(file.relative)
        if parts is None:
            raise StoreError(
                f"{record.get('id')!r}: its record lists {file.relative!r}, which is not a plain path "
                f"in its object. The record is not one a store wrote, and is not read."
            )
        inside[file.relative] = file.location
        if any(part.startswith((".", "_")) for part in parts) or parts[-1].lower().endswith(NOT_TABLES):
            continue
        if parts[-1].lower().endswith(".parquet") or _is_parquet(file.location):
            read.append(file.location)
    return FileLocation(path, tuple(read), listed=tuple(sorted(inside)), inside=inside, content_hash=content_hash, **said)


#: The endings of a file in a directory that is plainly not one of its tables, which a read of it passes over.
NOT_TABLES = (
    ".txt", ".md", ".rst", ".json", ".yaml", ".yml", ".csv", ".tsv", ".xml", ".html", ".log", ".crc",
)


def _is_parquet(file: Path) -> bool:
    """Whether a file begins or ends as a parquet file does, with ``PAR1``: eight bytes are read.

    A parquet file has the mark at both ends. Either is enough, so that one
    whose writer has begun and not finished (a copy that sets its size
    first and fills it in after) is read, and the read says it is broken,
    rather than its rows going missing; so is one that begins with four zero
    bytes, which no file that is plainly something else does, as a copy of
    that kind leaves before its first bytes come. One that cannot be read is
    taken as parquet, so that the read says why.
    """
    try:
        with open(file, "rb") as f:
            if f.read(4) in (b"PAR1", b"\0\0\0\0"):
                return True
            f.seek(0, os.SEEK_END)
            if f.tell() < 4:
                return False
            f.seek(-4, os.SEEK_END)
            return f.read(4) == b"PAR1"
    except OSError:
        return True


def _resolve_version(asset: AssetRef, manifest_dir: Path, entry: dict) -> Location:
    """Resolve a version of one of this pipeline's models, to the store.

    ``model/x@7f3a9c2e41b0`` names a version by the start of its content hash.
    ``model/x@champion`` names it by a label, which ``[models.x.aliases]``
    points at a version. A version is made by a snapshot, so it is found in
    this pipeline's snapshots, at any commit of its repository.
    """
    from chartbook import snapshot
    from chartbook.store import default_store

    local = str(dataclasses.replace(asset, rev=None))
    aliases = entry.get("aliases") if isinstance(entry.get("aliases"), dict) else {}
    # The labels a snapshot records, and no other: one it would leave out (`beef`, which reads as a hash; one
    # that names fewer than twelve digits) is not taken here either, so that a read and a snapshot agree
    recorded = snapshot.labels_of({"models": {asset.name: entry}}).get(f"model/{asset.name}", {})
    labels = {name: value for name, value in aliases.items() if name in recorded and isinstance(value, str)}
    # One that reads as the start of a hash is taken as one, as a dependant reading the snapshot takes it
    reads_as_hash = bool(re.fullmatch(r"[0-9a-f]{4,64}", asset.rev or ""))
    if isinstance(aliases.get(asset.rev), str) and asset.rev not in labels and not reads_as_hash:
        raise VersionNotFoundError(
            local,
            asset.rev,
            "no_such_version",
            f"{str(asset)!r}: the label {asset.rev!r} in [models.{asset.name}.aliases] is not one a snapshot "
            f"records. A label is letters, digits, '.', '_' and '-', does not read as a hash, and names a version "
            f"by twelve or more of its lowercase sha256 digits; `chartbook run --check` says the same.",
        )
    label = asset.rev if asset.rev in labels else None
    wanted = labels[label] if label else asset.rev
    algorithm, _, digits = wanted.rpartition(":")
    pointing = f" (the label {label!r} points at it)" if label else ""
    if algorithm and algorithm != "sha256":
        raise VersionNotFoundError(
            local,
            asset.rev,
            "no_such_version",
            f"{str(asset)!r}: a version is named by its sha256 hash, and "
            f"{wanted!r} names a {algorithm} one{pointing}.",
        )

    try:
        versions = snapshot.versions_of(manifest_dir, local)
    except snapshot.SnapshotError as error:
        raise VersionNotFoundError(
            local,
            asset.rev,
            "no_such_version",
            f"{str(asset)!r} names a version, and this pipeline has none: "
            f"{error}. A version is made by a snapshot.",
        ) from None
    records = {content_hash: taken.assets[local] for content_hash, taken in versions}
    hashes = list(records)
    known = ", ".join(snapshot.version_name(h, hashes) for h in hashes) or "(none)"

    if not all(c in "0123456789abcdef" for c in digits) or len(digits) < 4:
        raise VersionNotFoundError(
            local,
            asset.rev,
            "no_such_version",
            f"{str(asset)!r}: {asset.rev!r} is not a label of {local} (its labels "
            f"in [models.{asset.name}.aliases] are: "
            f"{', '.join(sorted(labels)) or '(none)'}), and is not the start of a "
            f"version's hash. Its versions on this machine are: {known}.",
        )
    matches = [h for h in hashes if h.split(":", 1)[-1].startswith(digits)]
    if not matches:
        raise VersionNotFoundError(
            local,
            asset.rev,
            "no_such_version",
            f"No version {wanted} of {local} is on this machine{pointing}. Its "
            f"versions here are: {known}. A version is made by a snapshot: "
            f"`chartbook snapshot`.",
        )
    if len(matches) > 1:
        raise VersionNotFoundError(
            local,
            asset.rev,
            "ambiguous",
            f"{wanted} is the start of {len(matches)} versions of {local}"
            f"{pointing}: {', '.join(snapshot.version_name(h, hashes) for h in matches)}. "
            f"Give more digits.",
        )
    store = default_store()
    if not store.has(matches[0], dict(versions)[matches[0]].pipeline):
        raise VersionNotFoundError(
            local,
            asset.rev,
            "not_in_store",
            f"Version {snapshot.version_name(matches[0], hashes)} of {local} was "
            f"made{pointing}, and the store at {store} no longer has its "
            f"bytes.",
        )
    return _held(store, records[matches[0]], dict(versions)[matches[0]].pipeline)


def _resolve_pinned_version(
    pinned: AssetRef, dependency: PipelineLocation, of_dependency: dict, locked, manifest_dir: Path
) -> Location:
    """A version of a dependency's model that the lockfile does not pin by label.

    ``other:model/x@7f3a9c2e41b0`` names a version by the start of its
    hash: it is looked for among the dependency's snapshots in the store,
    by the name the dependency gives itself, which the pinned snapshot
    says. Nothing of the other pipeline's folder is read. A label the
    lockfile does not have is a label the owner had not given when this
    pipeline pinned; ``chartbook lock inputs --update`` pins it.
    """
    from chartbook import snapshot
    from chartbook.multi_store import with_dependencies

    asset_id = str(pinned)
    without = str(dataclasses.replace(pinned, rev=None))
    labels = sorted(
        other["ref"]["rev"]
        for other in of_dependency.values()
        if other.get("ref", {}).get("rev") and other.get("ref", {}).get("name") == pinned.name
        and other.get("ref", {}).get("kind") == pinned.kind
    )
    algorithm, _, digits = pinned.rev.rpartition(":")
    if dependency.kind == "git":
        raise AssetNotPinnedError(
            asset_id,
            "not_in_lockfile",
            f"{dependency.id!r} is a git dependency, and a git dependency has no "
            f"versions: it is pinned from a checkout of its repository, not from a "
            f"snapshot, so no label of its models is pinned and no version of them "
            f"is in the store. {without!r} is its model as pinned.",
        )
    if (
        pinned.kind != "model"
        or (algorithm and algorithm != "sha256")
        or not all(c in "0123456789abcdef" for c in digits)
        or len(digits) < 4
    ):
        raise AssetNotPinnedError(
            asset_id,
            "not_in_lockfile",
            f"{pinned.rev!r} was not a label of {without} when the pipeline "
            f"{dependency.id!r} was pinned. Its labels then: "
            f"{', '.join(labels) or '(none)'}. If its owner has given the label "
            f"since, and made a snapshot, `chartbook lock inputs --update {dependency.id}` pins it.",
        )
    store = with_dependencies(manifest_dir)
    local = str(AssetRef(kind=pinned.kind, name=pinned.name))
    # A version a label of this lockfile pins is at hand whatever has become
    # of the snapshot that made it: the lockfile's root note keeps the bytes
    by_label = [
        other
        for other in of_dependency.values()
        if other.get("ref", {}).get("rev")
        and other.get("ref", {}).get("name") == pinned.name
        and other.get("ref", {}).get("kind") == pinned.kind
        and (other.get("content_hash") or "").split(":", 1)[-1].startswith(digits)
    ]
    from chartbook import lock as locks

    entry = next((e for e in locked.dependencies if e.get("id") == dependency.id), {})
    by_hash_pipeline = locks.pinned_pipeline(entry)
    if len({other["content_hash"] for other in by_label}) == 1 and store.has(by_label[0]["content_hash"], by_hash_pipeline):
        return _held(store, by_label[0], by_hash_pipeline)
    of_pipeline = locks.pinned_pipeline(entry, _folder_of(dependency))
    commit, made_at = entry.get("location", {}).get("commit"), entry.get("snapshot")
    if not (commit and made_at):
        raise AssetNotPinnedError(
            asset_id,
            "not_in_store",
            f"{asset_id!r} names a version by its hash, and the pin of "
            f"{dependency.id!r} in the lockfile names no snapshot, so its "
            f"versions cannot be looked up in the store. `chartbook lock inputs --update "
            f"{dependency.id}` pins it from a snapshot.",
        )
    every = _snapshots_in(store)
    pinned_snapshot = next(
        (t for t in every if t.same_moment(commit, made_at) and (of_pipeline is None or t.pipeline == of_pipeline)),
        None,
    )
    if pinned_snapshot is None:
        from chartbook.multi_store import refuse_a_missing_catalog

        refuse_a_missing_catalog(store)  # one of the stores it lists may have it
        raise AssetNotPinnedError(
            asset_id,
            "not_in_store",
            f"{asset_id!r} names a version by its hash, and the snapshot that "
            f"{dependency.id!r} is pinned to is not in the store, so its versions "
            f"cannot be looked up there. `chartbook lock inputs --update {dependency.id}` pins "
            f"one that is.",
        )
    of_it = [t for t in every if t.pipeline == pinned_snapshot.pipeline and t.subdirectory == pinned_snapshot.subdirectory]
    named_groups, unnamed_group = snapshot.repository_groups(of_it)
    group = next((g for g in named_groups if any(t is pinned_snapshot for t in g)), []) + unnamed_group
    versions = snapshot.versions_of_pipeline(
        store, pinned_snapshot.pipeline, pinned_snapshot.subdirectory, local, group
    )
    hashes = [h for h, _ in versions]
    matches = [(h, t) for h, t in versions if h.split(":", 1)[-1].startswith(digits)]
    if not matches:
        known = ", ".join(snapshot.version_name(h, hashes) for h in hashes) or "(none)"
        where = f"{pinned_snapshot.pipeline!r}" + (
            f" at {pinned_snapshot.subdirectory}" if pinned_snapshot.subdirectory else ""
        )
        raise AssetNotPinnedError(
            asset_id,
            "not_in_store",
            f"No snapshot of {where} in the store names a version {pinned.rev} of "
            f"{without}. Its versions there are: {known}. A version is made by a "
            f"snapshot, in its own pipeline; a snapshot `store gc` has cleared no "
            f"longer names one.",
        )
    if len(matches) > 1:
        raise AssetNotPinnedError(
            asset_id,
            "ambiguous",
            f"{pinned.rev} is the start of {len(matches)} versions of {without}: "
            f"{', '.join(snapshot.version_name(h, hashes) for h, _ in matches)}. Give more digits.",
        )
    content_hash, taken = matches[0]
    if not store.has(content_hash, taken.pipeline):
        raise AssetNotPinnedError(
            asset_id,
            "not_in_store",
            f"Version {pinned.rev} of {without} is named by a snapshot, and its "
            f"bytes are not in the store at {store}.",
        )
    return _held(store, taken.assets[local], taken.pipeline)


def _declared_in_source(dependency: PipelineLocation, name: str) -> Optional[str]:
    """``"table"`` or ``"query"`` if the dependency's manifest, where it can be
    read on this machine, declares the dataframe in a source; else None."""
    if dependency.path is None:
        return None
    try:
        raw = _read_raw_manifest(Path(dependency.path) / MANIFEST_NAME)
    except (OSError, ValueError):
        return None
    dataframes = raw.get("dataframes")
    entry = dataframes.get(name) if isinstance(dataframes, dict) else None
    if not isinstance(entry, dict):
        return None
    return "table" if "table" in entry else "query" if "query" in entry else None


def _resolve_local(asset: AssetRef, manifest_dir: Path) -> Location:
    """Resolve a local reference against one pipeline's raw manifest."""
    from chartbook.manifest import resolve_project_type

    name, table = asset.name, asset.table
    manifest_path = manifest_dir / ("catalog.toml" if (manifest_dir / "catalog.toml").is_file() else MANIFEST_NAME)
    raw = _read_raw_manifest(manifest_path)
    if manifest_path.name == "catalog.toml" or resolve_project_type(raw, source=str(manifest_path)) == "catalog":
        raise ValueError(
            f"{manifest_path} is a catalog, which declares no assets of its "
            f"own. A local reference resolves against a pipeline's "
            f"{MANIFEST_NAME}; run from inside the pipeline that declares "
            f"{str(asset)!r}."
        )

    # Only the table for the reference's kind is searched. The others are
    # read so that a miss can say what the name is, if it is something else.
    declared = declared_assets(manifest_dir)
    if name not in declared[table]:
        raise AssetNotDeclaredError(
            name,
            manifest_path,
            declared,
            kind=asset.kind,
            example_path=PATH_EXAMPLES[table].format(name=name),
            elsewhere=_of_a_dependency(asset, manifest_dir),
        )

    entry = raw[table][name]
    if not isinstance(entry, dict):
        raise ValueError(
            f"[{table}.{name}] in {manifest_path} must be a table, got {type(entry).__name__}."
        )
    if table == "dataframes" and ("table" in entry or "query" in entry):
        return _resolve_in_source(entry, name, raw, manifest_dir)
    if table == "claims":
        from chartbook import hashing as _hashing

        data_format = _hashing.claim_data_format(entry)
        payload_path: Optional[Path] = None
        if data_format == "toml" and isinstance(entry.get("data_path"), str):
            _refuse_a_backslash(entry["data_path"], f"[claims.{name}] data_path", manifest_dir)
            payload_path = Path(os.path.normpath(manifest_dir / entry["data_path"]))
        elif data_format == "csv" and isinstance(entry.get("table_path"), str):
            _refuse_a_backslash(entry["table_path"], f"[claims.{name}] table_path", manifest_dir)
            payload_path = Path(os.path.normpath(manifest_dir / entry["table_path"]))
        prov_path: Optional[Path] = None
        if isinstance(entry.get("provenance_path"), str) and entry["provenance_path"].strip():
            _refuse_a_backslash(entry["provenance_path"], f"[claims.{name}] provenance_path", manifest_dir)
            prov_path = Path(os.path.normpath(manifest_dir / entry["provenance_path"]))
        return ClaimLocation(
            data_format=data_format,
            path=payload_path,
            provenance_path=prov_path,
            entry=entry,
            base_dir=manifest_dir,
        )
    declared_path = entry.get("path")
    if not isinstance(declared_path, str) or not declared_path.strip():
        example = PATH_EXAMPLES[table].format(name=name)
        raise ValueError(
            f"[{table}.{name}] in {manifest_path} has no 'path'. Add one, "
            f'e.g. path = "{example}".'
        )
    if asset.rev is not None:
        # A version: what a snapshot kept, not what is in the folder now
        return _resolve_version(asset, manifest_dir, raw[table][name])
    _refuse_a_backslash(declared_path, f"[{table}.{name}] path", manifest_dir)
    # Joined lexically, not resolved: the declared path is the asset's real
    # location even when something has since linked another file into it.
    from chartbook.formats import declared

    reading = declared(entry) if table == "dataframes" else {}
    if table == "tables":
        from chartbook import hashing as _hashing

        data_format = _hashing.table_data_format(entry)
        data_file = _hashing.table_data_file(entry)
        preview = entry.get("preview_path")
        for field_name, value in (("data_path", entry.get("data_path")), ("preview_path", preview)):
            if isinstance(value, str):
                _refuse_a_backslash(value, f"[tables.{name}] {field_name}", manifest_dir)
        return TableBundleLocation(
            Path(os.path.normpath(manifest_dir / declared_path)),
            tier=_table_tier(data_format, entry),
            data_format=data_format,
            data_path=Path(os.path.normpath(manifest_dir / data_file)) if data_file else None,
            preview_path=Path(os.path.normpath(manifest_dir / preview)) if isinstance(preview, str) and preview.strip() else None,
            entry=entry,
            key_cols=_key_cols_of(entry),
        )
    return FileLocation(Path(os.path.normpath(manifest_dir / declared_path)), **reading)


def _refuse_a_backslash(declared_path: str, where: str, manifest_dir: Path) -> None:
    """Refuse a path written with backslashes in a pipeline's folder, as the manifest's check does (:func:`chartbook.manifest._refuse_backslashes`).

    A read of the raw manifest said "no file is there yet. If it is this
    pipeline's own, its build makes it." of ``.\\_data\\a.csv``, where
    ``chartbook run --check`` says what is wrong.
    """
    from pathlib import PureWindowsPath

    from chartbook.manifest import _a_working_folder, _backslash_said

    if "\\" in declared_path and not PureWindowsPath(declared_path).is_absolute() and _a_working_folder(manifest_dir):
        raise ValueError(_backslash_said(manifest_dir / MANIFEST_NAME, where, declared_path))


def _resolve_in_source(entry: dict, name: str, raw: dict, manifest_dir: Path) -> Location:
    """Resolve a dataframe that lives in a source, as its manifest declares."""
    from chartbook.manifest import validate_dataframe_location, validate_sources

    manifest_path = manifest_dir / MANIFEST_NAME
    try:
        sources = validate_sources(raw.get("sources"), manifest_dir)
        kind = validate_dataframe_location(entry, name, sources)
    except ValueError as error:
        raise ValueError(f"{manifest_path}: {error}") from None
    source = sources[entry["source"]]
    if kind == "table":
        return TableLocation(entry["source"], source["backend"], source["_resolved_url"], entry["table"])
    return QueryLocation(entry["source"], source["backend"], source["_resolved_url"], entry["query"])


def _resolve_in_catalog(
    catalog_path: Path, pipeline: str, dataframe: str
) -> Location:
    """Resolve a pipeline's dataframe through a catalog manifest."""
    from chartbook.manifest import load_manifest

    manifest = load_manifest(base_dir=catalog_path.parent)

    pipeline_key = locate_in_catalog(manifest, pipeline)

    pipeline_manifest = manifest["pipelines"][pipeline_key]
    available_dataframes = list(pipeline_manifest.get("dataframes", {}).keys())
    if dataframe not in pipeline_manifest.get("dataframes", {}):
        raise KeyError(
            f"Dataframe {dataframe!r} not found in pipeline {pipeline_key!r}. "
            f"Available dataframes: {available_dataframes}"
        )

    entry = pipeline_manifest["dataframes"][dataframe]
    if entry.get("_location_kind") in ("table", "query"):
        source = entry["_source"]
        if entry["_location_kind"] == "table":
            return TableLocation(entry["source"], source["backend"], source["_resolved_url"], entry["table"])
        return QueryLocation(entry["source"], source["backend"], source["_resolved_url"], entry["query"])
    resolved = entry.get("_resolved_path")
    if resolved is None:
        raise KeyError(
            f"Dataframe {dataframe!r} in pipeline {pipeline_key!r} has no "
            f"'path' set in its chartbook.toml."
        )
    from chartbook.formats import declared

    return FileLocation(Path(resolved), **declared(entry))


def pinned_companion(asset: AssetRef, which: str, start_dirs: Iterable[Union[str, Path]] = ()) -> Optional[Path]:
    """A pinned structured table's display file or preview (``which``): the one the lockfile names by its hash; None where its pin has none.

    The lockfile names it beside the table's data, and what it names is
    what is read, or nothing is: another snapshot's file, or another build's,
    is never given in its place. The file is hashed: it is one small file,
    about to be read whole, and nothing after this would tell.

    A lockfile of ChartBook 0.8.0 or earlier names neither file, until
    ``chartbook lock inputs`` next writes it. There, it is read from the
    snapshot that pin came from, or your own build of that commit, where it
    holds the same bundle. A dependency pinned from git (in full or in
    ``mode = "results"``) names no snapshot: its display file is read from
    the newest snapshot a pin made from its repository at the commit
    pinned (``made_by = "pin"``), which holds it where git tracks it. One
    git ignores is in none.

    From a script in no pipeline there is no pin: it is the newest snapshot's,
    as the table's data is (:func:`_outside_any_pipeline`).

    :raises AssetNotPinnedError: Where the lockfile names it and the store
        does not have it, or has it in part, or with other bytes.
    """
    from chartbook import lock as locks
    from chartbook.manifest import validate_dependencies
    from chartbook.multi_store import with_dependencies
    from chartbook.snapshot import companion_record, files_where_whole, safe_relative
    from chartbook.store import StoreError, record_companions

    try:
        manifest_dir = find_manifest_dir(*start_dirs)
    except ManifestNotFoundError:
        return _newest_companion(asset, which)
    raw = _read_raw_manifest(manifest_dir / MANIFEST_NAME)
    try:
        dependencies = validate_dependencies(raw.get("dependencies") or {}, manifest_dir)
        dependency = locate_pipeline(asset.pipeline_id, dependencies=dependencies)
    except (ValueError, PipelineNotFoundError):
        return None
    locked = _read_lock(manifest_dir)
    entry = next((e for e in locked.dependencies if e.get("id") == dependency.id), None) if locked else None
    record = locked.assets_of(dependency.id).get(str(asset.in_pipeline(dependency.id))) if locked else None
    if not isinstance(entry, dict) or not isinstance(record, dict) or not record.get("content_hash"):
        return None
    store = with_dependencies(manifest_dir)
    named = dict(record_companions(record))
    if named:
        if which not in named:
            return None  # its pin has the other one, and not this
        return _companion_named(record, which, named[which], dependency, dependencies.get(dependency.id) or {}, entry, locked, manifest_dir, store)
    for taken, held in locks.drawn_at_the_pin(entry, record, _snapshots_in(store), store, _folder_of(dependency)):
        part = held.get(which)
        if not isinstance(part, dict):
            continue
        plain = safe_relative(part.get("path"))
        companion = companion_record(held, which, part)
        if plain is None or companion is None:
            continue
        try:
            kept = files_where_whole(store, companion, taken.pipeline, Path(plain).name, (taken.commit, taken.made_at))
        except (StoreError, ValueError):
            continue
        if kept.files:
            if locks.names_a_snapshot(entry) and not taken.same_moment(entry["location"]["commit"], entry["snapshot"]):
                _say_another_drew_it(manifest_dir, asset, which, taken)
            return Path(kept.files[0].location)
    return None


def _say_another_drew_it(manifest_dir: Path, asset: AssetRef, which: str, taken) -> None:
    """Say, once a process, that a table's file is of another build than the one pinned: its data is the same, and what is drawn of it need not be."""
    import sys

    from chartbook import standins

    said = (str(manifest_dir), f"{asset} {which}", taken.commit, taken.made_at)
    if said in _said_stand_ins:
        return
    _said_stand_ins.add(said)
    sys.stderr.write(
        f"{asset}: its {which} file is from the build of {standins.build_said(taken)}, and not from the snapshot pinned, which the "
        f"store does not have. Its data is the same, and the file may not be: chartbook.lock, of ChartBook 0.8.0 or earlier, "
        f"does not record it. `chartbook lock inputs --update` pins the newest whole.\n"
    )


def _newest_companion(asset: AssetRef, which: str) -> Optional[Path]:
    """A structured table's display file or preview in the newest snapshot of its pipeline, for a script in none; None where that has none, or the store has not all of it."""
    from chartbook.snapshot import companion_record, files_where_whole, not_whole, safe_relative
    from chartbook.store import StoreError, default_store

    _, _, newest, _ = _newest_outside(asset)
    if newest is None:
        return None
    store = default_store()
    record, _ = _record_in(asset, newest, _snapshots_in(store), store)
    part = (record or {}).get(which)
    companion = companion_record(record, which, part) if isinstance(part, dict) else None
    plain = safe_relative(part.get("path")) if companion else None
    if plain is None or not store.has(companion["content_hash"], newest.pipeline) or not_whole(store, companion, newest.pipeline):
        return None
    try:
        return Path(files_where_whole(store, companion, newest.pipeline, Path(plain).name, (newest.commit, newest.made_at)).one.location)
    except (StoreError, ValueError):
        return None


def _companion_named(
    record: dict, which: str, part: dict, dependency: PipelineLocation, declared: dict, entry: dict, locked, manifest_dir: Path, store
) -> Path:
    """The display file or preview a lockfile's record names by its hash, where the store has it; nothing else is given in its place.

    :raises AssetNotPinnedError: Where the store does not have it, or has it in part or with other bytes, or the record is not one ChartBook wrote.
    """
    from chartbook import hashing
    from chartbook import lock as locks
    from chartbook.missing import _quoted
    from chartbook.snapshot import companion_record, files_where_whole, not_whole, safe_relative
    from chartbook.store import StoreError

    asset_id, content_hash = record["id"], part["content_hash"]
    pipeline = locks.pinned_pipeline(entry)
    plain = safe_relative(part["path"])
    if plain is None:
        raise AssetNotPinnedError(
            asset_id, "not_in_store",
            f"{asset_id!r}: the lockfile gives its {which} file the path {part['path']!r}, which is not a plain path inside its "
            f"pipeline's folder. The record is not one ChartBook wrote, and is not read: restore chartbook.lock from git, or run "
            f"`chartbook lock inputs --update {_quoted(dependency.id)}` in {manifest_dir}.",
        )

    def gone(reason: str) -> AssetNotPinnedError:
        """The read stops, with what gives the file, as ``chartbook lock inputs --check`` says it."""
        alone = {**record, **{other: None for other in locks.COMPANIONS if other != which}}
        found = locks.companions_gone(manifest_dir, entry, {asset_id: alone}, store, lambda: _snapshots_in(store), declared)
        said = locks.companion_gone_said(found[0], store) if found else (
            f"the store at {store} does not have its {which} file {plain} (pinned at {content_hash[:19]}…), nor the table's "
            f"data. `chartbook lock inputs --check` says what to do"
        )
        return AssetNotPinnedError(asset_id, reason, f"{asset_id!r}: {said}. (In {manifest_dir}.)")

    if not store.has(content_hash, pipeline) and locks.results_pinned_at_a_commit(entry):
        # Read from git at the commit pinned, as its table is: put in the store, or for a check in a scratch one
        assets = locked.assets_of(dependency.id)
        if reading_only():
            store = _results_read_for_a_check(asset_id, record["content_hash"], dependency, declared, entry, assets, manifest_dir)
        elif locks.results_from_git(entry):
            locks.fill_results_from_git(manifest_dir, dependency.id, declared, entry, assets, store)
        else:
            locks.fill_results_from_path(manifest_dir, dependency.id, _folder_of(dependency), entry, assets, store)
    if not store.has(content_hash, pipeline):
        raise gone("not_in_store")
    companion = companion_record(record, which, part)
    if not_whole(store, companion, pipeline):
        raise gone("not_synced")
    try:
        try:
            # Of several stores, one whose copy has the bytes pinned
            kept = files_where_whole(store, companion, pipeline, Path(plain).name, _moment_of(entry), hashed=True)
        except StoreError:
            kept = files_where_whole(store, companion, pipeline, Path(plain).name, _moment_of(entry))
    except (StoreError, ValueError) as error:
        raise AssetNotPinnedError(asset_id, "not_in_store", f"{asset_id!r}: its {which} file cannot be read from the store: {error}") from None
    file = Path(kept.one.location)
    if hashing.hash_file(file).content_hash != content_hash:
        raise AssetNotPinnedError(
            asset_id, "not_in_store",
            f"{asset_id!r}: its {which} file {plain} is pinned at {content_hash[:19]}…, and the copy the store has was changed: "
            f"{file} has other bytes. Remove that file, and `chartbook lock inputs --check` then says what gives the pinned "
            f"one again. (In {manifest_dir}.)",
        )
    _note_the_read(manifest_dir / "chartbook.lock", locked, store)
    return file


def resolve(
    ref: Union[str, AssetRef],
    *,
    kind: Optional[str] = None,
    pipeline: Optional[str] = None,
    catalog_path: Optional[Union[str, Path]] = None,
    start_dirs: Iterable[Union[str, Path]] = (),
) -> Location:
    """Resolve a reference to the location of the asset it names.

    This is the one resolver. With *pipeline* unset, *ref* is a reference
    in the grammar and resolves against the enclosing ``chartbook.toml``:
    live if it is local, and to the pinned copy if it names another
    pipeline. With *pipeline* set, *ref* is a dataframe of that pipeline
    and resolves through a catalog.

    :param ref: A reference, ``name``, ``kind/name`` or ``pipeline:name``;
        or, with *pipeline*, a dataframe's name.
    :param kind: The kind of asset the caller expects. A reference that
        names no kind takes it; one that names another kind is an error.
        By default a reference that names no kind is a dataframe.
    :param pipeline: A pipeline reference — bare name, scoped ID, or URL —
        to resolve *ref* within, through a catalog.
    :param catalog_path: The catalog to use when *pipeline* is given;
        defaults to the globally configured one.
    :param start_dirs: Directories to walk up from when looking for the
        ``chartbook.toml`` of the pipeline the caller is in, in order of
        preference: what a local reference resolves against, and what
        decides how another pipeline's asset is read (its pin, in a
        pipeline that declares it), by reference and through a catalog
        alike. Defaults to the current working directory.
    :returns: The asset's location.
    :raises ManifestNotFoundError: If a local reference has no enclosing
        ``chartbook.toml``.
    :raises AssetNotDeclaredError: If a local reference names nothing the
        manifest declares, of that kind.
    :raises DependencyNotDeclaredError: If a reference names a pipeline
        that ``[dependencies]`` does not declare.
    :raises AssetNotPinnedError: If another pipeline's asset has no pinned
        copy: there is no pin, or the store does not have its bytes.
    :raises UnsupportedReferenceError: For reserved reference syntax.
    :raises KeyError: If the pipeline or dataframe is not in the catalog.
    """
    if pipeline is None:
        asset = parse_declared_ref(ref, kind=kind, resolving=True)
        try:
            manifest_dir = find_manifest_dir(*start_dirs)
        except ManifestNotFoundError:
            if asset.is_local:
                raise
            manifest_dir = None
        if asset.is_local:
            return _resolve_local(asset, manifest_dir)
        return _read_another(asset, manifest_dir, _in_a_catalog_folder(catalog_path))
    if kind not in (None, DEFAULT_KIND):
        raise UnsupportedReferenceError(
            f"Only dataframes resolve through a catalog, not a {kind}."
        )
    # Through a catalog: the same read as a reference to the pipeline's
    # dataframe, by the ID its own chartbook.toml gives it. The catalog is
    # where its working version is read from when there is no snapshot to
    # read, with what it says when it has not got it.
    from chartbook.config import get_default_catalog_path
    from chartbook.manifest import resolve_project_type

    try:
        manifest_dir = find_manifest_dir(*start_dirs)
    except ManifestNotFoundError:
        manifest_dir = None
    in_pipeline = False
    if manifest_dir is not None and not (manifest_dir / "catalog.toml").is_file():
        try:
            raw_here = _read_raw_manifest(manifest_dir / MANIFEST_NAME)
            in_pipeline = resolve_project_type(raw_here, source=str(manifest_dir / MANIFEST_NAME)) != "catalog"
        except (OSError, ValueError):
            in_pipeline = True
    catalog, listed, key, folder, why_not = None, None, pipeline, None, None
    try:
        if (in_pipeline or batch()) and catalog_path is None:
            candidate = get_default_catalog_path()
            if candidate is None or not jsonfile.is_file(candidate):
                raise FileNotFoundError(candidate or "catalog.toml")
            catalog = candidate
        else:
            catalog = resolve_catalog_path(catalog_path)
        listed = _catalog_manifest(catalog)
        key = locate_in_catalog(listed, pipeline)
        folder = listed.get("pipelines", {}).get(key, {}).get("pipeline_base_dir")
    except (KeyError, OSError, ValueError) as error:
        why_not = error  # the store may still have it
    base_ref = parse_asset_ref(str(ref).strip(), kind="dataframe")
    try:
        asset = base_ref.in_pipeline((_own_id(Path(folder)) if folder else None) or key)
    except ValueError:
        if why_not is not None:
            raise why_not from None
        raise

    def from_the_catalog(asset: AssetRef, why: str, error: Exception) -> Location:
        if why_not is not None:
            raise why_not from None
        raise error from None

    catalog_stores = listed["stores"] if listed is not None and catalog is not None and (catalog.parent / "catalog.toml").is_file() else None
    if catalog_stores is not None and not in_pipeline:
        from chartbook import lock, snapshot
        if why_not is not None:
            raise why_not from None
        # The same rule as a reference: a batch run outside any pipeline reads nothing
        _refuse_a_batch_read_outside_a_pipeline(asset)
        stores = catalog_stores
        found = _snapshots_in(stores)
        # Which repository the ID means, where the catalog says: by its address, or by its first commit
        note = listed.get("pipeline_notes", {}).get(key, {})
        repository = note.get("repository")
        newest, why, _ = lock._newest_in_store(
            key, None, stores, repository, found=found, named=bool(repository),
            first_commit=None if repository else note.get("first_commit"),
        )
        if newest is None:
            # Another snapshot is the way only where there is none: two repositories claiming the ID are said in the catalog
            if any(taken.pipeline == key for taken in found):
                raise AssetNotPinnedError(str(asset), "no_snapshot", f"{asset}: {_outside_a_pipeline(why, key, catalog)}.")
            if isinstance(why, snapshot.CannotTell):
                raise AssetNotPinnedError(str(asset), "no_snapshot", and_also(f"{asset}: {why}"))
            raise AssetNotPinnedError(str(asset), "no_snapshot", f"{asset}: {why}. Run `chartbook snapshot` in its pipeline.")
        if asset.local_name not in newest.assets:
            raise KeyError(f"Dataframe {asset.name!r} not found in pipeline {key!r} in its newest snapshot. Available assets: {', '.join(sorted(newest.assets))}")
        location, why = _held_in(asset, newest, found, stores)
        if location is None:
            raise AssetNotPinnedError(str(asset), "no_snapshot", str(why))
        return location
    return _read_another(asset, manifest_dir, from_the_catalog, folder=folder, store=catalog_stores)


#: Set to ``1`` for a pipeline's ``build`` script under ``chartbook run``,
#: so that a read of another pipeline that nothing would record is refused
#: there, not warned about. CI can set it too.
BATCH_ENV_VAR = "CHARTBOOK_BATCH"

#: A file that ``chartbook run`` names for its build: a read the build is
#: refused, of a pipeline its manifest does not declare, is noted there, so
#: that the run can offer to declare it (``docs_src/design/one-command.md``)
UNDECLARED_ENV_VAR = "CHARTBOOK_RUN_UNDECLARED"


def _note_an_undeclared_read(asset: "AssetRef", manifest_dir: Path) -> None:
    """Tell the ``chartbook run`` that started this build which pipeline its code read without declaring it.

    One line of JSON in the file the run named: the pipeline asked for,
    the reference as written, and the folder of the pipeline that asked.
    Nothing scans source for names: a read is found when the code makes
    it. The read is refused whatever becomes of the note.
    """
    path = os.environ.get(UNDECLARED_ENV_VAR, "").strip()
    if not path:
        return

    line = jsonfile.dumps({
        "pipeline": asset.pipeline_id, "reference": str(asset), "from": str(Path(manifest_dir).resolve()),
    }) + "\n"
    try:
        # Appended in one write, and never made: a process the build left behind, reading after the
        # run has removed its file, writes nowhere
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND)
    except OSError:
        return
    try:
        os.write(descriptor, line.encode("utf-8"))
    except OSError:
        pass
    finally:
        os.close(descriptor)


def batch() -> bool:
    """Whether this is a batch run, where every read of another pipeline must be one the lockfile records."""
    from chartbook.config import says_yes

    return says_yes(BATCH_ENV_VAR)


#: Set while a check reads (``run --check``, ``audit``, ``claims check-tex``): nothing is written then. Its value
#: is the check's own scratch stores of ``mode = "results"`` pins, by dependency folder or address and commit
_check_state: "contextvars.ContextVar[Optional[dict]]" = contextvars.ContextVar("chartbook_reading_only", default=None)


def reading_only() -> bool:
    """Whether reads now write nothing: no pin, no lockfile, nothing in the store (a check is reading)."""
    return _check_state.get() is not None


@contextlib.contextmanager
def reads_only():
    """Read as a check reads: a dependency with no pin is not pinned, and nothing goes in the store.

    A read that would pin raises its :class:`AssetNotPinnedError` (reason
    ``no_lockfile``) instead; a ``mode = "results"`` pin whose bytes the
    store lacks is read from git at its commit into a scratch store of the
    process, never into the store, and never fetched.
    """
    outer = _check_state.get()
    stores = {} if outer is None else outer
    token = _check_state.set(stores)
    try:
        yield
    finally:
        _check_state.reset(token)
        if outer is None:
            _forget_results_read(stores)


def _forget_results_read(stores: dict) -> None:
    """Throw away the scratch stores one check read ``mode = "results"`` pins into: its own, and no other check's."""
    import shutil

    for scratch in stores.values():
        shutil.rmtree(scratch.root, ignore_errors=True)
        with _scratch_roots_lock:
            _scratch_roots.pop(id(scratch), None)
    stores.clear()


class UnrecordedReadWarning(UserWarning):
    """A read of another pipeline that nothing records: it is not in ``[dependencies]``."""


#: The pipelines already said to be undeclared, by the build or the check that is reading: not said again of a read
_undeclared_and_said: "contextvars.ContextVar[frozenset]" = contextvars.ContextVar("chartbook_undeclared_said", default=frozenset())


@contextlib.contextmanager
def undeclared_said(pipelines: Iterable[str]):
    """Read with no warning of the pipelines that were already said to be undeclared."""
    token = _undeclared_and_said.set(_undeclared_and_said.get() | set(pipelines))
    try:
        yield
    finally:
        _undeclared_and_said.reset(token)


class WorkingVersionWarning(UserWarning):
    """A read of another pipeline's working folder, as it is now, and not of a snapshot."""


def _warn(warning: Warning) -> None:
    """Warn, from the first caller outside ChartBook: the user's line that read."""
    import sys
    import warnings

    package = os.path.normcase(str(Path(__file__).parent)) + os.sep
    level, frame = 2, sys._getframe(1)
    while frame is not None and os.path.normcase(frame.f_code.co_filename).startswith(package):
        frame = frame.f_back
        level += 1
    warnings.warn(warning, stacklevel=level)


def _catalog_manifest(catalog_path: Path) -> dict:
    from chartbook.manifest import load_manifest

    return load_manifest(base_dir=Path(catalog_path).parent)


def _own_id(folder: Path) -> Optional[str]:
    """The ID a pipeline's own chartbook.toml gives it; None if it cannot be read."""
    from chartbook.identity import derive_pipeline_id

    try:
        raw = _read_raw_manifest(Path(folder) / MANIFEST_NAME)
        return derive_pipeline_id(raw.get("project", {}), Path(folder))
    except Exception:  # noqa: BLE001 - no pipeline there, or one that cannot be read
        return None


def _read_another(asset: AssetRef, manifest_dir: Optional[Path], working, folder=None, store=None) -> Location:
    """Another pipeline's asset, read from where the caller is: in a pipeline, or not.

    A catalog's folder is no pipeline, so a notebook there reads as one in
    no pipeline does. Through a catalog that lists the caller's own folder,
    the read is a local one. A name that is the caller's own ID, or the end
    of it, reads a dependency only where one is known to be that pipeline
    under another key; otherwise it is refused, and its own assets are read
    by their own names. Nothing is guessed: a dependency whose ID cannot be
    known here might be it.
    """
    from chartbook.manifest import resolve_project_type

    if manifest_dir is not None and (manifest_dir / "catalog.toml").is_file():
        manifest_dir = None
    if manifest_dir is not None:
        raw = _read_raw_manifest(manifest_dir / MANIFEST_NAME)
        if resolve_project_type(raw, source=str(manifest_dir / MANIFEST_NAME)) == "catalog":
            manifest_dir = None
        elif folder is not None and _same_directory(folder, manifest_dir):
            return _resolve_local(AssetRef(kind=asset.kind, name=asset.name, rev=asset.rev), manifest_dir)
        else:
            key = _refuse_this_pipeline_by_name(asset, manifest_dir, raw)
            if key is not None:
                # The dependency found to be the pipeline that name is: read it by its key
                asset = asset.in_pipeline(key)
    if manifest_dir is None:
        return _read_outside_a_pipeline(asset, working)
    return _read_in_a_pipeline(asset, manifest_dir, working, store=store)


def _names_this_pipeline(asset: AssetRef, manifest_dir: Path) -> Optional[str]:
    """This pipeline's own ID, if a reference's pipeline is it or the end of it; else None."""
    own, wanted = _own_id(manifest_dir), asset.pipeline_id
    if not own or (wanted != own and ("/" in wanted or own.rsplit("/", 1)[-1] != wanted)):
        return None
    return own


def names_this_pipeline(asset: AssetRef, start_dir: Union[str, Path]) -> bool:
    """Whether a reference's pipeline is the one the folder is in, and no dependency of it: its assets are read by their own names."""
    from chartbook.manifest import validate_dependencies

    try:
        manifest_dir = find_manifest_dir(start_dir)
    except ManifestNotFoundError:
        return False
    if asset.pipeline is None or _names_this_pipeline(asset, manifest_dir) is None:
        return False
    dependencies = validate_dependencies(_read_raw_manifest(manifest_dir / MANIFEST_NAME).get("dependencies") or {}, manifest_dir)
    try:
        locate_pipeline(asset.pipeline_id, dependencies=dependencies)
    except PipelineNotFoundError:
        return True
    return False


def _this_pipeline_error(asset: AssetRef, manifest_dir: Path, own: str, unknown=()) -> ValueError:
    from chartbook.missing import _quoted

    named = asset.local_name + (f"@{asset.rev}" if asset.rev else "")
    perhaps = (
        f" If you mean {', '.join(unknown)} in [dependencies], whose ID cannot be known here, read it "
        f"by that key (`chartbook lock inputs` may settle which pipeline it is)."
        if unknown else ""
    )
    return ValueError(
        f"{str(asset)!r} names this pipeline, {own}. Read its own assets by their own names "
        f"({named!r}, or `chartbook path {_quoted(f'{asset.kind}/{asset.name}')}` at a command line); a dependency by its key in [dependencies].{perhaps}"
    )


def _refuse_this_pipeline_by_name(asset: AssetRef, manifest_dir: Path, raw: dict) -> Optional[str]:
    """Refuse a name that is the caller's own pipeline, unless a dependency is known to be that pipeline.

    :returns: The key of the dependency under another key that the name is,
        if it is one; None otherwise (including a name that is no such
        thing, or a dependency's own key).
    :raises ValueError: If the name is this pipeline's own ID, or the end of
        it, and no dependency is known to be the pipeline it names; or if
        ``[dependencies]`` cannot be read.
    """
    from chartbook.manifest import validate_dependencies

    own = _names_this_pipeline(asset, manifest_dir)
    if own is None:
        return None
    try:
        dependencies = validate_dependencies(raw.get("dependencies") or {}, manifest_dir)
    except ValueError as error:
        raise type(error)(f"{manifest_dir / MANIFEST_NAME}: {error}") from None
    try:
        locate_pipeline(asset.pipeline_id, dependencies=dependencies)
        return None  # a dependency by that key
    except PipelineNotFoundError:
        pass
    key = _declared_as(asset.pipeline_id, manifest_dir)
    if key is not None:
        return key  # a dependency under another key that is that pipeline
    unknown = sorted(name for name, known in _dependency_ids(manifest_dir, dependencies).items() if known is None)
    raise _this_pipeline_error(asset, manifest_dir, own, unknown)


# Snapshot records read from a store, by file, with the (mtime, size) they
# were read at: a notebook that reads another pipeline in a loop reads each
# record once
_snapshot_cache: dict[str, tuple[tuple[int, int], object]] = {}


def _not_when_pinned(pinned: AssetRef, key: str, names: list, where: str, manifest_dir: Path) -> str:
    """That a dependency had no asset of that name when it was pinned: the nearest name or those it has, and a snapshot that has it."""
    close = difflib.get_close_matches(pinned.name, names, n=1)
    return "\n".join([
        f"{key!r} had no {pinned.kind} {pinned.name!r} when it was pinned.{f' Did you mean {close[0]!r}?' if close else ''}",
        *([] if close else [f"Its {KIND_TABLES[pinned.kind]} in {where}: {_say.a_few(names, 10) or 'none'}."]),
        *which_snapshot_has_it(pinned, key, manifest_dir),
    ])


def results_mode_said(key: str, declared: dict, manifest_path: Path) -> tuple[str, str]:
    """That a dependency is pinned for its claims and tables alone, and what is left to do to have the rest of it: two sentences' worth, the first without its stop.

    The mode may be gone from the manifest and still be in the lockfile, as
    it is until the pin is made again: that is then the one step to take.

    :param declared: The dependency's entry in ``[dependencies]`` as it is now.
    """
    update = f"run `chartbook lock inputs --update {key}` to pin a full snapshot."
    if declared.get("mode") == "results":
        return f'[dependencies] declares {key!r} with mode = "results"', f'Remove mode = "results" from [dependencies] in {manifest_path} and {update}'
    return f'chartbook.lock still has the pin of {key!r} that was made with mode = "results"', f"{update[0].upper()}{update[1:]}"


def which_snapshot_has_it(wanted: AssetRef, key: str, manifest_dir: Path) -> list[str]:
    """Where an asset is that the pinned snapshot of a dependency does not have, and what to type to read it, in lines; none where no snapshot of it here has one.

    The newest snapshot has it, and the pin is to move there; or an older one
    has it, as after an update, and the way back is said: git's, where the
    lockfile that was committed pins one that has it, else a line of
    ``[dependencies]`` that names the commit. An update is not offered where
    the newest lacks it too.
    """
    from chartbook import lock as locks
    from chartbook import tomlfile
    from chartbook.manifest import dependency_line
    from chartbook.multi_store import with_dependencies

    there = _in_its_folder(manifest_dir)
    update = f"  chartbook lock inputs --update {key}{there}"
    locked = _read_lock(manifest_dir)
    entry = next((one for one in locked.dependencies if one.get("id") == key), None) if locked else None
    theirs = []
    pipeline = locks.pinned_pipeline(entry) if locks.from_a_snapshot(entry) else None
    if pipeline is not None:
        theirs = [taken for taken in _snapshots_in(with_dependencies(manifest_dir)) if taken.pipeline == pipeline]
    if not theirs:  # a repository, or a store that is away: what it has now is not known here
        return ["If it has one since:", update]
    having = [taken for taken in theirs if (taken.assets.get(wanted.local_name) or {}).get("content_hash")]
    if not having:
        return []
    try:
        declared = tomlfile.loads((manifest_dir / MANIFEST_NAME).read_text(encoding="utf-8")).get("dependencies", {}).get(key)
    except (OSError, ValueError):
        declared = None
    declared = dict(declared) if isinstance(declared, dict) else {}
    if having[-1] is theirs[-1]:
        if "commit" not in declared:
            return ["Its newest snapshot has it. To move the pin there:", update]
        del declared["commit"]
        return ["Its newest snapshot has it. To move the pin there, write its line in chartbook.toml so:", f"  {dependency_line(key, declared)}", "Then:", update]
    committed = locks.committed(manifest_dir)
    before = next((one for one in committed.dependencies if one.get("id") == key), None) if committed else None
    if before is not None and any(taken.same_moment((before.get("location") or {}).get("commit"), before.get("snapshot")) for taken in having):
        return [
            "Its newest snapshot does not have it. The one your last commit pinned does. To go back to that:",
            f"  {locks.git_begins(manifest_dir)} checkout {locks.LOCK_FILE}",
        ]
    line = {name: value for name, value in declared.items() if name in ("id", "repository", "first_commit", "mode")}
    if "path" in declared and pipeline != key:
        line["id"] = pipeline
    return [
        f"Its newest snapshot does not have it. The one at {having[-1].commit[:7]} does.", "To go back to that one, write its line in chartbook.toml so:",
        f"  {dependency_line(key, {**line, 'commit': having[-1].commit[:7]})}", "Then:", update,
    ]


def _snapshots_in(store) -> list:
    """Every snapshot in a store that can be read, oldest first, each record parsed once while it is unchanged."""
    from chartbook import snapshot

    found = _read_snapshots(store.all_snapshot_files())
    found.sort(key=lambda taken: (taken.made_at, snapshot._count(taken.path, taken.made_at)))
    return found


def _read_snapshots(files) -> list:
    """The snapshot records among some files that can be read, each parsed once while it is unchanged."""
    from chartbook import snapshot

    found = []
    for file in files:
        try:
            found.append(snapshot.read(file))
        except (snapshot.SnapshotError, OSError):
            continue
    return found


def _catalog_notes() -> tuple[dict, Optional[Path]]:
    """The default catalog's notes of which repository each pipeline ID means (``[pipelines."ID"]``), and the catalog's file; nothing where there is none.

    Only that table of the file is read: no store is listed for it, so a read
    that asks it costs one small file.
    """
    from chartbook.config import get_default_catalog_path

    try:
        catalog = get_default_catalog_path()
        if catalog is None or not jsonfile.is_file(catalog):
            return {}, None
        from chartbook import tomlfile

        table = tomlfile.read(catalog).get("pipelines") or {}
    except Exception:  # noqa: BLE001 - a catalog that cannot be read says nothing here; its own commands say why
        return {}, None
    notes = {}
    for pipeline_id, note in table.items() if isinstance(table, dict) else ():
        if isinstance(note, dict):
            kept = {key: note[key] for key in ("repository", "first_commit") if isinstance(note.get(key), str) and note[key].strip()}
            if kept:
                notes[pipeline_id] = kept
    return notes, Path(catalog)


def _outside_a_pipeline(why: str, pipeline_id: str, catalog: Optional[Path]) -> str:
    """A reason worded for a read from no pipeline: there is no [dependencies] entry to say which repository an ID means, and the catalog's [pipelines] says it instead."""
    if "[dependencies] entry" not in why:
        return why
    if "[dependencies] entry, with" not in why:
        where = f"the catalog {catalog}" if catalog is not None else "the catalog (~/.chartbook/catalog.toml)"
        return why.replace("in its [dependencies] entry", f"in [pipelines.\"{pipeline_id}\"] of {where}")
    where = f"the catalog {catalog}" if catalog is not None else "the catalog (~/.chartbook/catalog.toml)"
    why = why.replace(
        "Say which in its [dependencies] entry, with",
        f"Say which in [pipelines.\"{pipeline_id}\"] of {where}, with",
    )
    return why.split("\nOr name a commit of it: commit = ")[0]


def _claimed_by_several(why: str) -> bool:
    """Whether a reason is that snapshots of several repositories claim one ID (:func:`chartbook.lock._newest_in_store`)."""
    return "repositories claim the ID" in why


def _none_has(store) -> str:
    """That no snapshot is in the store read, or in any of the catalog's: these by their names, since four folders' paths buried what was wrong."""
    names = [entry.name for entry in getattr(store, "entries", None) or []]
    return f"none of your stores ({', '.join(names)}) has a snapshot of" if len(names) > 1 else f"the store at {store} has no snapshot of"


def _newest_snapshot_of(asset: AssetRef, store=None, notes: Optional[dict] = None):
    """The asset as the newest snapshot of its pipeline in the store holds it.

    The pipeline is found by its ID, or by a bare name that only one ID in
    the store ends with; the snapshot by the rules of a dependency named by
    its ID (:func:`chartbook.lock._newest_in_store`). A version (``@hash``,
    ``@label``) is found among that repository's snapshots, by the labels
    the newest one records.

    :returns: The location (None if there is none to read); why there is
        none; the snapshot; and whether that is settled, so that the
        pipeline's working folder must not be read instead: the store could
        not be read, a bare name is more than one pipeline's, or the store
        has snapshots of it that none can be taken from.
    """
    from chartbook import lock
    from chartbook.store import StoreNotAvailableError, default_store

    try:
        store = default_store() if store is None else store
        found = _snapshots_in(store)
    except StoreNotAvailableError:
        raise
    except Exception as error:  # noqa: BLE001 - an unreadable store is a reason, said in the error
        return None, because("the store cannot be read", error), None, True
    pipeline_id = asset.pipeline_id
    ids = {taken.pipeline for taken in found}
    if pipeline_id not in ids:
        ending = sorted(i for i in ids if i.rsplit("/", 1)[-1] == pipeline_id)
        if len(ending) > 1:
            return None, f"the store has snapshots of {', '.join(ending)}; name one by its ID", None, True
        if not ending:
            from chartbook.snapshot import unreadable_newer

            unread = unreadable_newer(store, pipeline_id, passes=True)
            if unread:
                return None, unread, None, True
            other = close_to(ids, pipeline_id)
            hint = f" (did you mean {other!r}?{f' {CAPITALS_COUNT[:-1]}' if other.casefold() == pipeline_id.casefold() else ''})" if other else ""
            return None, f"{_none_has(store)} {pipeline_id}{hint}", None, False
        pipeline_id = ending[0]
    newest, why, _ = lock._newest_in_store(pipeline_id, None, store, found=found)
    if newest is None and notes is not None and _claimed_by_several(why):
        # Which repository the ID means, where the catalog says it: asked only when several claim it, so a
        # note that is stale, or names a store this read is not of, never stops a read that needs none
        note = notes.get(pipeline_id, {})
        repository = note.get("repository")
        if note:
            newest, why, _ = lock._newest_in_store(
                pipeline_id, None, store, repository, found=found, named=bool(repository),
                first_commit=None if repository else note.get("first_commit"),
            )
    if newest is None:
        return None, why, None, True
    location, why = _held_in(asset, newest, found, store)
    # A snapshot that lacks the asset settles it too: the folder is read
    # only when the store has no snapshot of the pipeline at all
    return location, why, newest, True


def _newest_outside(asset: AssetRef):
    """:func:`_newest_snapshot_of` for a script in no pipeline: the catalog's file is read only where several repositories claim the ID."""
    location, why, newest, settled = _newest_snapshot_of(asset)
    if location is None and _claimed_by_several(why):
        notes, catalog = _catalog_notes()
        location, why, newest, settled = _newest_snapshot_of(asset, notes=notes)
        if location is None:
            why = _outside_a_pipeline(why, asset.pipeline_id, catalog)
    return location, why, newest, settled


def _held_in(asset: AssetRef, newest, found: list, store):
    """The asset, or a version of it, where a snapshot has it (:func:`_record_in`); None, and why, where it does not."""
    record, why = _record_in(asset, newest, found, store)
    return (None, why) if record is None else (_held(store, record, newest.pipeline), "")


def _record_in(asset: AssetRef, newest, found: list, store):
    """The record of an asset, or of a version of it (``@hash``, ``@label``), as a snapshot holds it; None, and why, where it does not.

    A version is found among the snapshots of the snapshot's repository, by
    the labels it records, or by four or more digits of its hash.
    """
    from chartbook import snapshot

    name = asset.local_name
    if asset.rev is not None:
        start = (newest.labels.get(name) or {}).get(asset.rev)
        if start is None and not re.fullmatch(r"(sha256:)?[0-9a-f]{4,64}", asset.rev):
            return None, (
                f"{asset.rev!r} is neither a label its newest snapshot, {newest.commit[:7]}, gives {name}, "
                f"nor the start of a version"
            )
        start = (start or asset.rev).split(":", 1)[-1]
        of_it = [t for t in found if t.pipeline == newest.pipeline and t.subdirectory == newest.subdirectory]
        named, unnamed = snapshot.repository_groups(of_it + [newest])
        group = next((g for g in named if any(t is newest for t in g)), []) + unnamed
        held = [
            (content_hash, taken)
            for content_hash, taken in snapshot.versions_of_pipeline(store, newest.pipeline, newest.subdirectory, name, group)
            if content_hash.split(":", 1)[-1].startswith(start)
        ]
        if len(held) != 1:
            return None, (
                f"{'no' if not held else len(held)} version{'s' if len(held) > 1 else ''} of {name} in the store "
                f"{'starts' if len(held) <= 1 else 'start'} with {start}"
            )
        record = held[0][1].assets[name]
    else:
        record = newest.assets.get(name)
    if record is None:
        names = sorted(n for n in newest.assets if "/" not in n) if asset.kind == DEFAULT_KIND else sorted(newest.assets)
        close = difflib.get_close_matches(name, names, n=1)
        return None, (
            f"its newest snapshot, {newest.commit[:7]}, has no {name}"
            f"{f' (did you mean {close[0]!r}?)' if close else ''}; it has {', '.join(names) or 'nothing'}"
        )
    if not record.get("content_hash"):
        return None, f"its newest snapshot, {newest.commit[:7]}, did not build {name}"
    if not store.has(record["content_hash"], newest.pipeline):
        return None, (
            f"the store does not have the bytes of {name} from its newest snapshot. `chartbook store verify` says "
            f"more; its owner can run `chartbook snapshot` again"
        )
    return record, ""


def _refuse_working_in_a_batch(asset: AssetRef, why: str, folder: Path) -> None:
    if batch():
        raise AssetNotPinnedError(
            str(asset),
            "working",
            and_also(
                f"{asset} cannot be read: {why}",
                f"A batch run (`chartbook run`, or {BATCH_ENV_VAR}=1) does not read another pipeline's working folder, since "
                f"nothing would record what was read. Its owner makes a snapshot with `chartbook snapshot` in {folder}.",
            ),
        )


def _warn_working(asset: AssetRef, location: Location, folder: Path, why: str) -> None:
    what = f"{asset.local_name}@{asset.rev} as its working chartbook.toml names it" if asset.rev else "its WORKING version"
    _warn(
        WorkingVersionWarning(
            f"{asset.pipeline_id} has no snapshot to read this from ({why}): reading {what}, "
            f"{getattr(location, 'path', folder)}, as it is right now. Nothing records this read, "
            f"and a build under `chartbook run` refuses it."
        )
    )


def _read_working(asset: AssetRef, folder: Path, why: str, manifest_dir: Optional[Path] = None) -> Location:
    """A working read requires an explicit consumer-local link.

    The command that makes one names the pipeline by the ID its folder
    gives it, which is what ``chartbook link`` takes: a reference may name
    it by its key in ``[dependencies]`` (``up:out``), and that is no ID.

    :param manifest_dir: The folder of the pipeline that reads it, where
        that is known: named in the command where it is not the folder
        the read was made in, since the link is written beside its manifest.
    """
    from chartbook.missing import _quoted  # the folder is a manifest's `path`: one word of the command, as any shell takes it

    own = _own_id(folder)
    link = ""
    if own:
        where = ""
        try:
            if manifest_dir is not None and Path(manifest_dir).resolve() != Path.cwd().resolve():
                where = f" --project-dir {_quoted(manifest_dir)}"
        except OSError:
            pass
        link = f", or explicitly link it with `chartbook link {own} {_quoted(folder)}{where}`"
    # A pin's reason can say both what is missing and what to do ("it has no snapshot at or before …. In ../up:
    # commit, then run `chartbook snapshot`"): each is said once
    said = f"{asset} {why[len('it '):]}" if why.startswith("it has no snapshot") else f"{asset} has no snapshot: {why}"
    if "`chartbook snapshot`" not in why:
        said = f"{said}. Run `chartbook snapshot` in {folder}"
    raise AssetNotPinnedError(str(asset), "no_snapshot", f"{said}{link}.")


def _in_a_catalog_folder(catalog_path=None):
    """How a reference reads a pipeline's working version: from the folder a catalog lists it in.

    The folder's own chartbook.toml must give the pipeline's ID (a bare name:
    the end of it), so that a catalog's key never stands for another
    pipeline.

    :returns: A function of the asset, why there is no snapshot to read,
        and the error to raise when no catalog lists a folder of it.
    """
    from chartbook.manifest import get_pipeline_dirs

    def working(asset: AssetRef, why: str, error: Exception) -> Location:
        wanted = asset.pipeline_id
        try:
            # The catalog that is there; none is made to find a folder in
            found = resolve_catalog_path(catalog_path) if catalog_path is not None else get_default_catalog_path()
            if found is None:
                raise error
            folders = get_pipeline_dirs(_catalog_manifest(found))
        except Exception:  # noqa: BLE001 - no catalog: no folder to read
            raise error from None
        found = []
        for folder in folders.values():
            own = _own_id(Path(folder))
            if own and (own == wanted or ("/" not in wanted and own.rsplit("/", 1)[-1] == wanted)):
                found.append(Path(folder))
        if len(found) != 1:
            raise error from None
        return _read_working(asset, found[0], why)

    return working


def _refuse_a_batch_read_outside_a_pipeline(asset: AssetRef) -> None:
    """A batch run reads only what a lockfile pins, and outside any pipeline nothing records a read."""
    if batch():
        raise AssetNotPinnedError(
            str(asset),
            "no_pipeline",
            f"{asset} cannot be read: this is no pipeline (no {MANIFEST_NAME} encloses the calling file "
            f"or the working directory, or the one that does is a catalog's), so nothing would record "
            f"what was read, and a batch run (`chartbook run`, or {BATCH_ENV_VAR}=1) reads only what a "
            f"lockfile pins. Run it from the pipeline whose [dependencies] declare "
            f"{asset.pipeline_id} (in Python, project_dir says which one).",
        )


def _read_outside_a_pipeline(asset: AssetRef, working) -> Location:
    """Another pipeline's asset, read from a script in no pipeline: its newest snapshot, quietly.

    With no ``chartbook.toml`` there is no lineage to record, so nothing is
    said. With no snapshot to read, its working version is read, with the
    working-version warning: that one is about what was read, not about
    lineage. A batch run refuses the read, as it refuses every read that no
    lockfile records: a build is of a pipeline, and a script of one reads by
    that pipeline's rules wherever it is run from, since the pipeline is
    found from the calling file before the working directory.
    """
    _refuse_a_batch_read_outside_a_pipeline(asset)
    from chartbook.config import get_store_setting
    from chartbook.store import default_store, other_store_said

    location, why, _, settled = _newest_outside(asset)
    if location is not None:
        return location
    if settled:
        raise AssetNotPinnedError(str(asset), "no_snapshot", and_also(f"{asset} cannot be read: {why}"))
    store = default_store()
    away = getattr(store, "not_reached", lambda: [])()
    folder = getattr(store, "root", None)
    if not away and isinstance(folder, Path) and not folder.is_dir() and get_store_setting()[1] != "default":
        why += f", and its folder, {folder}, is not there (a drive to mount, a sync to start, or another folder to name)"
        advice = "."
    elif away:
        why += (
            f"; and the store{'s' if len(away) > 1 else ''} {', '.join(away)} cannot be reached, and may have it. Read it again "
            f"once {'they' if len(away) > 1 else 'it'} can be (a drive to mount, a sync to start)"
        )
        advice = "."
    else:
        advice = (
            f". {'If not, its' if '(did you mean' in why else 'Its'} owner makes a snapshot with `chartbook snapshot`. If that is done, "
            f"it is in a store that is not read here: {other_store_said()}"
            + ("." if os.environ.get("CHARTBOOK_STORE", "").strip() else ", or, with no `chartbook` command on this computer, set CHARTBOOK_STORE to its folder.")
        )
    error = AssetNotPinnedError(str(asset), "no_snapshot", f"{asset} cannot be read: {why}{advice}")
    return working(asset, why, error)


_ids_cache: dict[str, tuple[float, tuple, dict]] = {}


def _dependency_ids(manifest_dir: Path, dependencies: dict) -> dict[str, Optional[str]]:
    """Each dependency's own pipeline ID, where it can be known here; None where it cannot.

    A store entry names it. A folder's chartbook.toml gives it, or, for a
    folder not on this machine, the snapshot the lockfile pinned it from. A
    ``git`` dependency's checkout at its pinned commit gives it, if the git
    cache has it and its manifest names its ID (a checkout's folder is
    named after its commit, so an ID derived from it means nothing).
    Nothing is fetched, and a lockfile that cannot be read identifies
    nothing.
    """
    import time

    def stamp(path: Path):
        try:
            stat = path.stat()
            return (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None

    key = str(manifest_dir)
    stamps = (
        stamp(manifest_dir / MANIFEST_NAME),
        stamp(manifest_dir / "chartbook.lock"),
        # A dependency's folder may be given another ID at any moment
        tuple(
            stamp(Path(entry["_resolved_path"]) / MANIFEST_NAME)
            for _, entry in sorted(dependencies.items())
            if entry.get("_resolved_path")
        ),
    )
    cached = _ids_cache.get(key)
    if cached is not None and cached[1] == stamps and time.monotonic() - cached[0] < _TRY_AGAIN_SECONDS:
        return cached[2]

    from chartbook.gitcache import default_git_cache, local_url

    listed: Optional[dict] = None
    found: Optional[list] = None

    def lockfile_entry(name: str) -> dict:
        nonlocal listed
        if listed is None:
            try:
                locked = _read_lock(manifest_dir)
            except Exception:  # noqa: BLE001 - a lockfile that cannot be read identifies nothing
                locked = None
            listed = {
                entry.get("id"): entry
                for entry in (locked.dependencies if locked else [])
                if isinstance(entry, dict) and isinstance(entry.get("id"), str) and isinstance(entry.get("location"), dict)
            }
        return listed.get(name) or {}

    ids: dict[str, Optional[str]] = {}
    for name, entry in dependencies.items():
        own = entry.get("_store") or (_own_id(Path(entry["_resolved_path"])) if entry.get("_resolved_path") else None)
        if own is None:
            pinned_from = lockfile_entry(name).get("pinned_from")
            if isinstance(pinned_from, str) and pinned_from:
                own = pinned_from
        if own is None and "git" not in entry:
            pinned = lockfile_entry(name)
            commit, made_at = pinned.get("location", {}).get("commit"), pinned.get("snapshot")
            if commit and made_at:
                try:
                    from chartbook.multi_store import with_dependencies

                    found = found if found is not None else _snapshots_in(with_dependencies(manifest_dir))
                except Exception:  # noqa: BLE001 - a store that cannot be read identifies nothing
                    found = []
                own = next((t.pipeline for t in found if t.commit == commit and t.made_at == made_at), None)
        if own is None and "git" in entry:
            commit = lockfile_entry(name).get("location", {}).get("commit")
            checkout = None
            if commit:
                try:
                    checkout = default_git_cache().find(local_url(entry["git"], manifest_dir), commit)
                except Exception:  # noqa: BLE001 - no git cache: not known here
                    checkout = None
            if checkout is not None:
                try:
                    named = (_read_raw_manifest(Path(checkout) / MANIFEST_NAME).get("project") or {}).get("id")
                except Exception:  # noqa: BLE001 - a checkout with no manifest names nothing
                    named = None
                own = named if isinstance(named, str) and named else None
        ids[name] = own
    _ids_cache[key] = (time.monotonic(), stamps, ids)
    return ids


def _declared_as(pipeline_id: str, manifest_dir: Path) -> Optional[str]:
    """The key ``[dependencies]`` declares a pipeline under, when it is not its ID: by the ID it is known to have (:func:`_dependency_ids`)."""
    from chartbook.manifest import validate_dependencies

    dependencies = validate_dependencies(
        _read_raw_manifest(manifest_dir / MANIFEST_NAME).get("dependencies") or {}, manifest_dir
    )
    exact, ending = [], []
    for key, own in _dependency_ids(manifest_dir, dependencies).items():
        if own == pipeline_id:
            exact.append(key)
        elif own and "/" not in pipeline_id and own.rsplit("/", 1)[-1] == pipeline_id:
            ending.append(key)
    chosen = exact or ending
    if len(chosen) > 1:
        raise ValueError(
            f"{pipeline_id!r} is more than one dependency's: {', '.join(sorted(chosen))}. Name it by "
            f"its key in [dependencies]{'' if '/' in pipeline_id else ', or by its scoped ID'}."
        )
    return chosen[0] if chosen else None


def _pinned_now(report, key: str) -> None:
    """Say what a pin on first read pinned, on stderr, as ``uv`` says what it locked."""
    import sys

    from chartbook.run import in_its_folder

    if key in report.snapshots and any(e.dependency == key and e.status in ("pinned", "unlocked") for e in report.events):
        taken = report.snapshots[key]
        sys.stderr.write(
            f"{key}: pinned to its newest snapshot, {taken.commit[:7]}, made "
            f"{taken.made_at[:16].replace('T', ' ')} UTC ({report.lockfile.name}). "
            f"`chartbook lock inputs --update {key}{in_its_folder(report.lockfile.parent)}` moves it.\n"
        )
    from chartbook import lock

    if report.earlier and report.written:
        # The lockfile was of an earlier version, and this pin wrote it again: said here as `chartbook lock inputs` says it
        sys.stderr.write(lock.written_again_said(report.lockfile.name, report.left_out, report.kept_earlier) + "\n")
    if report.written:
        # And what `chartbook lock inputs` says of the rows of what it pins, when it writes a lockfile: a read
        # that writes one says it too, since the pin after it finds nothing changed and says nothing
        # (A read moves no pin, so none of them gains its rows here: that is `chartbook lock inputs --update`'s to say)
        if getattr(report, "without_rows", None):
            sys.stderr.write(lock.without_rows_said(report.without_rows) + "\n")
        if getattr(report, "folders_now", None):
            sys.stderr.write(lock.folders_now_said(report.folders_now, report.lockfile.parent) + "\n")
    if getattr(report, "floor", None) is not None:
        # And the ChartBook the manifest asks for, where it admits one that cannot read this lockfile:
        # a read writes no manifest, and says which command does
        sys.stderr.write(
            lock.floor_said(report.floor, report.floor.manifest.name, report.lockfile.name, lock.where_to_pin(report.floor)) + "\n"
        )


#: When a read last tried to pin a dependency that had no snapshot, so that
#: a loop of reads does not pin again on every one
_tried: dict[tuple[str, str], tuple[float, int, str, str]] = {}
_TRY_AGAIN_SECONDS = 30


def _read_in_a_pipeline(asset: AssetRef, manifest_dir: Path, working, store=None) -> Location:
    """Another pipeline's asset, read from a pipeline: through its lockfile, with the interactive rules.

    - Declared and pinned: the pinned copy.
    - Declared and not pinned, a folder or an ID: pinned now, to its newest
      snapshot, and said (as ``uv`` writes its lockfile on first use). A
      ``git`` dependency is not fetched to read it: ``chartbook lock inputs`` does.
    - Not declared: its newest snapshot, with a warning that nothing records
      the read.
    - No snapshot to read, and a folder of it here (a ``path`` dependency,
      or the catalog lists it): an error that names ``chartbook snapshot``
      there, and the ``chartbook link`` that reads it as it is.

    A dependency declared under a key other than its ID is found by its ID.
    A batch run (:func:`batch`) takes only the first: ``chartbook run`` pins
    before it builds, and the rest would read what no lockfile records.

    :param working: How its working version is read when there is no
        snapshot (:func:`_in_a_catalog_folder`).
    """
    import time

    try:
        return _resolve_pinned(asset, manifest_dir)
    except DependencyNotDeclaredError as error:
        key = _declared_as(asset.pipeline_id, manifest_dir)
        if key is not None:
            return _read_in_a_pipeline(asset.in_pipeline(key), manifest_dir, working, store=store)
        own = _names_this_pipeline(asset, manifest_dir)
        if own is not None:
            # Never this pipeline's own snapshot read as another's
            raise _this_pipeline_error(asset, manifest_dir, own) from None
        if batch():
            _note_an_undeclared_read(asset, manifest_dir)
            raise
        location, why, newest, settled = _newest_snapshot_of(asset, store=store)
        if location is None:
            if settled:
                raise AssetNotPinnedError(str(asset), "no_snapshot", and_also(f"{asset} cannot be read: {why}")) from None
            return working(asset, why, error)
        if asset.pipeline_id in _undeclared_and_said.get():
            return location
        from chartbook.manifest import validate_dependencies

        unknown = sorted(
            key for key, known in _dependency_ids(
                manifest_dir,
                validate_dependencies(_read_raw_manifest(manifest_dir / MANIFEST_NAME).get("dependencies") or {}, manifest_dir),
            ).items() if known is None
        )
        perhaps = (
            f" If it is {', '.join(unknown)} in [dependencies], whose ID cannot be known here, read it by that key."
            if unknown else ""
        )
        _warn(
            UnrecordedReadWarning(
                f"{asset.pipeline_id} is not declared in chartbook.toml: its newest snapshot, {newest.commit[:7]}, is read, "
                f"and nothing records that.{perhaps}\nTo declare it:\n  chartbook add {newest.pipeline}{_in_its_folder(manifest_dir)}"
            )
        )
        return location
    except AssetNotPinnedError as error:
        if error.reason != "no_lockfile" or batch() or reading_only():
            raise  # a check pins nothing: its dependency check says it is not pinned
        not_pinned = error

    from chartbook import lock
    from chartbook.manifest import validate_dependencies

    dependencies = validate_dependencies(
        _read_raw_manifest(manifest_dir / MANIFEST_NAME).get("dependencies") or {}, manifest_dir
    )
    dependency = locate_pipeline(asset.pipeline_id, dependencies=dependencies)
    if dependency.kind not in ("path", "store"):
        raise not_pinned  # a repository is fetched by `chartbook lock inputs`, never by a read
    entry = dependencies[dependency.id]
    # The pipeline by its own ID, which its snapshots carry, whatever key it is declared under
    if dependency.kind == "store":
        real_id = dependency.pipeline
    else:
        real_id = (_own_id(Path(dependency.path)) if dependency.path else None) or dependency.id
    real = asset.in_pipeline(real_id)
    if (dependency.kind == "store" and real_id == _own_id(manifest_dir)) or (
        dependency.kind == "path" and dependency.path is not None and _same_directory(dependency.path, manifest_dir)
    ):
        # As `chartbook lock inputs` refuses a store one and `chartbook run --check` a folder one
        raise AssetNotPinnedError(
            not_pinned.asset, "no_snapshot", f"{dependency.id!r} is this pipeline itself: a pipeline cannot depend on itself."
        )
    from chartbook.multi_store import with_dependencies

    store = with_dependencies(manifest_dir)
    try:
        found = _snapshots_in(store)
    except Exception as error:  # noqa: BLE001 - an unreadable store: no folder is read for want of it
        raise AssetNotPinnedError(not_pinned.asset, "no_snapshot", and_also(because("the store cannot be read", error))) from None
    has_snapshots = any(taken.pipeline == real_id for taken in found)

    # Declared, and nothing of it pinned: pin it now, from its newest
    # snapshot. One that could not be is not tried again on every read of a
    # loop, until the store has a snapshot of it.
    memo = (str(manifest_dir), dependency.id)
    tried = _tried.get(memo)
    retry_unwritable = tried is not None and tried[2] == "unwritable" and _writable(manifest_dir)
    # A cycle may be gone once the store has another snapshot (its owner dropped the dependency)
    retry_cycle = tried is not None and tried[2] == "cycle" and tried[4:5] != (_cycle_signature(manifest_dir, found),)
    if (
        tried is not None
        and not retry_unwritable
        and not retry_cycle
        and (not has_snapshots or tried[2] in ("unwritable", "cycle"))
        and time.monotonic() - tried[0] < _TRY_AGAIN_SECONDS
    ):
        kind, why = tried[2], tried[3]
    else:
        try:
            report = lock.pin(manifest_dir, only=[dependency.id], clone_missing=False)  # a read never fetches
        except OSError as failure:
            kind, why = "unwritable", str(failure)
        else:
            if report.refused:
                # Pinning it would make a cycle: nothing was written, and nothing is read. Not
                # tried again on every read of a loop, for a while
                _tried[memo] = (time.monotonic(), 0, "cycle", report.refused, _cycle_signature(manifest_dir, found))
                raise AssetNotPinnedError(
                    not_pinned.asset, "cycle", f"{not_pinned.asset!r} cannot be pinned: {report.refused}"
                )
            _pinned_now(report, dependency.id)
            try:
                return _resolve_pinned(asset, manifest_dir)
            except AssetNotPinnedError as error:
                no_snapshot = [e for e in report.problems if e.dependency == dependency.id and e.status == "no_snapshot"]
                # Its newest snapshot is in the store, and not all of it yet: a store in a synced folder
                not_whole = [e for e in report.problems if e.dependency == dependency.id and e.status in ("unsynced", "lost")]
                if error.reason == "no_lockfile" and not_whole:
                    reason = "not_synced" if not_whole[0].status == "unsynced" else "not_in_store"
                    raise AssetNotPinnedError(
                        not_pinned.asset, reason,
                        _say.ended(f"{not_pinned.asset!r} cannot be pinned yet: the store does not have all of {not_whole[0].asset}. {not_whole[0].detail}"),
                    ) from None
                if error.reason != "no_lockfile" or not no_snapshot:
                    raise
                kind, why = "no_snapshot", no_snapshot[0].detail or "it has no snapshot"
        _tried[memo] = (time.monotonic(), 0, kind, why)

    if kind == "cycle":
        raise AssetNotPinnedError(not_pinned.asset, "cycle", f"{not_pinned.asset!r} cannot be pinned: {why}")
    if kind == "unwritable":
        # The pipeline's folder cannot be written: read what a pin would take, and say nothing was pinned
        location, newest, reason = _as_a_pin_would_take(real, entry, store, found)
        if location is None and has_snapshots:
            raise AssetNotPinnedError(not_pinned.asset, "no_snapshot", and_also(f"{not_pinned.asset!r} cannot be read: {reason or why}"))
        if location is not None:
            _warn(
                UnrecordedReadWarning(
                    f"{dependency.id} could not be pinned ({why}): reading the snapshot a pin would take, "
                    f"{newest.commit[:7]}, and recording nothing."
                )
            )
            return location
    # Nothing a pin could take. Its working version is read only when the
    # store has no snapshot of it at all: one that two repositories claim,
    # one dated ahead, or none at the commit asked for, is not a reason to
    # read a folder.
    clone = ""
    if dependency.kind == "store":
        from chartbook.config import get_default_host
        from chartbook.identity import strip_url_credentials

        # The address pin would clone, if it would: the repository the
        # entry names, or the default host's
        converted = lock.clone_instead(
            entry, _own_id(manifest_dir) or "", None, True, lambda: found, get_default_host(), pinned=False, store=store
        )
        if "git" in converted:
            rev = entry.get("rev") or converted.get("rev")
            at = f" at {rev}" if rev else ""
            clone = (
                f" `chartbook lock inputs` gets it from its repository{at}, {strip_url_credentials(converted['git'])} "
                f"({converted['_from']}); a read never fetches."
            )
    if has_snapshots:
        raise AssetNotPinnedError(not_pinned.asset, "no_snapshot", and_also(f"{not_pinned.asset!r} cannot be pinned: {why}", clone.strip()))
    if dependency.kind == "path" and dependency.path is not None:
        return _read_working(asset, Path(dependency.path), why, manifest_dir)
    return working(
        real,
        why,
        AssetNotPinnedError(not_pinned.asset, "no_snapshot", and_also(f"{not_pinned.asset!r} cannot be pinned: {why}", clone.strip())),
    )


def _cycle_signature(manifest_dir: Path, found: list) -> tuple:
    """What a read refused for a cycle is tried again when it changes: the store's snapshots, and this pipeline's manifest and lockfile."""

    def stamp(path: Path):
        try:
            stat = path.stat()
            return (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None

    return (len(found), stamp(manifest_dir / MANIFEST_NAME), stamp(manifest_dir / "chartbook.lock"))


def _writable(folder: Path) -> bool:
    """Whether a file can be made in a folder, by making one: a directory's mode says nothing on Windows."""
    import tempfile

    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".chartbook-", delete=True):
            return True
    except OSError:
        return False


def _as_a_pin_would_take(asset: AssetRef, entry: dict, store, found: list):
    """The asset as the snapshot a pin of this dependency would take holds it, that snapshot, and why there is none."""
    from chartbook import lock, snapshot

    if entry.get("rev"):
        return None, None, f"rev = {entry['rev']!r} is resolved by `chartbook lock inputs`, which asks its repository"
    try:
        if entry.get("_store"):
            newest, why, _ = lock._newest_in_store(
                entry["_store"], entry.get("commit"), store, entry.get("_repository"),
                found=found, named=bool(entry.get("_repository")),
            )
        else:
            newest, _ = snapshot.newest_for(Path(entry["_resolved_path"]), store)
            why = ""
    except snapshot.SnapshotError as error:
        return None, None, str(error)
    if newest is None:
        return None, None, why
    location, why = _held_in(asset, newest, found, store)
    return location, newest, why


def caller_start_dirs(
    project_dir: Optional[Union[str, Path]], caller_frame
) -> list:
    """Where to start looking for the pipeline a call belongs to.

    "Walking up from the caller": the calling file first, so a script run
    from another directory still finds its own pipeline, then the working
    directory for callers with no file (a notebook, a REPL, ``python -c``).
    An explicit *project_dir* replaces both.

    :param project_dir: The directory the caller named, if any.
    :param caller_frame: The stack frame of the code that made the call,
        i.e. ``sys._getframe(1)`` in the public function.
    """
    if project_dir is not None:
        return [project_dir]
    start_dirs = [Path.cwd()]
    caller_file = caller_frame.f_globals.get("__file__")
    if caller_file:
        start_dirs.insert(0, os.path.dirname(os.path.abspath(caller_file)))
    return start_dirs


def require_single_path(location: Location, what: str, ref: str, kind: str) -> Path:
    """Return a file location's one path; a folder or a glob read from the store has none.

    :func:`require_file` first. Then, for an asset read from the store as
    several files (:attr:`FileLocation.listed`), raise: a store may keep each
    file once (a bucket does, and a store that ChartBook 0.5 laid out), so
    a snapshot's files may sit in other snapshots' folders, and there is
    then no one folder to hand out. By declaration, whatever the store, so that
    a call that works does not stop working when the upstream takes another
    snapshot.

    :param what: What it is the location of, to begin the error message.
    :param ref: The reference as it was asked for, for the message.
    :param kind: The kind of asset, for the message.
    :raises TypeError: If the location is not a file.
    :raises NoSinglePathError: If it is several files read from the store.
    """
    path = require_file(location, what)
    if getattr(location, "listed", ()):
        from chartbook.errors import NoSinglePathError

        inside = location.inside
        raise NoSinglePathError(ref, kind, len(inside), len({_kept_under(relative, where) for relative, where in inside.items()}))
    return path


def _kept_under(relative: str, where) -> Path:
    """The folder a file of an asset is kept under: its path inside the asset taken off where it is kept.

    A copy kept by its hash (an S3 store's) ends in no such path, and is
    kept in its own folder.
    """
    where = Path(where)
    depth = len(relative.split("/"))
    if depth <= len(where.parents) and where.as_posix().lower().endswith("/" + relative.lower()):
        return where.parents[depth - 1]
    return where.parent


def require_file(location: Location, what: str) -> Path:
    """Return a file location's path; no other kind of location has one.

    :param location: A resolved location.
    :param what: What it is the location of, to begin the error message.
    :raises TypeError: If the location is not a file.
    """
    if isinstance(location, FileLocation):
        return location.path
    if isinstance(location, ClaimLocation):
        if location.data_format in ("toml", "csv") and location.path is not None:
            return location.path
        raise TypeError(
            f"{what} is a {location.data_format}-backed claim and has no standalone data file. "
            f"Use chartbook.claims.load() to read it."
        )
    raise TypeError(
        f"{what} is {location.kind}-backed, so it has no file path. "
        f"Use data.load() to read it, data.sql() to query it, or data.ref() "
        f"for its name in SQL."
    )
