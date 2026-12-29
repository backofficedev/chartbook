"""A claim's or table's values as the site pages show them, the same in both writers.

The Python twin of the React shell's ``web/src/claimValues.ts``: nested
TOML tables flattened by ``/`` (a group), an estimate (``{value, se, …}``)
or a vector (``{values}``) one row with its value, unit and details. The
Sphinx pages list the rows; both writers give a link to a value (a claim's
``#part``, a table's cell) a title with the value and its unit
(:func:`part_title`).
"""

from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Any, Optional

from chartbook import jsonfile, units


def is_estimate(v: Any) -> bool:
    """Whether a value is an estimate: a table with a ``value``."""
    return isinstance(v, dict) and "value" in v


def is_vector(v: Any) -> bool:
    """Whether a value is a vector: a table with ``values``."""
    return isinstance(v, dict) and "values" in v


def leaves(values: Any, prefix: str = "") -> list[tuple[str, Any]]:
    """Each ``part = value`` of *values*: a group (a non-empty table that is neither an estimate nor a vector) flattened by ``/``."""
    out: list[tuple[str, Any]] = []
    if not isinstance(values, dict):
        return out
    for key, v in values.items():
        part = f"{prefix}/{key}" if prefix else str(key)
        if isinstance(v, dict) and v and not is_estimate(v) and not is_vector(v):
            out += leaves(v, part)
        else:
            out.append((part, v))
    return out


#: Room for every digit of a number below 1e21 to eight places
_WIDE = Context(prec=60)
#: A whole number so large that a page has it as text (a script rounds it): counted, it is grouped as any other
_LONG_WHOLE_RE = re.compile(r"-?[1-9][0-9]{15,399}")


def _number_text(v: Any) -> str:
    """A number as JavaScript's ``String(v)`` writes it, so that both writers show the same: ``2``, ``0.00001``, ``1e-7``."""
    if isinstance(v, int):
        return str(v)
    if not math.isfinite(v):
        return str(jsonfile.in_words(v))
    if v.is_integer() and abs(v) < 1e21:
        return str(int(Decimal(repr(v))))  # the digits it was written with, and zeros after them
    if 1e-6 <= abs(v) < 1e-4:
        return f"{Decimal(repr(v)):f}"  # Python writes 1e-05 here
    mantissa, e, exponent = repr(v).partition("e")
    return f"{mantissa}e{int(exponent):+d}" if e else mantissa


def without_noise(v: Any) -> Any:
    """A number without the noise of binary arithmetic (``withoutNoise``): 310.4 for a stored 310.40000000000003, as every message and ``\\cbval`` give it. A whole one has none."""
    return v if not isinstance(v, float) or v.is_integer() else units._without_noise(v)


def fmt_num(v: Any, counted: bool = False) -> str:
    """A number as a values view writes it (``fmtNum``): a tiny one to four figures.

    A whole one has its thousands grouped only where it is *counted*, or
    has a unit: a year or a ZIP code is no amount.
    """
    if v is None:
        return "—"
    v = without_noise(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if counted and (isinstance(v, int) or (v.is_integer() and abs(v) < 1e21)):
            return f"{int(_number_text(v)):,}"
        if 0 < abs(v) < 1e-4:
            # four figures, as JavaScript's toPrecision(4) writes them
            mantissa, _, exponent = f"{v:.3e}".partition("e")
            return f"{v:.{3 - int(exponent)}f}" if int(exponent) >= -6 else f"{mantissa}e{int(exponent)}"
        return _number_text(v)
    if counted and isinstance(v, str) and _LONG_WHOLE_RE.fullmatch(v):
        return f"{int(v):,}"
    return cell_text(v)


def fmt_score(v: Any) -> str:
    """A model's score as every page writes it (``fmtScore``): to four decimals, and to four figures where those say less."""
    if isinstance(v, bool) or not isinstance(v, float):
        return fmt_num(v, True)
    if not math.isfinite(v) or abs(v) >= 1e21 or v == 0:
        return _number_text(v)
    if abs(v) < 1e-4:
        return _number_text(float(f"{v:.3e}"))
    places = 3 - math.floor(math.log10(abs(v))) if abs(v) < 0.1 else 4
    while not v.is_integer() and places < 8 and float(f"{v:.{places}f}").is_integer():
        places += 1  # never as a whole number it is not
    shown = f"{Decimal(repr(v)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP, context=_WIDE):,f}"
    return shown.rstrip("0").rstrip(".") if "." in shown else shown


def cell_text(v: Any) -> str:
    """Any value as text (``cellText``): a scalar as written, a list in brackets, an estimate its value, any other table its JSON."""
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return _number_text(without_noise(v))
    if isinstance(v, list):
        return "[" + ", ".join(cell_text(x) for x in v) + "]"
    if isinstance(v, dict):
        if is_estimate(v):
            return cell_text(v["value"])
        if is_vector(v):
            return cell_text(v["values"])
        try:
            return jsonfile.dumps(v, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return "—"
    return str(v)


def value_row(part: str, v: Any) -> dict:
    """A leaf as a row of a values view (``valueRow``): its part, value as text, unit, and details (SE, CI, p, n, bounds)."""
    details: list[str] = []
    amount = isinstance(v, dict) and bool(v.get("unit"))
    if is_estimate(v):
        if v.get("se") is not None:
            details.append(f"SE {fmt_num(v['se'], amount)}")
        ci = v.get("ci")
        if isinstance(ci, list) and len(ci) == 2:
            details.append(f"CI [{fmt_num(ci[0], amount)}, {fmt_num(ci[1], amount)}]")
        if v.get("p_value") is not None:
            details.append(f"p = {fmt_num(v['p_value'])}")
        if v.get("n") is not None:
            details.append(f"n = {fmt_num(v['n'], True)}")
        if v.get("bounds"):
            details.append(f"bounds {cell_text(v['bounds'])}")
        unit = v["unit"] if isinstance(v.get("unit"), str) else ""
        return {"part": part, "value": fmt_num(v["value"], amount), "unit": unit, "details": details}
    if is_vector(v):
        if v.get("bounds"):
            details.append(f"bounds {cell_text(v['bounds'])}")
        unit = v["unit"] if isinstance(v.get("unit"), str) else ""
        vec = v["values"]
        if isinstance(vec, dict):
            shown = ", ".join(f"{label}: {fmt_num(x, amount)}" for label, x in vec.items())
        elif isinstance(vec, list):
            shown = "[" + ", ".join(fmt_num(x, amount) for x in vec) + "]"
        else:
            shown = fmt_num(vec, amount)
        return {"part": part, "value": shown, "unit": unit, "details": details}
    if isinstance(v, list):
        return {"part": part, "value": "[" + ", ".join(fmt_num(x) for x in v) + "]", "unit": "", "details": details}
    return {"part": part, "value": fmt_num(v), "unit": "", "details": details}


def short_text(v: Any) -> str:
    """A leaf in one line (``shortText``): ``value unit``, and an estimate's details after it."""
    row = value_row("", v)
    unit = f" {row['unit']}" if row["unit"] else ""
    return " · ".join([f"{row['value']}{unit}", *row["details"]])


def key_columns(table: dict) -> list[str]:
    """A keyed table's key columns: ``key_cols``, else ``key_col`` as a list of one."""
    cols = table.get("key_cols")
    if isinstance(cols, list) and cols:
        return [str(c) for c in cols]
    return [table["key_col"]] if isinstance(table.get("key_col"), str) else []


def row_key(row: dict, key_cols: list[str]) -> str:
    """A row's part: its key columns' values joined by ``/`` (``full/1``), each number whole, as a link names it."""
    return "/".join(_number_text(v) if isinstance(v := row.get(c), float) else cell_text(v) for c in key_cols)


def row_cells(row: dict, columns: list[str], table: dict) -> list[str]:
    """A keyed table's row as text, a cell for each of *columns*: an amount grouped where its column has a unit, a key never."""
    keys = key_columns(table)
    units = table.get("units") if isinstance(table.get("units"), dict) else {}
    return [fmt_num(row.get(c), bool(units.get(c)) and c not in keys) for c in columns]


def _with_unit(text: str, unit: Any) -> str:
    return f"{text} {unit}" if isinstance(unit, str) and unit else text


def part_value(record: dict, part: str) -> Optional[str]:
    """What a ``#part`` of a claim or table names, in words: ``0.4213 decimal · SE 0.08``; None when it names nothing there."""
    if not isinstance(part, str) or not part:
        return None
    values = record.get("values")
    if isinstance(values, dict):
        found = leaves(values)
        for p, v in found:
            if part == p:
                return short_text(v)
            if not part.startswith(p + "/"):
                continue
            rest = part[len(p) + 1:]
            if is_estimate(v) and rest in v and "/" not in rest:
                # a field of an estimate (ols/beta/se): the SE is in the estimate's unit
                unit = v.get("unit") if rest in ("se", "value", "ci") else None
                shown = cell_text(v[rest]) if isinstance(v[rest], (list, dict, str)) else fmt_num(v[rest], bool(unit) or rest == "n")
                return _with_unit(f"{rest} {shown}", unit)
            if is_vector(v):
                vec = v["values"]
                if isinstance(vec, dict) and rest in vec:
                    return _with_unit(fmt_num(vec[rest], bool(v.get("unit"))), v.get("unit"))
                if isinstance(vec, list) and rest.isdigit() and int(rest) < len(vec):
                    return _with_unit(fmt_num(vec[int(rest)], bool(v.get("unit"))), v.get("unit"))
            if isinstance(v, list) and rest.isdigit() and int(rest) < len(v):
                return fmt_num(v[int(rest)])
            return None
        # a group (ols): its first few values
        inside = [(p[len(part) + 1:], v) for p, v in found if p.startswith(part + "/")]
        if inside:
            shown = " · ".join(f"{p} = {short_text(v)}" for p, v in inside[:5])
            return shown + (" · …" if len(inside) > 5 else "")
    table = record.get("table")
    if isinstance(table, dict):
        key_cols = key_columns(table)
        units = table.get("units") if isinstance(table.get("units"), dict) else {}
        if not key_cols:
            return None
        for row in table.get("rows") or []:
            if not isinstance(row, dict):
                continue
            key = row_key(row, key_cols)
            if part == key:
                cols = [c for c in (table.get("columns") or row) if c not in key_cols and c in row]
                return " · ".join(_with_unit(f"{c} = {fmt_num(row[c], bool(units.get(c)))}", units.get(c)) for c in cols[:6]) or None
            if part.startswith(key + "/"):
                col = part[len(key) + 1:]
                if col in row and col not in key_cols:
                    return _with_unit(fmt_num(row[col], bool(units.get(col))), units.get(col))
    return None


def part_title(record: dict, part: str) -> Optional[str]:
    """A link's title for a value: ``ols/beta = 0.4213 decimal · SE 0.08 (sha256:…)``; None when the part names nothing there."""
    shown = part_value(record, part)
    if shown is None:
        return None
    short_hash = str(record.get("content_hash") or "")[:19]
    return f"{part} = {shown}" + (f" ({short_hash})" if short_hash else "")
