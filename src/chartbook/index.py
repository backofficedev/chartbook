"""The index: one JSON description of everything a build contains.

``chartbook docs build`` produces a website and, beside it, ``index.json``: the
resolved, composed view of the manifests, as a flat list of self-describing
records. Every pipeline and every asset is in it once, with a fully
qualified ID, a content hash, and what it was made from. A renderer, a
search box, an exporter or a diff of two builds can read that one file and
need nothing else.

The format is specified in ``docs_src/design/index-schema.md``. This module
writes ``Catalog``, ``Pipeline``, ``Dataframe``, ``Series``, ``Chart``,
``Notebook``, ``Note``, ``Model`` and ``File`` records, and each pipeline's declared
``dependencies``, with what ``chartbook.lock`` pins of them. ``Build``
records come with the part of the asset graph that produces them.

Two forms of the same index are written:

- the **full** index, in the build directory, in which each ``location``
  also has the absolute ``resolved_path`` on this machine;
- the **published** index, beside the HTML, with every machine-specific
  path removed (:func:`published`), since it goes wherever the site goes.

::

    from chartbook import index
    from chartbook.manifest import load_manifest

    idx = index.build_index(load_manifest("."))
    index.write_index(index.published(idx), "docs/index.json")

The index schema is singular by design: there is one writer, this one.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import warnings
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Union

from chartbook import _say, hashing, jsonfile, looking, reviewed
from chartbook.__about__ import __version__
from chartbook.identity import ID_COMPONENT_PATTERN, strip_url_credentials
from chartbook.manifest import (
    get_pipeline_dirs,
    _working_pipeline_ids,
    get_pipeline_manifest,
)
from chartbook.refs import KIND_TABLES, KINDS, AssetRef, parse_asset_ref
from chartbook.resolve import known_as, locate_pipeline
from chartbook.utils import and_also

#: The version of the file's envelope.
SCHEMA = "chartbook/index/v1"

#: The version every record written by this module carries.
RECORD_VERSION = "chartbook/v1"

#: The file's name, in the build directory and beside the HTML.
INDEX_FILE = "index.json"

#: Where the JSON Schemas for the envelope and for each record kind live.
SCHEMAS_DIR = Path(__file__).parent / "schemas" / "chartbook"

#: The kinds of asset this module writes records for, in the order a
#: pipeline's assets are listed.
ASSET_KINDS = KINDS

#: The most files a record of a files asset, or of a dataframe of many
#: parts, lists; ``file_count`` says how many there are in all.
FILES_LISTED = 1000

# Manifest keys that the index states in another form, or not at all
#: Manifest keys that become a record's structure (its location, its
#: write-up, its inputs) rather than declared metadata carried as it is.
#: A dataframe's ``series`` become Series records and are skipped where
#: that happens; a chart's ``series`` is metadata (the series it shows).
_STRUCTURAL_KEYS = frozenset(
    {
        "path",
        "docs",
        "docs_path",
        "dataframe",
        "linked_charts",
        "source",
        "table",
        "query",
        "depends_on",
        "derived_from",
        "trained_on",
        "inputs",
        "publish",
        "publishable",
        "data",
        "values",
        "data_path",
        "preview_path",
        "table_path",
        "provenance_path",
    }
)

#: Names a record uses for what is worked out of an asset's files. A field
#: of the manifest by one of these names is not carried, so that a record
#: says one thing under each (``files = ["raw.csv"]`` on a dataframe).
_RESERVED_KEYS = frozenset({"files", "file_count", "extensions"})


def record_kind(kind: str) -> str:
    """The record kind for an asset kind: ``chart`` is recorded as ``Chart``."""
    return kind.capitalize()


def schema_path(name: str) -> Path:
    """The JSON Schema file for a record kind, or for the envelope.

    :param name: A record kind (``"Dataframe"``), or ``"index"`` for the
        file's envelope.
    """
    if name == "index":
        return SCHEMAS_DIR / "index" / "v1.json"
    return SCHEMAS_DIR / "v1" / f"{name}.json"


def dtype_name(dtype: Any) -> str:
    """Name a column's type the way the index writes it.

    The name is the Polars type, lower-cased, with its parameters in square
    brackets: ``float64``, ``int32``, ``string``, ``boolean``, ``date``,
    ``datetime[ns]``, ``datetime[us, UTC]``, ``duration[ms]``,
    ``decimal[10,2]``, ``list[int64]``, ``categorical``, ``struct``. Polars
    is what ``data.load()`` returns, so this is the type a reader gets.
    """
    import polars as pl

    base = dtype.base_type().__name__.lower()
    if isinstance(dtype, pl.Datetime):
        zone = f", {dtype.time_zone}" if dtype.time_zone else ""
        return f"{base}[{dtype.time_unit}{zone}]"
    if isinstance(dtype, pl.Duration):
        return f"{base}[{dtype.time_unit}]"
    if isinstance(dtype, pl.Decimal):
        return f"{base}[{dtype.precision},{dtype.scale}]"
    if isinstance(dtype, (pl.List, pl.Array)):
        return f"{base}[{dtype_name(dtype.inner)}]"
    return base


def _jsonable(value: Any) -> Any:
    """Turn a manifest value into something JSON can hold.

    TOML has dates and JSON does not; they become ISO strings.
    """
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, Path):
        return value.as_posix()
    return value


def _declared_fields(entry: dict, skip: Iterable[str] = ()) -> dict:
    """The metadata an entry declares, as it is: absent stays absent.

    Keys are sorted, so that reordering a ``chartbook.toml`` does not
    reorder the index.
    """
    skip = _STRUCTURAL_KEYS | _RESERVED_KEYS | set(skip)
    return {
        key: _jsonable(entry[key])
        for key in sorted(entry)
        if not key.startswith("_") and key not in skip
    }


def _docs(entry: dict, base_dir: Optional[Path] = None, cache: Optional[hashing.HashCache] = None) -> Optional[dict]:
    """An entry's write-up: the file it is in, or the text itself if inline.

    With *base_dir*, the write-up's content hash too, so that a build says
    which text it showed and a diff says the write-up changed. Write-ups
    are not pinned; the commit holds them, and the hash names the version.
    """
    if entry.get("docs_path"):
        docs = {"path": entry["docs_path"]}
        if base_dir is not None:
            try:
                docs["content_hash"] = hashing.hash_file(Path(base_dir) / entry["docs_path"], cache).content_hash
            except OSError:
                pass  # a write-up that is not there: `chartbook run --check` reports it
        return docs
    if entry.get("docs"):
        import hashlib

        return {
            "text": entry["docs"],
            "content_hash": hashing.format_hash(hashlib.sha256(entry["docs"].encode("utf-8")).hexdigest()),
        }
    return None


def _modified_at(resolved: str) -> Optional[str]:
    """When a file, or the newest file a glob names, was last written, in UTC."""
    import glob as globbing

    if hashing.is_pattern(resolved):
        paths = globbing.glob(hashing.split_glob(resolved)[1], recursive=True)
    elif os.path.isdir(resolved):
        # A directory's own time moves only when an entry is added or
        # removed; the newest file inside says when it was last written.
        # The files that count are the ones its hash counts; a directory
        # with none has not been written
        paths = [str(path) for path in hashing.directory_files(resolved)]
    else:
        paths = [resolved]
    stamps = []
    for path in paths:
        try:
            stamps.append(os.stat(path).st_mtime)
        except OSError:
            continue
    if not stamps:
        return None
    return datetime.fromtimestamp(max(stamps), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _date_range(resolved: str, date_col: str, entry: Optional[dict] = None) -> Optional[dict]:
    """The first and last value of a dataframe's date column, in ISO 8601.

    A date or datetime column is read as it is. A text column is parsed as
    dates first, since its least and greatest text need not be its first
    and last date; what does not parse is left out, and a column with no
    date in it, or whose days and months cannot be told apart, gives nothing
    (:func:`chartbook.utils.text_dates`). One column is read, lazily, so a large
    parquet file costs one column and not the whole. The file is read as
    its entry's ``format`` and ``read_options`` say (:mod:`chartbook.formats`).
    None when the column is not there, holds no dates, or cannot be read.
    """
    import polars as pl

    from chartbook import formats

    entry = entry or {}
    try:
        frame = formats.scan(resolved, entry.get("format"), entry.get("read_options"))
        schema = frame.collect_schema()
        names = schema.names()
        if date_col not in names:
            return None
        column = pl.nth(names.index(date_col))
        if schema[date_col] == pl.String:
            from chartbook.utils import text_dates

            dates = text_dates(frame.select(column).collect().to_series())
            if dates is None:
                return None
            return _span_as_text(dates.min(), dates.max())
        elif not schema[date_col].is_temporal():
            return None
        first, last = (
            frame.select(column.min().alias("first"), column.max().alias("last")).collect(engine="streaming").row(0)
        )
    except (Exception, pl.exceptions.PanicException):  # noqa: BLE001 - polars raises many types for "not readable", and panics
        return None
    return _span_as_text(first, last)


def _span_as_text(first, last) -> Optional[dict]:
    """A first and last date or datetime as ISO 8601 text; None for anything else."""
    import datetime as dt

    if not isinstance(first, (dt.date, dt.datetime)) or not isinstance(last, (dt.date, dt.datetime)):
        return None
    return {"first": first.isoformat(), "last": last.isoformat()}


def _file_facts(
    base_dir: Path,
    declared_path: Any,
    cache: Optional[hashing.HashCache],
    list_files: bool = False,
) -> dict:
    """Where a declared file is, and its hash and size if it is there.

    :param list_files: If True and the path is a directory, also list the
        files in it, each with its own size and hash.
    """
    return _located_facts(base_dir, declared_path, cache, list_files)[0]


def _located_facts(
    base_dir: Path,
    declared_path: Any,
    cache: Optional[hashing.HashCache],
    list_files: bool = False,
) -> tuple[dict, Optional[hashing.ContentHash]]:
    """:func:`_file_facts`, and the hash it worked out, with each file's when there are several; None when not built."""
    if not isinstance(declared_path, str) or not declared_path.strip():
        return {}, None
    resolved = os.path.normpath(base_dir / declared_path)
    facts: dict = {
        "location": {
            "kind": "file",
            "path": declared_path,
            "resolved_path": resolved,
        }
    }
    try:
        content = hashing.hash_path(resolved, cache)
    except OSError as error:
        warnings.warn(f"Could not hash {resolved}: {error}", stacklevel=2)
        content = None
    if content is not None:
        facts["content_hash"] = content.content_hash
        facts["size_bytes"] = content.size_bytes
        modified = _modified_at(resolved)
        if modified:
            facts["location"]["modified_at"] = modified
        if list_files and os.path.isdir(resolved):
            facts["files"] = [
                {
                    "path": file.path,
                    "size_bytes": file.size_bytes,
                    "content_hash": file.content_hash,
                }
                for file in content.files
            ]
    return facts, content


def _listed_files(content: hashing.ContentHash, resolved: str, rows: bool = False) -> dict:
    """What a record says of the files an asset is made of: how many, and the first :data:`FILES_LISTED`.

    Each file with its path inside the asset, its size and its hash, and
    the keys of the ``key=value`` folders it is in (``partitions``). With
    *rows*, a parquet file's rows too, from its footer: no data is read.
    A path that names one file lists that file, under its own name.
    """
    from chartbook.files import listing_root, partitions

    if content.files:
        entries = list(content.files)
    elif _names_one_file(resolved):
        entries = [hashing.FileEntry(Path(resolved).name, content.size_bytes, content.content_hash)]
    else:
        entries = []  # a folder with no file in it
    root = listing_root(resolved)
    listed = []
    for entry in entries[:FILES_LISTED]:
        item: dict = {"path": entry.path, "size_bytes": entry.size_bytes, "content_hash": entry.content_hash}
        if rows:
            count = _parquet_rows(root.joinpath(*entry.path.split("/")))
            if count is not None:
                item["row_count"] = count
        keys = partitions(entry.path)
        if keys:
            item["partitions"] = keys
        listed.append(item)
    return {"file_count": len(entries), "files": listed}


def _names_one_file(resolved: str) -> bool:
    """Whether a declared path names one file, hashed as its bytes, and not a folder or a glob (:func:`chartbook.hashing.find_files`)."""
    return not hashing.is_pattern(resolved) and os.path.isfile(resolved)


def _parquet_rows(file: Path) -> Optional[int]:
    """A parquet file's rows, from its footer alone; None for a file that is not parquet, or cannot be read."""
    from chartbook.resolve import _is_parquet

    if not (file.name.lower().endswith((".parquet", ".pq")) or _is_parquet(file)):
        return None
    try:
        import pyarrow.parquet as pq

        return int(pq.read_metadata(file).num_rows)
    except Exception:  # noqa: BLE001 - pyarrow raises many types for "not readable"
        return None


def _source_facts(entry: dict) -> dict:
    """The location of a dataframe that is a table or a query in a source."""
    source = entry.get("_source") or {}
    location = {
        "kind": "table" if entry.get("table") else "query",
        "source": entry.get("source"),
        "backend": source.get("backend"),
        # The manifest's public url, never the machine's: a reader opens
        # the engine through chartbook.backends.source_url() from it
        "url": source.get("url"),
    }
    if entry.get("table"):
        location["identifier"] = entry["table"]
    else:
        location["sql"] = entry["query"]
    # A DuckDB file is a file: when it was last written is a fact about it
    resolved_url = source.get("_resolved_url") or ""
    if resolved_url.startswith("duckdb://"):
        from chartbook.backends import duckdb_path

        try:
            path = duckdb_path(resolved_url, ".")
        except ValueError:
            path = ":memory:"
        if path != ":memory:":
            modified = _modified_at(path)
            if modified:
                location["modified_at"] = modified
    return {"location": location}


def _describe_in_source(entry: dict, where: str) -> Optional[tuple[list[dict], int]]:
    """A table or query's columns and row count, asked of its engine.

    None, with a warning, when the engine cannot answer: the DuckDB file is
    not built yet (which ``chartbook run --check`` also reports), the table is
    not there, or the query does not bind.
    """
    from chartbook.backends import BackendError, open_backend
    from chartbook.resolve import QueryLocation, TableLocation

    source = entry.get("_source") or {}
    url = source.get("_resolved_url")
    if not url:
        return None
    if entry.get("table"):
        location = TableLocation(entry["source"], source["backend"], url, entry["table"])
    else:
        location = QueryLocation(entry["source"], source["backend"], url, entry["query"])
    try:
        return open_backend(source["backend"], url, entry["source"]).describe(location)
    except (BackendError, OSError) as error:
        warnings.warn(
            f"{where}: the engine could not describe it, so the index has no "
            f"columns for it. {error}",
            stacklevel=2,
        )
        return None


def _describe_span_in_source(entry: dict, date_col: str) -> Optional[dict]:
    """The first and last date of a table or query, asked of its engine."""
    from chartbook.backends import BackendError, open_backend
    from chartbook.resolve import QueryLocation, TableLocation

    source = entry.get("_source") or {}
    url = source.get("_resolved_url")
    if not url:
        return None
    if entry.get("table"):
        location = TableLocation(entry["source"], source["backend"], url, entry["table"])
    else:
        location = QueryLocation(entry["source"], source["backend"], url, entry["query"])
    try:
        first, last = open_backend(source["backend"], url, entry["source"]).span(location, date_col)
    except (BackendError, OSError, ValueError):
        return None
    return _span_as_text(first, last)


def _definition_hash(location: dict, columns: list[dict], url: Optional[str]) -> str:
    """A hash of what defines a table or query dataframe, with its schema.

    A warehouse table cannot be content-hashed cheaply, and a query is not
    bytes at all. What can be hashed is the definition, where it is (the
    source, its backend and the manifest's url for it) and the described
    columns; what cannot is recorded as absent.
    """
    import hashlib

    definition = location.get("identifier") or location.get("sql") or ""
    text = json.dumps(
        {
            "kind": location["kind"],
            "source": location.get("source"),
            "backend": location.get("backend"),
            "url": url,
            "definition": definition,
            "columns": columns,
        },
        sort_keys=True,
        allow_nan=True,
    )
    return hashing.format_hash(hashlib.sha256(text.encode("utf-8")).hexdigest())


def _describe_file(resolved_path: str, entry: dict) -> Optional[tuple[list[dict], int]]:
    """A dataframe's columns and row count, read the way ``data.load()`` reads it.

    By the shared reader, as its entry's ``format`` and ``read_options`` say
    (:mod:`chartbook.formats`). For parquet only the footers are read; a
    CSV or JSON lines file is read through to count its rows. Returns None
    when there is nothing readable there, which includes "not built yet".
    """
    import polars as pl

    from chartbook import formats

    try:
        frame = formats.scan(resolved_path, entry.get("format"), entry.get("read_options"))
        schema = frame.collect_schema()
        rows = frame.select(pl.len()).collect().item()
    except (Exception, pl.exceptions.PanicException):  # noqa: BLE001 - polars raises many types for "not readable", and panics
        return None
    columns = [
        {"name": name, "dtype": dtype_name(dtype)} for name, dtype in schema.items()
    ]
    return columns, int(rows)


def _head(kind: str, ref: AssetRef, pipeline_id: str, entry: dict) -> dict:
    """The fields every asset record starts with, in their fixed order."""
    record = {
        "kind": record_kind(kind),
        "version": RECORD_VERSION,
        "id": str(ref),
        "ref": ref.to_dict(),
        "pipeline": pipeline_id,
    }
    for key in ("name", "description"):
        if key in entry:
            record[key] = _jsonable(entry[key])
    return record


def _finish(
    record: dict,
    entry: dict,
    skip: Iterable[str] = (),
    base_dir: Optional[Path] = None,
    cache: Optional[hashing.HashCache] = None,
) -> dict:
    """Add an entry's remaining declared metadata, then its write-up, last."""
    for key, value in _declared_fields(entry, skip=skip).items():
        record.setdefault(key, value)
    docs = _docs(entry, base_dir, cache)
    if docs is not None:
        record["docs"] = docs
    return record


def _series_records(
    dataframe_ref: AssetRef,
    entry: dict,
    columns: Optional[list[dict]],
    where: str,
) -> list[dict]:
    """One record per series of a dataframe: every column but the date.

    A column documented by a ``[dataframes.x.series.y]`` table is addressed
    by that table's key and marked ``declared``. Any other column is
    addressed by its own name, if its name can be part of an address.
    """
    declared = entry.get("series") or {}
    key_of_column = {table.get("column", key): key for key, table in declared.items()}
    records = []

    def record(key: str, column: str, table: Optional[dict]) -> dict:
        ref = AssetRef(**{**dataframe_ref.to_dict(), "part": key})
        made = {
            "kind": "Series",
            "version": RECORD_VERSION,
            "id": str(ref),
            "ref": ref.to_dict(),
            "dataframe": str(dataframe_ref),
            "column": column,
            "declared": table is not None,
        }
        if table is not None:
            for field in ("name", "description"):
                if field in table:
                    made[field] = _jsonable(table[field])
            _finish(made, table, skip=("column",))
            unit_raw = table.get("unit") if "unit" in table else table.get("units")
            if isinstance(unit_raw, str) and unit_raw.strip():
                from chartbook.units import UnitError, parse_unit

                try:
                    spec = parse_unit(unit_raw)
                except UnitError:
                    spec = None
                if spec is not None:
                    made["unit"] = spec.canonical
                    made["unit_spec"] = spec.to_dict()
        return made

    seen = set()
    for column in [c["name"] for c in columns or []]:
        if column == entry.get("date_col"):
            continue
        if column in key_of_column:
            key = key_of_column[column]
            seen.add(key)
            records.append(record(key, column, declared[key]))
        elif ID_COMPONENT_PATTERN.match(column) and column not in declared:
            records.append(record(column, column, None))
        # Otherwise the column's name cannot be part of an address. It is
        # still listed in the dataframe's `columns`; a series table that
        # names it with `column = "..."` gives it one.

    for key in sorted(set(declared) - seen):
        table = declared[key]
        column = table.get("column", key)
        # The date column may be given a name and a unit too, and is there
        if columns is not None and column not in {c["name"] for c in columns}:
            warnings.warn(
                f"{where}: series {key!r} names the column {column!r}, which "
                f"the dataframe does not have.",
                stacklevel=3,
            )
        records.append(record(key, column, table))
    return records


def _input_id(
    reference: AssetRef,
    pipeline_id: str,
    dependencies: Mapping[str, dict],
    known_pipelines: Mapping[str, Path],
) -> str:
    """The ID of an asset that another one was made from.

    A local reference belongs to the pipeline that states it. One that
    names another pipeline is written by the ID that pipeline has in this
    build, if it is in it (a catalog knows ``rates`` as ``ftsfr/rates``);
    otherwise by the name ``[dependencies]`` declares it under; and as
    stated if nothing knows it.
    """
    if reference.is_local:
        return str(reference.in_pipeline(pipeline_id))
    try:
        location = locate_pipeline(
            reference.pipeline_id, dependencies=dependencies, catalog=known_pipelines
        )
    except (KeyError, ValueError):
        return str(reference)
    return str(reference.in_pipeline(known_as(location, known_pipelines)))


def _read_lock(base_dir: Path):
    """A pipeline's lockfile, or None if it has none or it cannot be read.

    The index says what is pinned when it can. A lockfile that cannot be
    read is a matter for ``chartbook lock inputs``, not a reason to fail a build.
    """
    from chartbook import lock

    try:
        return lock.read_lock(base_dir)
    except lock.LockError as error:
        warnings.warn(and_also(error, "What is pinned is left out of the index"), stacklevel=2)
        return None


def _dependency_records(
    dependencies: Mapping[str, dict],
    known_pipelines: Mapping[str, Path],
    locked=None,
) -> list[dict]:
    """A pipeline's declared dependencies, as its record lists them.

    Each is named by the ID it has in this build when it is one of the
    build's pipelines, and by its key in ``[dependencies]`` otherwise. One
    that the lockfile pins has its ``pinned_hash`` and the commit it is
    pinned at, and a directory pinned from a snapshot has the snapshot's
    time.

    :param locked: The pipeline's lockfile, if it has one.
    """
    in_lock = {
        entry["id"]: entry
        for entry in (locked.dependencies if locked is not None else [])
    }
    pinned = {key: entry.get("pinned_hash") for key, entry in in_lock.items()}
    records = []
    for key, entry in dependencies.items():
        location = locate_pipeline(key, dependencies={key: entry})
        if location.kind == "store" and in_lock.get(key, {}).get("location", {}).get("kind") == "git":
            # Named by its ID, and pinned from its repository: as the lockfile says
            from_repository = in_lock[key]["location"]
            where = {"kind": "git", "pipeline": location.pipeline}
            for name in ("rev", "commit"):
                if from_repository.get(name):
                    where[name] = from_repository[name]
            via = "rev"
        elif location.kind == "store":
            where = {"kind": "store", "pipeline": location.pipeline}
            if entry.get("commit"):
                where["at"] = entry["commit"]
            if entry.get("rev"):
                where["rev"] = entry["rev"]
            commit = in_lock.get(key, {}).get("location", {}).get("commit")
            if commit:
                # The commit of the snapshot the lockfile pins it at
                where["commit"] = commit
            via = "store"
        elif location.kind == "git":
            # The index is published; a token in the manifest's URL is not
            where = {"kind": "git", "url": strip_url_credentials(location.url)}
            if location.rev:
                where["rev"] = location.rev
            commit = in_lock.get(key, {}).get("location", {}).get("commit")
            if commit:
                # The commit the lockfile pins it at, whatever `rev` is now
                where["commit"] = commit
            via = "rev"
        else:
            where = {
                "kind": "path",
                "path": entry["path"],
                "value": location.path.as_posix(),
            }
            commit = in_lock.get(key, {}).get("location", {}).get("commit")
            if commit:
                # The commit of the snapshot the lockfile pins it at
                where["commit"] = commit
            via = "path"
        record = {
            "id": known_as(location, known_pipelines),
            "via": via,
            "location": where,
        }
        if record["id"] != key:
            # The name the pipeline knows it by, which its lockfile and
            # snapshots use, when it is not its ID in this build
            record["key"] = key
        if entry.get("mode"):
            record["mode"] = entry["mode"]
        if in_lock.get(key, {}).get("snapshot"):
            record["snapshot"] = in_lock[key]["snapshot"]
        if in_lock.get(key, {}).get("pinned_from"):
            record["pinned_from"] = in_lock[key]["pinned_from"]
        if pinned.get(key):
            record["pinned_hash"] = pinned[key]
        records.append(record)
    return sorted(records, key=lambda record: record["id"])


def _add_recorded_commits(dependencies: list[dict], was: object) -> None:
    """Give each dependency of a version laid out from the store the commit its snapshot recorded.

    A snapshot holds no ``chartbook.lock``, so the manifest alone would leave
    the version's site with nothing to say after "pinned at".

    :param was: The pipeline's own record in the snapshot's index. Anyone can
        write a store, so a commit is taken only where it is written as one.
    """
    recorded = was.get("dependencies") if isinstance(was, dict) else None
    commits = {}
    for entry in recorded if isinstance(recorded, list) else []:
        location = entry.get("location") if isinstance(entry, dict) else None
        commit = location.get("commit") if isinstance(location, dict) else None
        if isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit):
            commits[str(entry.get("key") or entry.get("id"))] = commit
    for dependency in dependencies:
        commit = commits.get(dependency.get("key") or dependency["id"])
        if commit and "commit" not in dependency["location"]:
            dependency["location"]["commit"] = commit


def _add_what_it_shows(
    record: dict, body: str, name: str, declared: list, pipeline_id: str, dependencies: Mapping[str, dict], known_pipelines: Mapping[str, Path], locked,
) -> None:
    """Add to a claim's ``inputs`` what its text shows and cites the numbers of (:func:`chartbook.crosslinks.rests_on`): it comes from that, whether its ``depends_on`` says so too or not."""
    from chartbook import crosslinks

    inputs = list(record.get("inputs") or [])
    shown = [ref for ref in crosslinks.rests_on(body, name) if _input_id(ref, pipeline_id, dependencies, known_pipelines) not in (*inputs, record["id"])]
    if shown:
        record["inputs"] = [*inputs, *(_input_id(ref, pipeline_id, dependencies, known_pipelines) for ref in shown)]
        pinned = _pinned_inputs([*declared, *shown], dependencies, known_pipelines, locked)
        if pinned:
            record["pinned_inputs"] = pinned


def _pinned_inputs(
    references: Iterable[AssetRef],
    dependencies: Mapping[str, dict],
    known_pipelines: Mapping[str, Path],
    locked,
) -> dict:
    """The content hash the lockfile pins each cross-pipeline input at.

    Keyed by the input's ID as ``inputs`` writes it. An input of this
    pipeline's own, and one that is not pinned, is not in it.

    This says what is pinned, which is what code that asks for the input
    is given. It is not a record of what one particular training run read;
    that comes with build records.
    """
    if locked is None:
        return {}
    pinned = {}
    for reference in references:
        if reference.is_local:
            continue
        try:
            location = locate_pipeline(reference.pipeline_id, dependencies=dependencies)
        except (KeyError, ValueError):
            continue
        record = locked.assets.get(str(reference.in_pipeline(location.id)))
        if record and record.get("content_hash"):
            written_as = reference.in_pipeline(known_as(location, known_pipelines))
            pinned[str(written_as)] = record["content_hash"]
    return pinned


#: Files over this many megabytes get no ``last_dates``: two dates are not worth reading the whole file for.
DEFAULT_SIZE_THRESHOLD_MB = 50.0

#: What a snapshot's own index recorded of an asset that a version laid out
#: from the store has no file of: taken as it is, so no data is read.
RECORDED_FACTS = (
    "content_hash", "size_bytes", "files", "file_count", "extensions", "columns", "row_count",
    "date_range", "glimpse", "last_dates", "preview", "definition_hash", "spec_hash", "method_hash", "code_hash", reviewed.SAME_TEXT,
    "links_out", "cited_by", "body", "values", "table", "key_col", "units", "bounds",
    "verified_by", "provenance", "key_cols", "tier", "data_format", "data_path", "preview_path", "tex",
)


def _from_the_stored_index(stored: Optional[Mapping[str, dict]], asset_id: str, facts: dict) -> Optional[dict]:
    """The snapshot's own record of an asset whose file is not in a laid-out version; None when there is a file, or no such record.

    A built asset has a ``content_hash``; a table or a query in a source has
    a ``definition_hash`` instead, and in a laid-out version its manifest
    names a parquet file that is not laid out either.
    """
    if not stored or "content_hash" in facts:
        return None
    was = stored.get(asset_id)
    if not isinstance(was, dict) or not (isinstance(was.get("content_hash"), str) or isinstance(was.get("definition_hash"), str)):
        return None
    return was


#: When a file was written, as an index records it.
_MODIFIED_AT = "%Y-%m-%dT%H:%M:%SZ"


def stored_modified_at(was: object) -> Optional[str]:
    """When a stored index says an asset's file was written; None when it says nothing of the shape ChartBook writes, as anyone can write a store."""
    location = was.get("location") if isinstance(was, dict) else None
    modified = location.get("modified_at") if isinstance(location, dict) else None
    if not isinstance(modified, str) or len(modified) != 20:
        return None
    try:
        datetime.strptime(modified, _MODIFIED_AT)
    except ValueError:
        return None
    return modified


#: How the last dates a page shows are written: a date and time, or N/A.
_LAST_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?)?|N/A( \(large file\))?)\Z")


def _well_formed(key: str, value: object) -> bool:
    """Whether a value a stored index gives for *key* has the shape the writers read: anyone can write a store, so each is checked, and one that is not is left out."""
    from chartbook.files import _inside
    from chartbook.utils import GLIMPSE_MAX_CHARS

    def text(v, longest=1000):
        return isinstance(v, str) and len(v) <= longest

    def path_inside(v):  # a path inside the asset, and nothing else: no `..`, no root, no drive
        return text(v, 4096) and _inside(v)

    def count(v):
        return isinstance(v, int) and not isinstance(v, bool) and v >= 0

    if key in ("content_hash", "definition_hash", "spec_hash", "method_hash", "code_hash"):
        return text(value, 200)
    if key == reviewed.SAME_TEXT:
        return isinstance(value, list) and len(value) <= 2 and all(text(one, 200) for one in value)
    if key == "review_rules_not_met":
        return isinstance(value, list) and len(value) <= 20 and all(isinstance(one, dict) and set(one) == {"scope", "rule"} and all(text(v, 200) for v in one.values()) for one in value)
    if key == "not_as_stored":
        return isinstance(value, list) and len(value) <= 50 and all(isinstance(one, dict) and set(one) == {"typed", "stored"} and all(text(v) for v in one.values()) for one in value)
    if key == "body":
        return text(value, 200_000)
    if key == "key_col":
        return text(value, 200)
    if key == "key_cols":
        return isinstance(value, list) and 0 < len(value) <= 50 and all(text(v, 200) for v in value)
    if key == "tier":
        return value in (1, 2, 3)
    if key == "tex":
        from chartbook import texir

        return texir.well_formed(value)
    if key == "data_format":
        return value in ("csv", "toml", "inline", "display")
    if key in ("data_path", "preview_path"):
        return path_inside(value)
    if key in ("links_out", "cited_by"):
        return isinstance(value, list) and all(text(v, 512) for v in value)
    if key in ("values", "table", "units", "bounds", "provenance"):
        return isinstance(value, dict)
    if key == "verified_by":
        return isinstance(value, list) and all(isinstance(v, dict) for v in value)
    if key in ("size_bytes", "row_count", "file_count"):
        return count(value)
    if key == "columns":
        return isinstance(value, list) and all(
            isinstance(c, dict) and text(c.get("name")) and text(c.get("dtype")) for c in value
        )
    if key == "files":
        return isinstance(value, list) and all(
            isinstance(f, dict) and path_inside(f.get("path")) and count(f.get("size_bytes"))
            and ("content_hash" not in f or text(f.get("content_hash"), 200))
            and ("row_count" not in f or count(f.get("row_count")))
            and ("partitions" not in f or (isinstance(f["partitions"], dict) and all(text(k) and text(v) for k, v in f["partitions"].items())))
            for f in value
        )
    if key == "extensions":
        return isinstance(value, dict) and all(text(k) and count(v) for k, v in value.items())
    if key == "date_range":
        return isinstance(value, dict) and text(value.get("first"), 64) and text(value.get("last"), 64)
    if key == "glimpse":
        return text(value, GLIMPSE_MAX_CHARS + 100)
    if key == "last_dates":
        return isinstance(value, dict) and all(isinstance(value.get(k), str) and _LAST_DATE.match(value[k]) for k in ("min", "max"))
    if key == "preview":
        return (
            isinstance(value, dict) and path_inside(value.get("path")) and value.get("kind") in ("text", "image")
            and ("text" not in value or text(value["text"], 64_000))
        )
    return False


def _recorded_facts(was: dict) -> dict:
    """What is taken from a snapshot's own record of an asset (:data:`RECORDED_FACTS`), each of the shape the writers read (:func:`_well_formed`); anyone's text, shown as text."""
    return {key: copy.deepcopy(was[key]) for key in RECORDED_FACTS if key in was and _well_formed(key, was[key])}


def _record_what_a_page_shows(record: dict, resolved: str, entry: dict, size_threshold: float) -> None:
    """Record a dataframe's glimpse and the last dates its page shows, read here once, so that no page reads the file.

    The glimpse is the first rows as text (:func:`chartbook.utils.get_dataframe_glimpse`);
    ``last_dates`` the least and greatest of each column's last non-null
    date (:func:`chartbook.utils.most_recent_valid_datapoints`), left out
    when they cannot be read. A version rendered from the store shows these
    from its snapshot's index, with the data not laid out.
    """
    import polars as pl

    from chartbook.utils import cap_glimpse, get_dataframe_glimpse, most_recent_valid_datapoints

    record["glimpse"] = cap_glimpse(get_dataframe_glimpse(Path(resolved), entry.get("format"), entry.get("read_options")))
    try:
        first, last = most_recent_valid_datapoints(
            Path(resolved), entry.get("date_col", "") or "", size_threshold, entry.get("format"), entry.get("read_options")
        )
    except (Exception, pl.exceptions.PanicException):  # noqa: BLE001 - a page shows no dates then, as before
        return
    record["last_dates"] = {"min": str(first), "max": str(last)}


def stored_index_records(base_dir: Path) -> dict:
    """The records of the index a laid-out version carries, by ID; empty unless the folder is one (:func:`chartbook.identity.read_version_file`).

    ``chartbook.snapshot.materialize`` lays the snapshot's own ``index.json``
    at ``_chartbook/index.json``. A version rendered for a catalog has its
    documents, charts and notebooks and not its data, and the build of its
    site takes what this index recorded of each dataframe, files asset and
    model (:data:`RECORDED_FACTS`).
    """
    from chartbook.identity import read_version_file

    if not read_version_file(base_dir):
        return {}
    saved = Path(base_dir) / "_chartbook" / INDEX_FILE
    try:
        stored = jsonfile.loads(saved.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    records = stored.get("records") if isinstance(stored, dict) else None
    if not isinstance(records, list):
        return {}
    return {r["id"]: r for r in records if isinstance(r, dict) and isinstance(r.get("id"), str)}


def _asset_records(
    kind: str,
    name: str,
    entry: dict,
    pipeline_id: str,
    base_dir: Path,
    cache: Optional[hashing.HashCache],
    dependencies: Mapping[str, dict],
    known_pipelines: Mapping[str, Path],
    locked=None,
    stored: Optional[Mapping[str, dict]] = None,
    size_threshold: float = DEFAULT_SIZE_THRESHOLD_MB,
    manifest: Optional[Mapping] = None,
) -> list[dict]:
    """The record for one asset, followed by its series if it is a dataframe.

    :param manifest: The manifest that *entry* is in (:func:`chartbook.hashing.asset_spec_dict`).
    :param stored: The records of the snapshot's own index, by ID, when the
        folder is a version laid out from the store without its data files
        (:func:`stored_index_records`): an asset whose file is not here
        takes what that index recorded of it, and no data is read.
    :param size_threshold: Files over this many megabytes get no
        ``last_dates`` (:func:`chartbook.utils.most_recent_valid_datapoints`).
    """
    ref = AssetRef(kind=kind, name=name).in_pipeline(pipeline_id)
    record = _head(kind, ref, pipeline_id, entry)
    if entry.get("publish") is False:
        record["publish"] = False
    facts, content = _located_facts(
        base_dir, entry.get("path"), cache, list_files=(kind == "model")
    )
    record.update(facts)
    was = _from_the_stored_index(stored, str(ref), facts)
    if was is not None:
        # A version laid out from the store without its data: the snapshot's
        # own index described the files when it had them, and that is shown
        record.update(_recorded_facts(was))
        if isinstance(was.get("content_hash"), str):
            facts["content_hash"] = was["content_hash"]  # a table or query has a definition_hash instead
        modified = stored_modified_at(was)
        if modified and "location" in record:
            record["location"]["modified_at"] = modified
    series: list[dict] = []
    skip: tuple = ()
    resolved = (facts.get("location") or {}).get("resolved_path")
    for key in sorted(_RESERVED_KEYS & set(entry)):
        warnings.warn(
            f"{base_dir / 'chartbook.toml'}: [{KIND_TABLES[kind]}.{name}] {key}: left out of the index, which "
            f"uses that name for the files an asset is made of. Rename the field to keep it.",
            stacklevel=2,
        )
    if kind == "file" and content is not None and not content.files and not _names_one_file(resolved):
        # A folder with no file in it, or none but what the system writes:
        # not built, as check and a snapshot have it, and no hash of nothing
        for key in ("content_hash", "size_bytes"):
            record.pop(key, None)
        record["location"].pop("modified_at", None)
    elif kind == "file" and content is not None:
        # What the page lists and counts: the files, and how many of each type
        from chartbook.files import count_by_extension, listing_root, preview_of

        listed = _listed_files(content, resolved)
        record["file_count"] = listed["file_count"]
        record["extensions"] = count_by_extension([entry.path for entry in content.files] or [Path(resolved).name])
        record["files"] = listed["files"]
        # And what its page previews, the first lines of the first text file,
        # recorded here so that a version rendered from the store shows it
        shown = preview_of(record["files"], listing_root(resolved))
        if shown is not None:
            record["preview"] = {"path": shown["path"], "kind": shown["kind"]}
            if shown["kind"] == "text":
                record["preview"]["text"] = shown["text"]
    elif kind == "dataframe" and content is not None and content.files:
        # A dataframe of many parts: each, with its rows, for its page
        record.update(_listed_files(content, resolved, rows=True))

    # Unified lineage across all 8 asset kinds (depends_on -> inputs & pinned_inputs)
    depends_refs = list(entry.get("_depends_on") or [])
    if not depends_refs and isinstance(entry.get("depends_on"), list):
        for raw_dep in entry["depends_on"]:
            if isinstance(raw_dep, str) and raw_dep.strip():
                try:
                    depends_refs.append(parse_asset_ref(raw_dep.strip(), require_kind=False))
                except ValueError:
                    pass
    if depends_refs or isinstance(entry.get("depends_on"), list):
        record["inputs"] = [
            _input_id(reference, pipeline_id, dependencies, known_pipelines)
            for reference in depends_refs
        ]
        pinned = _pinned_inputs(depends_refs, dependencies, known_pipelines, locked)
        if pinned:
            record["pinned_inputs"] = pinned

    if kind == "dataframe":
        skip = ("series",)  # series become Series records below
        described = None
        if entry.get("table") or entry.get("query"):
            # In a source: no file, so no content hash. The definition is
            # hashed instead, and the engine describes the columns.
            record.update(_source_facts(entry))
            described = _describe_in_source(entry, f"{base_dir / 'chartbook.toml'}: [dataframes.{name}]")
            if described is not None:
                record["definition_hash"] = _definition_hash(
                    record["location"], described[0], (entry.get("_source") or {}).get("url")
                )
                # What its page shows, recorded as a file's is: a version rendered from the store opens no engine
                from chartbook.utils import source_glimpse

                record["glimpse"] = source_glimpse(record, base_dir)
        elif was is not None:
            # What the snapshot's index recorded, with its glimpse and dates (_recorded_facts)
            columns_were, rows_were = was.get("columns"), was.get("row_count")
            # Anyone can write a store: its facts are of the shape the writers read, or left out
            if _well_formed("columns", columns_were) and _well_formed("row_count", rows_were):
                described = (copy.deepcopy(columns_were), rows_were)
        elif "content_hash" in facts:
            described = _describe_file(facts["location"]["resolved_path"], entry)
            if described is not None:
                _record_what_a_page_shows(record, facts["location"]["resolved_path"], entry, size_threshold)
        columns = None
        where = f"{base_dir / 'chartbook.toml'}: [dataframes.{name}]"
        if described is not None:
            columns, record["row_count"] = described
            record["columns"] = columns
            date_col = entry.get("date_col")
            if date_col and date_col not in {c["name"] for c in columns}:
                warnings.warn(
                    f"{where}: date_col is {date_col!r}, which the dataframe "
                    f"does not have. Its columns are: "
                    f"{', '.join(c['name'] for c in columns[:12])}"
                    f"{', ...' if len(columns) > 12 else ''}.",
                    stacklevel=2,
                )
        series = _series_records(ref, entry, columns, where)
        date_col = entry.get("date_col")
        if was is not None:
            pass  # date_range came with the recorded facts, or there was none
        elif date_col and "content_hash" in facts and columns and date_col in {c["name"] for c in columns}:
            span = _date_range(facts["location"]["resolved_path"], date_col, entry)
            if span:
                record["date_range"] = span
        elif date_col and record.get("location", {}).get("kind") in ("table", "query") and columns:
            span = _describe_span_in_source(entry, date_col)
            if span:
                record["date_range"] = span
                record["last_dates"] = {"min": span["first"], "max": span["last"]}  # as a table's page shows them
    elif kind in ("note", "notebook"):
        if isinstance(entry.get("collection"), str) and entry["collection"].strip():
            record["collection"] = entry["collection"].strip()
        if entry.get("lead") is True:
            record["lead"] = True
        if isinstance(entry.get("order"), (int, float)) and not isinstance(entry.get("order"), bool):
            import math

            if math.isfinite(entry["order"]):
                record["order"] = entry["order"]
        if kind == "note" and entry.get("path") and "docs" not in entry:
            if str(entry["path"]).lower().endswith(".ipynb"):
                record["format"] = "notebook"
            else:
                # A note is its own write-up
                entry = {**entry, "docs_path": entry["path"]}
    elif kind == "model":
        metrics = _model_metrics(base_dir, name, entry)
        if metrics is not None:
            record["metrics"] = jsonfile.in_words(metrics)
        versions = _model_versions(base_dir, name, entry)
        if versions:
            record["versions"] = versions
        stale = _model_staleness(base_dir, name, entry)
        if stale is not None:
            # Then, now, and the comparison: keyed alike, so a reader of the
            # record needs nothing else to say which input moved from what
            record["trained_with"] = stale.trained_with
            record["inputs_now"] = stale.now
            record["stale_inputs"] = stale.stale
    elif kind == "claim":
        from chartbook import claims as claims_mod

        skip = ("body", "body_path")
        data_format = hashing.claim_data_format(entry)
        body_text = ""
        if isinstance(entry.get("body"), str):
            body_text = entry["body"]
        elif isinstance(entry.get("body_path"), str):
            bp = base_dir / entry["body_path"]
            if bp.is_file():
                try:
                    body_text = bp.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    body_text = ""
        elif was is not None and isinstance(was.get("body"), str):
            body_text = was["body"]
        record["body"] = body_text
        _add_what_it_shows(record, body_text, name, depends_refs, pipeline_id, dependencies, known_pipelines, locked)

        loc: dict[str, Any] = {"kind": "claim", "data_format": data_format}
        payload_rel: Optional[str] = None
        if data_format == "toml" and isinstance(entry.get("data_path"), str):
            payload_rel = entry["data_path"]
        elif data_format == "csv" and isinstance(entry.get("table_path"), str):
            payload_rel = entry["table_path"]
        if payload_rel is not None:
            loc["path"] = payload_rel
            resolved_p = os.path.normpath(base_dir / payload_rel)
            loc["resolved_path"] = resolved_p
            mod = _modified_at(resolved_p)
            if mod:
                loc["modified_at"] = mod
        if isinstance(entry.get("body_path"), str):
            loc["body_path"] = entry["body_path"]
            if "modified_at" not in loc:
                mod = _modified_at(os.path.normpath(base_dir / entry["body_path"]))
                if mod:
                    loc["modified_at"] = mod
        if isinstance(entry.get("provenance_path"), str):
            loc["provenance_path"] = entry["provenance_path"]
        record["location"] = loc

        # Compute spec_hash and canonical bundle content_hash
        try:
            spec_hash, bundle_hash = hashing.hash_claim(entry, base_dir, body_text=body_text)
            record["spec_hash"] = spec_hash
            record["method_hash"] = hashing.claim_hashes(hashing.claim_definition_bytes(entry, base_dir, body_text=body_text), entry)["method_hash"]
            _note_the_other_hash(record, bundle_hash)
            record["content_hash"] = bundle_hash.content_hash
            record["size_bytes"] = bundle_hash.size_bytes
        except OSError:
            pass

        # Embed small plain-text payload into index.json for zero-data-read catalogs & diffs
        try:
            if data_format == "toml" and payload_rel is not None:
                p = base_dir / payload_rel
                if p.is_file():
                    items = claims_mod.parse_toml_payload(claims_mod.read_data_file(p), where=str(p))
                    cdata = claims_mod.ClaimData(
                        ref=str(ref), name=record.get("name", name), body=body_text,
                        data_format=data_format, items=items,
                    )
                    vals_idx = cdata.values_for_index()
                    if vals_idx is not None:
                        record["values"] = vals_idx
            elif data_format == "inline":
                raw_inline = entry.get("data") if "data" in entry and entry["data"] is not None else entry.get("values") or {}
                items = claims_mod.parse_toml_payload(raw_inline, where=f"[claims.{name}.data]")
                cdata = claims_mod.ClaimData(
                    ref=str(ref), name=record.get("name", name), body=body_text,
                    data_format=data_format, items=items,
                )
                vals_idx = cdata.values_for_index()
                if vals_idx is not None:
                    record["values"] = vals_idx
            elif data_format == "csv" and payload_rel is not None and entry.get("key_col"):
                p = base_dir / payload_rel
                if p.is_file():
                    tbl = claims_mod.parse_csv_payload(
                        p,
                        entry["key_col"],
                        units_map=entry.get("units"),
                        bounds_map=entry.get("bounds"),
                        where=str(p),
                        warn_size=False,
                    )
                    record["table"] = tbl.to_index_dict()
        except claims_mod.NotUtf8Error as error:
            warnings.warn(f"[claims.{name}]: its data is left out of the index: {error}", UserWarning, stacklevel=2)
        except (OSError, ValueError):
            pass

    if kind == "chart":
        if isinstance(entry.get("preview_path"), str) and entry["preview_path"].strip():
            record["preview_path"] = entry["preview_path"]
        from chartbook import textcharts

        if textcharts.is_text(entry, name):
            # Of its inputs, the one it is drawn from; and what it calls its lines, which that one may declare
            with contextlib.suppress(OSError, ValueError, TypeError):
                record["drawn_from"] = _input_id(parse_asset_ref(entry["data"].strip()), pipeline_id, dependencies, known_pipelines)
                record["drawn_words"] = (was or {}).get("drawn_words") or hashing.words_drawn(name, entry, manifest, base_dir)

    if kind == "table":
        _table_facts(record, entry, base_dir, ref, name, stored)

    if kind != "claim" and not (kind == "table" and hashing.table_is_structured(entry)):
        from chartbook import code

        try:
            spec_hash, typed = hashing.definition_hashes(kind, entry, base_dir, name=name, manifest=manifest)
            # A version laid out from the store has the hash that was recorded of it, by the ChartBook of its day
            other = {spec_hash: typed, typed: spec_hash}.get(record.setdefault("spec_hash", spec_hash))
            if other and spec_hash != typed:
                record[reviewed.OTHER_HASH] = other
            if kind not in code.TEXTS:
                record.setdefault("method_hash", hashing.method_hash(kind, entry, base_dir, name=name, manifest=manifest))
        except OSError:
            pass

    return [_finish(record, entry, skip=skip, base_dir=base_dir, cache=cache), *series]


def _note_its_method(record: dict, entry: dict) -> None:
    """Note the hash of a structured table's method, where it is another than its ``spec_hash``."""
    found = hashing.method_of_a_table(record["spec_hash"], entry)
    if found != record["spec_hash"]:
        record["method_hash"] = found


def _note_the_other_hash(record: dict, bundle: hashing.ContentHash) -> None:
    """Note, while the index is made, the hash of a claim's or a table's definition as typed, where it is another than its ``spec_hash`` (:data:`chartbook.reviewed.OTHER_HASH`)."""
    typed = next((file.content_hash for file in bundle.files if file.path == "definition.json"), None)
    if typed and typed != record["spec_hash"]:
        record[reviewed.OTHER_HASH] = typed


def _table_facts(
    record: dict, entry: dict, base_dir: Path, ref: AssetRef, name: str, stored: Optional[Mapping[str, dict]] = None
) -> None:
    """What a ``[tables.*]`` record says beyond its display file: its tier, and a structured table's data and hashes.

    A Tier 1 table is the file it is. A structured one (Tier 2 and 3) is
    hashed as its bundle (:func:`chartbook.hashing.hash_table`), so its
    ``content_hash`` is its snapshot's, and its data is embedded as a
    claim's is, so a catalog shows and diffs it without reading a file.
    """
    from chartbook import claims as claims_mod

    data_format = hashing.table_data_format(entry)
    tier = 1 if data_format == "display" else (2 if hashing.table_data_file(entry) == entry.get("path") else 3)
    record["tier"] = tier
    record["data_format"] = data_format
    _tex_facts(record, entry, base_dir, (stored or {}).get(str(ref)))
    if isinstance(entry.get("preview_path"), str) and entry["preview_path"].strip():
        record["preview_path"] = entry["preview_path"]
    if tier == 1:
        return
    key_cols = entry.get("key_cols") or ([entry["key_col"]] if isinstance(entry.get("key_col"), str) else None)
    if key_cols:
        record["key_cols"] = list(key_cols)
    data_file = hashing.table_data_file(entry)
    if data_file is not None and tier == 3:
        record["data_path"] = data_file
    try:
        spec_hash, bundle = hashing.hash_table(entry, base_dir)
    except OSError:
        return
    record["spec_hash"] = spec_hash
    _note_its_method(record, entry)
    _note_the_other_hash(record, bundle)
    if data_file is None or (base_dir / data_file).is_file():
        record["content_hash"] = bundle.content_hash
        record["size_bytes"] = bundle.size_bytes
    else:
        for key in ("content_hash", "size_bytes"):
            record.pop(key, None)
    try:
        if data_format == "csv" and key_cols and data_file is not None and (base_dir / data_file).is_file():
            table = claims_mod.parse_csv_payload(
                base_dir / data_file, key_cols, units_map=entry.get("units"), bounds_map=entry.get("bounds"),
                where=str(base_dir / data_file), warn_size=False,
            )
            record["table"] = table.to_index_dict()
        elif data_format in ("toml", "inline"):
            if data_format == "toml":
                if data_file is None or not (base_dir / data_file).is_file():
                    return
                from chartbook import tomlfile as _tomlfile

                raw = _tomlfile.read(base_dir / data_file)
            else:
                raw = entry.get("data") or {}
            items = claims_mod.parse_toml_payload(raw, where=f"[tables.{name}]")
            values = claims_mod.ClaimData(ref=str(ref), name=name, body="", data_format=data_format, items=items).values_for_index()
            if values is not None:
                record["values"] = values
    except claims_mod.NotUtf8Error as error:
        # Not left out unsaid: the site would show the table with no data and no word why
        warnings.warn(f"[tables.{name}]: its data is left out of the index: {error}", UserWarning, stacklevel=2)
    except (OSError, ValueError):
        pass  # `chartbook run --check` says what is wrong with the data


def _tex_facts(record: dict, entry: dict, base_dir: Path, was: object = None) -> None:
    """A ``.tex`` table read into the IR a page draws without TeX (:mod:`chartbook.texir`), each ``\\cbcheck`` cell given a tip.

    The tip says what the checked value is and whether the number written
    matches it, as ``chartbook run --check`` would. A file past the IR's
    bounds, or with no table in it, is recorded with no IR: its page shows
    its ``preview_path``, if it has one.

    :param was: The snapshot's own record of the table, when *base_dir* is a
        version laid out from the store. Its tips are taken: a version has
        no lockfile where git does not keep it, so a value of another
        pipeline cannot be looked up there, and the tip said that
        ``chartbook.lock`` was missing from a temporary folder of whoever
        built the site.
    """
    from chartbook import texir
    from chartbook.identity import read_version_file
    from chartbook.units import as_stored

    display = entry.get("path")
    if not isinstance(display, str) or not display.lower().endswith(".tex"):
        return
    path = base_dir / display
    if not path.is_file():
        return
    try:
        ir = texir.read(path)
    except (OSError, texir.TexTableError):
        return
    checked = [cell for row in ir["rows"] for cell in row["cells"] if "check" in cell]
    a_version = bool(checked) and bool(read_version_file(base_dir))
    recorded = was.get("tex") if a_version and isinstance(was, dict) else None
    if recorded is not None and texir.well_formed(recorded) and _without_tips(recorded) == ir:
        record["tex"] = copy.deepcopy(recorded)
        return
    if checked:
        try:
            from chartbook import claims as claims_mod

            results = claims_mod.check_tex_files([path], base_dir, follow_inputs=False)
        except Exception:  # noqa: BLE001 - a tip is a help; `chartbook run --check` says what is wrong
            results = []
        # Each cell is given its own citation's result, never another's of the same ref: the cells citing
        # one ref and the citations of it are each in reading order, so the i-th cell is the i-th citation.
        # Where the file cites it elsewhere too (outside the table), they cannot be paired: a cell is then
        # said to be checked only if every citation of the ref is
        by_ref: dict[str, list] = {}
        for result in results:
            by_ref.setdefault(texir.unescape_ref(result.hit.raw_ref), []).append(result)
        cells_by_ref: dict[str, int] = {}
        for cell in checked:
            cells_by_ref[cell["check"]] = cells_by_ref.get(cell["check"], 0) + 1
        seen: dict[str, int] = {}
        for cell in checked:
            ref_results = by_ref.get(cell["check"]) or []
            if not ref_results:
                continue
            at = seen.get(cell["check"], 0)
            seen[cell["check"]] = at + 1
            if len(ref_results) == cells_by_ref[cell["check"]]:
                result = ref_results[at]
            else:
                result = next((r for r in ref_results if not r.ok), ref_results[0])
            if result.resolved_ref is not None and result.stored_value is not None:
                unit = f" {result.stored_unit}" if result.stored_unit else ""
                said = f"{result.resolved_ref} = {as_stored(result.stored_value)}{unit}"
                tip = f"{said} (checked)" if result.ok else f"{said}: {result.message}"
            elif a_version:
                continue  # not compared here, and nothing of the reader's to put right
            else:
                tip = result.message
            cell["tip"] = texir.no_line_ends(tip)[: texir.MAX_TIP]
    record["tex"] = ir


def _without_tips(ir: dict) -> dict:
    """A table's IR as its file alone gives it."""
    return {**ir, "rows": [
        {**row, "cells": [{key: value for key, value in cell.items() if key != "tip"} for cell in row["cells"]]} for row in ir["rows"]
    ]}


def _model_staleness(base_dir: Path, name: str, entry: dict):
    """Whether the model file was trained on what its inputs are now; None if nothing can be said."""
    from chartbook.models import staleness

    return staleness(base_dir, name, entry)


def _model_versions(base_dir: Path, name: str, entry: dict) -> list[dict]:
    """A model's versions, oldest first: what the snapshots on this machine kept."""
    from chartbook.models import versions_in

    aliases = entry.get("aliases") if isinstance(entry.get("aliases"), dict) else {}
    return [version.to_dict() for version in versions_in(base_dir, name, aliases)]


def _model_metrics(base_dir: Path, name: str, entry: dict) -> Optional[dict]:
    """A model's scores, read from its metrics file if that is there and well formed."""
    from chartbook.models import read_metrics

    declared = entry.get("metrics_path")
    if not declared:
        return None
    metrics_file = base_dir / declared
    if not looking.is_file(metrics_file):
        return None
    try:
        return read_metrics(metrics_file)
    except (OSError, ValueError) as error:
        warnings.warn(
            f"{base_dir / 'chartbook.toml'}: [models.{name}]: its metrics are "
            f"left out of the index: {error}",
            stacklevel=3,
        )
        return None


def pipeline_records(
    pipeline_id: str,
    pipeline_manifest: dict,
    cache: Optional[hashing.HashCache] = None,
    known_pipelines: Optional[Mapping[str, Path]] = None,
    stored: Optional[Mapping[str, dict]] = None,
    size_threshold: float = DEFAULT_SIZE_THRESHOLD_MB,
    of_claims: Optional[list] = None,
) -> list[dict]:
    """The records for one pipeline: itself, then its assets.

    Assets come in the order dataframes, charts, notebooks, notes, models, files,
    each by name, and each dataframe is followed by its series.

    :param pipeline_id: The pipeline's ID in this build (a catalog's key).
    :param pipeline_manifest: Its loaded manifest.
    :param cache: A hash cache, so unchanged files are not read again.
    :param known_pipelines: Every pipeline in this build, each ID and its
        directory (:func:`chartbook.manifest.get_pipeline_dirs`), so that
        another one of them is written by the ID it has here.
    :param stored: For a version laid out from the store, the records of its
        snapshot's own index, by ID (:func:`stored_index_records`); by
        default read from the folder when it is one.
    :param size_threshold: As for :func:`build_index`.
    :param of_claims: As for :func:`build_index`.
    """
    base_dir = Path(pipeline_manifest["pipeline_base_dir"])
    if stored is None:
        stored = stored_index_records(base_dir)
    known_pipelines = dict(known_pipelines or {})
    dependencies = pipeline_manifest.get("dependencies") or {}
    locked = _read_lock(base_dir) if dependencies else None
    project = pipeline_manifest["project"]

    assets: list[dict] = []
    for kind in ASSET_KINDS:
        table = KIND_TABLES[kind]
        entries = pipeline_manifest.get(table) or {}
        for name in sorted(entries):
            try:
                assets += _asset_records(
                    kind,
                    name,
                    entries[name],
                    pipeline_id,
                    base_dir,
                    cache,
                    dependencies,
                    known_pipelines,
                    locked,
                    stored,
                    size_threshold,
                    pipeline_manifest,
                )
            except ValueError as error:
                # A key that cannot be written as an address has no ID
                warnings.warn(
                    f"{base_dir / 'chartbook.toml'}: [{table}.{name}] is left "
                    f"out of the index: {error}",
                    stacklevel=2,
                )

    _add_the_lines_of_sources(assets, pipeline_manifest, base_dir, stored)
    record: dict = {
        "kind": "Pipeline",
        "version": RECORD_VERSION,
        "id": pipeline_id,
        "name": project["name"],
    }
    for key in ("description", "maintainer", "contributors", "repo_url", "site_url", "copyright", "logo", "favicon"):
        if project.get(key):
            record[key] = _jsonable(project[key])
    compatibility = project.get("os_compatibility")
    if compatibility:
        record["os_compatibility"] = (
            [compatibility] if isinstance(compatibility, str) else list(compatibility)
        )
    record["location"] = {"kind": "path", "value": base_dir.as_posix()}
    scripts = pipeline_manifest.get("scripts") or {}
    if not scripts and project.get("build"):
        scripts = {"build": project["build"]}
    if scripts:
        record["scripts"] = {name: scripts[name] for name in sorted(scripts)}
    if "dependencies" in pipeline_manifest:
        # Absent when the manifest has no [dependencies]; empty when it has
        # the table and nothing in it
        record["dependencies"] = _dependency_records(
            dependencies, known_pipelines, locked
        )
        _add_recorded_commits(record["dependencies"], stored.get(pipeline_id))
    if project.get("show_reviews") is False:
        record["show_reviews"] = False  # said only where they are not to be shown: a catalog reads it from a snapshot
    record["assets"] = [a["id"] for a in assets if a["kind"] != "Series"]
    record["docs"] = _docs({"docs_path": project.get("readme") or "./README.md"}, base_dir, cache)
    site = _site_pages(project, base_dir)
    if site is not None:
        record["site_dir"], record["site_pages"] = site
    changed = code_changed_at(pipeline_manifest)
    if changed:
        record["code_changed_at"] = changed
    code_files = _note_the_code(pipeline_manifest, base_dir, assets, stored, pipeline_id)
    if project.get("code"):
        record["code"] = project["code"]
    if code_files:
        record["code_files"] = code_files
    from chartbook.identity import read_version_file

    laid_out = read_version_file(base_dir)
    if isinstance(laid_out.get("commit"), str) and isinstance(laid_out.get("made_at"), str):
        # A version laid out from the store: which snapshot this folder is
        record["from_snapshot"] = {"commit": laid_out["commit"], "made_at": laid_out["made_at"]}
        if isinstance(laid_out.get("subdirectory"), str) and laid_out["subdirectory"]:
            record["from_snapshot"]["subdirectory"] = laid_out["subdirectory"]

    # Append-only, hash-bound, free-form [[review]] records (outside hashed asset bytes)
    review_records: list[dict] = []
    try:
        from chartbook import reviews as reviews_mod
        from chartbook.reviewed import NOT_AS_STORED

        by_id: dict[str, dict] = {a["id"]: a for a in assets if isinstance(a, dict) and isinstance(a.get("id"), str)}
        if locked is not None:
            for asset_id, lrec in locked.assets.items():
                by_id.setdefault(asset_id, lrec)
        for asset in assets:  # a version laid out from the store: as its snapshot's own index says
            said = (stored.get(asset["id"]) or {}).get(NOT_AS_STORED)
            if said and _well_formed(NOT_AS_STORED, said):
                asset[NOT_AS_STORED] = said
        found_reviews = reviews_mod.load_reviews(pipeline_manifest, base_dir, records_by_id=by_id, code_files=code_files)
        found_reviews = reviews_mod.hold_to_the_numbers(pipeline_manifest, base_dir, found_reviews, by_id, own=not stored, of_claims=of_claims)
        review_records = [r.to_record() for r in found_reviews]
        if (pipeline_manifest.get("policy") or {}).get("reviews"):
            from chartbook import audit

            audit.note_the_rules_not_met(assets, review_records, pipeline_manifest["policy"], pipeline_id)
    except ValueError as err:
        warnings.warn(f"{base_dir / 'chartbook.toml'}: reviews skipped in index: {err}", stacklevel=2)

    return [record, *assets, *review_records]


def _add_the_lines_of_sources(assets: list[dict], manifest: dict, base_dir: Path, stored: Mapping[str, dict]) -> None:
    """Give each chart the line that says where its data are from (:mod:`chartbook.sourcing`), as a paper and its page have it; of a version laid out from the store, as its snapshot's own index says."""
    from chartbook.sourcing import sources_line

    elsewhere: dict = {}
    for record in assets:
        if record["kind"] != "Chart":
            continue
        line = (stored.get(record["id"]) or {}).get("sources_line") if stored else sources_line("chart", record["ref"]["name"], manifest, base_dir, elsewhere)
        if isinstance(line, str) and 0 < len(line) <= 4000:
            record["sources_line"] = line


def _note_the_code(manifest: dict, base_dir: Path, assets: list[dict], stored: Mapping[str, dict], pipeline_id: str) -> dict[str, str]:
    """Give each asset that names its code the hash of it (:mod:`chartbook.code`), and return the files of all of them, each with its own.

    A version laid out from the store does not have the code: what its
    snapshot's own index says of it is taken.
    """
    from chartbook import code

    if stored:
        for record in assets:
            said = (stored.get(record["id"]) or {}).get("code_hash")
            if _well_formed("code_hash", said):
                record["code_hash"] = said
        files = (stored.get(pipeline_id) or {}).get("code_files")
        return {str(name): said for name, said in files.items() if isinstance(said, str)} if isinstance(files, dict) else {}
    try:
        files = code.in_folder(manifest, base_dir)
    except (OSError, ValueError) as error:
        warnings.warn(f"{base_dir / 'chartbook.toml'}: the code its assets name could not be read: {error}", stacklevel=2)
        return {}
    code.give_the_hashes(manifest, files, {record["id"].partition(":")[2]: record for record in assets})
    return files


def _add_snapshots(records: list[dict], store=None, notes=None) -> None:
    """Give each Pipeline record the snapshots of it that are in the store, newest first.

    Read from the store of the machine that builds the index, as a model's
    versions are; a catalog renders each as its own site
    (:mod:`chartbook.versions`). A store that cannot be read is said, and
    the records have no ``snapshots``.
    """
    pipelines = [record for record in records if record.get("kind") == "Pipeline"]
    if not pipelines and store is None:
        return  # with stores of its own, a catalog may have no pipeline because no record in them can be read, which is said
    from chartbook import snapshot as snapshots
    from chartbook.store import StoreError, StoreNotAvailableError, default_store
    from chartbook.versions import name_of

    try:
        store = store if store is not None else default_store()
        found, unreadable = snapshots.readable_snapshots(store)
    except StoreNotAvailableError:
        raise
    except (StoreError, ValueError, OSError) as error:
        warnings.warn(f"The snapshots in the store are not in the index: {error}", stacklevel=3)
        return
    if unreadable:
        lines, advice = snapshots.unread_said(unreadable)
        listed = "\n".join(f"  {line}" for line in _say.first(lines))
        warnings.warn(
            f"{_say.count(len(unreadable), 'snapshot record')} in the store cannot be read, and {'is' if len(unreadable) == 1 else 'are'} not shown:\n{listed}"
            + (f"\n{advice}" if advice else ""),
            stacklevel=3,
        )
    for _, why in snapshots.not_read_yet(store):
        warnings.warn(f"a snapshot in the store is not shown: {why}", stacklevel=3)
    by_pipeline: dict[str, list] = {}
    for taken in found:
        by_pipeline.setdefault(taken.pipeline, []).append(taken)
    for record in pipelines:
        listed = []
        from chartbook.hubs import read_whole, said_which, selected_snapshots
        own = selected_snapshots(found, record["id"], **said_which((notes or {}).get(record["id"])), complete=read_whole(store, unreadable)) if notes is not None else by_pipeline.get(record["id"], [])
        for taken in sorted(own, key=lambda t: t.made_at, reverse=True):
            entry = {"commit": taken.commit, "made_at": taken.made_at, "name": name_of(taken, found)}
            if hasattr(store, "name_of"):
                entry["store"] = store.name_of(taken.path)
            if taken.built_by_run:
                entry["built_by_run"] = True
            if taken.let_through:
                entry["let_through"] = taken.let_through
            if taken.tags:
                entry["tags"] = list(taken.tags)
            if taken.subdirectory:
                entry["subdirectory"] = taken.subdirectory
            listed.append(entry)
        if listed:
            record["snapshots"] = listed
    _add_trained_from(records, by_pipeline)


def _describe_from_the_store(records: list[dict], store=None) -> None:
    """Give a pipeline shown from the store alone what its newest snapshot's own index says of it.

    Its name, description and maintainer as plain text, and its repository
    and site when they are web addresses, as its owner wrote them at the
    newest snapshot (the one its page links to); its ``assets``, as that
    index lists them, with each one's name as plain text in
    ``asset_names``; nothing of its folder, which is not here. Anyone who
    can write to the store can write these, so they are only ever text:
    the writers show them as written and never read them as markup.
    """
    from chartbook import snapshot as snapshots
    from chartbook.identity import plain_line, web_link
    from chartbook.store import default_store

    from_store = [
        r for r in records
        if r.get("kind") == "Pipeline" and (r.get("location") or {}).get("kind") == "store" and r.get("snapshots")
    ]
    if not from_store:
        return
    store = store if store is not None else default_store()
    found, _ = snapshots.readable_snapshots(store)
    for record in from_store:
        newest = record["snapshots"][0]
        taken = next(
            (t for t in found if t.pipeline == record["id"] and t.commit == newest["commit"] and t.made_at == newest["made_at"]),
            None,
        )
        own = snapshots.stored_pipeline_record(taken, store) if taken is not None else {}
        stored = snapshots.stored_assets(taken, store, published_only=True) if taken is not None else []
        record["assets"] = [asset["id"] for asset in stored]
        from chartbook.hubs import dependency_records, metadata_present
        record["metadata_present"] = metadata_present(own)
        record["dependencies"] = dependency_records(own.get("dependencies", []), taken.inputs if taken else ())
        named = {asset["id"]: asset["name"] for asset in stored if asset["name"]}
        if named:
            record["asset_names"] = named
        for key, longest in (("name", 200), ("description", 2000), ("maintainer", 200)):
            text = plain_line(own.get(key), longest)
            if text:
                record[key] = text
        for key in ("repo_url", "site_url"):
            if web_link(own.get(key)):
                record[key] = web_link(own[key])
        # What an asset's page says of its pipeline besides: who else wrote it, where it runs, what builds it
        for key in ("contributors", "os_compatibility"):
            said = own.get(key)
            said = [said] if isinstance(said, str) else said if isinstance(said, list) else []
            said = [text for text in (plain_line(item, 200) for item in said[:50]) if text]
            if said:
                record[key] = said
        build = plain_line((own.get("scripts") or {}).get("build") if isinstance(own.get("scripts"), dict) else None, 500)
        if build:
            record["scripts"] = {"build": build}
        # What its assets' pages say of the code that makes them (chartbook.code.shown)
        named = own.get("code")
        named = [one for one in ([named] if isinstance(named, str) else named if isinstance(named, list) else [])[:200] if isinstance(one, str)]
        if named:
            record["code"] = named
        if isinstance(own.get("code_files"), dict):
            files = {name: said for name, said in own["code_files"].items() if _well_formed("code_hash", said)}
            if files:
                record["code_files"] = files
        changed = own.get("code_changed_at")
        if isinstance(changed, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)", changed):
            record["code_changed_at"] = changed


def _add_trained_from(records: list[dict], by_pipeline: dict) -> None:
    """Give each Model record trained on another pipeline's data the snapshot that held it.

    ``trained_with`` says the hash of each input when the model was trained,
    keyed by the name the model's pipeline knows the other one by. What it
    was trained on is the snapshot of that pipeline the model's own
    pipeline was pinned to then, as recorded by the first snapshot of the
    model's pipeline that held the model's bytes; failing that, the newest
    snapshot holding those bytes made no later than that one. ``trained_from``
    is keyed as ``inputs`` are, by the input's ID in this build.

    A snapshot's index is made before the snapshot is in the store, so that of
    the first snapshot to hold a model's bytes has no ``trained_with``: it is
    read here from that snapshot, which recorded it.
    """
    by_id = {record["id"]: record for record in records}
    for record in records:
        if record.get("kind") != "Model":
            continue
        pipeline_id = record.get("pipeline")
        pipeline = by_id.get(pipeline_id) or {}
        by_key = {
            dependency.get("key") or dependency.get("id"): dependency
            for dependency in pipeline.get("dependencies") or []
            if dependency.get("id")
        }
        local_model = record["id"].rpartition(":")[2]
        held = min(
            (
                t for t in by_pipeline.get(pipeline_id, [])
                if record.get("content_hash") and (t.assets.get(local_model) or {}).get("content_hash") == record["content_hash"]
            ),
            key=lambda t: t.made_at,
            default=None,
        )
        if not record.get("trained_with"):
            then = (held.assets.get(local_model) or {}).get("trained_on") if held is not None else None
            then = {k: v for k, v in then.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(then, dict) else {}
            if not then:
                continue
            record["trained_with"] = then
        pins_then = {
            entry.get("id"): ((entry.get("location") or {}).get("commit"), entry.get("snapshot"))
            for entry in (held.inputs if held is not None else [])
            if isinstance(entry, dict)
        }
        found = {}
        for input_key, content_hash in sorted(record["trained_with"].items()):
            key, _, local = input_key.rpartition(":")
            dependency = by_key.get(key)
            if dependency is None:
                continue
            owner = dependency["id"]
            holding = [
                taken for taken in by_pipeline.get(owner, [])
                if (taken.assets.get(local) or {}).get("content_hash") == content_hash
            ]
            chosen = next((t for t in holding if (t.commit, t.made_at) == pins_then.get(key)), None)
            if chosen is None:
                earlier = [t for t in holding if held is not None and t.made_at <= held.made_at]
                chosen = max(earlier, key=lambda t: t.made_at, default=None)
            if chosen is not None:
                found[f"{owner}:{local}"] = {"commit": chosen.commit, "made_at": chosen.made_at}
        if found:
            record["trained_from"] = found


def _site_pages(project: dict, base_dir: Path) -> Optional[tuple[dict, list[str]]]:
    """The pages a pipeline supplies for its own site, and the folder they are in.

    The folder is ``[project] site_dir``, or ``docs_src/site/`` when that
    exists; None when the pipeline supplies none. The pages are every
    Markdown file under it, by path relative to the folder, sorted. The
    build copies them beside the generated pages; a writer lists them in
    the front page's table of contents and reads ``index_toc.md`` if it is
    one of them.
    """
    resolved = project.get("_resolved_site_dir")
    if not resolved:
        return None
    from chartbook.sitefiles import site_pages

    folder = Path(resolved)
    pages = site_pages(folder)
    try:
        shown = Path(os.path.relpath(folder, base_dir)).as_posix()
    except ValueError:  # on another drive (Windows), where no relative path reaches it
        shown = folder.as_posix()
    where = {
        "path": shown,
        "resolved_path": folder.as_posix(),
    }
    return where, pages


def code_changed_at(pipeline_manifest: dict) -> Optional[str]:
    """When the pipeline's code last changed, as a docs build worked it out, in UTC.

    Present only when :func:`chartbook.manifest.apply_code_change_times` has
    run on the manifest, which a docs build does once per pipeline and
    remembers across incremental builds: the last commit that touched the
    source where it is committed and unmodified, else the newest
    modification time. An index built from a manifest as loaded says
    nothing here, rather than passing off a file's modification time as
    the code's history. The index asks git for nothing itself.
    """
    moment = pipeline_manifest.get("_code_changed_at")
    return moment if isinstance(moment, str) else None


def apply_code_times(index: dict, manifest: dict) -> dict:
    """Set each ``Pipeline`` record's ``code_changed_at`` from the manifest's code times.

    For a build that works the times out after the index is made, as an
    incremental build does once it knows which pipelines it reuses.
    """
    from chartbook.manifest import get_pipeline_manifest

    for record in index.get("records", []):
        if record.get("kind") != "Pipeline":
            continue
        try:
            pipeline_manifest = get_pipeline_manifest(manifest, record["id"])
        except KeyError:
            continue
        changed = code_changed_at(pipeline_manifest)
        if changed:
            record["code_changed_at"] = changed
    return index


def build_index(
    manifest: dict,
    *,
    cache: Optional[hashing.HashCache] = None,
    skip_pipelines: Iterable[str] = (),
    generated_at: Optional[datetime] = None,
    size_threshold: float = DEFAULT_SIZE_THRESHOLD_MB,
    of_claims: Optional[list] = None,
    links: bool = True,
) -> dict:
    """Build the index for a loaded manifest, pipeline or catalog.

    Same manifests and same files give the same index, apart from
    ``generated_at``: records are in a fixed order and so are their keys.
    A catalog's index also lists the snapshots in this machine's store, as a
    model's versions are read from it.

    A declared asset whose file does not exist still has a record; it has
    no ``content_hash``. The index says what the manifest declares, and
    ``chartbook run --check`` is what complains about missing files.

    :param manifest: The manifest, from :func:`chartbook.manifest.load_manifest`.
    :param cache: A hash cache, so unchanged files are not read again.
    :param skip_pipelines: Pipelines left out of this build altogether.
    :param generated_at: The time to record; defaults to now.
    :param size_threshold: Files over this many megabytes get no
        ``last_dates``: the same threshold the writer takes.
    :param of_claims: What :func:`chartbook.check.check_claims` has just found
        of this manifest, where the caller asked it.
    :param links: Whether it has what ``chartbook.links.toml`` links. Without,
        that file is not read, which may be one that cannot be.
    :returns: The full index, with ``resolved_path`` in each location. Pass
        it through :func:`published` before it leaves this machine.
    """
    cache = cache if cache is not None else hashing.HashCache()
    skipped = set(skip_pipelines)
    pipeline_ids = sorted(p for p in _working_pipeline_ids(manifest) if p not in skipped)
    project = manifest["project"]

    records: list[dict] = []
    if project["type"] == "catalog":
        catalog: dict = {
            "kind": "Catalog",
            "version": RECORD_VERSION,
            "id": project["id"],
            "name": project["name"],
        }
        if project.get("description"):
            catalog["description"] = project["description"]
        # Where the catalog is, as for a pipeline: a writer looks there for
        # the catalog's own template overrides. Dropped when published
        catalog["location"] = {"kind": "path", "value": Path(manifest["base_dir"]).resolve().as_posix()}
        catalog["pipelines"] = sorted((set(pipeline_ids) | set(manifest.get("store_pipelines", []))) - skipped)
        if manifest.get("policy"):
            catalog["policy"] = _jsonable(manifest["policy"])
        records.append(catalog)

    directories = get_pipeline_dirs(manifest)
    known_pipelines = {
        pipeline_id: directories[pipeline_id] for pipeline_id in pipeline_ids
    }
    for pipeline_id in pipeline_ids:
        records += pipeline_records(
            pipeline_id,
            get_pipeline_manifest(manifest, pipeline_id),
            cache,
            known_pipelines=known_pipelines,
            size_threshold=size_threshold,
            of_claims=of_claims,
        )
    if project["type"] == "catalog":
        # A pipeline the catalog names with no folder here is shown from the store
        for pipeline_id in manifest.get("store_pipelines") or []:
            if pipeline_id in skipped:
                continue
            records.append(
                {
                    "kind": "Pipeline",
                    "version": RECORD_VERSION,
                    "id": pipeline_id,
                    "name": pipeline_id,
                    "location": {"kind": "store"},
                    "assets": [],
                }
            )
        # A catalog shows every version of its pipelines; a pipeline's own site does not
        _add_snapshots(records, manifest.get("stores"), manifest.get("pipeline_notes"))
        _describe_from_the_store(records, manifest.get("stores"))

    by_id: dict = {}
    if project["type"] == "pipeline":
        # A version laid out from the store: each asset keeps the time its
        # file was written, which this folder's copies do not have
        by_id = stored_index_records(Path(manifest["base_dir"]))
        for record in records:
            modified = stored_modified_at(by_id.get(record["id"]))
            if modified:
                record.setdefault("location", {})["modified_at"] = modified
        from chartbook.links import provenance
        linked = provenance(manifest["base_dir"]) if links else []
        if linked:
            for record in records:
                if record.get("kind") == "Pipeline":
                    record["links"] = linked
    stores_info = None
    unpublished_ids: set[str] = set()
    policies: dict[str, Optional[dict]] = {}  # of each pipeline whose snapshot does not say which rules for reviews are not met
    if project["type"] == "catalog" and manifest.get("stores") is not None:
        from chartbook.hubs import enrich
        with manifest["stores"].reading():  # it asks the stores for each asset of each snapshot
            stores_info = enrich(records, manifest["stores"], manifest.get("pipeline_notes"), unpublished_out=unpublished_ids, policies_out=policies)
        from chartbook import snapshot as snapshots
        found, _ = snapshots.readable_snapshots(manifest["stores"])
        by_pipeline = {}
        for taken in found:
            by_pipeline.setdefault(taken.pipeline, []).append(taken)
        _add_trained_from(records, by_pipeline)
        for record in records:
            if record.get("kind") == "Catalog":
                record["stores"] = stores_info
    from chartbook import crosslinks, reviews as reviews_mod
    from chartbook.config import published_only_build

    published_only = project["type"] == "catalog" or published_only_build()
    if published_only:
        records, unpublished_ids = _apply_published_only_projection(records, unpublished_ids)

    # Re-evaluate cross-pipeline Review records once all catalog/hub asset records exist
    all_by_id = {
        r["id"]: r
        for r in records
        if isinstance(r, dict) and isinstance(r.get("id"), str) and r.get("kind") != "Review"
    }
    for rec in records:
        # A review of a whole dependency is of its pinned commit, said when it was read
        if isinstance(rec, dict) and rec.get("kind") == "Review" and rec.get("scope") != reviews_mod.PIPELINE_SCOPE:
            target = all_by_id.get(rec.get("asset", ""))
            if target is not None:
                now = reviews_mod.judged_again(rec, target)
                rec["current"], rec["status"] = now["current"], now["status"]
                rec.pop("hashed_before", None)  # of an index made before 0.9.2
                if now["why"]:
                    rec["why"] = now["why"]
                else:
                    rec.pop("why", None)
    if policies:
        from chartbook import audit

        for pipeline_id, policy in policies.items():
            audit.note_the_rules_of(records, manifest.get("policy") if policy is None else policy, pipeline_id)

    crosslinks.populate_backlinks(records, unpublished_ids=unpublished_ids if published_only else None)
    moment = generated_at or datetime.now(timezone.utc)
    result = {
        "schema": SCHEMA,
        "generated_at": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generator": {"name": "chartbook", "version": __version__},
        "root": project["id"],
        "records": records,
        **({"stores": stores_info} if stores_info is not None else {}),
    }
    if published_only and unpublished_ids:
        result["unpublished_ids"] = sorted(unpublished_ids)
    return result


def build_site_index(manifest: dict, **options) -> dict:
    """:func:`build_index` as a site shows it: without the reviews the site is not to show (:func:`chartbook.reviews.shown_on_sites`)."""
    from chartbook.config import stored_version_build
    from chartbook.reviews import hide_from_site

    index = build_index(manifest, **options)
    if manifest["project"]["type"] != "catalog" and not manifest["_policy_declared"] and not stored_version_build():
        from chartbook import audit
        from chartbook.check import active_policy

        # The rules of this machine's catalog hold for it, and the audit goes by them: a badge is not green where it fails
        try:
            audit.note_the_rules_of(index["records"], active_policy(manifest)[0], manifest["project"]["id"])
        except (OSError, ValueError) as error:
            if any(record.get("kind") == "Review" for record in index["records"]):
                warnings.warn(f"The badges of reviews do not follow the rules of this computer's catalog, which cannot be read: {error}", stacklevel=2)
    return hide_from_site(index, manifest)


def _apply_published_only_projection(
    records: list[dict], extra_unpublished: Optional[set[str]] = None
) -> tuple[list[dict], set[str]]:
    """Strip ``publish = false`` assets, their Series, Reviews, and cross-link leaks.

    Preserves ``inputs`` edges on remaining published assets so writers can render
    muted ``<kind>/<name> (unpublished)`` pills using the returned ``unpublished_ids``.
    """
    unpublished: set[str] = set(extra_unpublished or ())
    for rec in records:
        if isinstance(rec, dict) and rec.get("publish") is False and isinstance(rec.get("id"), str):
            unpublished.add(rec["id"])
    if not unpublished:
        return records, unpublished

    kept: list[dict] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        kind = rec.get("kind")
        rid = rec.get("id")
        if rec.get("publish") is False or (isinstance(rid, str) and rid in unpublished):
            continue
        if kind == "Series" and rec.get("dataframe") in unpublished:
            continue
        if kind == "Review":
            target_asset = rec.get("asset")
            if isinstance(target_asset, str) and (
                target_asset in unpublished or target_asset.split("#", 1)[0] in unpublished
            ):
                continue
        if kind == "Pipeline":
            if isinstance(rec.get("assets"), list):
                rec["assets"] = [a for a in rec["assets"] if a not in unpublished]
            if isinstance(rec.get("asset_names"), dict):
                rec["asset_names"] = {k: v for k, v in rec["asset_names"].items() if k not in unpublished}
        for link_field in ("links_out", "cited_by"):
            if isinstance(rec.get(link_field), list):
                filtered = [
                    item for item in rec[link_field]
                    if isinstance(item, str)
                    and item not in unpublished
                    and item.split("#", 1)[0] not in unpublished
                ]
                if filtered:
                    rec[link_field] = filtered
                else:
                    rec.pop(link_field, None)
        kept.append(rec)
    return kept, unpublished


def published(index: dict) -> dict:
    """The index as it may leave this machine: no local absolute paths.

    Drops ``resolved_path`` from every asset's ``location``, ``unpublished_ids``
    (in-memory writer metadata), and the ``value`` of a pipeline's ``location``
    when it is a local directory, which goes for each of its dependencies too.
    Everything else, hashes included, is unchanged.
    """
    # A whole copy first: an index built in memory may hold one object in two places, and a part taken from one is
    # taken from both, as it always was. A comparison of indexes read from files uses :func:`published_view`
    return _published_by_copy(index)


class _UnusualShape(Exception):
    """An index :func:`published_view` leaves to :func:`_published_by_copy`, which says what it always said of it."""


def _without(mapping, *names) -> dict:
    if not isinstance(mapping, dict):
        raise _UnusualShape
    return {name: value for name, value in mapping.items() if name not in names}


def _public_store_entries(entries) -> list:
    from chartbook.config import store_kind

    if not isinstance(entries, list):
        raise _UnusualShape
    return [_without(e, "url") if store_kind(_without(e).get("url", "")) == "folder" else e for e in entries]


def published_view(index: dict) -> dict:
    """What :func:`published` gives, made of new containers only where it differs from *index*: the rest is shared.

    For reading only, such as a comparison: a change to it may change *index*.
    Of an index read from a file it is :func:`published`; of one built in
    memory that holds one object in two places, a part taken away is taken
    from where it is published, and not through the other place too.

    :raises _UnusualShape: For an index whose shape is not a plain one (a
        record that is not a mapping, a list that is not one), which a
        comparison copies whole instead (:func:`published`), and says of as
        it always did.
    """
    public = _without(index, "unpublished_ids")
    if "stores" in public:
        public["stores"] = _public_store_entries(public["stores"])
    if "records" not in public:
        return public
    if not isinstance(public["records"], list):
        raise _UnusualShape
    records = []
    for record in public["records"]:
        # What a catalog's page of an asset is made of, the stored record and its write-up's text:
        # the published index says of an asset what its own record says, and the snapshot's index has the rest
        record = _without(record, "stored", "write_up", "_notebook_text", "_notebook_too_large", "_notebook_pictures", "_pinned", reviewed.OTHER_HASH)
        records.append(record)
        if "stores" in record:
            record["stores"] = _public_store_entries(record["stores"])
        if "links" in record:
            if not isinstance(record["links"], list):
                raise _UnusualShape
            record["links"] = [_without(linked, "path") for linked in record["links"]]
        location = record.get("location")
        if not isinstance(location, dict):
            continue
        location = record["location"] = _without(location, "resolved_path")
        if record.get("kind") == "Pipeline" and str(record.get("site_url", "")).startswith("file://"):
            record.pop("site_url")  # a local path, not a site
        if record.get("kind") == "Catalog" and location.get("kind") == "path":
            # A catalog is only ever a folder: with the folder gone, the
            # location says nothing, so it goes too
            record.pop("location", None)
        if record.get("kind") == "Pipeline":
            if location.get("kind") == "path":
                record["location"] = _without(location, "value")
            if "dependencies" in record:
                if not isinstance(record["dependencies"], list):
                    raise _UnusualShape
                dependencies = []
                for dependency in record["dependencies"]:
                    place = _without(dependency).get("location")
                    if isinstance(place, dict) and place.get("kind") == "path":
                        dependency = {**dependency, "location": _without(place, "value")}
                    dependencies.append(dependency)
                record["dependencies"] = dependencies
            if isinstance(record.get("site_dir"), dict):
                record["site_dir"] = _without(record["site_dir"], "resolved_path")
    public["records"] = records
    return public


def _published_by_copy(index: dict) -> dict:
    """:func:`published` of an index of any shape, as it was always made: a copy of the whole, then each part taken away."""
    public = copy.deepcopy(index)
    public.pop("unpublished_ids", None)
    for record in public.get("records", []):
        # What a catalog's page of an asset is made of, the stored record and its write-up's text:
        # the published index says of an asset what its own record says, and the snapshot's index has the rest
        record.pop("stored", None)
        record.pop("write_up", None)
    for entry in public.get("stores", []):
        from chartbook.config import store_kind
        if store_kind(entry.get("url", "")) == "folder":
            entry.pop("url", None)
    for record in public.get("records", []):
        if "stores" in record:
            for entry in record["stores"]:
                from chartbook.config import store_kind
                if store_kind(entry.get("url", "")) == "folder":
                    entry.pop("url", None)
        for linked in record.get("links", []):
            linked.pop("path", None)
        record.pop("_notebook_text", None)
        record.pop("_notebook_too_large", None)
        record.pop("_notebook_pictures", None)
        record.pop("_pinned", None)
        record.pop(reviewed.OTHER_HASH, None)
        location = record.get("location")
        if not isinstance(location, dict):
            continue
        location.pop("resolved_path", None)
        if record.get("kind") == "Pipeline" and str(record.get("site_url", "")).startswith("file://"):
            record.pop("site_url")  # a local path, not a site
        if record.get("kind") == "Catalog" and location.get("kind") == "path":
            # A catalog is only ever a folder: with the folder gone, the
            # location says nothing, so it goes too
            record.pop("location", None)
        if record.get("kind") == "Pipeline":
            places = [location]
            places += [d.get("location") for d in record.get("dependencies", [])]
            for place in places:
                if isinstance(place, dict) and place.get("kind") == "path":
                    place.pop("value", None)
            if isinstance(record.get("site_dir"), dict):
                record["site_dir"].pop("resolved_path", None)
    return public


def write_index(
    index: dict, path: Union[str, Path], only_if_changed: bool = False
) -> Path:
    """Write an index as JSON.

    :param only_if_changed: If True, and the file already holds this index
        in everything but ``generated_at``, leave the file as it is. A build
        that finds nothing different then touches nothing, and
        ``generated_at`` stays the time the index last changed.
    :returns: The path of the file.
    """
    path = Path(path)
    if only_if_changed and _same_but_for_time(index, path):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        jsonfile.dump(index, f, indent=2, ensure_ascii=False, default=str)
        f.write("\n")
    return path


def is_published(index: dict, path: Path) -> bool:
    """Whether the published index at *path* is this one in all but the time it was made."""
    return _same_but_for_time(published(index), path)


def _same_but_for_time(index: dict, path: Path) -> bool:
    """Whether a file already holds an index, ignoring when it was generated."""
    try:
        with open(path, encoding="utf-8") as f:
            existing = jsonfile.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(existing, dict):
        return False

    def timeless(value: dict) -> dict:
        return {key: item for key, item in value.items() if key != "generated_at"}

    # Through JSON, so that the comparison is of what would be written
    return timeless(existing) == timeless(jsonfile.loads(jsonfile.dumps(index, default=str)))
