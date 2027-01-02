"""``[tables.*]``: a table exhibit, and the structured data behind it.

A thin front door, as :mod:`chartbook.claims` is for claims. ChartBook lays
nothing out: your script writes the ``.tex`` or ``.html``; this reads and
writes what the table *says* (``docs_src/design/tables-and-unified-grammar-0.7.0.md`` §3).

Three tiers, by what the entry declares:

1. **Display only**: ``path`` is a ``.tex``, ``.html``, ``.md``, ``.png``,
   ``.svg`` or ``.pdf``. :func:`path` gives it; there is no data to load.
2. **Data first**: ``path`` is a ``.csv`` (with ``key_col`` or ``key_cols``)
   or a ``.toml`` of values.
3. **Exhibit and data**: a display ``path`` plus ``data_path`` (or inline
   ``data``).

Example::

    from chartbook import tables

    t = tables.load("table/returns")            # this pipeline's
    t["SMALL/alpha"].value                       # a cell of a keyed CSV
    tables.get("ff:table/table6#S1B1/alpha", as_unit="bp")
    tables.path("table/returns")                 # the display file
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Union

from chartbook import hashing, jsonfile
from chartbook.claims import (
    ClaimData,
    ClaimTable,
    ClaimValue,
    ClaimVector,
    _atomic_write_text,
    _dataframe_or_rows_to_csv,
    _normalize_write_payload,
    parse_csv_payload,
    parse_toml_payload,
    serialize_toml_payload,
    val,
    validate_part,
    vec,
    read_data_file,
)
from chartbook.refs import AssetRef, parse_asset_ref
from chartbook.resolve import FileLocation, TableBundleLocation, caller_start_dirs, resolve

__all__ = ["TableData", "TableFrame", "data_path", "get", "load", "path", "val", "vec", "write"]

#: A keyed CSV table: rows by key (``key_cols`` joined by ``/``), cells by column.
TableFrame = ClaimTable


@dataclass
class TableData(ClaimData):
    """A table's structured data, as :func:`load` reads it.

    ``t[key]`` is a row of a keyed CSV (:data:`TableFrame`), or a value or
    group of a TOML table; ``t["row/col"]`` a cell. :attr:`meta` has its
    name, ``key_cols``, ``depends_on`` and hashes; :attr:`display_path`
    its display file, where there is one to hand.
    """

    display_path: Optional[Path] = None
    tier: int = 1

    _noun = "Table"


def _table_location(ref: Union[str, AssetRef], start_dirs: list, display: bool = False) -> tuple[AssetRef, Union[TableBundleLocation, FileLocation]]:
    """Where a table is.

    :param display: Whether the one file of another pipeline's table that is a display file alone will do. It is pinned as a file, with no data.
    """
    asset = parse_asset_ref(ref, kind="table")
    if asset.part is not None:
        raise ValueError(
            f"Reference {str(asset)!r} includes '#{asset.part}'. Use tables.get({str(asset)!r}) for one cell, "
            f"or tables.load({str(asset).split('#', 1)[0]!r}) for the whole table."
        )
    location = resolve(asset, kind="table", start_dirs=start_dirs)
    if type(location) is FileLocation:  # of which a table's own location is a kind
        if display:
            return asset, location
        raise _no_data(str(asset), Path(location.path))
    if not isinstance(location, TableBundleLocation):
        raise TypeError(f"Expected a table location for {str(asset)!r}, got {type(location).__name__}.")
    return asset, location


def _no_data(ref_text: str, path: Path) -> TypeError:
    """What is raised where the data is asked for of a table that is a display file alone."""
    return TypeError(
        f"Table {ref_text!r} is a display file alone ({path.name}), with no structured data to load. "
        f"Use tables.path({ref_text!r}) for the file, or declare data_path (or make path a .csv/.toml) to load it."
    )


def load_from_location(ref_text: str, location: TableBundleLocation) -> TableData:
    """A :class:`TableData` from a resolved :class:`~chartbook.resolve.TableBundleLocation`."""
    entry = dict(location.entry or {})
    definition: dict[str, Any] = {}
    if location.definition_path is not None and Path(location.definition_path).is_file():
        definition = jsonfile.loads(Path(location.definition_path).read_text(encoding="utf-8"))
    # Its name, description and tags are never in definition.json (spec §3.2): a pinned table's
    # record carries them beside its bundle (:func:`chartbook.snapshot.table_presentation`)
    for key in ("depends_on", "units", "bounds", "verified_by", "docs"):
        if key in definition and key not in entry:
            entry[key] = definition[key]
    key_cols = list(location.key_cols or definition.get("key_cols") or [])
    data_format = location.data_format
    items: dict[str, Union[ClaimValue, ClaimVector]] = {}
    table: Optional[ClaimTable] = None
    if data_format == "display":
        raise _no_data(ref_text, Path(location.path))
    data_file = location.data_path
    if data_format in ("csv", "toml") and (data_file is None or not Path(data_file).is_file()):
        raise FileNotFoundError(f"Table {ref_text!r}: no data file is at {data_file}. If it is this pipeline's own, its build makes it.")
    if data_format == "csv":
        if not key_cols:
            raise ValueError(f"Table {ref_text!r} is a CSV without key_col or key_cols.")
        with hashing.refusing_a_pointer(data_file):
            table = parse_csv_payload(
                Path(data_file), key_cols, units_map=entry.get("units"), bounds_map=entry.get("bounds"), where=str(data_file),
            )
    elif data_format == "toml":
        with hashing.refusing_a_pointer(data_file):
            held = read_data_file(data_file)
        items = parse_toml_payload(held, where=str(data_file))
    elif data_format == "inline":
        if data_file is not None and Path(data_file).is_file():
            raw = read_data_file(data_file)
        else:
            raw = entry.get("data") or {}
        items = parse_toml_payload(raw, where=f"[tables.{ref_text}.data]")

    spec_hash, content_hash = location.spec_hash, location.content_hash
    if content_hash is None:
        # A local table: hashed as its snapshot would stage it
        try:
            computed_spec, computed = hashing.hash_table(entry, _pipeline_dir(location), reviewed=hashing.reads_markdown())
            spec_hash, content_hash = spec_hash or computed_spec or None, computed.content_hash
        except (OSError, ValueError):
            pass
    name = entry.get("name") if isinstance(entry.get("name"), str) and entry.get("name") else ref_text.rsplit("/", 1)[-1]
    tags = entry.get("tags")
    meta = {
        "ref": ref_text,
        "name": name,
        "description": entry["description"] if isinstance(entry.get("description"), str) else "",
        "data_format": data_format,
        "tier": location.tier,
        "key_cols": key_cols,
        "depends_on": list(entry.get("depends_on") or []),
        "tags": [tag for tag in tags if isinstance(tag, str)] if isinstance(tags, (list, tuple)) else [],
        "verified_by": list(entry.get("verified_by") or []),
        "spec_hash": spec_hash,
        "content_hash": content_hash,
    }
    if entry.get("units"):
        meta["units"] = dict(entry["units"])
    if entry.get("bounds"):
        meta["bounds"] = dict(entry["bounds"])
    if data_file is not None:
        meta["data_path"] = str(data_file)
    display = location.path if location.content_hash is None and location.tier != 2 else None
    return TableData(
        ref=ref_text, name=name, body="", data_format=data_format, items=items, table=table, meta=meta,
        spec_hash=spec_hash, content_hash=content_hash, display_path=display, tier=location.tier,
    )


def _pipeline_dir(location: TableBundleLocation) -> Optional[Path]:
    """The pipeline folder of a local table: where its manifest is, above its path."""
    from chartbook.resolve import MANIFEST_NAME

    start = Path(location.path).parent
    for folder in (start, *start.parents):
        if (folder / MANIFEST_NAME).is_file():
            return folder
    return None


def load(ref: Union[str, AssetRef], *, project_dir: Optional[Union[str, Path]] = None) -> TableData:
    """Load a table's structured data: this pipeline's, or one pinned from another."""
    asset, location = _table_location(ref, caller_start_dirs(project_dir, sys._getframe(1)))
    return load_from_location(str(asset), location)


def get(
    ref: Union[str, AssetRef],
    *,
    as_unit: Optional[str] = None,
    project_dir: Optional[Union[str, Path]] = None,
) -> Union[ClaimValue, float]:
    """One cell or value of a table, by ``table/x#key/column`` (CSV) or ``table/x#group/value`` (TOML)."""
    asset = parse_asset_ref(ref, kind="table")
    if asset.part is None:
        raise ValueError(f"tables.get({str(asset)!r}) needs a '#part' (e.g. '{asset}#row/column'). Use tables.load() for the table.")
    validate_part(asset.part)
    whole = AssetRef(registry=asset.registry, scope=asset.scope, pipeline=asset.pipeline, kind="table", name=asset.name, rev=asset.rev)
    _, location = _table_location(whole, caller_start_dirs(project_dir, sys._getframe(1)))
    value = load_from_location(str(whole), location).get_part(asset.part)
    return value.as_unit(as_unit) if as_unit is not None else value


def path(ref: Union[str, AssetRef], *, project_dir: Optional[Union[str, Path]] = None) -> Path:
    """A table's own file: its display file (Tier 1 and 3), or its CSV/TOML (Tier 2)."""
    from chartbook.assets import _make_room

    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset, location = _table_location(ref, start_dirs, display=True)
    if not isinstance(location, TableBundleLocation):
        return Path(location.path)
    if location.content_hash is not None and location.tier == 3:
        return pinned_display(asset, start_dirs)
    if asset.is_local and location.content_hash is None:
        _make_room(location.path, start_dirs)
    return Path(location.path)


def pinned_display(asset: AssetRef, start_dirs: list) -> Path:
    """A pinned Tier 3 table's display file, the one ``chartbook.lock`` names: what :func:`path` and ``chartbook path`` give for one.

    :raises AssetNotPinnedError: Where its pin has none, or the store does
        not have the one the lockfile names: no other is given.
    """
    from chartbook.errors import AssetNotPinnedError
    from chartbook.resolve import pinned_companion

    display = pinned_companion(asset, "display", start_dirs) if not asset.is_local else None
    if display is not None:
        return display
    whole = str(AssetRef(registry=asset.registry, scope=asset.scope, pipeline=asset.pipeline, kind="table", name=asset.name, rev=asset.rev))
    raise AssetNotPinnedError(
        whole, "results_only_no_display",
        f"{whole!r} is pinned as its structured data alone: no snapshot in the store holds its display file "
        f"(git does not track it at the commit pinned, or no snapshot of that commit was kept). Use tables.data_path({whole!r}) or tables.load({whole!r}).",
    )


def data_path(ref: Union[str, AssetRef], *, project_dir: Optional[Union[str, Path]] = None) -> Path:
    """A structured table's data file: the Tier 2 ``path``, the Tier 3 ``data_path``, or ``data.*`` in a pinned bundle."""
    from chartbook.assets import _make_room

    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset, location = _table_location(ref, start_dirs)
    if location.data_path is None:
        raise TypeError(
            f"Table {str(asset)!r} has no data file ({location.data_format}). "
            + ("Use tables.load() for its inline data." if location.data_format == "inline" else "Use tables.path() for its display file.")
        )
    if asset.is_local and location.content_hash is None:
        _make_room(location.data_path, start_dirs)
    return Path(location.data_path)


def write(name: Union[str, AssetRef], payload: Any, *, project_dir: Optional[Union[str, Path]] = None) -> Path:
    """Write a local table's structured data to its declared file, atomically.

    A mapping of values for a ``.toml`` table, rows (or a polars frame) for
    a keyed ``.csv``. ChartBook never edits ``chartbook.toml``: a display-only
    table, or one with inline ``data``, is refused with what to declare.
    """
    from chartbook.assets import _make_room

    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset = parse_asset_ref(name, kind="table")
    if not asset.is_local:
        raise ValueError(f"Cannot write to another pipeline's table ({str(asset)!r}): tables.write() writes this pipeline's own.")
    if asset.part is not None:
        raise ValueError(f"tables.write() writes a whole table's data file, not one part ({str(asset)!r}).")
    _, location = _table_location(asset, start_dirs)
    where = f"[tables.{asset.name}]"
    if location.data_format not in ("csv", "toml") or location.data_path is None:
        raise ValueError(
            f"{where} is {location.data_format}: it has no data file to write. Declare "
            f'data_path = "./tables/{asset.name}.toml" (or make path a .csv with key_col) first; ChartBook never edits chartbook.toml.'
        )
    if location.data_format == "toml":
        if not isinstance(payload, Mapping):
            raise TypeError(f"{where}: a .toml table takes a mapping of keys to values, got {type(payload).__name__}.")
        rendered = serialize_toml_payload(_normalize_write_payload(payload, where=where))
    else:
        entry = dict(location.entry or {})
        key_cols = list(location.key_cols)
        if len(key_cols) != 1:
            raise ValueError(
                f"{where}: tables.write() writes a CSV keyed by one key_col, and this one has {len(key_cols)} (key_cols). "
                f"Write the file with your own script, e.g. df.write_csv(chartbook.tables.data_path({asset.name!r})), "
                f"or keep the table's data in a .toml (data_path)."
            )
        rendered = _dataframe_or_rows_to_csv(payload, key_cols[0], units_map=entry.get("units"), bounds_map=entry.get("bounds"), where=where)
    _make_room(location.data_path, start_dirs)
    _atomic_write_text(Path(location.data_path), rendered)
    return Path(location.data_path)
