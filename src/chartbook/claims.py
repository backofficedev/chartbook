"""Claims: first-class empirical assertions, summary numbers, vectors, and small tables.

A claim lives in ``[claims.<name>]`` (in ``chartbook.toml`` or included via
``[project] claims = ["./claims/*.toml"]``) with optional git-committed
plain-text data in TOML (``data_path`` / inline ``values``) or small keyed CSV
(``table_path`` + ``key_col``).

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
import io
import json
import math
import os
import re
import sys
import uuid
import warnings
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Union

from chartbook import hashing, tomlfile, units
from chartbook.identity import ID_COMPONENT_PATTERN
from chartbook.refs import AssetRef, parse_asset_ref
from chartbook.replacing import replace_when_let
from chartbook.resolve import ClaimLocation, caller_start_dirs, resolve

__all__ = [
    "CSV_CELL_WARNING",
    "CSV_BYTES_WARNING",
    "ClaimData",
    "ClaimTable",
    "ClaimValue",
    "ClaimVector",
    "TexCheckHit",
    "TexCheckResult",
    "check_tex_files",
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
                raise ValueError(f"ci lower bound {lo} exceeds upper bound {hi}.")
            object.__setattr__(self, "ci", (self.ci[0], self.ci[1]))
        if self.p_value is not None:
            if not _is_number(self.p_value):
                raise ValueError(f"p_value must be numeric, got {self.p_value!r}.")
            _check_finite_if_number(self.p_value, "p_value")
            if not (0.0 <= float(self.p_value) <= 1.0):
                raise ValueError(f"p_value must be in [0, 1], got {self.p_value!r}.")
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
        raise KeyError(f"Unknown subfield {'/'.join(segments)!r} on scalar claim value.")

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
                        f"Nested structures are not allowed inside ClaimVector at key {k!r}; use table_path CSV for 2D data."
                    )
                _check_finite_if_number(v, f"values[{k!r}]")
                _numbers_only_under(unit_spec, v, f"values[{k!r}]")
        else:
            for idx, v in enumerate(self.values):
                if isinstance(v, (dict, list)):
                    raise ValueError(
                        f"Nested structures are not allowed inside ClaimVector at index {idx}; use table_path CSV for 2D data."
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
    """A small keyed CSV table attached to a claim (``table_path`` + ``key_col``)."""

    key_col: str
    columns: list[str]
    rows_by_key: dict[str, dict[str, Any]]
    units: dict[str, str] = field(default_factory=dict)
    bounds: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.rows_by_key)

    def keys(self) -> list[str]:
        return list(self.rows_by_key.keys())

    def __contains__(self, row_key: object) -> bool:
        return row_key in self.rows_by_key

    def __getitem__(self, row_key: str) -> ClaimTableRow:
        if row_key not in self.rows_by_key:
            raise KeyError(f"Row {row_key!r} not found in claim table; keys: {', '.join(list(self.rows_by_key)[:10])}.")
        return ClaimTableRow(row_key, self.rows_by_key[row_key], self.units, self.bounds)

    def get_cell(self, row_key: str, col: str) -> ClaimValue:
        return self[row_key][col]

    def to_dataframe(self):
        """Return this claim table as a :class:`polars.DataFrame` for formatting scripts."""
        import polars as pl

        rows = [self.rows_by_key[k] for k in self.rows_by_key]
        if not rows:
            return pl.DataFrame({c: [] for c in self.columns})
        return pl.DataFrame(rows).select(self.columns)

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

    def to_index_dict(self, *, max_rows: int = 500) -> dict[str, Any]:
        """Serialize for ``index.json`` (bounded so zero-data-read catalogs stay fast)."""
        all_rows = [
            {c: _json_scalar(row.get(c)) for c in self.columns}
            for row in self.rows_by_key.values()
        ]
        truncated = len(all_rows) > max_rows
        out: dict[str, Any] = {
            "key_col": self.key_col,
            "columns": list(self.columns),
            "row_count": len(all_rows),
            "rows": all_rows[:max_rows],
        }
        if self.units:
            out["units"] = dict(self.units)
        if self.bounds:
            out["bounds"] = dict(self.bounds)
        if truncated:
            out["truncated"] = True
        return out


@dataclass
class ClaimData:
    """Loaded claim data and metadata returned by :func:`claims.load`.

    Indexing (``claim[key]``) and :meth:`get_part` ALWAYS address the claim's
    data payload and NEVER built-in metadata (``body``, ``name``,
    ``description``, ``derived_from``). Metadata is exposed on :attr:`meta`.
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

    def __getitem__(self, key: str) -> Any:
        if "/" in key:
            return self.get_part(key)
        if self.table is not None:
            return self.table[key]
        if key not in self.items:
            available = ", ".join(sorted(self.items)) or "(none)"
            raise KeyError(f"Claim {self.ref!r} has no data key {key!r}. Available keys: {available}.")
        return self.items[key]

    def get_part(self, part: str) -> ClaimValue:
        """Resolve a ``#part`` path strictly against this claim's data payload."""
        segments = validate_part(part)
        if self.table is not None:
            if len(segments) != 2:
                raise KeyError(
                    f"CSV claim {self.ref!r} addresses cells as '#<row_key>/<column>', got '#{part}'."
                )
            return self.table.get_cell(segments[0], segments[1])
        if not self.items:
            raise KeyError(
                f"Claim {self.ref!r} has no data payload (format={self.data_format!r}), so '#{part}' cannot be resolved."
            )
        head = segments[0]
        if head not in self.items:
            available = ", ".join(sorted(self.items)) or "(none)"
            raise KeyError(
                f"Claim {self.ref!r} has no data key {head!r} (from '#{part}'). Available keys: {available}."
            )
        item = self.items[head]
        rest = segments[1:]
        if isinstance(item, ClaimVector):
            if not rest:
                raise KeyError(
                    f"Key {head!r} on claim {self.ref!r} is a vector; address an element such as '#{head}/0' or '#{head}/<label>'."
                )
            if len(rest) != 1:
                raise KeyError(f"Vector element '#{part}' has extra trailing segments after {rest[0]!r}.")
            return item[rest[0]]
        if not rest:
            return item
        return item.subfield(rest)

    def to_dataframe(self):
        """Return a :class:`polars.DataFrame` for CSV-backed claims."""
        if self.table is None:
            raise TypeError(
                f"Claim {self.ref!r} has format {self.data_format!r}, not a keyed CSV table (table_path). "
                f"Access values via claim['<key>']."
            )
        return self.table.to_dataframe()

    def values_for_index(self) -> Optional[dict[str, Any]]:
        """Serialize TOML/inline values for ``index.json``."""
        if self.table is not None or not self.items:
            return None
        out: dict[str, Any] = {}
        for k in sorted(self.items):
            v = self.items[k]
            if isinstance(v, ClaimVector):
                out[k] = [_json_scalar(x) for x in v.values] if v.is_plain_untyped_list() else v.to_dict()
            elif v.is_plain_untyped():
                out[k] = _json_scalar(v.value)
            else:
                out[k] = v.to_dict()
        return out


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


def parse_toml_payload(
    raw: Mapping[str, Any], *, where: str = "claim data"
) -> dict[str, Union[ClaimValue, ClaimVector]]:
    """Parse a TOML claim payload (from ``data_path``, inline ``values``, or ``values.json``).

    Enforces Section 3.1 of ``docs_src/design/claims.md``:
    - Bare scalar -> untyped :class:`ClaimValue`
    - Bare list -> untyped positional :class:`ClaimVector`
    - Table with ``value`` (and keys subset of :data:`TYPED_VALUE_KEYS`) -> typed :class:`ClaimValue`
    - Table with ``values`` (and keys subset of :data:`TYPED_VECTOR_KEYS`) -> typed :class:`ClaimVector`
    - Unknown keys or arbitrary nested tables -> clear ``ValueError``
    """
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}: claim data must be a table of keys, got {type(raw).__name__}.")
    items: dict[str, Union[ClaimValue, ClaimVector]] = {}
    for key, entry in raw.items():
        if not isinstance(key, str) or not ID_COMPONENT_PATTERN.match(key):
            raise ValueError(
                f"{where}: invalid claim data key {key!r}. Keys must match [A-Za-z0-9._-]+."
            )
        if isinstance(entry, dict):
            has_value = "value" in entry
            has_values = "values" in entry
            if has_value and has_values:
                raise ValueError(
                    f"{where}.{key}: cannot declare both 'value' and 'values' in one entry."
                )
            if has_value:
                unknown = sorted(set(entry) - TYPED_VALUE_KEYS)
                if unknown:
                    raise ValueError(
                        f"{where}.{key}: unknown key(s) {unknown} in typed scalar entry. "
                        f"Allowed: {sorted(TYPED_VALUE_KEYS)}."
                    )
                if isinstance(entry["value"], (dict, list)):
                    raise ValueError(
                        f"{where}.{key}: 'value' must be a scalar, not {type(entry['value']).__name__}. "
                        f"Use 'values' for a vector or table_path CSV for 2D data."
                    )
                try:
                    items[key] = ClaimValue(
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
                    raise ValueError(f"{where}.{key}: {err}") from err
            elif has_values:
                unknown = sorted(set(entry) - TYPED_VECTOR_KEYS)
                if unknown:
                    raise ValueError(
                        f"{where}.{key}: unknown key(s) {unknown} in typed vector entry. "
                        f"Allowed: {sorted(TYPED_VECTOR_KEYS)}."
                    )
                try:
                    items[key] = ClaimVector(
                        values=entry["values"],
                        unit=entry.get("unit"),
                        bounds=entry.get("bounds"),
                        range=entry.get("range"),
                        note=entry.get("note"),
                    )
                except ValueError as err:
                    raise ValueError(f"{where}.{key}: {err}") from err
            else:
                raise ValueError(
                    f"{where}.{key}: nested TOML tables must contain either 'value' (typed scalar) "
                    f"or 'values' (typed vector). For 2D tables, use table_path CSV."
                )
        elif isinstance(entry, list):
            try:
                items[key] = ClaimVector(values=list(entry))
            except ValueError as err:
                raise ValueError(f"{where}.{key}: {err}") from err
        else:
            try:
                items[key] = ClaimValue(value=entry)
            except ValueError as err:
                raise ValueError(f"{where}.{key}: {err}") from err
    return items


_INT_RE = re.compile(r"^[+-]?\d+\Z")
_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?\Z")


def _coerce_csv_cell(raw_val: str, *, is_key_col: bool, has_unit: bool) -> Any:
    text = raw_val.strip()
    if is_key_col:
        return text
    if text == "":
        return None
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


def parse_csv_payload(
    source: Union[str, Path, bytes],
    key_col: str,
    *,
    units_map: Optional[Mapping[str, str]] = None,
    bounds_map: Optional[Mapping[str, Any]] = None,
    where: str = "claim table",
    warn_size: bool = True,
) -> ClaimTable:
    """Parse a small keyed CSV claim payload (Section 3.2 of ``docs_src/design/claims.md``)."""
    if isinstance(source, Path):
        raw_bytes = source.read_bytes()
        text = raw_bytes.decode("utf-8-sig")
    elif isinstance(source, bytes):
        raw_bytes = source
        text = raw_bytes.decode("utf-8-sig")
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
                f"{where}: CSV column name {h!r} must match [A-Za-z0-9._-]+ so it can be addressed as '#row/col'."
            )
    if key_col not in headers:
        raise ValueError(
            f"{where}: key_col {key_col!r} not found in CSV header ({', '.join(headers)})."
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
                    is_key_col=(col == key_col),
                    has_unit=(col in canonical_units and not units.parse_unit(canonical_units[col]).custom),
                )
            except ValueError as err:
                raise ValueError(f"{where} line {line_no}, column {col!r}: {err}") from err
        rkey = row_dict[key_col]
        if not isinstance(rkey, str) or not rkey:
            raise ValueError(f"{where} line {line_no}: empty key in key_col {key_col!r}.")
        if not ID_COMPONENT_PATTERN.match(rkey):
            raise ValueError(
                f"{where} line {line_no}: row key {rkey!r} must match [A-Za-z0-9._-]+."
            )
        if rkey in rows_by_key:
            raise ValueError(f"{where} line {line_no}: duplicate row key {rkey!r} in key_col {key_col!r}.")
        rows_by_key[rkey] = row_dict

    n_cells = len(rows_by_key) * len(headers)
    if warn_size and (n_cells > CSV_CELL_WARNING or len(raw_bytes) > CSV_BYTES_WARNING):
        warnings.warn(
            f"{where}: claim CSV has {n_cells:,} cells ({len(raw_bytes):,} bytes), exceeding the "
            f"recommended guardrail ({CSV_CELL_WARNING:,} cells / {CSV_BYTES_WARNING // 1_000_000} MB). "
            f"Consider declaring a [dataframes.*] asset instead of a claim table.",
            UserWarning,
            stacklevel=2,
        )

    return ClaimTable(
        key_col=key_col,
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
    return json.dumps(k)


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
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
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


def serialize_toml_payload(items: Mapping[str, Union[ClaimValue, ClaimVector]]) -> str:
    """Serialize validated claim items into canonical, cleanly diffable TOML."""
    scalar_lines: list[str] = []
    table_blocks: list[str] = []

    for key in sorted(items):
        item = items[key]
        k = _toml_key(key)
        if isinstance(item, ClaimValue):
            if item.is_plain_untyped():
                scalar_lines.append(f"{k} = {_toml_scalar(item.value)}")
            else:
                fields: dict[str, Any] = {"value": item.value}
                if item.unit is not None:
                    fields["unit"] = item.unit
                if item.se is not None:
                    fields["se"] = item.se
                if item.ci is not None:
                    fields["ci"] = list(item.ci)
                if item.p_value is not None:
                    fields["p_value"] = item.p_value
                if item.n is not None:
                    fields["n"] = item.n
                if item.bounds is not None:
                    fields["bounds"] = item.bounds
                if item.range is not None:
                    fields["range"] = dict(item.range)
                if item.note is not None:
                    fields["note"] = item.note
                scalar_lines.append(f"{k} = {_toml_inline_table(fields)}")
        elif isinstance(item, ClaimVector):
            if item.is_plain_untyped_list():
                arr = ", ".join(_toml_scalar(x) for x in item.values)
                scalar_lines.append(f"{k} = [{arr}]")
            elif isinstance(item.values, list):
                fields = {"values": list(item.values)}
                if item.unit is not None:
                    fields["unit"] = item.unit
                if item.bounds is not None:
                    fields["bounds"] = item.bounds
                if item.range is not None:
                    fields["range"] = dict(item.range)
                if item.note is not None:
                    fields["note"] = item.note
                scalar_lines.append(f"{k} = {_toml_inline_table(fields)}")
            else:
                # Labeled vector: multiline table when >3 entries, inline when <=3
                if len(item.values) <= 3 and item.bounds is None and item.range is None and item.note is None:
                    fields = {}
                    if item.unit is not None:
                        fields["unit"] = item.unit
                    fields["values"] = dict(item.values)
                    scalar_lines.append(f"{k} = {_toml_inline_table(fields)}")
                else:
                    block = [f"[{k}]"]
                    if item.unit is not None:
                        block.append(f"unit = {_toml_scalar(item.unit)}")
                    if item.bounds is not None:
                        block.append(f"bounds = {_toml_scalar(item.bounds)}")
                    if item.range is not None:
                        block.append(f"range = {_toml_inline_table(item.range)}")
                    if item.note is not None:
                        block.append(f"note = {_toml_scalar(item.note)}")
                    block.append(f"[{k}.values]")
                    for vk, vv in item.values.items():
                        block.append(f"{_toml_key(vk)} = {_toml_scalar(vv)}")
                    table_blocks.append("\n".join(block))
        else:
            raise TypeError(f"Unsupported claim item type for {key!r}: {type(item).__name__}.")

    sections: list[str] = []
    if scalar_lines:
        sections.append("\n".join(scalar_lines))
    sections.extend(table_blocks)
    return ("\n\n".join(sections) + "\n") if sections else ""


def _atomic_write_text(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        replace_when_let(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def _normalize_write_payload(
    payload: Mapping[str, Any], *, where: str
) -> dict[str, Union[ClaimValue, ClaimVector]]:
    normalized: dict[str, Union[ClaimValue, ClaimVector]] = {}
    for key, item in payload.items():
        if not isinstance(key, str) or not ID_COMPONENT_PATTERN.match(key):
            raise ValueError(f"{where}: invalid claim data key {key!r}. Keys must match [A-Za-z0-9._-]+.")
        if isinstance(item, (ClaimValue, ClaimVector)):
            normalized[key] = item
        elif isinstance(item, dict):
            parsed = parse_toml_payload({key: item}, where=where)
            normalized[key] = parsed[key]
        elif isinstance(item, (list, tuple)):
            normalized[key] = ClaimVector(values=list(item))
        else:
            normalized[key] = ClaimValue(value=item)
    # Validate bounds before touching disk
    for key, item in normalized.items():
        if isinstance(item, ClaimValue):
            err = item.check_bounds()
            if err:
                raise ValueError(f"{where}.{key}: {err}")
        else:
            errs = item.check_bounds()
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
        rows = payload.to_dict(orient="records")
    elif isinstance(payload, Sequence) and not isinstance(payload, (str, bytes)):
        rows = [dict(r) for r in payload]
        if not rows:
            raise ValueError(f"{where}: cannot write empty row list without columns.")
        columns = list(rows[0].keys())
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


def load_from_location(ref_text: str, location: ClaimLocation) -> ClaimData:
    """Materialize a :class:`ClaimData` from a resolved :class:`ClaimLocation`."""
    entry = dict(location.entry or {})
    base_dir = location.base_dir
    definition: dict[str, Any] = {}
    if location.definition_path is not None and location.definition_path.is_file():
        definition = json.loads(location.definition_path.read_text(encoding="utf-8"))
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
        if location.path is None or not location.path.is_file():
            raise FileNotFoundError(
                f"Claim {ref_text!r} declares data_path, but no file exists at {location.path}."
            )
        raw_data = tomlfile.read(location.path)
        items = parse_toml_payload(raw_data, where=str(location.path))
    elif data_format == "csv":
        if location.path is None or not location.path.is_file():
            raise FileNotFoundError(
                f"Claim {ref_text!r} declares table_path, but no file exists at {location.path}."
            )
        key_col = entry.get("key_col")
        if not isinstance(key_col, str) or not key_col:
            raise ValueError(f"Claim {ref_text!r} uses table_path without a key_col.")
        table = parse_csv_payload(
            location.path,
            key_col,
            units_map=entry.get("units"),
            bounds_map=entry.get("bounds"),
            where=str(location.path),
        )
    elif data_format == "inline":
        if location.path is not None and location.path.name in ("data.json", "values.json") and location.path.is_file():
            raw_vals = json.loads(location.path.read_text(encoding="utf-8"))
        elif "data" in entry and entry["data"] is not None:
            raw_vals = entry["data"]
        else:
            raw_vals = entry.get("values") or {}
        items = parse_toml_payload(raw_vals, where=f"[claims.{ref_text}.data]")

    spec_hash = location.spec_hash
    content_hash = location.content_hash
    if spec_hash is None or content_hash is None:
        try:
            computed_spec, computed_content = hashing.hash_claim(entry, base_dir, body_text=body)
            spec_hash = spec_hash or computed_spec
            content_hash = content_hash or computed_content.content_hash
        except OSError:
            pass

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
    """Return metadata for a claim (``body``, ``name``, ``description``, ``derived_from``, hashes)."""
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
    """Return the path to a claim's ``data_path`` or ``table_path`` file.

    Raises :class:`TypeError` for prose-only or inline-``values`` claims.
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
    """Atomically write validated claim data to a local claim's declared ``data_path`` or ``table_path``.

    ChartBook never programmatically edits ``chartbook.toml``; prose-only or
    inline-``values`` claims raise loudly instructing the user to declare
    ``data_path`` or ``table_path``.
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
            f"Claim {asset.name!r} is {loc.data_format}-backed and has no data_path or table_path. "
            f'Declare data_path = "./claims/data/{asset.name}.toml" (or table_path + key_col) '
            f"in [claims.{asset.name}] before calling claims.write(); ChartBook never edits chartbook.toml."
        )
    where = f"[claims.{asset.name}]"
    if loc.data_format == "toml":
        if not isinstance(payload, Mapping):
            raise TypeError(
                f"{where}: data_path claim expects a mapping of keys to values, got {type(payload).__name__}."
            )
        normalized = _normalize_write_payload(payload, where=where)
        rendered = serialize_toml_payload(normalized)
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


_VERBATIM_ENVS = frozenset({"verbatim", "verbatim*", "lstlisting", "minted", "comment"})
_DEF_MACROS = frozenset({"newcommand", "renewcommand", "providecommand", "def", "edef", "gdef", "xdef"})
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
    start = pos + 1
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


def _parse_cbcheck_ref(raw_ref: str) -> tuple[str, dict[str, str]]:
    """Split ``ref[?as=...&tol=...&scale=...]`` into ``(ref_str, query_dict)``."""
    from urllib.parse import parse_qsl

    ref_part = raw_ref.strip()
    query: dict[str, str] = {}
    if "?" in ref_part:
        ref_part, qstr = ref_part.split("?", 1)
        for k, v in parse_qsl(qstr, keep_blank_values=True):
            query[k] = v
    return ref_part.strip(), query


def _scan_single_tex(tex_path: Path) -> list[tuple[str, Any]]:
    """Scan one ``.tex`` file, returning ordered events ``('cbcheck', TexCheckHit)`` and ``('input', str)``."""
    raw = tex_path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # A paper in Latin-1 (\usepackage[latin1]{inputenc}): its commands and numbers are ASCII,
        # read alike in either, so it is read, not refused
        text = raw.decode("latin-1")
    text = text.replace("\r\n", "\n")
    events: list[tuple[str, Any]] = []
    n = len(text)
    i = 0

    def _line_at(idx: int) -> int:
        return text.count("\n", 0, idx) + 1

    while i < n:
        ch = text[i]
        # Skip unescaped % comments
        if ch == "%" and not _is_escaped(text, i):
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch != "\\":
            i += 1
            continue
        # Handle \\ line break
        if i + 1 < n and text[i + 1] == "\\":
            i += 2
            continue
        # Read control sequence name
        m = re.match(r"\\([A-Za-z@]+)\*?", text[i:])
        if not m:
            i += 2
            continue
        cmd = m.group(1)
        cmd_end = i + len(m.group(0))

        # Skip \verb|...| / \verb*|...|
        if cmd == "verb":
            if cmd_end < n:
                delim = text[cmd_end]
                close = text.find(delim, cmd_end + 1)
                i = n if close == -1 else close + 1
            else:
                i = cmd_end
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
                # Skip until first balanced {...} body
                while j < n and text[j] != "{":
                    j += 1
                _, after = _read_brace_group(text, j)
                i = after
                continue
            # \newcommand[*]{\foo}[n][default]{body}
            if j < n and text[j] == "{":
                _, j = _read_brace_group(text, j)
            elif j < n and text[j] == "\\":
                m2 = re.match(r"\\[A-Za-z@]+", text[j:])
                j = j + len(m2.group(0)) if m2 else j + 1
            while True:
                j = _skip_ws_and_comments(text, j)
                if j < n and text[j] == "[":
                    close_b = text.find("]", j + 1)
                    j = n if close_b == -1 else close_b + 1
                else:
                    break
            j = _skip_ws_and_comments(text, j)
            _, after = _read_brace_group(text, j)
            i = after
            continue

        # Track \input{...} and \include{...} for document-order traversal
        if cmd in ("input", "include"):
            j = _skip_ws_and_comments(text, cmd_end)
            target, after = _read_brace_group(text, j)
            if target is None and cmd == "input":
                # TeX's own form, `\input sub`: the name runs to a space or a brace
                bare = re.match(r"[^\s{}\\%]+", text[j:])
                if bare:
                    target, after = bare.group(0), j + len(bare.group(0))
            if target is not None:
                # `\input{"sub dir/part"}`: the quotes a path with a space is written in are not of the name
                name = target.strip()
                if len(name) >= 2 and name[0] == name[-1] == '"':
                    name = name[1:-1]
                events.append(("input", (name, _line_at(i))))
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
                            ),
                        )
                    )
                    i = j4
                    continue
        i = cmd_end

    return events


def _resolve_tex_include(target: str, current_file: Path, root_dir: Path, main_dir: Optional[Path] = None) -> Optional[Path]:
    """Resolve a LaTeX ``\\input`` / ``\\include`` path as LaTeX does.

    LaTeX reads a path against the folder it runs in, the main file's
    (*main_dir*); the including file's folder and *root_dir* are tried after,
    for papers built from elsewhere. A file outside *root_dir* is never read.
    """
    candidates = []
    bases = [b for b in (main_dir, current_file.parent, root_dir) if b is not None]
    for base in dict.fromkeys(bases):
        p = base / target
        candidates.append(p)
        if p.suffix == "":
            candidates.append(p.with_suffix(".tex"))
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


def scan_tex_cbchecks(
    tex_paths: Sequence[Union[str, Path]],
    *,
    root_dir: Optional[Union[str, Path]] = None,
    follow_inputs: bool = True,
) -> list[TexCheckHit]:
    """Scan one or more ``.tex`` files in document reading order for ``\\cbcheck{val}{ref}`` macros."""
    hits: list[TexCheckHit] = []
    visited: set[Path] = set()

    def _walk(tex_file: Path, root: Path, active_stack: set[Path], main_dir: Path) -> None:
        resolved = tex_file.resolve()
        # Read once: a file both listed (`tex_files = ["paper/*.tex"]`) and \input from another
        # is one file, its citations checked and numbered once
        if resolved in active_stack or resolved in visited or not resolved.is_file():
            return
        active_stack.add(resolved)
        visited.add(resolved)
        try:
            for kind, payload in _scan_single_tex(resolved):
                if kind == "cbcheck":
                    hits.append(payload)
                elif kind == "input" and follow_inputs:
                    target, at = payload
                    child = _resolve_tex_include(target, resolved, root, main_dir)
                    if child is None:
                        if _a_project_file(target, main_dir, root):
                            hits.append(TexCheckHit(file=resolved, line=at, written="", raw_ref="",
                                                    problem=f"\\input{{{target}}} names no file inside the project, so its citations were not checked"))
                    elif child not in active_stack:
                        _walk(child, root, active_stack, main_dir)
        finally:
            active_stack.discard(resolved)

    for raw_p in tex_paths:
        p = Path(raw_p).resolve()
        r = Path(root_dir).resolve() if root_dir is not None else p.parent
        _walk(p, r, set(), p.parent)
    return hits


def check_tex_files(
    tex_paths: Sequence[Union[str, Path]],
    project_dir: Union[str, Path],
    *,
    follow_inputs: bool = True,
) -> list[TexCheckResult]:
    """Verify every ``\\cbcheck{val}{ref}`` across *tex_paths* against resolved claims."""
    base_dir = Path(project_dir).resolve()
    hits = scan_tex_cbchecks(tex_paths, root_dir=base_dir, follow_inputs=follow_inputs)
    results: list[TexCheckResult] = []
    loaded_cache: dict[str, ClaimData] = {}

    for idx, hit in enumerate(hits, start=1):
        if hit.problem is not None:
            results.append(TexCheckResult(index=idx, hit=hit, ok=False, message=hit.problem))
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
                    message=f"unknown query parameter(s) {', '.join(bad_q)} in \\cbcheck ref {hit.raw_ref!r}",
                )
            )
            continue
        try:
            asset = parse_asset_ref(hit.raw_ref, require_kind=True)
        except ValueError as err:
            results.append(TexCheckResult(index=idx, hit=hit, ok=False, message=str(err)))
            continue
        if asset.kind not in ("claim", "table"):
            results.append(
                TexCheckResult(
                    index=idx,
                    hit=hit,
                    ok=False,
                    message=f"\\cbcheck ref {hit.raw_ref!r} names a {asset.kind}; \\cbcheck only checks claim/... or table/... values.",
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
                )
            )
            continue
        try:
            validate_part(asset.part)
        except ValueError as err:
            results.append(TexCheckResult(index=idx, hit=hit, ok=False, message=str(err)))
            continue

        whole = AssetRef(
            registry=asset.registry,
            scope=asset.scope,
            pipeline=asset.pipeline,
            kind="claim",
            name=asset.name,
            rev=asset.rev,
        )
        whole_key = str(whole)
        try:
            if whole_key not in loaded_cache:
                loc = resolve(whole, kind="claim", start_dirs=[base_dir])
                if not isinstance(loc, ClaimLocation):
                    raise TypeError(f"{whole_key!r} is not a claim.")
                loaded_cache[whole_key] = load_from_location(whole_key, loc)
            claim_data = loaded_cache[whole_key]
            cv = claim_data.get_part(asset.part)
        except Exception as err:  # noqa: BLE001
            results.append(
                TexCheckResult(
                    index=idx,
                    hit=hit,
                    ok=False,
                    message=f"cannot resolve {hit.raw_ref!r}: {err}",
                    resolved_ref=str(asset),
                )
            )
            continue

        match = units.check_prose_match(
            cv.value,
            hit.written,
            stored_unit=cv.unit,
            query=hit.query or None,
            latex=True,
        )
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
                "status": "OK" if res.ok else "FAIL",
                "source": f"{src}:{res.hit.line}",
                "written": res.hit.written,
                "ref": res.resolved_ref or res.hit.raw_ref,
                "stored": "" if res.stored_value is None else str(res.stored_value),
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
    for row in rows:
        unit = f" {_latex_escaped(row['unit'])}" if row["unit"] else ""
        lines.append(
            f"\\item[{row['index']}.] {row['status']}: \\texttt{{{_latex_escaped(row['written'])}}} "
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
        status = "OK" if res.ok else "FAIL"
        try:
            src = (
                res.hit.file.relative_to(base_dir).as_posix()
                if base_dir is not None
                else res.hit.file.name
            )
        except ValueError:
            src = res.hit.file.name
        short_hash = (res.content_hash or "")[:19]
        unit_str = res.stored_unit or ""
        stored_str = "" if res.stored_value is None else str(res.stored_value)
        written = res.hit.written.replace("|", "\\|")
        ref_disp = (res.resolved_ref or res.hit.raw_ref).replace("|", "\\|")
        lines.append(
            f"| {res.index} | {status} | `{src}:{res.hit.line}` | `{written}` | `{ref_disp}` | `{stored_str}` | `{unit_str}` | `{short_hash}` |"
        )
    lines.append("")
    return "\n".join(lines)
