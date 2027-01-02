"""Claims: first-class empirical assertions, summary numbers, vectors, and small tables.

A claim lives in ``[claims.<name>]`` (in ``chartbook.toml`` or included via
``[project] claims = ["./claims/*.toml"]``) with optional git-committed
plain-text data in TOML: in a file (``data_path``) or inline (``data``). A keyed
CSV is a ``[tables.<name>]`` entry.

Public front door::

    from chartbook import claims

    claims.write(
        "peak_10y_yield",
        {
            "peak_yield": claims.val(4.98142, unit="pct"),
            "alpha": claims.val(-0.00341, unit="decimal", se=0.00142, p_value=0.016),
            "yield_curve": claims.vec({"2y": 4.55, "10y": 4.94}, unit="pct"),
            "n_obs": 14200,
        },
    )

    c = claims.load("peak_10y_yield")
    c["peak_yield"].value          # 4.98142
    c["alpha"].as_unit("bps")      # -34.1
    val = claims.get("peak_10y_yield#peak_yield")
    p = claims.path("peak_10y_yield")

The specification is ``docs_src/design/claims.md``.
"""

from __future__ import annotations

import contextlib
import csv
import difflib
import io
import json
import math
import os
import re
import sys
import uuid
import warnings
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Union

from chartbook import hashing, jsonfile, looking, tomlfile, units
from chartbook.identity import ID_COMPONENT_PATTERN
from chartbook.refs import AssetRef, parse_asset_ref
from chartbook.replacing import rewrite_when_let
from chartbook.resolve import ClaimLocation, _own_id, caller_start_dirs, resolve

__all__ = [
    "CSV_CELL_WARNING",
    "CSV_BYTES_WARNING",
    "ClaimData",
    "ClaimGroup",
    "ClaimTable",
    "ClaimValue",
    "ClaimVector",
    "TexCheckHit",
    "TexCheckResult",
    "TexNote",
    "check_tex_files",
    "tex_scan_paths",
    "get",
    "load",
    "meta",
    "parse_csv_payload",
    "parse_provenance",
    "parse_toml_payload",
    "path",
    "render_tex_appendix",
    "scan_tex_cbchecks",
    "val",
    "validate_part",
    "vec",
    "write",
]

#: Soft size guardrail thresholds for ``table_path`` CSV claims (warn, do not block by default).
CSV_CELL_WARNING = 5_000
CSV_BYTES_WARNING = 1_000_000

#: Allowed keys on a typed scalar / estimate TOML table (``value`` required).
TYPED_VALUE_KEYS = frozenset({"value", "unit", "se", "ci", "p_value", "n", "bounds", "range", "note"})

#: Allowed keys on a typed vector TOML table (``values`` required).
TYPED_VECTOR_KEYS = frozenset({"values", "unit", "bounds", "range", "note"})


def validate_part(part: str) -> list[str]:
    """Validate and split a claim ``#part`` address into non-empty path segments.

    Rejects empty segments (``""``, ``"/a"``, ``"a/"``, ``"a//b"``), whitespace,
    as well as ``"."`` and ``".."``.
    """
    if not isinstance(part, str) or not part:
        raise ValueError("Claim #part must be a non-empty key path.")
    segments = part.split("/")
    for seg in segments:
        if not seg or seg in (".", "..") or any(ch.isspace() for ch in seg):
            raise ValueError(
                f"Invalid claim #part {part!r}: empty, whitespace, '.', and '..' segments are not allowed."
            )
    return segments


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _plain(v: Any) -> Any:
    """A value as Python holds it: a numpy or polars scalar (``df["y"].max()``) or a Decimal as an int or a float.

    ``np.float64`` is a float that writes itself as ``np.float64(4.98)``, which
    is no TOML, and ``np.int64`` is no int; a ``datetime64`` becomes a date or
    a datetime. Anything else is as given.
    """
    from decimal import Decimal

    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() and v.is_finite() else float(v)
    module = type(v).__module__
    if module.startswith("numpy"):
        kind = getattr(getattr(v, "dtype", None), "kind", "")
        if kind == "M":  # datetime64: to microseconds, which .item() gives as a datetime
            moment = v.astype("datetime64[us]").item()
            return moment.date() if isinstance(moment, datetime) and moment == datetime.combine(moment.date(), datetime.min.time()) and str(v.dtype) == "datetime64[D]" else moment
        if hasattr(v, "item"):
            return v.item()
    if isinstance(v, float) and type(v) is not float:
        return float(v)
    if isinstance(v, int) and type(v) is not int:
        return int(v)
    return v


def _numbers_only_under(unit_spec, value: Any, label: str) -> None:
    """Refuse text under a unit ChartBook converts: ``"1,234"`` under ``pct`` is not a number it can check."""
    if unit_spec is not None and not unit_spec.custom and isinstance(value, str):
        raise ValueError(
            f"{label} is {value!r}, text, under the unit {unit_spec.canonical!r}: a value with a unit is a number "
            f"(write it without separators or a % sign), or leave the unit out."
        )


def _check_finite_if_number(v: Any, label: str) -> None:
    if _is_number(v) and not math.isfinite(float(v)):
        raise ValueError(f"{label} must be finite, got {v!r}.")


@dataclass(frozen=True)
class ClaimValue:
    """A scalar claim value or statistical estimate with optional dimensional unit and bounds."""

    value: Any
    unit: Optional[str] = None
    se: Optional[float] = None
    ci: Optional[tuple[float, float]] = None
    p_value: Optional[float] = None
    n: Optional[int] = None
    bounds: Optional[str] = None
    range: Optional[dict[str, float]] = None
    note: Optional[str] = None

    def __post_init__(self) -> None:
        for name in ("value", "se", "p_value", "n"):
            object.__setattr__(self, name, _plain(getattr(self, name)))
        if self.ci is not None and isinstance(self.ci, (list, tuple)):
            object.__setattr__(self, "ci", tuple(_plain(x) for x in self.ci))
        _check_finite_if_number(self.value, "value")
        unit_spec = None
        if self.unit is not None:
            if not isinstance(self.unit, str):
                raise ValueError(f"unit must be a string, got {type(self.unit).__name__}.")
            unit_spec = units.parse_unit(self.unit)
            object.__setattr__(self, "unit", unit_spec.canonical)
        _numbers_only_under(unit_spec, self.value, "value")
        if self.bounds is not None or self.range is not None:
            units.validate_bounds_spec(unit_spec, bounds=self.bounds, range_spec=self.range, where="claim value")
        if self.se is not None:
            if not _is_number(self.se):
                raise ValueError(f"se must be numeric, got {self.se!r}.")
            _check_finite_if_number(self.se, "se")
            if float(self.se) < 0:
                raise ValueError(f"se must be non-negative, got {self.se!r}.")
        if self.ci is not None:
            if not isinstance(self.ci, (list, tuple)) or len(self.ci) != 2 or not all(_is_number(x) for x in self.ci):
                raise ValueError(f"ci must be a 2-element numeric sequence [lo, hi], got {self.ci!r}.")
            lo, hi = float(self.ci[0]), float(self.ci[1])
            _check_finite_if_number(lo, "ci[0]")
            _check_finite_if_number(hi, "ci[1]")
            if lo > hi:
                raise ValueError(f"ci lower bound {units.as_stored(lo)} exceeds upper bound {units.as_stored(hi)}.")
            object.__setattr__(self, "ci", (self.ci[0], self.ci[1]))
        if self.p_value is not None:
            if not _is_number(self.p_value):
                raise ValueError(f"p_value must be numeric, got {self.p_value!r}.")
            _check_finite_if_number(self.p_value, "p_value")
            if not (0.0 <= float(self.p_value) <= 1.0):
                raise ValueError(f"p_value must be in [0, 1], got {units.as_stored(self.p_value)}.")
        if self.n is not None:
            if not isinstance(self.n, int) or isinstance(self.n, bool) or self.n < 0:
                raise ValueError(f"n must be a non-negative integer, got {self.n!r}.")
        if self.note is not None and not isinstance(self.note, str):
            raise ValueError(f"note must be a string, got {type(self.note).__name__}.")

    @property
    def unit_spec(self) -> Optional[units.UnitSpec]:
        return units.parse_unit(self.unit) if self.unit is not None else None

    def check_bounds(self) -> Optional[str]:
        """Validate ``self.value`` against declared ``bounds`` / ``range``; returns error string or None."""
        if self.bounds is None and self.range is None:
            return None
        return units.check_bounds(self.value, self.unit_spec, bounds=self.bounds, range_spec=self.range)

    def as_unit(self, target_unit: str, *, allow_strip_period: bool = False) -> float:
        """Convert this value to *target_unit*, raising :class:`chartbook.units.UnitError` on mismatch."""
        if not _is_number(self.value):
            raise units.UnitError(f"Cannot convert non-numeric value {self.value!r} to {target_unit!r}.")
        if self.unit is None:
            raise units.UnitError(
                f"Cannot convert untyped value {self.value!r} to {target_unit!r}: declare a unit first."
            )
        # convert() is exact (a Fraction); a caller wants a number to print or compute with
        return float(units.convert(self.value, self.unit, target_unit, allow_strip_period=allow_strip_period))

    def subfield(self, segments: Sequence[str]) -> "ClaimValue":
        """Resolve an estimate subfield such as ``['se']``, ``['p_value']``, ``['n']``, ``['ci', '0']``."""
        if not segments:
            return self
        head = segments[0]
        rest = list(segments[1:])
        if head == "value" and not rest:
            return self
        if head == "se" and not rest:
            if self.se is None:
                raise KeyError("Claim value has no 'se' subfield.")
            return ClaimValue(value=self.se, unit=self.unit)
        if head == "p_value" and not rest:
            if self.p_value is None:
                raise KeyError("Claim value has no 'p_value' subfield.")
            return ClaimValue(value=self.p_value, unit="decimal", bounds="probability")
        if head == "n" and not rest:
            if self.n is None:
                raise KeyError("Claim value has no 'n' subfield.")
            return ClaimValue(value=self.n, unit="count", bounds="nonnegative")
        if head == "note" and not rest:
            if self.note is None:
                raise KeyError("Claim value has no 'note' subfield.")
            return ClaimValue(value=self.note)
        if head == "ci":
            if self.ci is None:
                raise KeyError("Claim value has no 'ci' subfield.")
            if not rest:
                return ClaimValue(value=list(self.ci), unit=self.unit)
            if len(rest) == 1 and rest[0] in ("0", "1"):
                return ClaimValue(value=self.ci[int(rest[0])], unit=self.unit)
            raise KeyError(f"Invalid confidence interval index {'/'.join(rest)!r}; use '0' or '1'.")
        raise KeyError(f"It is one value, and has no {'/'.join(segments)!r} in it.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize to plain JSON-compatible dict for ``index.json`` and CLI ``--json``."""
        out: dict[str, Any] = {"value": _json_scalar(self.value)}
        if self.unit is not None:
            out["unit"] = self.unit
        if self.se is not None:
            out["se"] = self.se
        if self.ci is not None:
            out["ci"] = list(self.ci)
        if self.p_value is not None:
            out["p_value"] = self.p_value
        if self.n is not None:
            out["n"] = self.n
        if self.bounds is not None:
            out["bounds"] = self.bounds
        if self.range is not None:
            out["range"] = dict(self.range)
        if self.note is not None:
            out["note"] = self.note
        return out

    def is_plain_untyped(self) -> bool:
        return (
            self.unit is None
            and self.se is None
            and self.ci is None
            and self.p_value is None
            and self.n is None
            and self.bounds is None
            and self.range is None
            and self.note is None
        )


@dataclass(frozen=True)
class ClaimVector:
    """A positional list or labeled key->value vector with optional shared unit and bounds."""

    values: Union[list[Any], dict[str, Any]]
    unit: Optional[str] = None
    bounds: Optional[str] = None
    range: Optional[dict[str, float]] = None
    note: Optional[str] = None

    def __post_init__(self) -> None:
        if isinstance(self.values, tuple):
            object.__setattr__(self, "values", list(self.values))
        if isinstance(self.values, list):
            object.__setattr__(self, "values", [_plain(v) for v in self.values])
        elif isinstance(self.values, dict):
            object.__setattr__(self, "values", {k: _plain(v) for k, v in self.values.items()})
        if not isinstance(self.values, (list, dict)):
            raise ValueError(f"ClaimVector.values must be a list or dict, got {type(self.values).__name__}.")
        unit_spec = None
        if self.unit is not None:
            if not isinstance(self.unit, str):
                raise ValueError(f"unit must be a string, got {type(self.unit).__name__}.")
            unit_spec = units.parse_unit(self.unit)
            object.__setattr__(self, "unit", unit_spec.canonical)
        if self.bounds is not None or self.range is not None:
            units.validate_bounds_spec(unit_spec, bounds=self.bounds, range_spec=self.range, where="claim vector")
        if isinstance(self.values, dict):
            for k, v in self.values.items():
                if not isinstance(k, str) or not k:
                    raise ValueError(f"Vector keys must be non-empty strings, got {k!r}.")
                if isinstance(v, (dict, list)):
                    raise ValueError(
                        f"Nested structures are not allowed inside ClaimVector at key {k!r}; a table of rows and columns is a [tables.*] entry."
                    )
                _check_finite_if_number(v, f"values[{k!r}]")
                _numbers_only_under(unit_spec, v, f"values[{k!r}]")
        else:
            for idx, v in enumerate(self.values):
                if isinstance(v, (dict, list)):
                    raise ValueError(
                        f"Nested structures are not allowed inside ClaimVector at index {idx}; a table of rows and columns is a [tables.*] entry."
                    )
                _check_finite_if_number(v, f"values[{idx}]")
                _numbers_only_under(unit_spec, v, f"values[{idx}]")
        if self.note is not None and not isinstance(self.note, str):
            raise ValueError(f"note must be a string, got {type(self.note).__name__}.")

    @property
    def is_labeled(self) -> bool:
        return isinstance(self.values, dict)

    @property
    def unit_spec(self) -> Optional[units.UnitSpec]:
        return units.parse_unit(self.unit) if self.unit is not None else None

    def __len__(self) -> int:
        return len(self.values)

    def __getitem__(self, key: Union[int, str]) -> ClaimValue:
        if isinstance(self.values, list):
            if isinstance(key, str):
                if not re.fullmatch(r"-?\d+", key):
                    raise KeyError(f"Positional vector requires integer index, got {key!r}.")
                idx = int(key)
            elif isinstance(key, int) and not isinstance(key, bool):
                idx = key
            else:
                raise KeyError(f"Invalid vector index {key!r}.")
            if idx < 0 or idx >= len(self.values):
                raise KeyError(f"Vector index {idx} out of range (length {len(self.values)}).")
            elem = self.values[idx]
        else:
            skey = str(key)
            if skey not in self.values:
                raise KeyError(f"Vector key {skey!r} not found; keys: {', '.join(self.values)}.")
            elem = self.values[skey]
        return ClaimValue(value=elem, unit=self.unit, bounds=self.bounds, range=self.range)

    def check_bounds(self) -> list[str]:
        if self.bounds is None and self.range is None:
            return []
        errors: list[str] = []
        uspec = self.unit_spec
        if isinstance(self.values, dict):
            pairs = self.values.items()
        else:
            pairs = ((str(i), v) for i, v in enumerate(self.values))
        for k, v in pairs:
            err = units.check_bounds(v, uspec, bounds=self.bounds, range_spec=self.range)
            if err:
                errors.append(f"{k}: {err}")
        return errors

    def to_dict(self) -> dict[str, Any]:
        if isinstance(self.values, dict):
            vals: Any = {k: _json_scalar(v) for k, v in self.values.items()}
        else:
            vals = [_json_scalar(v) for v in self.values]
        out: dict[str, Any] = {"values": vals}
        if self.unit is not None:
            out["unit"] = self.unit
        if self.bounds is not None:
            out["bounds"] = self.bounds
        if self.range is not None:
            out["range"] = dict(self.range)
        if self.note is not None:
            out["note"] = self.note
        return out

    def is_plain_untyped_list(self) -> bool:
        return (
            isinstance(self.values, list)
            and self.unit is None
            and self.bounds is None
            and self.range is None
            and self.note is None
        )


#: How deep named groups may nest in a TOML table or claim (spec §3.3).
MAX_GROUP_DEPTH = 3


class ClaimGroup(Mapping[str, Any]):
    """A named group of values in a TOML table or claim: ``[spec1.panel_a]`` holding leaves or smaller groups.

    A part is addressed through it by its path: ``#spec1/panel_a/beta``.
    """

    def __init__(self, children: Mapping[str, Any]):
        self.children = dict(children)

    def __getitem__(self, key: str) -> Any:
        if key not in self.children:
            raise KeyError(f"No key {key!r} in this group; keys: {', '.join(sorted(self.children)) or '(none)'}.")
        return self.children[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.children)

    def __len__(self) -> int:
        return len(self.children)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, ClaimGroup) and other.children == self.children

    def __repr__(self) -> str:
        return f"ClaimGroup({self.children!r})"

    def check_bounds(self) -> list[str]:
        errors: list[str] = []
        for key, item in self.children.items():
            if isinstance(item, ClaimValue):
                err = item.check_bounds()
                if err:
                    errors.append(f"{key}: {err}")
            else:
                errors.extend(f"{key}/{e}" if isinstance(item, ClaimGroup) else f"{key}: {e}" for e in item.check_bounds())
        return errors

    def to_dict(self) -> dict[str, Any]:
        return {k: _item_for_index(v) for k, v in sorted(self.children.items())}


_BUILT_ITEMS = (ClaimValue, ClaimVector, ClaimGroup)


def _item_for_index(item: Any) -> Any:
    """One value, vector or group as ``index.json`` and the site read it (the shared leaf predicate reads it back)."""
    if isinstance(item, ClaimGroup):
        return item.to_dict()
    if isinstance(item, ClaimVector):
        return [_json_scalar(x) for x in item.values] if item.is_plain_untyped_list() else item.to_dict()
    if item.is_plain_untyped():
        return _json_scalar(item.value)
    return item.to_dict()


class ClaimTableRow(Mapping[str, ClaimValue]):
    """One row of a keyed CSV claim, exposing ``row[col] -> ClaimValue``."""

    def __init__(
        self,
        row_key: str,
        raw_row: dict[str, Any],
        units_map: Mapping[str, str],
        bounds_map: Mapping[str, Any],
    ):
        self.key = row_key
        self._raw = dict(raw_row)
        self._units = dict(units_map)
        self._bounds = dict(bounds_map)

    def __getitem__(self, col: str) -> ClaimValue:
        if col not in self._raw:
            raise KeyError(f"Column {col!r} not found in row {self.key!r}; columns: {', '.join(self._raw)}.")
        b = self._bounds.get(col)
        bounds_str = b if isinstance(b, str) else None
        range_dict = b if isinstance(b, dict) else None
        return ClaimValue(
            value=self._raw[col],
            unit=self._units.get(col),
            bounds=bounds_str,
            range=range_dict,
        )

    def __iter__(self) -> Iterator[str]:
        return iter(self._raw)

    def __len__(self) -> int:
        return len(self._raw)

    def __repr__(self) -> str:
        return f"ClaimTableRow({self.key!r}, {self._raw!r})"


@dataclass
class ClaimTable:
    """A small keyed CSV table: a ``[tables.*]`` CSV with ``key_col`` or composite ``key_cols``.

    A row's key is its key cells joined by ``/`` (``panel_a/ols`` for
    ``key_cols = ["panel", "model"]``), so a cell is ``#<key>/<column>``.
    """

    key_col: str
    columns: list[str]
    rows_by_key: dict[str, dict[str, Any]]
    units: dict[str, str] = field(default_factory=dict)
    bounds: dict[str, Any] = field(default_factory=dict)
    key_cols: Optional[list[str]] = None

    def __post_init__(self) -> None:
        if not self.key_cols:
            self.key_cols = [self.key_col]

    def __len__(self) -> int:
        return len(self.rows_by_key)

    def keys(self) -> list[str]:
        return list(self.rows_by_key.keys())

    def __iter__(self) -> Iterator[str]:
        return iter(self.rows_by_key)

    def __contains__(self, row_key: object) -> bool:
        return (str(row_key) if isinstance(row_key, int) else row_key) in self.rows_by_key

    def __getitem__(self, row_key: Union[str, int]) -> ClaimTableRow:
        row_key = str(row_key) if isinstance(row_key, int) else row_key
        if row_key not in self.rows_by_key:
            raise KeyError(f"Row {row_key!r} not found in the table; keys: {', '.join(list(self.rows_by_key)[:10])}.")
        return ClaimTableRow(row_key, self.rows_by_key[row_key], self.units, self.bounds)

    def get_cell(self, row_key: Union[str, int], col: str) -> ClaimValue:
        return self[row_key][col]

    def get_segments(self, segments: Sequence[str], *, what: str = "Table") -> ClaimValue:
        """A cell by ``#<key part>/.../<column>``: one key part per key column, then the column."""
        n = len(self.key_cols or [self.key_col])
        if len(segments) != n + 1:
            shape = "/".join(f"<{c}>" for c in (self.key_cols or [self.key_col]))
            raise KeyError(f"{what} addresses cells as '#{shape}/<column>', got '#{'/'.join(segments)}'.")
        return self.get_cell("/".join(segments[:n]), segments[n])

    def to_dataframe(self):
        """Return this claim table as a :class:`polars.DataFrame` for formatting scripts."""
        import polars as pl

        rows = [self.rows_by_key[k] for k in self.rows_by_key]
        if not rows:
            return pl.DataFrame({c: [] for c in self.columns})
        # Every row is read for a column's type: from the first 100, 0.75 after 100 integers is 0
        from chartbook.formats import _this_column

        return pl.DataFrame(rows, infer_schema_length=None).select([_this_column(name) for name in self.columns])

    def check_bounds(self) -> list[str]:
        errors: list[str] = []
        for col, bound_spec in self.bounds.items():
            if col not in self.columns:
                errors.append(f"bounds references unknown column {col!r}")
                continue
            uspec = units.parse_unit(self.units[col]) if col in self.units else None
            b_str = bound_spec if isinstance(bound_spec, str) else None
            r_dict = bound_spec if isinstance(bound_spec, dict) else None
            for rkey, row in self.rows_by_key.items():
                v = row.get(col)
                if v is None or v == "":
                    continue
                err = units.check_bounds(v, uspec, bounds=b_str, range_spec=r_dict)
                if err:
                    errors.append(f"{rkey}/{col}: {err}")
        return errors

    def to_index_dict(self, *, max_rows: int = 500, max_cols: int = 50) -> dict[str, Any]:
        """Serialize for ``index.json`` (bounded so zero-data-read catalogs stay fast).

        At most *max_rows* rows and *max_cols* columns (the key columns
        always among them, as ``texir`` bounds a display table); ``columns``
        names the columns the rows hold, ``column_count`` how many the table
        has. ``numeric_columns`` is read from every row and column, so a
        check of units (``[policy.units]``) sees the whole table.
        """
        key_cols = list(self.key_cols or [self.key_col])
        others = [c for c in self.columns if c not in key_cols][:max(max_cols - len(key_cols), 0)]
        kept = {*key_cols, *others}
        shown = [c for c in self.columns if c in kept]
        numeric = [
            c for c in self.columns
            if c not in key_cols and any(_is_number(row.get(c)) for row in self.rows_by_key.values())
        ]
        rows = [
            {c: _json_scalar(row.get(c)) for c in shown}
            for _, row in zip(range(max_rows), self.rows_by_key.values())
        ]
        out: dict[str, Any] = {
            "key_col": self.key_col,
            "key_cols": key_cols,
            "columns": shown,
            "column_count": len(self.columns),
            "numeric_columns": numeric,
            "row_count": len(self.rows_by_key),
            "rows": rows,
        }
        if self.units:
            out["units"] = dict(self.units)
        if self.bounds:
            out["bounds"] = dict(self.bounds)
        if len(self.rows_by_key) > max_rows:
            out["truncated"] = True
        if len(shown) < len(self.columns):
            out["columns_truncated"] = True
        return out


@dataclass
class ClaimData:
    """Loaded claim data and metadata returned by :func:`claims.load`.

    Indexing (``claim[key]``) and :meth:`get_part` ALWAYS address the claim's
    data payload and NEVER built-in metadata (``body``, ``name``,
    ``description``, ``depends_on``). Metadata is exposed on :attr:`meta`.
    """

    ref: str
    name: str
    body: str
    data_format: str
    items: dict[str, Union[ClaimValue, ClaimVector]] = field(default_factory=dict)
    table: Optional[ClaimTable] = None
    meta: dict[str, Any] = field(default_factory=dict)
    spec_hash: Optional[str] = None
    content_hash: Optional[str] = None

    #: How messages name what this holds: a claim, or a table (:class:`chartbook.tables.TableData`).
    _noun = "Claim"

    def __iter__(self) -> Iterator[str]:
        return iter(self.keys())

    def keys(self) -> list[str]:
        if self.table is not None:
            return self.table.keys()
        return list(self.items.keys())

    def __len__(self) -> int:
        if self.table is not None:
            return len(self.table)
        return len(self.items)

    def __contains__(self, key: object) -> bool:
        if self.table is not None:
            return key in self.table
        return key in self.items

    def __getitem__(self, key: Union[str, int]) -> Any:
        if self.table is not None and key in self.table:
            return self.table[key]  # a row, whose key may hold '/' (composite key_cols)
        if isinstance(key, str) and "/" in key:
            return self.get_part(key)
        if self.table is not None:
            return self.table[key]
        if key not in self.items:
            available = ", ".join(sorted(self.items)) or "(none)"
            raise KeyError(f"{self._noun} {self.ref!r} has no data key {key!r}. Available keys: {available}.")
        return self.items[key]

    def get_part(self, part: str) -> ClaimValue:
        """Resolve a ``#part`` path strictly against this claim's data payload."""
        segments = validate_part(part)
        if self.table is not None:
            return self.table.get_segments(segments, what=f"{self._noun} {self.ref!r}")
        if not self.items:
            raise KeyError(
                f"{self._noun} {self.ref!r} has no data payload (format={self.data_format!r}), so '#{part}' cannot be resolved."
            )
        head = segments[0]
        if head not in self.items:
            available = ", ".join(sorted(self.items)) or "(none)"
            raise KeyError(
                f"{self._noun} {self.ref!r} has no data key {head!r} (from '#{part}'). Available keys: {available}."
            )
        item = self.items[head]
        rest = segments[1:]
        walked = [head]
        while isinstance(item, ClaimGroup):
            if not rest:
                raise KeyError(
                    f"Key {'/'.join(walked)!r} on {self._noun.lower()} {self.ref!r} is a group; address a value in it, "
                    f"such as '#{'/'.join(walked)}/{next(iter(item), '<key>')}'."
                )
            item = item[rest[0]]
            walked.append(rest[0])
            rest = rest[1:]
        if isinstance(item, ClaimVector):
            if not rest:
                path = "/".join(walked)
                raise KeyError(
                    f"Key {path!r} on {self._noun.lower()} {self.ref!r} is a vector; address an element such as "
                    f"'#{path}/0' or '#{path}/<label>'."
                )
            if len(rest) != 1:
                raise KeyError(f"Vector element '#{part}' has extra trailing segments after {rest[0]!r}.")
            return item[rest[0]]
        if not rest:
            return item
        try:
            return item.subfield(rest)
        except KeyError as error:
            raise KeyError(f"{self._noun} {self.ref!r}, '#{part}': {error.args[0]}") from None

    def unit_kept_in(self, part: str) -> Optional[tuple[str, str]]:
        """Where the unit of the value at *part* is given, as :func:`chartbook.units.check_prose_match` takes it; None for a number by itself.

        That of a cell of a CSV is its column's, in ``chartbook.toml``; that
        of an estimate or of one of several values is beside them.
        """
        segments = validate_part(part)
        if self.table is not None:
            keys = len(self.table.key_cols or [self.table.key_col])
            return ("column", segments[keys]) if len(segments) > keys else None
        item, walked = self.items.get(segments[0]), segments[:1]
        while isinstance(item, ClaimGroup) and len(walked) < len(segments):
            walked = segments[: len(walked) + 1]
            item = item[walked[-1]]
        if isinstance(item, ClaimVector):
            return "values", "/".join(walked)
        return None if isinstance(item, ClaimValue) and item.is_plain_untyped() else ("value", "/".join(walked))

    def to_dataframe(self):
        """Return a :class:`polars.DataFrame` for CSV-backed claims."""
        if self.table is None:
            raise TypeError(
                f"{self._noun} {self.ref!r} keeps its values in {'a .toml file' if self.data_format == 'toml' else 'chartbook.toml'}, "
                f"and only a table whose data is a .csv is read as a dataframe. Read a value by its key, "
                f"{self._noun.lower()}['<key>']."
            )
        return self.table.to_dataframe()

    def values_for_index(self) -> Optional[dict[str, Any]]:
        """Serialize TOML/inline values for ``index.json``."""
        if self.table is not None or not self.items:
            return None
        return {k: _item_for_index(self.items[k]) for k in sorted(self.items)}


# ---------------------------------------------------------------------------
# Constructors
# ---------------------------------------------------------------------------


def val(
    value: Any,
    *,
    unit: Optional[str] = None,
    se: Optional[float] = None,
    ci: Optional[Sequence[float]] = None,
    p_value: Optional[float] = None,
    n: Optional[int] = None,
    bounds: Optional[str] = None,
    range: Optional[dict[str, float]] = None,
    note: Optional[str] = None,
) -> ClaimValue:
    """Construct a typed scalar or statistical estimate for :func:`claims.write`."""
    return ClaimValue(
        value=value,
        unit=unit,
        se=se,
        ci=tuple(ci) if ci is not None else None,
        p_value=p_value,
        n=n,
        bounds=bounds,
        range=range,
        note=note,
    )


def vec(
    values: Union[Sequence[Any], Mapping[str, Any]],
    *,
    unit: Optional[str] = None,
    bounds: Optional[str] = None,
    range: Optional[dict[str, float]] = None,
    note: Optional[str] = None,
) -> ClaimVector:
    """Construct a typed positional or labeled vector for :func:`claims.write`."""
    if isinstance(values, Mapping):
        copied: Union[list[Any], dict[str, Any]] = {str(k): v for k, v in values.items()}
    else:
        copied = list(values)
    return ClaimVector(values=copied, unit=unit, bounds=bounds, range=range, note=note)


# ---------------------------------------------------------------------------
# TOML & CSV payload parsers
# ---------------------------------------------------------------------------


def _json_scalar(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Path):
        return value.as_posix()
    return value


def _parse_leaf_value(entry: dict, where: str) -> ClaimValue:
    try:
        return ClaimValue(
            value=entry["value"],
            unit=entry.get("unit"),
            se=entry.get("se"),
            ci=tuple(entry["ci"]) if entry.get("ci") is not None else None,
            p_value=entry.get("p_value"),
            n=entry.get("n"),
            bounds=entry.get("bounds"),
            range=entry.get("range"),
            note=entry.get("note"),
        )
    except ValueError as err:
        raise ValueError(f"{where}: {err}") from err


def _parse_leaf_vector(entry: dict, where: str) -> ClaimVector:
    try:
        return ClaimVector(
            values=entry["values"],
            unit=entry.get("unit"),
            bounds=entry.get("bounds"),
            range=entry.get("range"),
            note=entry.get("note"),
        )
    except ValueError as err:
        raise ValueError(f"{where}: {err}") from err


def _parse_group(entry: Mapping[str, Any], where: str, depth: int) -> ClaimGroup:
    if not entry:
        raise ValueError(f"{where}: an empty group. Give it values, or leave it out.")
    if depth > MAX_GROUP_DEPTH:
        raise ValueError(f"{where}: groups nest at most {MAX_GROUP_DEPTH} deep. Flatten it, or make it a keyed CSV table.")
    return ClaimGroup({key: _parse_item(key, child, f"{where}.{key}", depth) for key, child in entry.items()})


def _parse_item(key: Any, entry: Any, where: str, depth: int) -> Any:
    """One key of a TOML table or claim, by the strict leaf predicate (spec §3.3).

    A table with ``value``: a group when ``value`` is itself a table (a
    regressor named ``value``); refused when it is a list; a typed scalar
    when every key is one :data:`TYPED_VALUE_KEYS` has; else refused, since
    ``{ value = 0.45, units = "bps" }`` is a typo, not a group. A table with
    ``values``: a group when ``values`` is a table holding tables or lists;
    a typed vector when every key is one :data:`TYPED_VECTOR_KEYS` has; else
    refused. Any other table is a named group.
    """
    if not isinstance(key, str) or not ID_COMPONENT_PATTERN.match(key):
        raise ValueError(f"{where.rsplit('.', 1)[0]}: invalid data key {key!r}. Keys must match [A-Za-z0-9._-]+.")
    if isinstance(entry, _BUILT_ITEMS):
        # Built in Python (``tables.val(0.42, se=0.08)``) and nested in a dict given to write()
        return entry
    if isinstance(entry, dict):
        if "value" in entry:
            inner = entry["value"]
            if isinstance(inner, (dict, *_BUILT_ITEMS)):
                return _parse_group(entry, where, depth + 1)
            if isinstance(inner, list):
                raise ValueError(f"{where}: 'value' must be a scalar; use 'values' for a vector.")
            if "values" in entry:
                raise ValueError(f"{where}: cannot declare both 'value' and 'values' in one entry.")
            unknown = sorted(set(entry) - TYPED_VALUE_KEYS)
            if unknown:
                raise ValueError(
                    f"{where}: unknown {'key' if len(unknown) == 1 else 'keys'} {unknown} beside 'value'. Allowed: {sorted(TYPED_VALUE_KEYS)}. "
                    f"If 'value' is the name of a regressor, wrap it: value = {{ value = ... }}."
                )
            return _parse_leaf_value(entry, where)
        if "values" in entry:
            inner = entry["values"]
            if isinstance(inner, dict) and any(isinstance(child, (dict, list, *_BUILT_ITEMS)) for child in inner.values()):
                return _parse_group(entry, where, depth + 1)
            unknown = sorted(set(entry) - TYPED_VECTOR_KEYS)
            if unknown:
                raise ValueError(
                    f"{where}: unknown {'key' if len(unknown) == 1 else 'keys'} {unknown} beside 'values'. Allowed: {sorted(TYPED_VECTOR_KEYS)}."
                )
            return _parse_leaf_vector(entry, where)
        return _parse_group(entry, where, depth + 1)
    if isinstance(entry, list):
        try:
            return ClaimVector(values=list(entry))
        except ValueError as err:
            raise ValueError(f"{where}: {err}") from err
    try:
        return ClaimValue(value=entry)
    except ValueError as err:
        raise ValueError(f"{where}: {err}") from err


def parse_toml_payload(
    raw: Mapping[str, Any], *, where: str = "claim data"
) -> dict[str, Any]:
    """Parse a TOML payload of a claim or a table (``data_path``, inline ``data``, ``data.json``).

    - Bare scalar -> untyped :class:`ClaimValue`
    - Bare list -> untyped positional :class:`ClaimVector`
    - Table with ``value`` (keys a subset of :data:`TYPED_VALUE_KEYS`) -> typed :class:`ClaimValue`
    - Table with ``values`` (keys a subset of :data:`TYPED_VECTOR_KEYS`) -> typed :class:`ClaimVector`
    - Any other table -> a named :class:`ClaimGroup`, at most :data:`MAX_GROUP_DEPTH` deep
    - A typo beside ``value``/``values``, or an empty group -> ``ValueError``
    """
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}: data must be a table of keys, got {type(raw).__name__}.")
    return {key: _parse_item(key, entry, f"{where}.{key}", 0) for key, entry in raw.items()}


_INT_RE = re.compile(r"^[+-]?\d+\Z")
#: How a cell of a column of codes may be written: letters, digits and dashes, and no sign or decimal point
_CODE_CELL_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]*\Z")
#: A cell that no number is written as: 01001, 17275R10, 01001-1234, and 912828E4, which reads as 9128280000 (1e5 may be a number)
_CODE_RE = re.compile(r"^(?:0\d+|\d{6,}[eE]\d+|(?!\d+[eE]-?\d+\Z)(?=.*\d)(?=.*[A-Za-z]).*|0\d+-\d+)\Z")
_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?\Z")


def _plain_key(text: str) -> str:
    """A key to suggest for *text*: "São Paulo" is ``sao_paulo``, "S&P 500" is ``s_p_500``."""
    import unicodedata

    # Letters that are not, to Unicode, a letter and an accent
    text = text.lower().translate(str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ð": "d", "þ": "th", "ß": "ss", "æ": "ae", "œ": "oe", "ı": "i"}))
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9.-]+", "_", plain.lower()).strip("_") or "code_1"


def number_in(text: str) -> Optional[Union[int, float]]:
    """The number *text* writes, also as Stata and awk do, ``.5`` and ``-.5``; None for a word, and for a code such as 01001."""
    if re.match(r"[+-]?0\d", text) or not _FLOAT_RE.match(text):
        return None
    return int(text) if _INT_RE.match(text) else float(text)


def _coerce_csv_cell(raw_val: str, *, is_key_col: bool, has_unit: bool, is_code: bool = False) -> Any:
    text = raw_val.strip()
    if is_key_col:
        return text
    if text == "":
        return None
    if is_code:
        return text
    if text.lower() in ("nan", "inf", "-inf", "+inf", "infinity", "-infinity"):
        if has_unit:
            raise ValueError(f"non-finite value {text!r}")
        return text
    if _INT_RE.match(text):
        return int(text)
    if _FLOAT_RE.match(text):
        return float(text)
    if has_unit:
        # Under a unit ChartBook converts, a cell is a number: "1,234" or "-0.34%" is text it cannot check
        raise ValueError(f"{text!r} is text under the column's unit; write the number without separators or a % sign")
    return text


class NotUtf8Error(ValueError):
    """A data file that is not UTF-8 text: said with how to save it as UTF-8."""


def parse_csv_payload(
    source: Union[str, Path, bytes],
    key_col: Union[str, Sequence[str]],
    *,
    units_map: Optional[Mapping[str, str]] = None,
    bounds_map: Optional[Mapping[str, Any]] = None,
    where: str = "claim table",
    warn_size: bool = True,
) -> ClaimTable:
    """Parse a small keyed CSV claim payload (Section 3.2 of ``docs_src/design/claims.md``)."""
    if isinstance(source, (Path, bytes)):
        raw_bytes = source.read_bytes() if isinstance(source, Path) else source
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as err:
            raise NotUtf8Error(
                f"{where}: the file is not UTF-8 (byte {raw_bytes[err.start]:#04x} at position {err.start} is not "
                f"UTF-8 text), as a file saved in a Windows code page such as cp1252 is. Save it as UTF-8: "
                f"in Excel, Save As \"CSV UTF-8 (Comma delimited)\"."
            ) from None
    else:
        text = source.lstrip("\ufeff")
        raw_bytes = text.encode("utf-8")

    reader = csv.reader(io.StringIO(text))
    rows_raw = list(reader)
    if not rows_raw:
        raise ValueError(f"{where}: CSV file is empty.")
    headers = [h.strip() for h in rows_raw[0]]
    if not headers or any(not h for h in headers):
        raise ValueError(f"{where}: CSV header contains an empty column name.")
    if len(set(headers)) != len(headers):
        raise ValueError(f"{where}: CSV header contains duplicate column names: {headers}.")
    for h in headers:
        if not ID_COMPONENT_PATTERN.match(h):
            raise ValueError(
                f"{where}: the column name {h!r} is part of an address ('#row/column'), so it takes letters A to Z, "
                f"digits, '.', '_' and '-' only. Name the column {_plain_key(h)!r}, for example."
            )
    key_cols = [key_col] if isinstance(key_col, str) else list(key_col)
    if not key_cols:
        raise ValueError(f"{where}: key_cols is empty.")
    for kc in key_cols:
        if kc not in headers:
            raise ValueError(
                f"{where}: key column {kc!r} not found in CSV header ({', '.join(headers)})."
            )

    canonical_units: dict[str, str] = {}
    if units_map:
        for col, ustr in units_map.items():
            if col not in headers:
                raise ValueError(f"{where}: units declares unknown column {col!r} (columns: {', '.join(headers)}).")
            canonical_units[col] = units.parse_unit(ustr).canonical

    validated_bounds: dict[str, Any] = {}
    if bounds_map:
        for col, bspec in bounds_map.items():
            if col not in headers:
                raise ValueError(f"{where}: bounds declares unknown column {col!r} (columns: {', '.join(headers)}).")
            uspec = units.parse_unit(canonical_units[col]) if col in canonical_units else None
            b_str = bspec if isinstance(bspec, str) else None
            r_dict = bspec if isinstance(bspec, dict) else None
            units.validate_bounds_spec(uspec, bounds=b_str, range_spec=r_dict, where=f"{where}.{col}")
            validated_bounds[col] = bspec

    # A column of codes (FIPS, ZIP, CUSIP) is text, all of it: as numbers 01001 would lose its zero, and 912828E4 be
    # 9128280000. One with a unit or bounds, or with a 0.42, a -3 or a 5% in it, is of numbers, whatever its other
    # cells look like. A cell with no digit, a gap written n/a, says nothing of what the others are
    codes = set()
    for i, col in enumerate(headers):
        if col in canonical_units or col in validated_bounds:
            continue
        cells = [cell for cell in (row[i].strip() for row in rows_raw[1:] if len(row) > i) if any(map(str.isdigit, cell))]
        if all(map(_CODE_CELL_RE.match, cells)) and any(map(_CODE_RE.match, cells)):
            codes.add(col)
    rows_by_key: dict[str, dict[str, Any]] = {}
    for line_no, raw_row in enumerate(rows_raw[1:], start=2):
        if not raw_row or all(not cell.strip() for cell in raw_row):
            continue
        if len(raw_row) != len(headers):
            raise ValueError(
                f"{where} line {line_no}: expected {len(headers)} columns, got {len(raw_row)}."
            )
        row_dict: dict[str, Any] = {}
        for col, cell_text in zip(headers, raw_row):
            try:
                row_dict[col] = _coerce_csv_cell(
                    cell_text,
                    is_key_col=(col in key_cols),
                    has_unit=(col in canonical_units and not units.parse_unit(canonical_units[col]).custom),
                    is_code=(col in codes),
                )
            except ValueError as err:
                raise ValueError(f"{where} line {line_no}, column {col!r}: {err}") from err
        parts = []
        for kc in key_cols:
            cell = row_dict[kc]
            if not isinstance(cell, str) or not cell:
                raise ValueError(f"{where} line {line_no}: empty key in key column {kc!r}.")
            if not ID_COMPONENT_PATTERN.match(cell):
                raise ValueError(
                    f"{where} line {line_no}: {cell!r} in the key column {kc!r} is part of an address ('#row/column'), "
                    f"so it takes letters A to Z, digits, '.', '_' and '-' only. Add a column of short codes "
                    f"({_plain_key(cell)!r}, for example), name it in key_cols, and keep {kc!r} for people to read."
                )
            parts.append(cell)
        rkey = "/".join(parts)
        if rkey in rows_by_key:
            raise ValueError(f"{where} line {line_no}: duplicate row key {rkey!r} in {', '.join(key_cols)}.")
        rows_by_key[rkey] = row_dict

    n_cells = len(rows_by_key) * len(headers)
    if warn_size and (n_cells > CSV_CELL_WARNING or len(raw_bytes) > CSV_BYTES_WARNING):
        warnings.warn(
            f"{where}: table CSV has {n_cells:,} cells ({len(raw_bytes):,} bytes), exceeding the "
            f"recommended guardrail ({CSV_CELL_WARNING:,} cells / {CSV_BYTES_WARNING // 1_000_000} MB). "
            f"A table this large reads better as a [dataframes.*] asset.",
            UserWarning,
            stacklevel=2,
        )

    return ClaimTable(
        key_col=key_cols[0],
        key_cols=key_cols,
        columns=headers,
        rows_by_key=rows_by_key,
        units=canonical_units,
        bounds=validated_bounds,
    )


# ---------------------------------------------------------------------------
# Canonical TOML & CSV writers (atomic, cleanly diffable)
# ---------------------------------------------------------------------------


def _toml_key(k: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]+", k):
        return k
    return jsonfile.dumps(k)


def _toml_scalar(v: Any) -> str:
    v = _plain(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ValueError(f"Cannot write non-finite float {v!r} to claim TOML.")
        return repr(v)
    if isinstance(v, datetime):
        if v != v:  # pandas' NaT, which is a datetime
            raise ValueError("Cannot write a missing date (NaT) to claim TOML.")
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        return jsonfile.dumps(v, ensure_ascii=False)
    raise ValueError(f"Unsupported scalar type {type(v).__name__} in claim TOML.")


def _toml_inline_table(d: Mapping[str, Any]) -> str:
    parts = []
    for k, v in d.items():
        if isinstance(v, dict):
            parts.append(f"{_toml_key(k)} = {_toml_inline_table(v)}")
        elif isinstance(v, (list, tuple)):
            parts.append(f"{_toml_key(k)} = [{', '.join(_toml_scalar(x) for x in v)}]")
        else:
            parts.append(f"{_toml_key(k)} = {_toml_scalar(v)}")
    return "{ " + ", ".join(parts) + " }"


def _value_fields(item: ClaimValue) -> dict[str, Any]:
    fields: dict[str, Any] = {"value": item.value}
    for name in ("unit", "se", "ci", "p_value", "n", "bounds", "range", "note"):
        v = getattr(item, name)
        if v is not None:
            fields[name] = list(v) if name == "ci" else (dict(v) if name == "range" else v)
    return fields


def _emit_toml_table(items: Mapping[str, Any], prefix: list[str], blocks: list[str]) -> list[str]:
    """The lines of one TOML table's own keys; its sub-tables are appended to *blocks*, after it."""
    header = lambda path: "[" + ".".join(_toml_key(p) for p in path) + "]"  # noqa: E731 - each segment quoted alone
    lines: list[str] = []
    later: list[tuple[str, Any]] = []
    for key in sorted(items):
        item = items[key]
        k = _toml_key(key)
        if isinstance(item, ClaimGroup):
            later.append((key, item))
        elif isinstance(item, ClaimValue):
            lines.append(f"{k} = {_toml_scalar(item.value)}" if item.is_plain_untyped() else f"{k} = {_toml_inline_table(_value_fields(item))}")
        elif isinstance(item, ClaimVector):
            if item.is_plain_untyped_list():
                lines.append(f"{k} = [{', '.join(_toml_scalar(x) for x in item.values)}]")
            elif isinstance(item.values, list):
                fields = {"values": list(item.values)}
                for name in ("unit", "bounds", "range", "note"):
                    v = getattr(item, name)
                    if v is not None:
                        fields[name] = dict(v) if name == "range" else v
                lines.append(f"{k} = {_toml_inline_table(fields)}")
            elif len(item.values) <= 3 and item.bounds is None and item.range is None and item.note is None:
                fields = {"unit": item.unit} if item.unit is not None else {}
                fields["values"] = dict(item.values)
                lines.append(f"{k} = {_toml_inline_table(fields)}")
            else:
                later.append((key, item))
        else:
            raise TypeError(f"Unsupported data item type for {key!r}: {type(item).__name__}.")
    for key, item in later:
        path = [*prefix, key]
        if isinstance(item, ClaimGroup):
            own = _emit_toml_table(item.children, path, sub := [])
            blocks.append("\n".join([header(path), *own]) if own else header(path))
            blocks.extend(sub)
        else:
            block = [header(path)]
            if item.unit is not None:
                block.append(f"unit = {_toml_scalar(item.unit)}")
            if item.bounds is not None:
                block.append(f"bounds = {_toml_scalar(item.bounds)}")
            if item.range is not None:
                block.append(f"range = {_toml_inline_table(item.range)}")
            if item.note is not None:
                block.append(f"note = {_toml_scalar(item.note)}")
            block.append(header([*path, "values"]))
            block.extend(f"{_toml_key(vk)} = {_toml_scalar(vv)}" for vk, vv in item.values.items())
            blocks.append("\n".join(block))
    return lines


def serialize_toml_payload(items: Mapping[str, Any]) -> str:
    """Serialize validated items (values, vectors, groups) into canonical, cleanly diffable TOML.

    A table's own keys come before any of its sub-tables, so no key lands
    in the wrong table; each segment of a header is quoted alone
    (``[spec1."panel.a"]``).
    """
    blocks: list[str] = []
    top = _emit_toml_table(items, [], blocks)
    sections = (["\n".join(top)] if top else []) + blocks
    return ("\n\n".join(sections) + "\n") if sections else ""


def _atomic_write_text(target: Path, text: str) -> bool:
    """Write *text* to *target* by a rename; a file that holds these bytes already is left as it is (False), but in a build.

    With LF line endings, or CRLF where the file there has them throughout:
    a committed file git checked out in CRLF (``core.autocrlf`` on Windows)
    and written again in LF shows as changed to ``git status``, though it
    is the same, and a snapshot would stop for it.
    """
    newline = "\n"
    try:
        existing = target.read_bytes() if target.is_file() else None
        if existing and b"\r\n" in existing and existing.count(b"\r\n") == existing.count(b"\n"):
            newline = "\r\n"
        if existing is not None and existing == text.replace("\n", newline).encode("utf-8"):
            from chartbook import built

            if not built.to_be_written(target):  # a build writes it, so that it is the build's (built.finished)
                return False
    except OSError:
        pass
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline=newline)
        rewrite_when_let(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    return True


def _refuse_null(item: Any, where: str) -> None:
    """:raises ValueError: Naming the place, if a value to be written is null or holds one: TOML has none."""
    if item is None:
        raise ValueError(f"{where}: null is no value. Give it one, or leave it out.")
    inner = item.items() if isinstance(item, Mapping) else enumerate(item) if isinstance(item, (list, tuple)) else ()
    for key, one in inner:
        _refuse_null(one, f"{where}.{key}")


def _arrays_listed(item: Any, *, one_too: bool = False) -> Any:
    """*item* with each numpy array and each polars or pandas column in it as a list, as a regression gives its coefficients.

    A numpy array of one number is that number, but under ``values`` (*one_too*).
    """
    if isinstance(item, dict):
        return {key: _arrays_listed(value, one_too=key == "values") for key, value in item.items()}
    shape, library = getattr(item, "shape", ()), type(item).__module__.partition(".")[0]
    if library in ("polars", "pandas") and shape or library == "numpy" and shape and (one_too or math.prod(shape) != 1):
        for name in ("tolist", "to_list"):
            if hasattr(item, name):
                return getattr(item, name)()
    return item


def as_its_file(rendered: str, path: Union[str, Path]) -> str:
    """The text to write to a data file: TOML as :func:`serialize_toml_payload` has it, or the same in JSON where the file is a ``.json``."""
    if not str(path).lower().endswith(".json"):
        return rendered
    return json.dumps(tomlfile.loads(rendered), indent=2, ensure_ascii=False, default=str, allow_nan=True) + "\n"


def _normalize_write_payload(
    payload: Mapping[str, Any], *, where: str
) -> dict[str, Union[ClaimValue, ClaimVector]]:
    normalized: dict[str, Union[ClaimValue, ClaimVector]] = {}
    for key, item in payload.items():
        if not isinstance(key, str) or not ID_COMPONENT_PATTERN.match(key):
            raise ValueError(f"{where}: invalid claim data key {key!r}. Keys must match [A-Za-z0-9._-]+.")
        item = _arrays_listed(item)
        _refuse_null(item, f"{where}.{key}")
        if isinstance(item, (ClaimValue, ClaimVector, ClaimGroup)):
            normalized[key] = item
        elif isinstance(item, dict):
            parsed = parse_toml_payload({key: item}, where=where)
            normalized[key] = parsed[key]
        else:
            try:
                normalized[key] = ClaimVector(values=list(item)) if isinstance(item, (list, tuple)) else ClaimValue(value=item)
            except ValueError as error:
                raise ValueError(f"{where}.{key}: {error}") from None
    # Validate bounds before touching disk
    for key, item in normalized.items():
        if isinstance(item, ClaimValue):
            err = item.check_bounds()
            if err:
                raise ValueError(f"{where}.{key}: {err}")
        else:
            errs = item.check_bounds()  # a vector's, or every value's in a group
            if errs:
                raise ValueError(f"{where}.{key}: {'; '.join(errs)}")
    return normalized


def _dataframe_or_rows_to_csv(
    payload: Any,
    key_col: str,
    *,
    units_map: Optional[Mapping[str, str]],
    bounds_map: Optional[Mapping[str, Any]],
    where: str,
) -> str:
    # Support Polars DataFrame, Pandas DataFrame, or Sequence[Mapping]
    if hasattr(payload, "to_dicts") and callable(payload.to_dicts):
        rows = payload.to_dicts()
        columns = list(payload.columns)
    elif hasattr(payload, "to_dict") and hasattr(payload, "columns"):
        columns = [str(c) for c in payload.columns]
        # A gap is an empty cell, as a polars null is: pandas' own are NaN, NaT and NA, which are words in a file
        rows = [
            {str(name): value if there[name] else None for name, value in row.items()}
            for row, there in zip(payload.to_dict(orient="records"), payload.notna().to_dict(orient="records"))
        ]
    elif isinstance(payload, Sequence) and not isinstance(payload, (str, bytes)):
        rows = [dict(r) for r in payload]
        if not rows:
            raise ValueError(f"{where}: cannot write empty row list without columns.")
        # Every row's keys, in the order they come: a column only a later row has is a column
        columns = list(dict.fromkeys(key for row in rows for key in row))
    else:
        raise TypeError(
            f"{where}: table_path claim expects a Polars DataFrame, Pandas DataFrame, or list of row dicts; "
            f"got {type(payload).__name__}."
        )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: ("" if row.get(c) is None else _json_scalar(_plain(row.get(c)))) for c in columns})
    csv_text = buf.getvalue()
    # Validate parsed CSV (key uniqueness, ID pattern, units, bounds) BEFORE touching disk
    table = parse_csv_payload(
        csv_text,
        key_col,
        units_map=units_map,
        bounds_map=bounds_map,
        where=where,
    )
    bound_errs = table.check_bounds()
    if bound_errs:
        raise ValueError(f"{where}: {'; '.join(bound_errs)}")
    return csv_text


#: Schema identifier for optional git-tracked claim provenance stamps.
PROVENANCE_SCHEMA = "chartbook/provenance/v1"


def parse_provenance(
    raw: Mapping[str, Any], *, where: str = "provenance"
) -> dict[str, Any]:
    """Validate and normalize a ``chartbook/provenance/v1`` claim provenance stamp."""
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}: provenance must be a TOML table, got {type(raw).__name__}.")
    schema = raw.get("schema")
    if schema != PROVENANCE_SCHEMA:
        raise ValueError(
            f"{where}: expected schema = {PROVENANCE_SCHEMA!r}, got {schema!r}."
        )
    out: dict[str, Any] = {"schema": PROVENANCE_SCHEMA}
    if "claim_id" in raw:
        if not isinstance(raw["claim_id"], str) or not raw["claim_id"].strip():
            raise ValueError(f"{where}: 'claim_id' must be a non-empty string.")
        out["claim_id"] = raw["claim_id"].strip()
    if "written_at" in raw:
        out["written_at"] = _json_scalar(raw["written_at"])
    raw_inputs = raw.get("inputs", [])
    if not isinstance(raw_inputs, list):
        raise ValueError(f"{where}: 'inputs' must be an array of tables ([[inputs]]).")
    normalized_inputs: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_inputs):
        if not isinstance(item, Mapping):
            raise ValueError(f"{where}: inputs[{idx}] must be a table.")
        ref = item.get("ref")
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError(f"{where}: inputs[{idx}] requires a non-empty 'ref' string.")
        norm_item: dict[str, Any] = {"ref": ref.strip()}
        for k in ("content_hash", "as_of", "license_expiration"):
            if k in item and item[k] is not None:
                norm_item[k] = _json_scalar(item[k])
        normalized_inputs.append(norm_item)
    if normalized_inputs:
        out["inputs"] = normalized_inputs
    return out


# ---------------------------------------------------------------------------
# Loading a ClaimData from a ClaimLocation (local or pinned store bundle)
# ---------------------------------------------------------------------------


def read_data_file(path: Union[str, Path]) -> dict:
    """What a claim's or table's TOML or JSON data file holds. :raises ValueError: That names the file, where it is neither.

    A snapshot keeps either as ``data.toml``, so that it is JSON is told by
    its first character: no TOML begins with ``{``.
    """
    try:
        text = tomlfile.read_text(path)
        if str(path).lower().endswith(".json") or text.lstrip("\ufeff \t\r\n").startswith("{"):
            return jsonfile.loads(text)
        return tomlfile.loads(text)
    except tomlfile.NotUtf8Error:
        raise  # names the file already
    except ValueError as error:
        kind = "JSON" if str(path).lower().endswith(".json") else "TOML"
        raise ValueError(f"{path} is not valid {kind}: {error}") from None


def load_from_location(ref_text: str, location: ClaimLocation) -> ClaimData:
    """Materialize a :class:`ClaimData` from a resolved :class:`ClaimLocation`."""
    entry = dict(location.entry or {})
    base_dir = location.base_dir
    definition: dict[str, Any] = {}
    if location.definition_path is not None and location.definition_path.is_file():
        definition = jsonfile.loads(location.definition_path.read_text(encoding="utf-8"))
        # Populate missing structural fields from canonical definition.json (pinned store bundles)
        for k in ("body", "data_format", "depends_on", "derived_from", "key_col", "units", "bounds", "verified_by", "docs"):
            if k in definition and k not in entry:
                entry[k] = definition[k]
        if "depends_on" not in entry and "derived_from" in entry:
            entry["depends_on"] = entry["derived_from"]

    body = ""
    if isinstance(entry.get("body"), str):
        body = entry["body"]
    elif isinstance(entry.get("body_path"), str) and base_dir is not None:
        bp = base_dir / entry["body_path"]
        if bp.is_file():
            body = bp.read_text(encoding="utf-8", errors="replace")  # run --check says a body that is not UTF-8

    data_format = location.data_format or hashing.claim_data_format(entry)
    items: dict[str, Union[ClaimValue, ClaimVector]] = {}
    table: Optional[ClaimTable] = None

    if data_format == "toml":
        if location.path is None or not looking.is_file(location.path):
            raise FileNotFoundError(
                f"Claim {ref_text!r} declares data_path, but no file exists at {location.path}."
            )
        with hashing.refusing_a_pointer(location.path):
            raw_data = read_data_file(location.path)
        items = parse_toml_payload(raw_data, where=str(location.path))
    elif data_format == "csv":
        if location.path is None or not looking.is_file(location.path):
            raise FileNotFoundError(
                f"Claim {ref_text!r} declares table_path, but no file exists at {location.path}."
            )
        key_col = entry.get("key_col")
        if not isinstance(key_col, str) or not key_col:
            raise ValueError(f"Claim {ref_text!r} uses table_path without a key_col.")
        with hashing.refusing_a_pointer(location.path):
            table = parse_csv_payload(
                location.path,
                key_col,
                units_map=entry.get("units"),
                bounds_map=entry.get("bounds"),
                where=str(location.path),
            )
    elif data_format == "inline":
        if location.path is not None and location.path.name in ("data.json", "values.json") and looking.is_file(location.path):
            raw_vals = read_data_file(location.path)
        elif "data" in entry and entry["data"] is not None:
            raw_vals = entry["data"]
        else:
            raw_vals = entry.get("values") or {}
        items = parse_toml_payload(raw_vals, where=f"[claims.{ref_text}.data]")

    spec_hash = location.spec_hash
    content_hash = location.content_hash
    if spec_hash is None or content_hash is None:
        try:
            # What a review covers is the tool's to say: a project with the client alone reads the values
            computed_spec, computed_content = hashing.hash_claim(entry, base_dir, body_text=body, reviewed=hashing.reads_markdown())
            spec_hash = spec_hash or computed_spec or None
            content_hash = content_hash or computed_content.content_hash
        except OSError:
            pass
        except ValueError as error:
            raise ValueError(f"{base_dir / 'chartbook.toml' if base_dir is not None else ref_text}: {error}") from None

    name = str(entry.get("name") or ref_text.rsplit("/", 1)[-1].split("#", 1)[0])
    deps = list(entry.get("depends_on") or entry.get("derived_from") or [])
    meta_dict: dict[str, Any] = {
        "ref": ref_text,
        "name": name,
        "description": entry.get("description", ""),
        "body": body,
        "data_format": data_format,
        "depends_on": deps,
        "tags": list(entry.get("tags") or []),
        "verified_by": list(entry.get("verified_by") or []),
        "spec_hash": spec_hash,
        "content_hash": content_hash,
    }
    if entry.get("key_col"):
        meta_dict["key_col"] = entry["key_col"]
    if entry.get("units"):
        meta_dict["units"] = dict(entry["units"])
    if entry.get("bounds"):
        meta_dict["bounds"] = dict(entry["bounds"])
    if location.path is not None:
        meta_dict["path"] = str(location.path)
    if location.provenance_path is not None and location.provenance_path.is_file():
        try:
            meta_dict["provenance"] = parse_provenance(
                tomlfile.read(location.provenance_path), where=str(location.provenance_path)
            )
        except (OSError, ValueError):
            pass

    return ClaimData(
        ref=ref_text,
        name=name,
        body=body,
        data_format=data_format,
        items=items,
        table=table,
        meta=meta_dict,
        spec_hash=spec_hash,
        content_hash=content_hash,
    )


# ---------------------------------------------------------------------------
# Public front-door functions
# ---------------------------------------------------------------------------


def _resolve_claim(ref: Union[str, AssetRef], start_dirs: list) -> tuple[AssetRef, ClaimLocation]:
    asset = parse_asset_ref(ref, kind="claim")
    if asset.part is not None:
        raise ValueError(
            f"Reference {str(asset)!r} includes '#{asset.part}'. Use claims.get({str(asset)!r}) "
            f"for a single part, or claims.load({str(asset).split('#', 1)[0]!r}) for the whole claim."
        )
    loc = resolve(asset, kind="claim", start_dirs=start_dirs)
    if not isinstance(loc, ClaimLocation):
        raise TypeError(f"Expected a claim location for {str(asset)!r}, got {type(loc).__name__}.")
    return asset, loc


def load(
    ref: Union[str, AssetRef],
    *,
    project_dir: Optional[Union[str, Path]] = None,
) -> ClaimData:
    """Load a local or pinned cross-pipeline claim as a :class:`ClaimData`."""
    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset, loc = _resolve_claim(ref, start_dirs)
    return load_from_location(str(asset), loc)


def meta(
    ref: Union[str, AssetRef],
    *,
    project_dir: Optional[Union[str, Path]] = None,
) -> dict[str, Any]:
    """Return metadata for a claim (``body``, ``name``, ``description``, ``depends_on``, hashes)."""
    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset, loc = _resolve_claim(ref, start_dirs)
    return dict(load_from_location(str(asset), loc).meta)


def get(
    ref: Union[str, AssetRef],
    *,
    as_unit: Optional[str] = None,
    project_dir: Optional[Union[str, Path]] = None,
) -> Union[ClaimValue, float]:
    """Fetch a single ``#part`` from a local or pinned claim.

    When *as_unit* is given, converts the resolved value and returns a ``float``.
    Otherwise returns the :class:`ClaimValue`.
    """
    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset = parse_asset_ref(ref, kind="claim")
    if asset.part is None:
        raise ValueError(
            f"claims.get({str(asset)!r}) requires a '#part' (e.g. '{asset}#peak_yield'). "
            f"Use claims.load({str(asset)!r}) to load the whole claim."
        )
    validate_part(asset.part)
    whole = AssetRef(
        registry=asset.registry,
        scope=asset.scope,
        pipeline=asset.pipeline,
        kind="claim",
        name=asset.name,
        rev=asset.rev,
    )
    loc = resolve(whole, kind="claim", start_dirs=start_dirs)
    if not isinstance(loc, ClaimLocation):
        raise TypeError(f"Expected a claim location for {str(whole)!r}, got {type(loc).__name__}.")
    data = load_from_location(str(whole), loc)
    cv = data.get_part(asset.part)
    if as_unit is not None:
        return cv.as_unit(as_unit)
    return cv


def path(
    ref: Union[str, AssetRef],
    *,
    project_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Return the path to a claim's ``data_path`` file.

    Raises :class:`TypeError` for a claim that is prose alone, or whose data is inline.
    """
    from chartbook.assets import _make_room

    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset, loc = _resolve_claim(ref, start_dirs)
    if loc.data_format not in ("toml", "csv") or loc.path is None:
        raise TypeError(
            f"Claim {str(asset)!r} is {loc.data_format}-backed and has no standalone data file. "
            f"Use claims.load({str(asset)!r}) to read it."
        )
    if asset.is_local and not loc.content_hash:
        _make_room(loc.path, start_dirs)
    return loc.path


def write(
    name: Union[str, AssetRef],
    payload: Any,
    *,
    project_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Atomically write validated claim data to a local claim's declared ``data_path``.

    ChartBook never programmatically edits ``chartbook.toml``; a claim that
    is prose alone, or whose data is inline, raises an error that says to
    declare a ``data_path``.
    """
    from chartbook.assets import _make_room

    start_dirs = caller_start_dirs(project_dir, sys._getframe(1))
    asset = parse_asset_ref(name, kind="claim")
    if not asset.is_local:
        raise ValueError(
            f"Cannot write to another pipeline's claim ({str(asset)!r}). "
            f"claims.write() only writes claims declared in this pipeline."
        )
    if asset.part is not None:
        raise ValueError(
            f"claims.write() writes a whole claim's data file, not a single part ({str(asset)!r})."
        )
    loc = resolve(asset, kind="claim", start_dirs=start_dirs)
    if not isinstance(loc, ClaimLocation):
        raise TypeError(f"Expected a claim location for {str(asset)!r}, got {type(loc).__name__}.")
    if loc.data_format not in ("toml", "csv") or loc.path is None:
        raise ValueError(
            f"Claim {asset.name!r} is {loc.data_format}-backed and has no data_path. "
            f'Declare data_path = "./claims/data/{asset.name}.toml" '
            f"in [claims.{asset.name}] before calling claims.write(); ChartBook never edits chartbook.toml."
        )
    where = f"[claims.{asset.name}]"
    if loc.data_format == "toml":
        if not isinstance(payload, Mapping):
            raise TypeError(
                f"{where}: data_path claim expects a mapping of keys to values, got {type(payload).__name__}."
            )
        normalized = _normalize_write_payload(payload, where=where)
        rendered = as_its_file(serialize_toml_payload(normalized), loc.path)
    else:
        entry = dict(loc.entry or {})
        key_col = entry.get("key_col")
        if not isinstance(key_col, str) or not key_col:
            raise ValueError(f"{where}: table_path claim requires key_col.")
        rendered = _dataframe_or_rows_to_csv(
            payload,
            key_col,
            units_map=entry.get("units"),
            bounds_map=entry.get("bounds"),
            where=where,
        )
    _make_room(loc.path, start_dirs)
    _atomic_write_text(loc.path, rendered)
    return loc.path


# ---------------------------------------------------------------------------
# LaTeX \cbcheck{val}{ref} balanced-brace scanner & --appendix generator
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TexCheckHit:
    """One ``\\cbcheck{val}{ref}`` invocation found in a ``.tex`` source file."""

    file: Path
    line: int
    written: str
    raw_ref: str
    query: dict[str, str] = field(default_factory=dict)
    #: Set when the citation could not be read at all (a missing argument, an ``\input`` that
    #: names no file): reported as a failure, never passed over.
    problem: Optional[str] = None
    #: Whether the problem is that the file is no LaTeX source: a Word file, a PDF, a file that is not text
    not_latex: bool = False
    #: Whether the problem is an ``\\input`` of a file of the project that is not there
    no_such_input: bool = False
    #: The text that follows it, as far as a unit typed after the number goes: ``\\,\\% of GDP``
    after: str = ""


#: Files a paper is written in that are no LaTeX source, by their ending: no number in them is read
_NOT_LATEX = {
    ".docx": "a Word file", ".docm": "a Word file", ".doc": "a Word file", ".rtf": "a Rich Text file", ".odt": "an OpenDocument file",
    ".pptx": "a PowerPoint file", ".ppt": "a PowerPoint file", ".xlsx": "an Excel file", ".xlsm": "an Excel file", ".xls": "an Excel file",
    ".pdf": "a PDF",
}


def not_latex_source(path: Path, head: Optional[bytes] = None) -> Optional[str]:
    """What *path* is, where it is no file of LaTeX source: ``a Word file``, ``a PDF``; None for a file of text.

    By its ending, and by how it begins where *head*, its first bytes, is
    given: a zip (which a Word file is), a PDF, or bytes that are no text.
    A file of text is read whatever its ending: a README with an example.
    """
    kind = _NOT_LATEX.get(path.suffix.lower())
    if kind is None and head is not None:
        if head.startswith(b"%PDF-"):
            kind = "a PDF"
        elif head.startswith(b"PK\x03\x04"):
            kind = "a zip file, as a Word, PowerPoint or Excel file is,"
        elif b"\x00" in head[:8192]:
            kind = "not a file of text"
    return kind


def not_latex_said(name: str, kind: str) -> str:
    """One sentence for a file that is given to be checked and is no LaTeX source."""
    return (
        f"{name} is {kind} and what is checked is LaTeX source (.tex): no number in it was read. A number that is not in LaTeX "
        f"goes in a note, as [4.26%](cb:claim/NAME#KEY), which `chartbook run --check` checks."
    )


@dataclass(frozen=True)
class TexCheckResult:
    """Verification outcome for a single ``\\cbcheck{val}{ref}`` hit."""

    index: int
    hit: TexCheckHit
    ok: bool
    message: str
    resolved_ref: Optional[str] = None
    stored_value: Any = None
    stored_unit: Optional[str] = None
    content_hash: Optional[str] = None
    #: What is worth saying of a check that holds (:attr:`chartbook.units.MatchResult.warnings`)
    warnings: tuple[str, ...] = ()
    #: Not checked, and no failure: it cites a dependency with no pin, which a check does not pin (its warning says so),
    #: or one pinned at a commit git on this machine does not have, which a check does not fetch
    unchecked: bool = False
    #: Why it was not checked, for the summary: "not pinned yet" or "not fetched here"
    unchecked_why: str = ""
    #: What is wrong, in a word, where it does not hold: a key of :data:`chartbook.units.FAULTS`
    fault: Optional[str] = None
    #: What to write in place of ``hit.written``: the stored value in its unit, places and markup; None where none would be right
    expected: Optional[str] = None
    #: Whether it cites a value that there is no more (:func:`is_gone`)
    gone: bool = False


_VERBATIM_ENVS = frozenset({
    "verbatim", "verbatim*", "Verbatim", "lstlisting", "minted", "comment", "filecontents", "filecontents*",
})
#: Commands that typeset what follows between two marks as it is: \\verb|...|, \\lstinline[...]|...|
_VERBATIM_COMMANDS = frozenset({"verb", "lstinline", "Verb", "mintinline", "mint"})
_DEF_MACROS = frozenset({
    "newcommand", "renewcommand", "providecommand", "def", "edef", "gdef", "xdef", "DeclareRobustCommand",
    "NewDocumentCommand", "RenewDocumentCommand", "ProvideDocumentCommand", "DeclareDocumentCommand",
})
#: xparse's definitions, whose argument spec is a group of its own: \NewDocumentCommand{\foo}{m m}{body}
_XPARSE_MACROS = frozenset({"NewDocumentCommand", "RenewDocumentCommand", "ProvideDocumentCommand", "DeclareDocumentCommand"})
_BARE_INPUT_RE = re.compile(r"[^\s{}\\%]+")
_CONTROL_RE = re.compile(r"\\([A-Za-z@]+)\*?")
_NAME_ONLY_RE = re.compile(r"\\[A-Za-z@]+")
#: A \cbcheck in the body of the paper's own macro, given its two arguments (its own definition has none)
_WRAPS_CBCHECK_RE = re.compile(r"\\cbcheck\s*\{")
#: Another name for \cbcheck: \let\chk\cbcheck, \let\chk=\cbcheck
_LET_CBCHECK_RE = re.compile(r"\s*(\\[A-Za-z@]+)\s*=?\s*\\cbcheck(?![A-Za-z@])")
#: The name and the body of a \cbtable's definition in `chartbook export tex`'s file
_EXPORT_TABLE_NAME_RE = re.compile(r"\s*cb@table@\\detokenize\{([^{}]*)\}\s*")
_EXPORT_TABLE_INPUT_RE = re.compile(r"\s*\\input\{([^{}]*)\}\s*")
_INPUT_MACRO_RE = re.compile(r"\\(input|include)\s*\{([^}]+)\}")


def _is_escaped(text: str, pos: int) -> bool:
    """Return True if *text[pos]* is preceded by an odd number of backslashes."""
    n = 0
    j = pos - 1
    while j >= 0 and text[j] == "\\":
        n += 1
        j -= 1
    return (n % 2) == 1


def _read_brace_group(text: str, pos: int) -> tuple[Optional[str], int]:
    """Read a balanced ``{...}`` group starting at *pos*, skipping ``%`` comments inside."""
    n = len(text)
    if pos >= n or text[pos] != "{":
        return None, pos
    depth = 0
    i = pos
    buf: list[str] = []
    while i < n:
        ch = text[i]
        if ch == "%" and not _is_escaped(text, i):
            # Skip to end of line
            nl = text.find("\n", i)
            if nl == -1:
                i = n
                break
            i = nl + 1
            continue
        if ch == "{" and not _is_escaped(text, i):
            if depth > 0:
                buf.append(ch)
            depth += 1
            i += 1
            continue
        if ch == "}" and not _is_escaped(text, i):
            depth -= 1
            if depth == 0:
                return "".join(buf), i + 1
            buf.append(ch)
            i += 1
            continue
        if depth > 0:
            buf.append(ch)
        i += 1
    return None, pos


def _skip_ws_and_comments(text: str, pos: int) -> int:
    n = len(text)
    i = pos
    while i < n:
        if text[i].isspace():
            i += 1
        elif text[i] == "%" and not _is_escaped(text, i):
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
        else:
            break
    return i


#: Commands whose first argument is an address, in which % is a character and no comment
_ADDRESS_MACROS = frozenset({"url", "nolinkurl", "path", "href"})


def _after_address(text: str, pos: int) -> int:
    """Past the ``{...}`` at *pos*, read as an address: a ``%`` in it is itself. *pos* where there is none, or it does not close in its paragraph.

    ``\\href``'s options before it (``[page=2]``) are passed, and
    ``\\url|...|`` is read to its second bar.
    """
    options = _ADDRESS_OPTIONS.match(text, pos)
    start = options.end() if options else pos
    if start < len(text) and text[start] in "|!+":
        ends = re.compile(r"[\n" + re.escape(text[start]) + "]").search(text, start + 1)
        return ends.end() if ends and ends.group(0) != "\n" else pos
    if start >= len(text) or text[start] != "{":
        return pos
    depth = 0
    for found in _ADDRESS_ENDS.finditer(text, start):
        if found.group(0) not in "{}":
            break
        if not _is_escaped(text, found.start()):
            depth += 1 if found.group(0) == "{" else -1
            if depth == 0:
                return found.end()
    return pos


#: \href's options, on the line, before its address
_ADDRESS_OPTIONS = re.compile(r"[ \t]*(?:\[[^\]\n]*\][ \t]*)?")
#: A brace, or a blank line, which ends any argument
_ADDRESS_ENDS = re.compile(r"[{}]|\n[ \t]*\n")
_SPACES = re.compile(r"[ \t]*")
_END_DOCUMENT = re.compile(r"\s*\{\s*document\s*\}")
#: Commands that a name follows, which is made or set there and not used: \\newif\\ifdraft, \\let\\code\\lstinline
_NAMES_FOLLOW = {"newif": 1, "let": 2}


class _Nesting:
    """How deep a scan of a ``.tex`` file is in groups and in ``\\if…`` … ``\\fi``, told of each brace and command it passes.

    The scan passes over comments, verbatim text, addresses and
    ``\\iffalse`` blocks itself, so what is in them is not counted.
    """

    def __init__(self) -> None:
        self.groups = 0
        self.conditionals = 0
        #: An \\if… with a { after it was passed: one with branches in groups, or \\ifdraft{\\small …}\\fi
        self.unsure = False

    def character(self, ch: str) -> None:
        if ch == "{":
            self.groups += 1
        elif ch == "}":
            self.groups = max(0, self.groups - 1)

    def command(self, text: str, cmd: str, cmd_end: int) -> None:
        if cmd == "fi":
            self.conditionals = max(0, self.conditionals - 1)
        elif cmd.startswith("if") and cmd not in _NOT_CONDITIONALS:
            # \ifthenelse{...}, \ifstrequal {a}...: their branches are groups, and they have no \fi.
            # \newcommand{\ifempty}: a name, and no condition
            after = _skip_ws_and_comments(text, cmd_end)
            if text[after:after + 1] not in ("{", "}"):
                self.conditionals += 1
            elif text[after] == "{":
                self.unsure = True

    def past_iffalse(self, text: str, start: int) -> int:
        """Past what an ``\\iffalse`` whose body begins at *start* leaves out: past its ``\\fi``, or past its ``\\else``, after which LaTeX typesets until the ``\\fi``."""
        depth = 1
        for found in _TEX_CONDITIONAL.finditer(text, start):
            if _is_escaped(text, found.start()):
                continue  # \\fi: a line break, then letters
            opens = text.rfind("\n", 0, found.start()) + 1
            if any(not _is_escaped(text, opens + at.start()) for at in re.finditer("%", text[opens:found.start()])):
                continue  # in a comment, which TeX passes over here too
            word = found.group(1)
            if word == "else":
                if depth == 1:
                    self.conditionals += 1  # its \fi is still to come
                    return found.end()
            elif word == "fi":
                depth -= 1
                if depth == 0:
                    return found.end()
            elif word not in _NOT_CONDITIONALS:
                depth += 1
        return len(text)

    def ends_the_file(self, text: str, cmd: str, cmd_end: int) -> bool:
        """Whether LaTeX reads nothing after this command: ``\\end{document}`` or ``\\endinput``, on no condition and in no group."""
        if cmd != "endinput" and not (cmd == "end" and _END_DOCUMENT.match(text, cmd_end)):
            return False
        if self.groups or self.conditionals:
            return False
        return not self.unsure or not self._has_a_fi_for_it(text, cmd_end)

    @staticmethod
    def _has_a_fi_for_it(text: str, start: int) -> bool:
        """Whether a ``\\fi`` after *start* closes a condition begun before it."""
        depth = 0
        for found in _TEX_CONDITIONAL.finditer(text, start):
            if _is_escaped(text, found.start()) or found.group(1) == "else":
                continue
            if found.group(1) == "fi":
                if depth == 0:
                    return True
                depth -= 1
            elif found.group(1) not in _NOT_CONDITIONALS and text[_skip_ws_and_comments(text, found.end()):][:1] not in ("{", "}"):
                depth += 1
        return False


def _after_names(text: str, cmd: str, pos: int) -> int:
    """Past the names that follow ``\\newif``, ``\\let`` or a definition's command."""
    for _ in range(_NAMES_FOLLOW.get(cmd, 1)):
        at = _skip_ws_and_comments(text, pos)
        if text[at:at + 1] == "=":
            at = _skip_ws_and_comments(text, at + 1)
        name = _NAME_ONLY_RE.match(text, at)
        if name is None:
            break
        pos = name.end()
    return pos


def _after_verbatim(text: str, cmd: str, pos: int) -> int:
    """Past what ``\\verb``, ``\\lstinline`` or another of their kind, whose name ends at *pos*, typesets as it is."""
    n = len(text)
    if cmd != "verb":
        options = _ADDRESS_OPTIONS.match(text, pos)
        pos = options.end() if options else pos
        if cmd in ("mintinline", "mint"):  # \mintinline[...]{python}|...|: its language first
            if text[pos:pos + 1] != "{":
                return pos
            pos = _SPACES.match(text, _after_address(text, pos)).end()
        if text[pos:pos + 1] == "{":
            return _after_address(text, pos)
    elif text[pos - 1:pos] != "*":
        pos = _SPACES.match(text, pos).end()  # TeX passes over the spaces after a command's name: \verb |%|
    if pos >= n or text[pos] in "\n }":
        return pos  # named, and not used
    close = text.find(text[pos], pos + 1)
    line_end = text.find("\n", pos)
    return pos if close == -1 or -1 < line_end < close else close + 1  # it closes on its line


#: Commands that read another file in, by how many arguments name it: \import{folder/}{file} takes two
_INPUT_MACROS = {
    "input": 1, "include": 1, "subfile": 1, "subfileinclude": 1, "InputIfFileExists": 1,
    "import": 2, "subimport": 2, "inputfrom": 2, "subinputfrom": 2, "includefrom": 2, "subincludefrom": 2,
}


def _parse_cbcheck_ref(raw_ref: str) -> tuple[str, dict[str, str]]:
    """Split ``ref[?as=...&tol=...&scale=...]`` into ``(ref_str, query_dict)``."""
    from urllib.parse import parse_qsl

    # Written in a .tex file, # and _ are escaped where tabularx, \caption and beamer need them: \# and \_
    ref_part = raw_ref.strip().replace("\\#", "#").replace("\\_", "_").replace("\\&", "&")
    query: dict[str, str] = {}
    if "?" in ref_part:
        ref_part, qstr = ref_part.split("?", 1)
        for k, v in parse_qsl(qstr, keep_blank_values=True):
            query[k] = v
    return ref_part.strip(), query


def _plain_name(name: str) -> str:
    """A file as LaTeX is asked for it, one way: ``./gen/v.tex`` and ``gen/v`` are one."""
    import posixpath

    return posixpath.normpath(name.strip()).removesuffix(".tex")


@dataclass(frozen=True)
class TexInput:
    """An ``\\input``, or another command that reads a file in."""

    target: str
    line: int
    #: The paper says itself that the file need not be there
    may_be_absent: bool = False
    command: str = "input"

    @property
    def moves(self) -> bool:
        """Whether the file read in looks for its own ``\\input`` files in its own folder first."""
        return self.command not in ("input", "include", "InputIfFileExists")


def read_tex(tex_path: Path, raw: Optional[bytes] = None) -> tuple[str, Optional[str]]:
    """The text of a LaTeX file, and None; or no text and what the file is, where it is no LaTeX source (:func:`not_latex_source`).

    :param raw: The file's bytes, where they are read already.
    """
    if raw is None:
        raw = tex_path.read_bytes()
    kind = not_latex_source(tex_path, raw[:8192])
    if kind is not None:
        return "", kind
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # A paper in Latin-1 (\usepackage[latin1]{inputenc}): its commands and numbers are ASCII,
        # read alike in either, so it is read, not refused
        text = raw.decode("latin-1")
    return text.replace("\r\n", "\n"), None


def _scan_single_tex(tex_path: Path, raw: Optional[bytes] = None) -> list[tuple[str, Any]]:
    """Scan one ``.tex`` file, returning ordered events ``('cbcheck', TexCheckHit)`` and ``('input', str)``.

    :param raw: The file's bytes, where they are read already.
    """
    text, kind = read_tex(tex_path, raw)
    if kind is not None:
        return [("not_latex", kind)]
    events: list[tuple[str, Any]] = []
    may_be_absent: set[str] = set()
    nesting = _Nesting()
    n = len(text)
    i = 0

    import bisect

    line_starts = [m.end() for m in re.finditer("\n", text)]

    def _line_at(idx: int) -> int:
        return bisect.bisect_right(line_starts, idx) + 1

    while i < n:
        ch = text[i]
        # Skip unescaped % comments
        if ch == "%" and not _is_escaped(text, i):
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch != "\\":
            nesting.character(ch)
            i += 1
            continue
        # Handle \\ line break
        if i + 1 < n and text[i + 1] == "\\":
            i += 2
            continue
        # Read control sequence name
        m = _CONTROL_RE.match(text, i)
        if not m:
            i += 2
            continue
        cmd = m.group(1)
        cmd_end = i + len(m.group(0))

        # Skip \verb|...| / \verb*|...|
        if cmd in _VERBATIM_COMMANDS:
            i = _after_verbatim(text, cmd, cmd_end)
            continue

        if nesting.ends_the_file(text, cmd, cmd_end):
            break
        if cmd != "iffalse":  # its block is passed over whole, below
            nesting.command(text, cmd, cmd_end)
        if cmd == "let" and (alias := _LET_CBCHECK_RE.match(text, cmd_end)):
            events.append(("wrapper", (alias.group(1), _line_at(i))))
            i = alias.end()
            continue
        if cmd in _NAMES_FOLLOW:
            i = _after_names(text, cmd, cmd_end)
            continue

        # \IfFileExists{x}{\input{x}}{}: the paper itself says x may not be there
        if cmd == "IfFileExists":
            asked, _ = _read_brace_group(text, _skip_ws_and_comments(text, cmd_end))
            if asked is not None:
                may_be_absent.add(_plain_name(asked))
            i = cmd_end
            continue

        # Skip \iffalse ... \fi, which LaTeX never typesets, up to its \else where it has one
        if cmd == "iffalse":
            i = nesting.past_iffalse(text, cmd_end)
            continue

        # Skip verbatim / listing / minted / comment environments
        if cmd == "begin":
            j = _skip_ws_and_comments(text, cmd_end)
            env_name, after = _read_brace_group(text, j)
            if env_name is not None and env_name.strip() in _VERBATIM_ENVS:
                end_pat = re.compile(r"\\end\s*\{" + re.escape(env_name.strip()) + r"\}")
                end_m = end_pat.search(text, after)
                i = n if end_m is None else end_m.end()
                continue
            i = after
            continue

        # Skip macro definitions (\newcommand{\cbcheck}[2]{#1}, \def\cbcheck#1#2{#1}, etc.)
        if cmd in _DEF_MACROS:
            j = _skip_ws_and_comments(text, cmd_end)
            if cmd == "def" or cmd.endswith("def"):
                # The name: one control sequence, or \csname ... \endcsname, whose braces are not the body's
                name_text = own = None
                if text.startswith("\\csname", j):
                    end_cs = text.find("\\endcsname", j)
                    if end_cs == -1:
                        i = n
                        continue
                    name_text = text[j + len("\\csname"):end_cs]
                    j = end_cs + len("\\endcsname")
                else:
                    own = _NAME_ONLY_RE.match(text, j)
                    j = own.end() if own else j + 1
                # The parameter text holds no brace: the body is the first balanced {...}
                while j < n and text[j] != "{":
                    j += 1
                body, after = _read_brace_group(text, j)
                # `chartbook export tex` defines each \cbtable as an \input of the table's file: noted, and
                # followed where the paper uses \cbtable, not here where the export defines it
                table_name = _EXPORT_TABLE_NAME_RE.fullmatch(name_text) if name_text is not None else None
                table_input = _EXPORT_TABLE_INPUT_RE.fullmatch(body) if body is not None else None
                if table_name and table_input:
                    events.append(("cbtable_def", (table_name.group(1), table_input.group(1).strip())))
                elif own is not None and body and _WRAPS_CBCHECK_RE.search(body):
                    events.append(("wrapper", (own.group(0), _line_at(i))))
                i = after
                continue
            # \newcommand[*]{\foo}[n][default]{body}
            own_name: Optional[str] = None
            if j < n and text[j] == "{":
                own_name, j = _read_brace_group(text, j)
            elif j < n and text[j] == "\\":
                m2 = _NAME_ONLY_RE.match(text, j)
                own_name = m2.group(0) if m2 else None
                j = m2.end() if m2 else j + 1
            if cmd in _XPARSE_MACROS:
                _, j = _read_brace_group(text, _skip_ws_and_comments(text, j))
            while True:
                j = _skip_ws_and_comments(text, j)
                if j < n and text[j] == "[":
                    close_b = text.find("]", j + 1)
                    j = n if close_b == -1 else close_b + 1
                else:
                    break
            j = _skip_ws_and_comments(text, j)
            body, after = _read_brace_group(text, j)
            if own_name and body and _WRAPS_CBCHECK_RE.search(body):
                events.append(("wrapper", (own_name.strip(), _line_at(i))))
            i = after
            continue

        if cmd in _ADDRESS_MACROS:
            i = _after_address(text, cmd_end)
            continue

        # Track \input{...}, \include{...} and their kin for document-order traversal
        if cmd in _INPUT_MACROS:
            j = _skip_ws_and_comments(text, cmd_end)
            target, after = _read_brace_group(text, j)
            if target is None and cmd == "input":
                # TeX's own form, `\input sub`: the name runs to a space or a brace
                bare = _BARE_INPUT_RE.match(text, j)
                if bare:
                    target, after = bare.group(0), bare.end()
            folder = ""
            if target is not None and _INPUT_MACROS[cmd] == 2:
                folder = target.strip()
                target, after = _read_brace_group(text, _skip_ws_and_comments(text, after))
            if target is not None:
                # `\input{"sub dir/part"}`: the quotes a path with a space is written in are not of the name
                name = target.strip()
                if len(name) >= 2 and name[0] == name[-1] == '"':
                    name = name[1:-1]
                if folder:
                    name = f"{folder.rstrip('/')}/{name}"
                # \InputIfFileExists says itself that the file may not be there
                absent = cmd == "InputIfFileExists" or _plain_name(name) in may_be_absent
                events.append(("input", TexInput(name, _line_at(i), absent, cmd)))
                i = after
                continue

        # \cbtable[opts]{name}: the table's file is read here, in the paper's order
        if cmd == "cbtable":
            j = _skip_ws_and_comments(text, cmd_end)
            if j < n and text[j] == "[":
                close_b = text.find("]", j + 1)
                j = n if close_b == -1 else _skip_ws_and_comments(text, close_b + 1)
            table_text, after = _read_brace_group(text, j)
            if table_text is not None:
                events.append(("cbtable", (table_text.strip(), _line_at(i))))
                i = after
                continue

        # Parse \cbcheck{val}{ref}
        if cmd == "cbcheck":
            line_no = _line_at(i)
            j = _skip_ws_and_comments(text, cmd_end)
            val_text, j2 = _read_brace_group(text, j)
            if val_text is not None:
                j3 = _skip_ws_and_comments(text, j2)
                ref_text, j4 = _read_brace_group(text, j3)
                if ref_text is None:
                    events.append(("cbcheck", TexCheckHit(file=tex_path, line=line_no, written=val_text.strip(), raw_ref="",
                                                          problem="\\cbcheck has one argument; it takes two, {written}{claim#part}")))
                    i = j2
                    continue
                if ref_text is not None:
                    ref_clean, qdict = _parse_cbcheck_ref(ref_text)
                    events.append(
                        (
                            "cbcheck",
                            TexCheckHit(
                                file=tex_path,
                                line=line_no,
                                written=val_text.strip(),
                                raw_ref=ref_clean,
                                query=qdict,
                                after=text[j4:j4 + _UNIT_IS_WITHIN],
                            ),
                        )
                    )
                    i = j4
                    continue
        i = cmd_end

    return events


def _resolve_tex_include(target: str, current_file: Path, root_dir: Path, folders: Sequence[Path] = ()) -> Optional[Path]:
    """Resolve a LaTeX ``\\input`` / ``\\include`` path as LaTeX does.

    LaTeX reads a path against the folder it runs in, the main file's, and
    in an imported file against that file's folder before it (*folders*, in
    order); the including file's folder and *root_dir* are tried after, for
    papers built from elsewhere. A file outside *root_dir* is never read.
    """
    candidates = []
    bases = [*folders, current_file.parent, root_dir]
    for base in dict.fromkeys(bases):
        # LaTeX's order: `name.tex`, then `name`, and a dot in the name (res_v1.2) is no ending
        if not target.lower().endswith(".tex"):
            candidates.append(base / f"{target}.tex")
        candidates.append(base / target)
    for cand in candidates:
        if cand.is_file():
            resolved = cand.resolve()
            if hashing.escapes(resolved, root_dir) is None:
                return resolved
    return None


def _a_project_file(target: str, main_dir: Path, root_dir: Path) -> bool:
    """Whether an ``\\input`` that found nothing named a file of the project, so that its absence is a fault.

    Not a bare name, ``\\input{glyphtounicode}``, which TeX may find on its
    own search path; not a path outside the project, which is never read.
    A path with a folder or a ``.tex`` ending, inside the project, is.
    """
    text = target.strip()
    if not text or ("/" not in text and "\\" not in text and not text.lower().endswith(".tex")):
        return False
    if Path(text).is_absolute():
        return False
    return hashing.escapes(main_dir / text, root_dir) is None


@dataclass(frozen=True)
class TexNote:
    """Something worth saying of a paper that is no failure: an ``\\input`` not made yet or outside the project, a macro round ``\\cbcheck``.

    Its citations are unchecked, and the note says why and what to do.
    """

    file: Path
    line: int
    message: str
    #: The file the ``\\input`` names, where it is one of the project's
    target: Optional[Path] = None
    #: Why an ``\\input`` was not read: ``"ignored"`` (git ignores the file, and the build has not written it yet), ``"absent"``
    #: (no git to say, and it is not there yet), ``"macro"`` (a path made of a macro), ``"outside"`` (a file outside the
    #: project); empty for a note that is of no ``\\input``
    cause: str = ""
    #: The file as it is shown, by its path from the project
    shown: str = ""
    #: The ``\\input`` as the paper has it
    written: str = ""

    @property
    def unwritten(self) -> bool:
        """Whether it is of a file of the project that is not there yet, as one that the build writes is before the build: what the paper reads is not known whole."""
        return self.cause in ("ignored", "absent")


def _who_writes_it(shown: str) -> str:
    """What writes a file a paper inputs that the build makes: the export of the values, or the fact-checker's appendix."""
    from chartbook.missing import _quoted

    return (
        f"If it is the export of this pipeline's values, `chartbook export tex {_quoted(shown)}` writes it; if it is "
        f"the fact-checker's appendix, `chartbook claims check-tex --appendix {_quoted(shown)}` does. Either goes "
        f"in the build script, so `chartbook run` makes it."
    )


#: Why a file that a paper reads in is not there (:attr:`TexNote.cause`): of one file, and of several; and the same once the build has run
_NOT_WRITTEN = {
    "ignored": ("git ignores and the build has not written yet",) * 2,
    "absent": ("is not there yet", "are not there yet"),
}
_NOT_WRITTEN_BY_IT = {
    "ignored": ("git ignores and the build did not write",) * 2,
    "absent": ("is not there after the build", "are not there after the build"),
}


def notes_said(notes: Sequence[TexNote], base_dir: Union[str, Path], *, builds: bool, built: bool = False) -> list[tuple[str, list[str]]]:
    """What a person is told of the notes of a paper, and with each text one text for every note it is of, as ``--json`` lists them.

    A paper in a clone that is not built yet reads in a file for each table
    and each section the build writes, and a note for each said the same
    advice. Those of files not written yet are one text: the cause once,
    the files (a few, then how many more), and one line to type. Where the
    pipeline has a build script that line is ``chartbook run``, which
    writes what a build writes, and each note's own text names it too; in
    a run, whose build has just ended without writing them, it is the build
    script or the path that has to change, and no line is given. One such
    file in a pipeline with no build script keeps the commands that write
    it, with its path. Every other note (a path made of a macro, a
    file outside the project, a macro round ``\\cbcheck``) is said as it
    is, after its file and line.

    :param builds: Whether the pipeline has a ``[scripts] build``.
    :param built: Whether the build has just run.
    """
    from chartbook import _say

    base = Path(base_dir).resolve()

    def shown(path: Path) -> str:
        try:
            return path.relative_to(base).as_posix()
        except ValueError:
            return str(path)

    whys = _NOT_WRITTEN_BY_IT if built else _NOT_WRITTEN

    def alone(note: TexNote) -> str:
        """A note after its file and line; of a file that the build writes, what is not there, and no command."""
        said = note.message
        if builds and note.unwritten:
            said = f"{note.written} names {note.shown}, which {whys[note.cause][0]}, so its citations are unchecked."
        return f"{shown(note.file)}:{note.line}: {said}"

    run = ""
    if builds and any(note.unwritten for note in notes):
        from chartbook.run import in_its_folder

        run = f"chartbook run{in_its_folder(base)}"
    said: list[tuple[str, list[str]]] = []
    told: set[str] = set()
    for note in notes:
        if not note.unwritten:
            said.append((alone(note), [alone(note)]))
            continue
        if note.cause in told:
            continue
        told.add(note.cause)
        alike = [one for one in notes if one.cause == note.cause]
        files = list(dict.fromkeys(one.shown for one in alike))
        one_file = len(files) == 1
        # Git says what a build writes, by what it ignores; with no git, a name that is not there may be misspelled
        correct = "" if note.cause == "ignored" else f"correct the {'path' if one_file else 'paths'}"
        lead = ""
        if built:
            lead = f"Have the build script write {'it' if one_file else 'them'}, or correct the {'path' if one_file else 'paths'}."
            each = [f"{alone(one)} Have the build script write it, or correct the path." for one in alike]
        elif builds:
            lead = f"To build, where the build writes {'it' if one_file else 'them'} (else {correct}):" if correct else "To build:"
            each = [f"{alone(one)} {lead} `{run}`" for one in alike]
        else:
            each = [alone(one) for one in alike]
        if one_file and not builds:
            said.append((each[0], each))
            continue
        if one_file:
            what = alone(note)
        else:
            why = whys[note.cause][1] if builds else f"{'git ignores and ' if note.cause == 'ignored' else ''}are not there yet"
            papers = list(dict.fromkeys(shown(one.file) for one in alike))
            what = (
                f"{_say.a_few(papers)} {'reads' if len(papers) == 1 else 'read'} in {len(files):,} files that {why}, so their citations "
                f"are unchecked: {_say.a_few(files)}."
            )
        if built:
            said.append((f"{what} {lead}", each))
        elif builds:
            said.append((f"{what}\n{lead}\n  {run}", each))
        else:
            said.append((
                f"{what}\nchartbook.toml has no [scripts] build that would write them. The export of this pipeline's values is "
                f"written by `chartbook export tex` and the fact-checker's appendix by `chartbook claims check-tex --appendix`, each with "
                f"the file's path; either goes in a build script, so `chartbook run` makes it.{f' Else {correct}.' if correct else ''}",
                each,
            ))
    return said


def _as_written(path: Path) -> list[Path]:
    """The files a name in an ``\\input`` may be of: the name with ``.tex``, and as it is where it has an ending."""
    if path.suffix.lower() == ".tex":
        return [path]
    with_tex = path.with_name(f"{path.name}.tex")
    return [path, with_tex] if path.suffix else [with_tex]


def _ignored(root_dir: Path, written: Path) -> bool:
    """Whether git ignores *written*, a file of the project that is not there."""
    from chartbook.identity import git_ignores

    # The path as written, from the project's folder: resolved, a mapped drive may become a UNC path git refuses
    try:
        asked = os.path.relpath(written.absolute(), root_dir.absolute())
    except ValueError:
        asked = str(written)
    return git_ignores(root_dir, asked)


def _unread_input_note(target: str, including: Path, line: int, folders: Sequence[Path], root_dir: Path) -> Union[TexNote, str, None]:
    """What is said of an ``\\input`` that found no file to read; None for a name TeX finds on its own path.

    A file of the project that git ignores, as the export ``chartbook export
    tex`` writes is in a fresh clone before the build, is a note with the
    command that writes it. A file outside the project is never read: a
    note. Any other file of the project that is not there (a misspelled
    ``\\input{sections/intor}``) is a failure: the message (a str) is returned.
    In a project that is not in git, any file of it not there is a note, and
    so is a path made of a macro (``\\input{\\PathToOutput/t.tex}``), whose
    file is not known here.

    :param folders: Where LaTeX looks, in order, as for :func:`_resolve_tex_include`.
    """
    from chartbook.identity import in_git_work_tree

    text = target.strip()
    if not text:
        return None
    if _CONTROL_RE.search(text):
        return TexNote(
            including, line,
            f"\\input{{{target}}} has a path made of a macro, which is not followed, so its citations are unchecked. "
            f"List the file in [project] tex_files to have them checked.",
            cause="macro",
        )
    if text.startswith("|"):
        return None  # a command's output, \\input{|"date"}: no file
    looked_in = [folder for folder in dict.fromkeys(folders) if _a_project_file(target, folder, root_dir)]
    outside = [folder for folder in dict.fromkeys(folders) if hashing.escapes(folder / text, root_dir) is not None]
    if any(place.is_file() for folder in outside for place in _as_written(folder / text)):
        looked_in = []  # one of the places LaTeX looks is outside the project, and it is there
    # Where the build writes it, by what git ignores, may be beside the file that reads it in
    beside = [folder for folder in [including.parent] if folder not in folders and _a_project_file(target, folder, root_dir)]
    in_git = in_git_work_tree(root_dir) if looked_in or beside else False
    ignored = next(
        (place for folder in [*looked_in, *beside] for place in _as_written(folder / text) if _ignored(root_dir, place)), None
    ) if in_git else None
    if looked_in or ignored is not None:
        written = ignored or _as_written(looked_in[0] / text)[0]
        try:
            shown = written.resolve().relative_to(root_dir.resolve()).as_posix()
        except ValueError:
            shown = text
        if not in_git:
            # No git to say what the build writes: a file not there yet is noted, as an export before its build
            return TexNote(
                including, line,
                f"\\input{{{target}}} names {shown}, which {_NOT_WRITTEN['absent'][0]}, so its citations are unchecked. "
                f"{_who_writes_it(shown)} Else correct the path.",
                written.resolve(), "absent", shown, f"\\input{{{target}}}",
            )
        if ignored is not None:
            return TexNote(
                including, line,
                f"\\input{{{target}}} names {shown}, which {_NOT_WRITTEN['ignored'][0]}, so its citations are unchecked. "
                f"{_who_writes_it(shown)}",
                written.resolve(), "ignored", shown, f"\\input{{{target}}}",
            )
        return (
            f"\\input{{{target}}} names {shown}, which is not in the project, so its citations were not checked. "
            f"Correct the path if it is misspelled. If it is a file the build writes, such as the export of "
            f"`chartbook export tex`, git-ignore it, and it is noted until the build writes it."
        )
    if ("/" in text or "\\" in text or text.lower().endswith(".tex")) and (
        Path(text).is_absolute() or outside
    ):
        return TexNote(
            including, line,
            f"\\input{{{target}}} names a file outside the project, which is never read, so its citations are unchecked.",
            cause="outside",
        )
    return None


#: Where a file says it is a document of its own, and no part of one
_IS_A_DOCUMENT = re.compile(rb"^[^%\r\n]*\\document(?:class|style)\b", re.M)


def _folders_of_the_documents(tex_paths: Sequence[Path]) -> tuple[dict[Path, bool], list[Path]]:
    """Whether each of *tex_paths* is a document of its own (it has a ``\\documentclass``), and the folders of those that are."""
    is_one: dict[Path, bool] = {}
    for path in tex_paths:
        try:
            is_one[path] = _IS_A_DOCUMENT.search(path.read_bytes()) is not None
        except OSError:
            is_one[path] = True  # not there, or not to be read: nothing is looked for elsewhere on its account
    return is_one, list(dict.fromkeys(path.parent for path in tex_paths if is_one[path]))


def scan_tex_cbchecks(
    tex_paths: Sequence[Union[str, Path]],
    *,
    root_dir: Optional[Union[str, Path]] = None,
    follow_inputs: bool = True,
    notes: Optional[list] = None,
    read: Optional[list] = None,
) -> list[TexCheckHit]:
    """Scan one or more ``.tex`` files in document reading order for ``\\cbcheck{val}{ref}`` macros.

    A section listed beside its paper, as one is that the paper reads in by a
    macro of its own (``\\sect{results}``), has no ``\\documentclass``: LaTeX
    runs in the paper's folder, so what the section reads in is looked for in
    the folders of the listed papers too, the ones that hold it first.

    :param notes: A list to append a :class:`TexNote` to for each ``\\input`` that found
        no file to read and is no failure (a file not made yet, one outside the project).
    :param read: A list to append each file read to, in reading order.
    """
    hits: list[TexCheckHit] = []
    visited: set[Path] = set()
    # What `chartbook export tex` says each \cbtable inputs, by the table's name
    table_inputs: dict[str, str] = {}

    def _walk(tex_file: Path, root: Path, active_stack: set[Path], folders: tuple[Path, ...]) -> None:
        resolved = tex_file.resolve()
        # Read once: a file both listed (`tex_files = ["paper/*.tex"]`) and \input from another
        # is one file, its citations checked and numbered once
        if resolved in active_stack or resolved in visited or not resolved.is_file():
            return
        active_stack.add(resolved)
        visited.add(resolved)
        if read is not None:
            read.append(resolved)
        try:
            # A Word file by its name is not opened: nothing in it is LaTeX
            named = not_latex_source(resolved)
            for kind, payload in [("not_latex", named)] if named else _scan_single_tex(resolved):
                if kind == "not_latex":
                    try:
                        shown = resolved.relative_to(root).as_posix()
                    except ValueError:
                        shown = resolved.name
                    hits.append(TexCheckHit(file=resolved, line=1, written="", raw_ref="", problem=not_latex_said(shown, payload), not_latex=True))
                elif kind == "cbcheck":
                    hits.append(payload)
                elif kind == "input" and follow_inputs:
                    target, at = payload.target, payload.line
                    child = _resolve_tex_include(target, resolved, root, folders)
                    if child is None:
                        # Not a failure: an export git ignores and the build has not written (a fresh clone),
                        # or a file outside the project. Any other project file not there is one
                        note = _unread_input_note(target, resolved, at, folders, root)
                        if isinstance(note, str) and not payload.may_be_absent:
                            hits.append(TexCheckHit(file=resolved, line=at, written="", raw_ref="", problem=note, no_such_input=True))
                        elif isinstance(note, TexNote) and notes is not None:
                            notes.append(note)
                    elif child not in active_stack:
                        _walk(child, root, active_stack, (child.parent, *folders) if payload.moves else folders)
                elif kind == "wrapper" and notes is not None:
                    name, at = payload
                    notes.append(TexNote(resolved, at, (
                        f"{name} is a macro of the paper's own round \\cbcheck, and is not read as one: no number given to it is "
                        f"checked. Write \\cbcheck{{written}}{{claim#part}} where the number is."
                    )))
                elif kind == "cbtable_def":
                    table_inputs[payload[0]] = payload[1]
                elif kind == "cbtable" and follow_inputs:
                    # Where the paper uses the table, its citations are read; another pipeline's file in
                    # the store is outside the project, and is not
                    target = table_inputs.get(payload[0])
                    child = _resolve_tex_include(target, resolved, root, folders) if target else None
                    if child is not None and child not in active_stack:
                        _walk(child, root, active_stack, folders)
        finally:
            active_stack.discard(resolved)

    paths = [Path(raw_p).resolve() for raw_p in tex_paths]
    is_a_document, documents_in = _folders_of_the_documents(paths) if len(paths) > 1 and follow_inputs else ({}, [])
    for p in paths:
        r = Path(root_dir).resolve() if root_dir is not None else p.parent
        around = [] if is_a_document.get(p, True) else sorted(documents_in, key=lambda folder: not p.is_relative_to(folder))
        _walk(p, r, set(), tuple(dict.fromkeys([*around, p.parent])))
    return hits


def tex_scan_paths(manifest: Mapping[str, Any], base_dir: Union[str, Path], *, source: Optional[str] = None) -> list[Path]:
    """The ``.tex`` files whose ``\\cbcheck`` citations a pipeline checks, in reading order.

    ``[project] tex_files`` first, then each ``[tables.*]`` whose display file
    is a ``.tex`` file, so a paper that reads a table with ``\\input`` has it read where the
    paper does (a file is read once, :func:`scan_tex_cbchecks`). A table not
    yet built, as a git-ignored output is before ``chartbook run``, is left
    out here: ``chartbook run --check`` says it is missing.

    Raises ValueError when a ``tex_files`` pattern is refused.
    """
    from chartbook.manifest import expand_project_globs

    base = Path(base_dir).resolve()
    patterns = (manifest.get("project") or {}).get("tex_files") or []
    paths: list[Path] = []
    if patterns:
        paths.extend(
            Path(p) for p in expand_project_globs(patterns, base, field="tex_files", source=source or str(base / "chartbook.toml"))
        )
    for entry in (manifest.get("tables") or {}).values():
        display = entry.get("path") if isinstance(entry, Mapping) else None
        if isinstance(display, str) and display.lower().endswith(".tex"):
            path = (base / display).resolve()
            if path.is_file() and hashing.escapes(path, base) is None:
                paths.append(path)
    return list(dict.fromkeys(p.resolve() for p in paths))


@dataclass
class TexMacroProblem:
    """A ``\\cbval``, ``\\cbtable`` or ``\\cbchart`` in a paper that names nothing it can give."""

    file: Path
    line: int
    written: str
    message: str
    #: Which macro: "cbval", "cbtable" or "cbchart"
    kind: str = "cbval"
    #: What it names: ``claim/fit#r2`` of a \cbval, ``table/t2`` of a \cbtable
    ref: Optional[str] = None


#: A ``\cbval{claim/fit}{r2}`` or a ``\cbvallink``: the asset, and the part
#: How far after a citation a unit typed for its number is looked for
_UNIT_IS_WITHIN = 40
CBVAL_AT = re.compile(r"\\cbval(?:link)?\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_EXHIBIT_AT = re.compile(r"\\cb(table|chart|figure|notes)\s*(?:\[[^\[\]{}]*\])?\s*\{([^{}]*)\}")
#: A macro's parameter (``#1``): an argument of a definition's body, which names nothing until the macro is used
_TEX_PARAMETER = re.compile(r"#+\d")
#: The macros a paper types, each with what it does; the file `chartbook export tex` writes defines them
CB_MACROS = ("cbcheck", "cbval", "cbvallink", "cbtable", "cbchart", "cbfigure", "cbnotes", "cbchecklink", "cbclaimsappendix")
#: What else begins with ``\cb`` and is no mistake: the switches of that file, and macros of LaTeX and of the changebar package
_OTHER_CB_MACROS = frozenset({"cbLinkstrue", "cbLinksfalse", "cbexportrestoreat", "cbezier", "cbstart", "cbend", "cbdelete", "cbcolor"})
_CB_MACRO_AT = re.compile(r"\\(cb[A-Za-z]+)(?![A-Za-z@])")
_DEFINES_A_MACRO = re.compile(
    r"\\(?:(?:re|provide)?newcommand|(?:re|provide)?newrobustcmd|DeclareRobustCommand|DeclareMathOperator|(?:New|Renew|Provide|Declare)(?:Expandable)?DocumentCommand"
    r"|newlength|newsavebox|newcount|newdimen|newskip|newtoks|newbox|let|[egx]?def|chardef|mathchardef)\*?\s*\{?\s*\\(cb[A-Za-z]+)"
    r"|\\newif\s*\\if(cb[A-Za-z]+)|\\(?:re)?newenvironment\*?\s*\{(cb[A-Za-z]+)\}"
)
_LOADS_A_PACKAGE = re.compile(r"\\(?:usepackage|RequirePackage|documentclass|LoadClass)\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}")
#: A ``\cbcheck{written}{reference}`` on one line, the written value with braces of its own two deep


def _cb_macros_defined(text: str) -> set[str]:
    """The ``\\cb...`` macros that *text* defines for itself: a paper's own ``\\cbnote`` is no mistake of ``\\cbcheck``."""
    found: set[str] = set()
    for one in _DEFINES_A_MACRO.finditer(text):
        if one.group(2):
            found |= {f"{one.group(2)}true", f"{one.group(2)}false"}
        else:
            found.add(one.group(1) or one.group(3))
    return found


def _arguments_after(line: str, at: int, most: int = 3) -> list[str]:
    """The ``{...}`` arguments that follow position *at* of *line*, braces within them kept."""
    found: list[str] = []
    n = len(line)
    while len(found) < most:
        while at < n and line[at] in " \t":
            at += 1
        if at >= n or line[at] != "{":
            break
        depth, start = 0, at
        while at < n:
            if line[at] == "\\":
                at += 2
                continue
            depth += {"{": 1, "}": -1}.get(line[at], 0)
            at += 1
            if depth == 0:
                break
        if depth:
            break
        found.append(line[start + 1 : at - 1])
    return found


def _reads_as_a_reference(text: str) -> bool:
    """Whether a macro's argument is a reference with its kind: ``claim/fit#r2``, ``rates:table/t2``."""
    from chartbook.texir import unescape_ref

    ref_text = unescape_ref(text).partition("?")[0]
    if "/" not in ref_text or " " in ref_text:
        return False
    try:
        ref = parse_asset_ref(ref_text, require_kind=True)
    except ValueError:
        return False
    return re.match(rf"(?:[^:#]*:)?{re.escape(ref.kind)}/", ref_text) is not None
#: A conditional's start, its other branch or its end, as an ``\\iffalse`` block counts them: ``\\ifx``, ``\\ifnum``, ``\\if`` … ``\\else`` … ``\\fi``
_TEX_CONDITIONAL = re.compile(r"\\(if[A-Za-z@]*|else|fi)(?![A-Za-z@])")
#: Commands that begin with "if" and are no conditional, so take no \fi
_NOT_CONDITIONALS = frozenset({"iff", "ifthenelse"})


#: Environments that typeset mathematics or draw, and the list of references: no number in them is one of the prose
_NOT_PROSE_ENVS = frozenset({
    "math", "displaymath", "equation", "align", "alignat", "flalign", "gather", "multline", "eqnarray",
    "tikzpicture", "pgfpicture", "thebibliography",
})
#: Commands whose arguments name something, set the type or are a checked number, by how many of them are no words of the paper
_NOT_PROSE_ARGUMENTS = {
    **dict.fromkeys((
        "label", "ref", "eqref", "pageref", "autoref", "cref", "Cref", "nameref", "vref", "cite", "citep", "citet", "citealp", "citealt",
        "citeauthor", "citeyear", "parencite", "textcite", "autocite", "footcite", "includegraphics", "ensuremath", "linespread", "setstretch",
        "color", "textcolor", "scalebox", "cbtable", "cbchart", "cbfigure", "cbnotes",
    ), 1),
    **dict.fromkeys(("fontsize", "cbcheck", "cbval", "cbvallink"), 2),
    **dict.fromkeys(("cbchecklink", "definecolor"), 3),
}
_TEX_MATH_RE = re.compile(r"\$\$.*?\$\$|\$(?:\\.|[^\\$\n]|\n(?!\s*\n))+\$|\\\(.*?\\\)|\\\[.*?\\\]", re.S)


def tex_prose(text: str) -> str:
    """*text* with all but the words of the paper blanked, newlines kept, so that each character left stands where it does in the file.

    What LaTeX never typesets goes, as for the checks, and with it
    mathematics, the list of references, the definitions of macros,
    addresses, labels and references, and every ``\\cbcheck`` and
    ``\\cbval``, whose number is a checked one. The title of the paper is
    in its preamble, which stays.
    """
    return _blank_tex_non_code(text, prose=True)


def _blank_tex_non_code(text: str, *, prose: bool = False) -> str:
    """*text* with what LaTeX never typesets blanked, newlines kept: comments, ``\\verb`` spans, verbatim environments, ``\\iffalse`` blocks.

    A ``%`` after an even number of backslashes begins a comment (``\\\\%``
    is a line break, then one); after an odd number it is a percent sign.

    :param prose: Whether what is typeset and is no words goes too (:func:`tex_prose`).
    """
    out = list(text)
    nesting = _Nesting()
    n = len(text)

    def blank(start: int, end: int) -> None:
        for k in range(start, min(end, n)):
            if out[k] != "\n":
                out[k] = " "

    def arguments(at: int, most: int) -> int:
        """Past the first *most* ``{...}`` that follow a command at *at*, and the ``[...]`` before each."""
        for _ in range(most):
            opens = _skip_ws_and_comments(text, at)
            if text.startswith("[", opens):
                opens = _skip_ws_and_comments(text, text.find("]", opens) + 1 or n)
            group, end = _read_brace_group(text, opens)
            if group is None:
                break
            at = end
        return at

    i = 0
    while i < n:
        ch = text[i]
        if ch == "%" and not _is_escaped(text, i):
            nl = text.find("\n", i)
            end = n if nl == -1 else nl
            blank(i, end)
            i = end
            continue
        mathematics = _TEX_MATH_RE.match(text, i) if prose and ch in "$\\" else None
        if mathematics is not None:
            blank(i, mathematics.end())
            i = mathematics.end()
            continue
        if ch != "\\":
            nesting.character(ch)
            i += 1
            continue
        if i + 1 < n and text[i + 1] == "\\":
            i += 2
            continue
        m = _CONTROL_RE.match(text, i)
        if not m:
            i += 2
            continue
        cmd, cmd_end = m.group(1), i + len(m.group(0))
        if cmd in _VERBATIM_COMMANDS and cmd_end < n:
            end = _after_verbatim(text, cmd, cmd_end)
            blank(i, end)
            i = end
            continue
        if nesting.ends_the_file(text, cmd, cmd_end):
            blank(i, n)
            break
        if cmd != "iffalse":  # its block is passed over whole, below
            nesting.command(text, cmd, cmd_end)
        if cmd in _NAMES_FOLLOW or cmd in _DEF_MACROS or cmd in _ADDRESS_MACROS or (prose and cmd in _NOT_PROSE_ARGUMENTS):
            if cmd in _ADDRESS_MACROS:
                end = _after_address(text, cmd_end)
            elif cmd in _NAMES_FOLLOW or cmd in _DEF_MACROS:
                end = _after_names(text, cmd, cmd_end)
                end = arguments(end, 2) if prose and cmd in _DEF_MACROS else end  # what the macro is defined as
            else:
                end = arguments(cmd_end, _NOT_PROSE_ARGUMENTS[cmd])
            if prose:
                blank(i, end)
            i = end
            continue
        if cmd == "iffalse":
            end = nesting.past_iffalse(text, cmd_end)
            blank(i, end)
            i = end
            continue
        if cmd == "begin":
            j = _skip_ws_and_comments(text, cmd_end)
            env_name, after = _read_brace_group(text, j)
            if env_name is not None and (env_name.strip() in _VERBATIM_ENVS or (prose and env_name.strip().rstrip("*") in _NOT_PROSE_ENVS)):
                found = re.compile(r"\\end\s*\{" + re.escape(env_name.strip()) + r"\}").search(text, after)
                end = n if found is None else found.end()
                blank(i, end)
                i = end
                continue
        i = cmd_end
    return "".join(out)


def cbcheck_key(hit: TexCheckHit) -> tuple:
    """What a ``\\cbcheck`` is checked by, and nothing else: its reference, the reference's query, and the text written.

    Two citations with one key hold or fail together, whichever file each
    is in: a section that a build copies into the file the paper reads in
    is checked there.
    """
    return ("cbcheck", hit.raw_ref, tuple(sorted(hit.query.items())), hit.written, units.unit_words_after(hit.after, 0, latex=True))


def _value_key(found: "re.Match") -> tuple:
    """What a ``\\cbval`` or ``\\cbvallink`` (a match of :data:`CBVAL_AT`) is checked by: the asset and the part, as the checker reads them."""
    from chartbook.texir import unescape_ref

    return ("cbvallink" if found.group(0).startswith("\\cbvallink") else "cbval", unescape_ref(found.group(1)), found.group(2).strip(),
            units.unit_words_after(found.string, found.end(), latex=True))


def _exhibit_kind(found: "re.Match") -> str:
    """What a match of :data:`_EXHIBIT_AT` names: a table, or for ``\\cbchart``, ``\\cbfigure`` and ``\\cbnotes`` a chart."""
    return "table" if found.group(1) == "table" else "chart"


def _exhibit_key(found: "re.Match") -> tuple:
    """What a ``\\cbtable`` or ``\\cbchart`` (a match of :data:`_EXHIBIT_AT`) is checked by: the macro and the name."""
    return (f"cb{found.group(1)}", found.group(2).strip())


def tex_macros(tex_paths: Sequence[Union[str, Path]], project_dir: Union[str, Path]) -> list[tuple[Path, int, str, str]]:
    """Each ``\\cbval``, ``\\cbtable`` and ``\\cbchart`` of the paper's files and of those they read in: the file, the line, what is written, and the asset it names (``claim/fit``, ``table/t2``).

    The file ``chartbook export tex`` writes is passed over, and so is a
    macro in another's definition, which names nothing yet.
    """
    from chartbook import shown
    from chartbook.texir import unescape_ref

    files: list[Path] = []
    scan_tex_cbchecks(tex_paths, root_dir=Path(project_dir).resolve(), read=files)
    found: list[tuple[Path, int, str, str]] = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if text.startswith("% Written by `chartbook export tex`"):
            continue
        text = _blank_tex_non_code(text.replace("\r\n", "\n").replace("\r", "\n"))
        for number, line in enumerate(text.split("\n"), start=1):
            for value in CBVAL_AT.finditer(line):
                if not _TEX_PARAMETER.search(value.group(1)) and not _TEX_PARAMETER.search(value.group(2)):
                    found.append((path, number, value.group(0), unescape_ref(value.group(1)).split("#", 1)[0].strip()))
            for exhibit in _EXHIBIT_AT.finditer(line):
                if not _TEX_PARAMETER.search(exhibit.group(2)):
                    name = exhibit.group(2).strip()
                    as_shown = shown.named_in_a_paper(name) if _exhibit_kind(exhibit) == "chart" else None  # claim/slope/2: of the claim
                    found.append((path, number, exhibit.group(0), f"claim/{as_shown[0]}" if as_shown else f"{_exhibit_kind(exhibit)}/{name}"))
    return found


def check_tex_macros(
    tex_paths: Sequence[Union[str, Path]], project_dir: Union[str, Path], manifest: Mapping[str, Any],
    *, follow_inputs: bool = True, stale: Optional[list] = None, seen: Optional[list] = None, cited: Optional[set] = None,
) -> list[TexMacroProblem]:
    """Check each ``\\cbval{ref}{part}``, ``\\cbtable{name}`` and ``\\cbchart{name}`` of the paper's files, and of those they read in.

    A value must be one the claim or table holds; a table or chart must be
    one this pipeline declares, with a file LaTeX includes (as ``chartbook
    export tex`` writes it). Otherwise only pdflatex would say so. The file
    ``chartbook export tex`` writes is passed over.

    :param seen: Given a list, it is added each ``\\cbval``, ``\\cbtable`` and ``\\cbchart`` that was checked, as written.
    :param cited: Given a set, it is added what each of them is checked by (the ``cited`` of :func:`unchecked_tex`),
        from the one reading of each file that checks them.
    :param stale: Given a list, it is added each ``\\cbval`` whose value in
        that file is not the claim's or table's now: the paper prints the
        file's. It is often git-ignored, so a ``git pull`` brings the new
        claim and not the file. A paper that reads in no such file yet has none.
    """
    from chartbook import export_tex, shown
    from chartbook.texir import unescape_ref

    base_dir = Path(project_dir).resolve()
    problems: list[TexMacroProblem] = []
    loaded: dict[str, Any] = {}
    files: list[Path] = []
    scan_tex_cbchecks(tex_paths, root_dir=base_dir, follow_inputs=follow_inputs, read=files)
    exported: dict[Path, list[str]] = {}
    if stale is not None:
        for path in files:
            if export_tex._is_an_export(path):
                with contextlib.suppress(OSError):
                    exported[path] = path.read_text(encoding="utf-8", errors="replace").splitlines()
    texts: dict[Path, str] = {}
    its_own: set[str] = set()
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        its_own |= _cb_macros_defined(text)
        if not text.startswith("% Written by `chartbook export tex`"):
            texts[path] = _blank_tex_non_code(text.replace("\r\n", "\n").replace("\r", "\n"))
    of_its_packages: Optional[set[str]] = None

    def in_a_package_of_its_own(name: str) -> bool:
        """Whether a package or a class of the paper's own, beside one of its files, defines the macro. Looked for once, and only when asked."""
        nonlocal of_its_packages
        if of_its_packages is None:
            of_its_packages = set()
            for path, text in texts.items():
                for using in _LOADS_A_PACKAGE.finditer(text):
                    for package in using.group(1).split(","):
                        for ending in (".sty", ".cls"):
                            with contextlib.suppress(OSError, ValueError):
                                of_its_packages |= _cb_macros_defined((path.parent / (package.strip() + ending)).read_text(encoding="utf-8", errors="replace"))
        return name in of_its_packages

    for path, text in texts.items():
        begins = 0  # where the line begins in the text: a unit may be the first word of the next one
        for number, line in enumerate(text.split("\n"), start=1):
            begun, begins = begins, begins + len(line) + 1
            for found in _CB_MACRO_AT.finditer(line):
                name = found.group(1)
                if name in CB_MACROS or name in _OTHER_CB_MACROS or name in its_own or in_a_package_of_its_own(name):
                    continue
                given = _arguments_after(line, found.end())
                close = difflib.get_close_matches(name, CB_MACROS, n=1, cutoff=0.8)  # \cbchek, \cbtabel; not \cbar
                # A macro of some package is none of ChartBook's business: said only of one that is nearly ChartBook's, or is given a reference
                if not close and not any(_reads_as_a_reference(one) for one in given):
                    continue
                problems.append(
                    TexMacroProblem(
                        path, number, found.group(0) + "".join(f"{{{one}}}" for one in given),
                        f"\\{name} is no macro of ChartBook's, so nothing here is checked"
                        + (f"; did you mean \\{close[0]}?" if close else f". Its macros: {', '.join(chr(92) + one for one in CB_MACROS[:5])}."),
                        name,
                    )
                )
            for found in CBVAL_AT.finditer(line):
                if _TEX_PARAMETER.search(found.group(1)) or _TEX_PARAMETER.search(found.group(2)):
                    continue  # in a macro's definition: what it names is given where the macro is used
                if seen is not None:
                    seen.append(found.group(0))
                if cited is not None:
                    cited.add(_value_key(found))
                ref_text, part = unescape_ref(found.group(1)), found.group(2).strip()
                said = _cbval_problem(ref_text, part, base_dir, loaded)
                if not said and loaded.get(ref_text) is not None:
                    said = _other_unit_said(ref_text, part, loaded[ref_text], text, begun + found.end())
                if said:
                    problems.append(TexMacroProblem(path, number, found.group(0), said, "cbval", f"{ref_text}#{part}"))
                elif exported and loaded.get(ref_text) is not None:
                    said = _old_in_the_export(ref_text, part, loaded[ref_text], exported, base_dir)
                    if said:
                        stale.append(TexMacroProblem(path, number, found.group(0), said, "cbval", f"{ref_text}#{part}"))
            for found in _EXHIBIT_AT.finditer(line):
                if _TEX_PARAMETER.search(found.group(2)):
                    continue
                if seen is not None:
                    seen.append(found.group(0))
                if cited is not None:
                    cited.add(_exhibit_key(found))
                kind, name = _exhibit_kind(found), found.group(2).strip()
                macro, named = f"cb{found.group(1)}", f"{kind}/{name}"
                if kind == "chart" and shown.named_in_a_paper(name):
                    try:
                        said = shown.problem_in_a_paper(name, manifest, base_dir)
                        if said is None and exported:
                            old = _old_words_in_the_export(name, macro, exported, manifest, base_dir)
                            if old:
                                stale.append(TexMacroProblem(path, number, found.group(0), old, macro, name))
                    except shown.ShownError as error:
                        said = str(error)
                    if said:
                        problems.append(TexMacroProblem(path, number, found.group(0), said, macro, name))
                    continue
                section = f"{kind}s"
                entry = (manifest.get(section) or {}).get(name)
                if not isinstance(entry, Mapping):
                    known = sorted((manifest.get(section) or {}).keys())
                    close = difflib.get_close_matches(name, known, n=1)
                    plain = name.removeprefix(f"{kind}/")
                    if plain != name and plain in known or ":" in name:
                        said = (
                            f"write the name alone: \\{macro}{{{plain}}}" if plain in known
                            else f"a paper prints the {kind}s of its own project. To print another's, show it under a claim, shown_by = [\"{name}\"], and write \\{macro}{{claim/NAME}}" if kind == "chart"
                            else f"a paper prints the {kind}s of its own project, and {name} is another's."
                        )
                        problems.append(TexMacroProblem(path, number, found.group(0), said, macro, named))
                        continue
                    problems.append(
                        TexMacroProblem(
                            path, number, found.group(0),
                            f"this pipeline declares no {kind} named {name!r}"
                            + (f"; did you mean {close[0]!r}?" if close else f"; its {section}: {', '.join(known) or '(none)'}."),
                            macro, named,
                        )
                    )
                    continue
                if exported and macro in ("cbfigure", "cbnotes"):
                    said = _old_words_in_the_export(name, macro, exported, manifest, base_dir)
                    if said:
                        stale.append(TexMacroProblem(path, number, found.group(0), said, macro, named))
                if macro == "cbnotes":
                    continue  # the lines under a chart, whatever its file is
                how, _path, why = export_tex._exhibit(dict(entry), base_dir, base_dir)
                if how is None:
                    own = entry.get("path") if isinstance(entry.get("path"), str) else ""
                    if kind == "table" and Path(own).suffix.lower() in export_tex.DATA_SUFFIXES:
                        why = (
                            f"it has no display file ({own} is its data), so \\cbtable cannot draw it: give it a .tex "
                            f"path, or a preview_path LaTeX includes"
                        )
                    problems.append(TexMacroProblem(path, number, found.group(0), f"{kind}/{name}: {why}", macro, named))
    return problems


@dataclass(frozen=True)
class UncheckedTex:
    """A ``.tex`` file of the project with citations that nothing checks: it is not in ``tex_files``, no file there reads it in, and no file that is read has them."""

    file: Path
    #: The line of the first of them
    line: int
    #: How many citations of it nothing checks: one that a file that is read has too is checked there, and is not counted
    count: int
    #: The macros they are written with, in the order of :data:`CB_MACROS`: ``("cbcheck", "cbval")``
    macros: tuple[str, ...]
    #: How many more citations it has that a file that is read has too: checked there, and not counted
    elsewhere: int = 0
    #: What to add to ``tex_files``, where several files are outside it: every one of them that no other reads in,
    #: so that the line of each is the same and none is lost by pasting the next over it. Empty: this file
    add: tuple[Path, ...] = ()

    def said(self, base_dir: Path, patterns: Sequence[str] = ()) -> str:
        """One sentence, with the line to write in chartbook.toml: *patterns* is what ``tex_files`` has now."""
        added = [file.relative_to(base_dir).as_posix() if file.is_relative_to(base_dir) else file.as_posix() for file in self.add or (self.file,)]
        names = [f"\\{macro}" for macro in self.macros]
        with_ = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        one = self.count == 1
        # A TOML string, which JSON's is: a backslash and a quote of the name escaped
        listed = ", ".join(jsonfile.dumps(text, ensure_ascii=False) for text in [*patterns, *added])
        if self.elsewhere:
            # Sections that a build puts together, and this one, or this line of it, was left out
            why = (
                f"{'it is' if one else 'they are'} in no file that is read, as the file's {self.elsewhere:,} other "
                f"{'citation is' if self.elsewhere == 1 else 'citations are'}"
            )
        else:
            why = "no file there reads it in"
        return (
            f"{self.count:,} {with_} {'citation' if one else 'citations'} here {'is' if one else 'are'} not checked: the file is not in "
            f"tex_files, and {why}. To check {'it' if one else 'them'}, under [project] in chartbook.toml: "
            f"tex_files = [{listed}]"
        )


def _citations_used(path: Path) -> list[tuple[int, str, tuple]]:
    """The line, the macro and the key of each citation that a file uses, as the checkers read it: ``\\cbcheck``, ``\\cbval``, ``\\cbtable``, ``\\cbchart``.

    The key is what the citation is checked by (:func:`cbcheck_key`).

    The file is read once. None in a comment, in a verbatim block, in a
    macro's definition, in a file that is not text, or in the file that
    ``chartbook export tex`` writes, which defines them.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    # Each of the macros begins \cb: a file without those bytes, as most tables are, is not read through
    if b"\\cb" not in raw or raw.startswith(b"% Written by `chartbook export tex`") or not_latex_source(path, raw[:8192]) is not None:
        return []
    found = [(payload.line, "cbcheck", cbcheck_key(payload)) for kind, payload in _scan_single_tex(path, raw) if kind == "cbcheck"]
    text = _blank_tex_non_code(raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n"))
    for number, line in enumerate(text.split("\n"), start=1):
        for value in CBVAL_AT.finditer(line):
            if not _TEX_PARAMETER.search(value.group(1)) and not _TEX_PARAMETER.search(value.group(2)):
                key = _value_key(value)
                found.append((number, key[0], key))
        for exhibit in _EXHIBIT_AT.finditer(line):
            if not _TEX_PARAMETER.search(exhibit.group(2)):
                found.append((number, f"cb{exhibit.group(1)}", _exhibit_key(exhibit)))
    return sorted(found, key=lambda one: one[:2])


def unchecked_tex(
    tracked: Sequence[str], base_dir: Union[str, Path], read: Sequence[Path], cited: Collection[tuple] = (),
) -> list[UncheckedTex]:
    """The ``.tex`` files that git tracks in a project with a citation that nothing checks: none of the files that were checked, and none of them has it.

    A paper written and committed, with ``tex_files`` never written or
    naming another file, had every command say OK of numbers nobody
    checked. A draft that git does not track is no one's paper yet, and is
    passed over; so is a file of a project of its own in a folder below
    (one with a tracked ``chartbook.toml``).

    A citation that a file that was read has too is checked there: the
    sections that a build puts together into the file the paper reads in
    (``\\input{_output/sections_01}``) are tracked, are in no ``tex_files``,
    and each of their numbers is checked in the file that was made of them.
    Only a citation that no file read has is counted, and a file with none
    left is passed over. The caller asks only where every ``\\input`` was
    found: before the build has written such a file, what is read is not
    known whole.

    :param tracked: Every file that git tracks in *base_dir*, by its path from it (:meth:`chartbook.identity.GitFileStatus.tracked_names`).
    :param read: The files that were checked: ``tex_files``, the tables in LaTeX, and what they read in
        (the ``read`` of :func:`scan_tex_cbchecks`). None of them is opened again.
    :param cited: What each citation of those files is checked by: :func:`cbcheck_key` of each hit, and the
        ``cited`` of :func:`check_tex_macros`. The checks that read the files have them.
    """
    import unicodedata

    def key(path: Union[str, Path]) -> str:
        return unicodedata.normalize("NFC", os.path.normcase(str(path)))

    base = Path(base_dir).resolve()
    names = [name for name in tracked if name.lower().endswith(".tex")]
    if not names:
        return []
    # Another project's folder below this one: its own tex_files say what is checked there
    others = tuple(name[: -len("chartbook.toml")] for name in tracked if name.endswith("/chartbook.toml"))
    checked = {key(path) for path in read}
    same_files: Optional[set] = None
    found: list[UncheckedTex] = []
    for name in names:
        if others and name.startswith(others):
            continue
        path = base / name
        try:
            resolved = path.resolve()
            if key(resolved) in checked or not resolved.is_file() or hashing.escapes(path, base) is not None:
                continue
            # A name written in another case, where the system takes either: the same file, by what the system says
            if same_files is None:
                same_files = set()
                for one in read:
                    with contextlib.suppress(OSError):
                        at = os.stat(one)
                        same_files.add((at.st_dev, at.st_ino))
            at = os.stat(resolved)
            if same_files and at.st_ino and (at.st_dev, at.st_ino) in same_files:
                continue
        except (OSError, ValueError):
            continue
        every = _citations_used(resolved)
        used = [one for one in every if one[2] not in cited]
        if used:
            macros = {macro for _, macro, _ in used}
            found.append(UncheckedTex(path, used[0][0], len(used), tuple(macro for macro in CB_MACROS if macro in macros), len(every) - len(used)))
    if len(found) < 2:
        return found
    # A paper of several files, none of them listed: the main file brings those it reads in
    read_in: set[str] = set()
    for one in found:
        reads: list[Path] = []
        scan_tex_cbchecks([one.file], root_dir=base, read=reads)
        read_in |= {key(path) for path in reads} - {key(one.file.resolve())}
    add = tuple(one.file for one in found if key(one.file.resolve()) not in read_in) or tuple(one.file for one in found)
    return [replace(one, add=add) for one in found]


def _old_in_the_export(ref_text: str, part: str, data: Any, exported: Mapping[Path, list[str]], base_dir: Path) -> Optional[str]:
    """What to say of a ``\\cbval`` whose value, in every file of ``chartbook export tex`` the paper reads in, is not what the asset holds now; None where one has it."""
    from chartbook import export_tex

    held = next((value for name, value in export_tex.iter_parts(data) if name == part), None)
    now = export_tex.render_value(held)
    if now is None:
        return None
    begins = r"\expandafter\def" + export_tex._csname("cb@val@", ref_text, part) + "{"
    said = None
    for path, lines in exported.items():
        # As TeX reads it, the last definition is the one the paper prints
        old = next((line[len(begins):].removesuffix("}") for line in reversed(lines) if line.startswith(begins)), None)
        if old == now or (isinstance(held, float) and old == repr(held)):  # as ChartBook 0.8 wrote it, noise and all
            return None
        try:
            name = path.relative_to(base_dir).as_posix()
        except ValueError:
            name = str(path)
        has = f"gives {old}, and" if old is not None else "does not have it, and"
        said = said or f"{name} {has} it is {now} now. The build, or `chartbook export tex`, writes that file again"
    return said


def _points_of(ref_text: str, location: object, base_dir: Path):
    """The points of a chart, for a citation of one of them.

    Of a chart of the project itself, those that its data make now: a page
    that was drawn before the data changed would pass the old number.
    """
    from chartbook import charts, textcharts
    from chartbook.manifest import load_manifest
    from chartbook.resolve import FileLocation

    if not isinstance(location, FileLocation):
        raise TypeError(f"{ref_text!r} is not a chart.")
    ref = parse_asset_ref(ref_text, kind="chart")
    now = None
    if ref.is_local:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # said by what reads the manifest next
            manifest = load_manifest(base_dir)
        if textcharts.is_text((manifest.get("charts") or {}).get(ref.name), ref.name):
            now = textcharts.figure_now(base_dir, ref.name, manifest)
    return charts.load_from_location(ref_text, location, now)


def _old_words_in_the_export(name: str, macro: str, exported: Mapping[Path, list[str]], manifest: Mapping[str, Any], base_dir: Path) -> Optional[str]:
    """What to say of a ``\\cbfigure`` or a ``\\cbnotes`` whose title, note or sources, in every export that the paper reads in, are not those of today, or of a claim's chart its picture; None where one has them."""
    from chartbook import export_tex, shown

    begins, ends = export_tex.words_of(name, macro, manifest, base_dir)
    told = shown.DRAWN_OF.search(ends) is not None  # without it, its data are not here to say what it would be drawn of
    for lines in exported.values():
        if any(line.startswith(begins) and (line if told else shown.DRAWN_OF.sub("", line)).endswith(ends) for line in lines):
            return None
    path = next(iter(exported))
    try:
        file = path.relative_to(base_dir).as_posix()
    except ValueError:
        file = str(path)
    if "/" in name and macro != "cbnotes":
        return f"{file} has the chart of {name} as it was before its data, its limits or its words changed. The build, or `chartbook export tex`, draws it and writes that file again"
    what = "title, note and sources" if macro == "cbfigure" else "note and sources"
    whose = name if "/" in name else f"chart/{name}"
    return f"{file} does not have the {what} that {whose} has now. The build, or `chartbook export tex`, writes that file again"


def _cbval_problem(ref_text: str, part: str, base_dir: Path, loaded: dict) -> Optional[str]:
    """What is wrong with ``\\cbval{ref_text}{part}``; None where it names a value (or cannot be read in a check for want of a pin)."""
    try:
        ref = parse_asset_ref(ref_text, require_kind=True)
    except ValueError as err:
        return str(err)
    if ref.kind not in ("claim", "table", "chart"):
        return f"{ref_text!r} names a {ref.kind}; \\cbval reads claims, tables and charts"
    if ref.part is not None:
        return f"{ref_text!r}: \\cbval takes the part as its second argument, \\cbval{{{ref_text.split('#', 1)[0]}}}{{{ref.part}}}"
    try:
        validate_part(part)
    except ValueError as err:
        return str(err)
    try:
        if ref_text not in loaded:
            loc = resolve(ref, kind=ref.kind, start_dirs=[base_dir])
            if ref.kind == "table":
                from chartbook import tables as tables_mod
                from chartbook.resolve import TableBundleLocation

                if not isinstance(loc, TableBundleLocation):
                    return f"{ref_text!r} is not a table"
                if loc.data_format == "display":
                    loaded[ref_text] = None
                else:
                    loaded[ref_text] = tables_mod.load_from_location(ref_text, loc)
            elif ref.kind == "chart":
                loaded[ref_text] = _points_of(ref_text, loc, base_dir)
            else:
                if not isinstance(loc, ClaimLocation):
                    return f"{ref_text!r} is not a claim"
                loaded[ref_text] = load_from_location(ref_text, loc)
        data = loaded[ref_text]
        if data is None:
            return f"{ref_text} is a display file alone: it has no values for \\cbval to give"
        data.get_part(part)
    except Exception as err:  # noqa: BLE001
        if _not_pinned_in_a_check(err):
            return None
        said = str(err.args[0]) if isinstance(err, KeyError) and err.args else str(err)
        return f"{ref_text} has no value at {part!r}: {said}"
    return None


def _other_unit_said(ref_text: str, part: str, data: Any, text: str, end: int) -> Optional[str]:
    """What is wrong with the unit typed after a ``\\cbval``, which prints the stored number and no unit; None where nothing is."""
    try:
        value = data.get_part(part)
    except (LookupError, ValueError):
        return None  # a check that could not read it has said so
    other = units.other_unit_after(value.value, None, text, end, stored_unit=value.unit, latex=True)
    if other is None:
        return None
    link = f"\\cbcheck{{{other.number}}}{{{_with_as(f'{ref_text}#{part}', other.as_unit)}}}" if other.number is not None else None
    return other.message(link)


def _not_pinned_in_a_check(error: BaseException) -> bool:
    """Whether a read failed only because a check does not pin a dependency that has no pin yet."""
    from chartbook.errors import AssetNotPinnedError
    from chartbook.resolve import reading_only

    return reading_only() and isinstance(error, AssetNotPinnedError) and error.reason in ("no_lockfile", "not_fetched")


def valued(held: ClaimValue, part: str) -> ClaimValue:
    """*held*, the value that a text cites by *part*; of a cell that is empty there is none to compare with.

    :raises KeyError: It is empty.
    """
    if held.value is None:
        raise KeyError(f"#{part} is empty: there is no value to compare with.")
    return held


def is_gone(error: BaseException) -> bool:
    """Whether a read failed because there is no such value any more: its asset, its key or its point is gone, its file cannot be read, or its chart cannot be drawn of its data.

    Not where it is only not here: a file or a chart that is not built, a pin
    or a fetch that this computer lacks, a store that cannot be reached. Then
    nothing is known of the value, and a review of a text that cites it stands.
    """
    from chartbook.errors import AssetNotDeclaredError, AssetNotPinnedError
    from chartbook.store import StoreError
    from chartbook.textcharts import DataNotThereError

    if isinstance(error, AssetNotPinnedError):  # the version that is pinned has no such asset, or never gives one of its kind
        return error.reason in ("not_in_lockfile", "results_only")
    return isinstance(error, (KeyError, ValueError, TypeError, AssetNotDeclaredError)) and not isinstance(error, (StoreError, DataNotThereError))


def _unchecked_said(error: BaseException, asset: AssetRef) -> tuple[str, str]:
    """What a check says of a citation it could not read for want of a pin or a fetch, and the short reason for its summary."""
    if getattr(error, "reason", None) == "not_fetched":
        return f"not checked: {error}", "not fetched here"
    return (
        f"not checked: {asset.pipeline_id} is not pinned yet, and a check pins nothing. `chartbook lock inputs` pins it.",
        "not pinned yet",
    )


def _with_as(ref: str, unit: Optional[str]) -> str:
    """A ``\\cbcheck`` reference that asks for the value in *unit*, if in one, as LaTeX takes it: ``claim/credit\\#hy?as=pct``."""
    return f"{ref}?as={unit}".replace("#", "\\#").replace("_", "\\_") if unit else ref.replace("#", "\\#").replace("_", "\\_")


def check_tex_files(
    tex_paths: Sequence[Union[str, Path]],
    project_dir: Union[str, Path],
    *,
    follow_inputs: bool = True,
    notes: Optional[list] = None,
    read: Optional[list] = None,
) -> list[TexCheckResult]:
    """Verify every ``\\cbcheck{val}{ref}`` across *tex_paths* against resolved claims.

    :param notes: As for :func:`scan_tex_cbchecks`: what is said of an ``\\input`` not read.
    :param read: As for :func:`scan_tex_cbchecks`: each file read, in reading order.
    """
    base_dir = Path(project_dir).resolve()
    hits = scan_tex_cbchecks(tex_paths, root_dir=base_dir, follow_inputs=follow_inputs, notes=notes, read=read)
    results: list[TexCheckResult] = []
    loaded_cache: dict[str, ClaimData] = {}

    for idx, hit in enumerate(hits, start=1):
        if hit.problem is not None:
            results.append(TexCheckResult(index=idx, hit=hit, ok=False, message=hit.problem, fault="load"))
            continue
        # Validate query keys
        allowed_q = {"as", "tol", "scale"}
        bad_q = sorted(set(hit.query) - allowed_q)
        if bad_q:
            results.append(
                TexCheckResult(
                    index=idx,
                    hit=hit,
                    ok=False,
                    message=f"unknown query {'parameter' if len(bad_q) == 1 else 'parameters'} {', '.join(bad_q)} in \\cbcheck ref {hit.raw_ref!r}",
                    fault="query",
                )
            )
            continue
        try:
            asset = parse_asset_ref(hit.raw_ref, require_kind=True)
        except ValueError as err:
            results.append(TexCheckResult(index=idx, hit=hit, ok=False, message=str(err), fault="ref"))
            continue
        if asset.kind not in ("claim", "table", "chart"):
            results.append(
                TexCheckResult(
                    index=idx,
                    hit=hit,
                    ok=False,
                    message=f"\\cbcheck ref {hit.raw_ref!r} names a {asset.kind}; \\cbcheck only checks claim/..., table/... or chart/... values.",
                    fault="ref",
                )
            )
            continue
        if asset.part is None:
            results.append(
                TexCheckResult(
                    index=idx,
                    hit=hit,
                    ok=False,
                    message=f"\\cbcheck ref {hit.raw_ref!r} must include a '#part' to check a value.",
                    fault="ref",
                )
            )
            continue
        try:
            validate_part(asset.part)
        except ValueError as err:
            results.append(TexCheckResult(index=idx, hit=hit, ok=False, message=str(err), fault="ref"))
            continue

        whole = AssetRef(
            registry=asset.registry,
            scope=asset.scope,
            pipeline=asset.pipeline,
            kind=asset.kind,
            name=asset.name,
            rev=asset.rev,
        )
        whole_key = str(whole)
        try:
            if whole_key not in loaded_cache:
                loc = resolve(whole, kind=asset.kind, start_dirs=[base_dir])
                if asset.kind == "table":
                    from chartbook import tables as tables_mod
                    from chartbook.resolve import TableBundleLocation

                    if not isinstance(loc, TableBundleLocation):
                        raise TypeError(f"{whole_key!r} is not a table.")
                    loaded_cache[whole_key] = tables_mod.load_from_location(whole_key, loc)
                elif asset.kind == "chart":
                    loaded_cache[whole_key] = _points_of(whole_key, loc, base_dir)
                else:
                    if not isinstance(loc, ClaimLocation):
                        raise TypeError(f"{whole_key!r} is not a claim.")
                    loaded_cache[whole_key] = load_from_location(whole_key, loc)
            claim_data = loaded_cache[whole_key]
            cv = valued(claim_data.get_part(asset.part), asset.part)
        except Exception as err:  # noqa: BLE001
            if _not_pinned_in_a_check(err):
                said, why = _unchecked_said(err, asset)
                results.append(
                    TexCheckResult(
                        index=idx, hit=hit, ok=True, message="", resolved_ref=str(asset), unchecked=True,
                        warnings=(said,), unchecked_why=why,
                    )
                )
                continue
            results.append(
                TexCheckResult(
                    index=idx,
                    hit=hit,
                    ok=False,
                    message=f"cannot resolve {hit.raw_ref!r}: {err}",
                    resolved_ref=str(asset),
                    # a key, a row or a column that is not there; or a claim or a table that could not be read
                    fault="key" if isinstance(err, (KeyError, LookupError)) else "load",
                    gone=is_gone(err),
                )
            )
            continue

        written, starred = units.strip_tex_decorations(hit.written)
        # A standard error in parentheses, as a regression table prints it under its estimate: (0.083).
        # Only of a `/se` part, never negative: elsewhere parentheses are an accounting negative, refused
        normalized = units._normalize_latex_value(written)
        paren = re.fullmatch(r"\(\s*([^()]*?)\s*\)", normalized)
        if (
            paren is not None and asset.part.endswith("/se")
            and isinstance(cv.value, (int, float)) and not isinstance(cv.value, bool) and cv.value >= 0
        ):
            written = paren.group(1)
        kept_in = None
        if cv.unit is None:
            theirs = asset.pipeline_id is not None and asset.pipeline_id != _own_id(base_dir)
            kept_in = ("pipeline", asset.pipeline_id) if theirs else claim_data.unit_kept_in(asset.part)
        match = units.check_prose_match(cv.value, written, stored_unit=cv.unit, query=hit.query or None, latex=True, kept_in=kept_in)
        # What to write in its place, with what stood round the number put back: 0.38\sym{***}, (0.091)
        expected, found = match.expected_written, hit.written.find(written)
        if expected is not None and written != hit.written:
            expected = hit.written[:found] + expected + hit.written[found + len(written):] if found >= 0 else None
        warned = list(match.warnings)
        if starred and cv.p_value is not None and float(cv.p_value) > 0.10:
            warned.append(
                f"{hit.raw_ref!r} is written with significance stars, and its p-value is {units.as_stored(cv.p_value)}: "
                f"past 0.10, where a table puts none."
            )
        other = units.other_unit_after(cv.value, written, hit.after, 0, stored_unit=cv.unit, query=hit.query, latex=True, kept_in=kept_in)
        if other is not None:
            shown = other.number if written == hit.written else None
            link = f"\\cbcheck{{{shown}}}{{{_with_as(hit.raw_ref, other.as_unit)}}}" if shown is not None else None
            match = units.MatchResult(ok=False, message=other.message(link), expected_display=match.expected_display, fault=other.fault)
            expected = None  # the number alone would still be read in the unit after it
        results.append(
            TexCheckResult(
                index=idx,
                hit=hit,
                ok=match.ok,
                message=match.message,
                resolved_ref=str(asset),
                stored_value=cv.value,
                stored_unit=cv.unit,
                content_hash=claim_data.content_hash,
                warnings=tuple(warned),
                fault=match.fault,
                expected=expected,
            )
        )

    return results


_LATEX_SPECIALS = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "#": r"\#",
    "$": r"\$",
    "%": r"\%",
    "&": r"\&",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def _latex_escaped(text: str) -> str:
    """*text* as LaTeX prints it literally."""
    return "".join(_LATEX_SPECIALS.get(char, char) for char in text)


#: Control words a citation's text may keep as written in the appendix: they print a character, and need no package
_TEX_SAFE_WORDS = frozenset({"textendash", "textemdash", "ldots", "dots", "textasciitilde", "textbackslash"})


def _tex_as_written(text: str) -> Optional[str]:
    """A citation's text as the paper wrote it, in a group, where it is TeX that is safe to set anywhere; else None.

    The text of a ``\\cbcheck`` is LaTeX already (``4.26\\%``), and the
    appendix should print what the paper prints, not its source. It is
    kept only with its braces balanced, no character that changes TeX's
    mode or ends the line (``$ # ^ _ & %`` unescaped), and no control
    sequence but an escaped character or a word of :data:`_TEX_SAFE_WORDS`.
    Anything else is written to print literally (:func:`_latex_escaped`).
    """
    if re.search(r"\n\s*\n", text):
        return None  # a blank line ends the paragraph, inside \\texttt too
    depth, i = 0, 0
    while i < len(text):
        char = text[i]
        if char == "\\":
            following = text[i + 1:i + 2]
            if following.isascii() and following.isalpha():
                end = i + 1
                while end < len(text) and text[end].isascii() and text[end].isalpha():
                    end += 1
                if text[i + 1:end] not in _TEX_SAFE_WORDS:
                    return None
                i = end
                continue
            if not following or following not in "%$&#_{},;!: ":
                return None
            i += 2
            continue
        if char in "$#^_&%" or (ord(char) < 32 and char not in "\n\t"):
            return None
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return None
        i += 1
    return "{" + text + "}" if depth == 0 else None


def _appendix_rows(results: Sequence[TexCheckResult], base_dir: Optional[Path]) -> list[dict]:
    rows = []
    for res in results:
        try:
            src = (
                res.hit.file.relative_to(base_dir).as_posix()
                if base_dir is not None
                else res.hit.file.name
            )
        except ValueError:
            src = res.hit.file.name
        rows.append(
            {
                "index": res.index,
                "status": "UNCHECKED" if res.unchecked else ("OK" if res.ok else "FAIL"),
                "source": f"{src}:{res.hit.line}",
                # On one line, as the paper prints it: a blank line in it would end the appendix's paragraph
                "written": " ".join(res.hit.written.split()),
                "ref": res.resolved_ref or res.hit.raw_ref,
                "stored": "" if res.stored_value is None else units.as_stored(res.stored_value),
                "unit": res.stored_unit or "",
                "hash": (res.content_hash or "")[:19],
            }
        )
    return rows


def render_tex_appendix_latex(results: Sequence[TexCheckResult], *, base_dir: Optional[Path] = None) -> str:
    """The fact-checker appendix as LaTeX, for a paper to ``\\input``: one numbered item per citation.

    It needs no package: a list breaks across pages where a table would not.
    """
    lines = [
        "% Generated by `chartbook claims check-tex --appendix`, in document reading order.",
        r"\section*{Fact-checker appendix}",
    ]
    rows = _appendix_rows(results, base_dir)
    if not rows:
        lines.append(r"No \texttt{\textbackslash{}cbcheck} citations were found.")
        lines.append("")
        return "\n".join(lines)
    lines.append(r"\begin{description}")
    for res, row in zip(results, rows):
        if res.hit.problem is not None:
            # A file that could not be read, or a citation that is not one: there is no value to show
            lines.append(f"\\item[{row['index']}.] FAIL ({_latex_escaped(row['source'])}): {_latex_escaped(' '.join(res.message.split()))}")
            continue
        if res.unchecked:
            reason = " ".join((res.unchecked_why or res.message or "unchecked").split())
            lines.append(
                f"\\item[{row['index']}.] UNCHECKED: "
                f"\\texttt{{{_tex_as_written(row['written']) or _latex_escaped(row['written'])}}} "
                f"({_latex_escaped(row['source'])}) is \\texttt{{{_latex_escaped(row['ref'])}}}, "
                f"{_latex_escaped(reason)}."
            )
            continue
        unit = f" {_latex_escaped(row['unit'])}" if row["unit"] else ""
        lines.append(
            f"\\item[{row['index']}.] {row['status']}: "
            f"\\texttt{{{_tex_as_written(row['written']) or _latex_escaped(row['written'])}}} "
            f"({_latex_escaped(row['source'])}) is \\texttt{{{_latex_escaped(row['ref'])}}}, "
            f"stored {_latex_escaped(row['stored'])}{unit} "
            f"(\\texttt{{{_latex_escaped(row['hash'])}}})."
        )
    lines.append(r"\end{description}")
    lines.append("")
    return "\n".join(lines)


def render_tex_appendix(results: Sequence[TexCheckResult], *, base_dir: Optional[Path] = None) -> str:
    """Render an auto-numbered fact-checker appendix in document reading order, as Markdown."""
    lines = [
        "# Fact-Checker Appendix",
        "",
        "Generated by `chartbook claims check-tex --appendix` in document reading order.",
        "",
        "| # | Status | Source | Written | Claim Ref | Stored Value | Unit | Content Hash |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for res in results:
        status = "UNCHECKED" if res.unchecked else ("OK" if res.ok else "FAIL")
        try:
            src = (
                res.hit.file.relative_to(base_dir).as_posix()
                if base_dir is not None
                else res.hit.file.name
            )
        except ValueError:
            src = res.hit.file.name
        if res.hit.problem is not None:
            said = " ".join(res.message.split()).replace("|", "\\|")
            lines.append(f"| {res.index} | FAIL | `{src}:{res.hit.line}` | {said} | | | | |")
            continue
        short_hash = (res.content_hash or "")[:19]
        unit_str = res.stored_unit or ""
        stored_str = "" if res.stored_value is None else units.as_stored(res.stored_value)
        written = " ".join(res.hit.written.split()).replace("|", "\\|")
        ref_disp = (res.resolved_ref or res.hit.raw_ref).replace("|", "\\|")
        if res.unchecked and not stored_str:
            reason = " ".join((res.unchecked_why or res.message or "unchecked").split()).replace("|", "\\|")
            lines.append(
                f"| {res.index} | {status} | `{src}:{res.hit.line}` | `{written}` | `{ref_disp}` | {reason} | | |"
            )
            continue
        lines.append(
            f"| {res.index} | {status} | `{src}:{res.hit.line}` | `{written}` | `{ref_disp}` | `{stored_str}` | `{unit_str}` | `{short_hash}` |"
        )
    lines.append("")
    return "\n".join(lines)
