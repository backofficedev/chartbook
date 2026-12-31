"""Gradual dimensional unit and type system shared across dataframe series and claims.

One singular module owns unit parsing, exact rational conversion, domain-bound
validation, prose number/date parsing, and precision-aware comparison
(``docs_src/design/units-and-types.md``).

Design rules:

- **Optional.** Untyped values still work everywhere at scale ``1``.
- **Exact arithmetic.** Conversions use :class:`fractions.Fraction` (converting
  Python floats via ``Decimal(str(x))``, never ``Decimal(x)``) so base-10 and
  sexagesimal/calendar factors suffer zero floating-point drift.
- **Refuse, do not guess.** Mismatched dimensions, mismatched currencies,
  mismatched per-period denominators (``pct/mo`` vs ``pct/yr``), bare ``Mbbl``,
  accounting parentheses ``($1.2B)``, bare ``¥``, ambiguous slash dates
  ``04/05/2026``, and ``?as=`` on untyped values all raise loudly.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP
from fractions import Fraction
from typing import Any, Literal, Optional, Union

#: Valid built-in per-period denominators.
PERIODS = ("sec", "min", "hr", "day", "wk", "mo", "qtr", "yr")

_PERIOD_ALIASES: dict[str, str] = {
    "s": "sec",
    "sec": "sec",
    "second": "sec",
    "seconds": "sec",
    "min": "min",
    "minute": "min",
    "minutes": "min",
    "h": "hr",
    "hr": "hr",
    "hour": "hr",
    "hours": "hr",
    "d": "day",
    "day": "day",
    "days": "day",
    "w": "wk",
    "wk": "wk",
    "week": "wk",
    "weeks": "wk",
    "mo": "mo",
    "mth": "mo",
    "month": "mo",
    "months": "mo",
    "q": "qtr",
    "qtr": "qtr",
    "quarter": "qtr",
    "quarters": "qtr",
    "y": "yr",
    "yr": "yr",
    "year": "yr",
    "years": "yr",
}

#: Colon scale multipliers (strictly SI / base-10: ``M`` is always 10^6).
_SCALE_SUFFIXES: dict[str, int] = {
    "k": 10**3,
    "M": 10**6,
    "B": 10**9,
    "T": 10**12,
}

#: Built-in units spelled with three capital letters, never a currency.
_NON_CURRENCY_3LETTER = frozenset({"PCT", "BPS", "BBL", "KWH", "MWH", "GWH", "TWH", "SEC", "MIN", "DAY", "QTR", "YRS"})

#: The ISO 4217 currency codes (and BTC, ETH): only these three capital letters are a currency.
#: Any other (ROE, GDP, EPS) is a label, kept as written, as any other unit ChartBook does not know.
_CURRENCY_CODES = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BOV BRL BSD BTN BWP
    BYN BZD CAD CDF CHE CHF CHW CLF CLP CNH CNY COP COU CRC CUC CUP CVE CZK DJF DKK DOP DZD EGP ERN
    ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HRK HTG HUF IDR ILS INR IQD IRR ISK JMD
    JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP
    MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON
    RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SLL SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP
    TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF XAG XAU XBA XBB XBC XBD
    XCD XCG XDR XOF XPD XPF XPT XSU XUA YER ZAR ZMW ZWG ZWL
    BTC ETH
    """.split()
)

#: Allowed symbolic domain bounds.
VALID_BOUNDS = frozenset({"probability", "correlation", "nonnegative"})

#: Built-in numerator specifications: lowered key -> (canonical, dimension, num, den, display).
_BUILTIN_NUMERATORS: dict[str, tuple[str, str, int, int, str]] = {
    # Ratio / rate
    "decimal": ("decimal", "ratio", 1, 1, "decimal"),
    "ratio": ("decimal", "ratio", 1, 1, "decimal"),
    "pct": ("pct", "ratio", 1, 100, "%"),
    "%": ("pct", "ratio", 1, 100, "%"),
    "percent": ("pct", "ratio", 1, 100, "%"),
    "percentage": ("pct", "ratio", 1, 100, "%"),
    "pp": ("pp", "ratio", 1, 100, "pp"),
    "percentage point": ("pp", "ratio", 1, 100, "pp"),
    "percentage points": ("pp", "ratio", 1, 100, "pp"),
    "bps": ("bps", "ratio", 1, 10_000, "bps"),
    "bp": ("bps", "ratio", 1, 10_000, "bps"),
    "basis point": ("bps", "ratio", 1, 10_000, "bps"),
    "basis points": ("bps", "ratio", 1, 10_000, "bps"),
    # Count
    "count": ("count", "count", 1, 1, "count"),
    "1": ("count", "count", 1, 1, "count"),
    # Energy
    "wh": ("Wh", "energy", 1, 1, "Wh"),
    "kwh": ("kWh", "energy", 10**3, 1, "kWh"),
    "mwh": ("MWh", "energy", 10**6, 1, "MWh"),
    "gwh": ("GWh", "energy", 10**9, 1, "GWh"),
    "twh": ("TWh", "energy", 10**12, 1, "TWh"),
    # Oil / gas volume
    "bbl": ("bbl", "oil_volume", 1, 1, "bbl"),
    "kbbl": ("bbl:k", "oil_volume", 10**3, 1, "bbl:k"),
    "mmbbl": ("bbl:M", "oil_volume", 10**6, 1, "bbl:M"),
    # Exact duration
    "sec": ("sec", "duration", 1, 1, "sec"),
    "s": ("sec", "duration", 1, 1, "sec"),
    "second": ("sec", "duration", 1, 1, "sec"),
    "seconds": ("sec", "duration", 1, 1, "sec"),
    "min": ("min", "duration", 60, 1, "min"),
    "minute": ("min", "duration", 60, 1, "min"),
    "minutes": ("min", "duration", 60, 1, "min"),
    "hr": ("hr", "duration", 3600, 1, "hr"),
    "h": ("hr", "duration", 3600, 1, "hr"),
    "hour": ("hr", "duration", 3600, 1, "hr"),
    "hours": ("hr", "duration", 3600, 1, "hr"),
    "day": ("day", "duration", 86_400, 1, "day"),
    "d": ("day", "duration", 86_400, 1, "day"),
    "days": ("day", "duration", 86_400, 1, "day"),
    "wk": ("wk", "duration", 604_800, 1, "wk"),
    "week": ("wk", "duration", 604_800, 1, "wk"),
    "weeks": ("wk", "duration", 604_800, 1, "wk"),
    # Calendar duration (distinct dimension — never silently converts to days)
    "mo": ("mo", "duration_calendar", 1, 1, "mo"),
    "month": ("mo", "duration_calendar", 1, 1, "mo"),
    "months": ("mo", "duration_calendar", 1, 1, "mo"),
    "qtr": ("qtr", "duration_calendar", 3, 1, "qtr"),
    "quarter": ("qtr", "duration_calendar", 3, 1, "qtr"),
    "quarters": ("qtr", "duration_calendar", 3, 1, "qtr"),
    "yr": ("yr", "duration_calendar", 12, 1, "yr"),
    "year": ("yr", "duration_calendar", 12, 1, "yr"),
    "years": ("yr", "duration_calendar", 12, 1, "yr"),
    # Statistics
    "stat": ("stat", "stat", 1, 1, "stat"),
    "t_stat": ("stat", "stat", 1, 1, "stat"),
    "z_stat": ("stat", "stat", 1, 1, "stat"),
    "f_stat": ("stat", "stat", 1, 1, "stat"),
}

_CURRENCY_SYMBOL_MAP: dict[str, str] = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
}

_PROSE_SCALE_MAP: dict[str, str] = {
    "k": "k",
    "K": "k",
    "M": "M",
    "B": "B",
    "T": "T",
}

_MONTH_NAMES: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


class UnitError(ValueError):
    """Raised when a unit declaration, conversion, or bound check fails."""


@dataclass(frozen=True)
class UnitSpec:
    """Canonical parsed representation of a dimensional unit."""

    canonical: str
    dimension: str
    scale_num: int = 1
    scale_den: int = 1
    currency: Optional[str] = None
    period: Optional[str] = None
    display: str = ""
    custom: bool = False

    @property
    def scale(self) -> Fraction:
        return Fraction(self.scale_num, self.scale_den)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to strict JSON-safe dict for ``index.json``."""
        return {
            "canonical": self.canonical,
            "dimension": self.dimension,
            "scale_num": self.scale_num,
            "scale_den": self.scale_den,
            "currency": self.currency,
            "period": self.period,
            "display": self.display,
            "custom": self.custom,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "UnitSpec":
        return cls(
            canonical=str(data["canonical"]),
            dimension=str(data["dimension"]),
            scale_num=int(data.get("scale_num", 1)),
            scale_den=int(data.get("scale_den", 1)),
            currency=data.get("currency"),
            period=data.get("period"),
            display=str(data.get("display", data["canonical"])),
            custom=bool(data.get("custom", False)),
        )


def _parse_numerator(raw: str) -> Optional[tuple[str, str, int, int, Optional[str], str]]:
    """Parse the numerator portion of a unit string into canonical parts, or None for custom."""
    stripped = raw.strip()
    if not stripped:
        raise UnitError("Unit string cannot be empty.")

    # Refuse bare Mbbl explicitly (Roman M = 10^3 in oil vs SI M = 10^6)
    if stripped.lower() == "mbbl":
        raise UnitError(
            "Unit 'Mbbl' is ambiguous (1,000 barrels in oil/gas convention vs. 1,000,000 in SI). "
            "Use 'bbl:k' for thousands of barrels or 'bbl:M' (or 'MMbbl') for millions."
        )

    lowered = re.sub(r"\s+", " ", stripped).lower()
    if stripped == "mWh":
        return None  # a milliwatt-hour, not the megawatt-hour of "MWh" or "mwh": kept as a label
    if lowered in _BUILTIN_NUMERATORS:
        canon, dim, num, den, display = _BUILTIN_NUMERATORS[lowered]
        return canon, dim, num, den, None, display

    # Scaled forms: count:k, count:M, count:B; bbl:k, bbl:M, bbl:B; <ISO>:k|M|B|T
    if ":" in stripped:
        base, suffix = stripped.split(":", 1)
        base = base.strip()
        suffix = suffix.strip()
        if suffix not in _SCALE_SUFFIXES:
            return None
        mult = _SCALE_SUFFIXES[suffix]
        if base.lower() == "count" and suffix in ("k", "M", "B"):
            return f"count:{suffix}", "count", mult, 1, None, f"count:{suffix}"
        if base.lower() == "bbl" and suffix in ("k", "M", "B"):
            return f"bbl:{suffix}", "oil_volume", mult, 1, None, f"bbl:{suffix}"
        if base in _CURRENCY_CODES:
            return f"{base}:{suffix}", f"currency:{base}", mult, 1, base, f"{base}:{suffix}"
        return None

    # Unscaled 3-letter uppercase ISO currency code (USD, EUR, GBP, JPY, CAD, ...)
    if stripped in _CURRENCY_CODES:
        return stripped, f"currency:{stripped}", 1, 1, stripped, stripped

    return None


#: Words for a period that are not ones ChartBook reads, and a period mistyped often
_NEAR_PERIODS = frozenset({"m", "mon", "mnth", "mnths", "annum", "annual", "annually", "yearly", "monthly",
                           "quarterly", "weekly", "daily", "hourly", "yrs", "hrs", "mins", "secs", "wks", "qtrs"})


def _looks_like_a_period(text: str) -> bool:
    """Whether the right side of a unit reads like a time period mistyped (``mnth``, ``annum``), not a label (``USD``, ``bbl``)."""
    import difflib

    word = text.strip().lower()
    return word in _NEAR_PERIODS or bool(difflib.get_close_matches(word, [a for a in _PERIOD_ALIASES if len(a) > 2], n=1, cutoff=0.75))


def parse_unit(text: str) -> UnitSpec:
    """Parse a unit string into a canonical :class:`UnitSpec`.

    Built-in dimensional families parse into exact rational :class:`UnitSpec`
    objects. Free-text strings that do not match a built-in family become
    custom display-only units (``custom=True``).

    A built-in numerator over a time period (``pct/mo``) is a rate; over
    anything else (``GBP/USD``, ``USD/bbl``) the whole is a custom label.

    :raises UnitError: On empty input or ambiguous ``Mbbl``.
    """
    if not isinstance(text, str):
        raise UnitError(f"Unit must be a string, not {type(text).__name__}.")
    raw = text.strip()
    if not raw:
        raise UnitError("Unit string cannot be empty.")

    # Split optional single /period denominator only when there is one slash
    # and the left side is a built-in numerator (so custom labels like
    # "Billions of Dollars / Percent" degrade cleanly to custom display-only).
    if "/" in raw:
        parts = raw.split("/")
        if len(parts) == 2:
            left, right = parts[0].strip(), parts[1].strip()
            num_parsed = _parse_numerator(left)
            # Per a time period only: "GBP/USD", "USD/bbl" are labels, as any unit ChartBook
            # does not convert is, and as they were before units were read
            if num_parsed is not None and right.lower() not in _PERIOD_ALIASES and _looks_like_a_period(right):
                import warnings

                warnings.warn(
                    f"Unit {raw!r}: {right!r} is not a time period ChartBook knows ({', '.join(PERIODS)}), "
                    f"so the unit is kept as a label and nothing converts it. If you meant a rate, write "
                    f"one of those, as in {left}/mo.",
                    UserWarning,
                    stacklevel=2,
                )
            if num_parsed is not None and right.lower() in _PERIOD_ALIASES:
                period = _PERIOD_ALIASES[right.lower()]
                canon, dim, num, den, currency, display = num_parsed
                return UnitSpec(
                    canonical=f"{canon}/{period}",
                    dimension=dim,
                    scale_num=num,
                    scale_den=den,
                    currency=currency,
                    period=period,
                    display=f"{display}/{period}",
                    custom=False,
                )
        # Multi-slash or custom numerator -> custom display-only unit
        return UnitSpec(
            canonical=raw,
            dimension=f"custom:{raw.lower()}",
            scale_num=1,
            scale_den=1,
            currency=None,
            period=None,
            display=raw,
            custom=True,
        )

    num_parsed = _parse_numerator(raw)
    if num_parsed is not None:
        canon, dim, num, den, currency, display = num_parsed
        return UnitSpec(
            canonical=canon,
            dimension=dim,
            scale_num=num,
            scale_den=den,
            currency=currency,
            period=None,
            display=display,
            custom=False,
        )

    return UnitSpec(
        canonical=raw,
        dimension=f"custom:{raw.lower()}",
        scale_num=1,
        scale_den=1,
        currency=None,
        period=None,
        display=raw,
        custom=True,
    )


#: A written number's power of ten stays within this many places either way: 1e400 or 1e-999999999 is
#: refused, since an exact fraction of it is huge (or slow to build) and no real value needs it.
MAX_DECIMAL_EXPONENT = 100


def _decimal_to_fraction(dec: Decimal, shown: Any) -> Fraction:
    """An exact fraction of a finite *dec*, refused past :data:`MAX_DECIMAL_EXPONENT`."""
    if not dec.is_finite():
        raise UnitError(f"Non-finite numeric value: {shown!r}")
    if dec and abs(dec.adjusted()) > MAX_DECIMAL_EXPONENT:
        raise UnitError(
            f"The number {shown!r} is too large or too small: its power of ten is past "
            f"{MAX_DECIMAL_EXPONENT} either way."
        )
    return Fraction(dec)


def _display_number(value: Fraction) -> str:
    """*value* to 6 significant digits, as '%.6g' writes it; never raises for a value past a float's range."""
    try:
        return f"{float(value):.6g}"
    except OverflowError:
        from decimal import localcontext

        with localcontext() as ctx:
            ctx.prec = 12
            return f"{Decimal(value.numerator) / Decimal(value.denominator):.6g}"


def as_stored(value: Any) -> str:
    """A stored value as a message shows it: a float in its shortest honest form, anything else as it is.

    A value that a script computed can carry the noise of binary
    arithmetic: ``0.1 + 0.2`` is stored as ``0.30000000000000004``, and
    ``3.5746000000000007`` is 3.5746. A message shows ``0.3`` and
    ``3.5746``: the float rounded to 12 significant digits, where that
    changes it by less than one part in ten million million. Real digits
    are never dropped: a float that fifteen digits or fewer write exactly
    (``1.00000000000001``) is shown whole, and so is one whose digits
    past the twelfth are no noise (``0.3333333333333333``). Each number of
    a vector is shown so.
    """
    return str(_without_noise(value))


def _without_noise(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _without_noise(one) for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return [_without_noise(one) for one in value]
    if not isinstance(value, float) or not math.isfinite(value):
        return value
    digits = repr(abs(value)).partition("e")[0].replace(".", "").lstrip("0")
    short = float(f"{value:.12g}")
    return short if len(digits) > 15 and abs(value - short) <= abs(value) * 1e-13 else value


def _to_fraction(value: Union[int, float, Decimal, Fraction, str]) -> Fraction:
    """Convert any finite numeric value to an exact :class:`Fraction`.

    Floats always convert via ``Decimal(str(x))`` so binary representation noise
    like ``0.14500000000000002`` never corrupts rounding ties.
    """
    if isinstance(value, bool):
        raise UnitError("Boolean values are not numeric.")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value, 1)
    if isinstance(value, Decimal):
        return _decimal_to_fraction(value, value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise UnitError(f"Non-finite numeric value: {value}")
        return Fraction(Decimal(str(value)))
    if isinstance(value, str):
        try:
            dec = Decimal(value.strip())
        except InvalidOperation as error:
            raise UnitError(f"Cannot parse numeric value {value!r}.") from error
        return _decimal_to_fraction(dec, value)
    raise UnitError(f"Expected numeric value, got {type(value).__name__}.")


def convert(
    value: Union[int, float, Decimal, Fraction],
    from_unit: Union[str, UnitSpec],
    to_unit: Union[str, UnitSpec],
    *,
    allow_strip_period: bool = False,
) -> Fraction:
    """Convert *value* from *from_unit* to *to_unit* using exact rational arithmetic.

    :param allow_strip_period: When True (used ONLY for bare numerator display in
        prose brackets, e.g. ``[-0.34%](#alpha)`` against stored ``pct/mo``), a
        target unit with ``period=None`` is permitted to match the numerator
        dimension of a per-period stored unit. Explicit ``?as=`` and Python
        ``.as_unit()`` always keep ``allow_strip_period=False``.
    :raises UnitError: On incompatible dimensions, currencies, periods, or custom units.
    """
    src = parse_unit(from_unit) if isinstance(from_unit, str) else from_unit
    dst = parse_unit(to_unit) if isinstance(to_unit, str) else to_unit

    if src.custom or dst.custom:
        if src.custom and dst.custom and src.canonical == dst.canonical:
            return _to_fraction(value)
        if src.canonical.lower() == dst.canonical.lower():
            raise UnitError(
                f"{src.canonical!r} and {dst.canonical!r} differ in their capitals, which can be two units (MW and mW), "
                f"so nothing converts between them. If they are one, write both the same way."
            )
        if not src.custom:
            colon = " (a scaled currency is written with a colon, e.g. 'USD:B')" if "_" in dst.canonical else ""
            raise UnitError(
                f"Cannot convert {src.canonical!r} to {dst.canonical!r}: {dst.canonical!r} is not a unit "
                f"chartbook knows, so it is display-only and nothing converts to it{colon}."
            )
        raise UnitError(
            f"Cannot convert custom display-only unit {src.canonical!r} to {dst.canonical!r}."
        )

    if src.dimension != dst.dimension:
        raise UnitError(
            f"Dimension mismatch: cannot convert {src.canonical!r} ({src.dimension}) "
            f"to {dst.canonical!r} ({dst.dimension})."
        )

    if src.period != dst.period:
        if allow_strip_period and src.period is not None and dst.period is None:
            pass
        else:
            raise UnitError(
                f"Period mismatch: cannot convert {src.canonical!r} to {dst.canonical!r}. "
                f"ChartBook refuses silent time-period compounding; compute the target-period "
                f"series explicitly in your script."
            )

    return _to_fraction(value) * src.scale / dst.scale


def validate_bounds_spec(
    unit: Optional[Union[str, UnitSpec]],
    bounds: Optional[str] = None,
    range_spec: Optional[dict[str, Any]] = None,
    *,
    where: str = "",
) -> None:
    """Validate manifest-time ``bounds`` and ``range`` declarations and unit compatibility."""
    prefix = f"{where}: " if where else ""
    spec = parse_unit(unit) if isinstance(unit, str) else unit

    if bounds is not None:
        if not isinstance(bounds, str) or bounds not in VALID_BOUNDS:
            raise UnitError(
                f"{prefix}unknown bounds {bounds!r}; expected one of: {', '.join(sorted(VALID_BOUNDS))}."
            )
        if bounds in ("probability", "correlation") and spec is not None and not spec.custom and spec.dimension != "ratio":
            raise UnitError(
                f"{prefix}bounds = {bounds!r} requires a dimensionless ratio unit (decimal/pct/bps) "
                f"or untyped value, not {spec.canonical!r} ({spec.dimension})."
            )

    if range_spec is not None:
        if not isinstance(range_spec, dict):
            raise UnitError(
                f"{prefix}range must be an inline table with 'min' and/or 'max', "
                f"e.g. range = {{ min = 0, max = 100 }}."
            )
        unknown = set(range_spec) - {"min", "max"}
        if unknown:
            raise UnitError(
                f"{prefix}range has unknown {'key' if len(unknown) == 1 else 'keys'} {', '.join(sorted(unknown))}; "
                f"allowed keys are 'min' and 'max'."
            )
        if not range_spec:
            raise UnitError(f"{prefix}range must specify at least one of 'min' or 'max'.")
        parsed: dict[str, Fraction] = {}
        for k in ("min", "max"):
            if k in range_spec:
                v = range_spec[k]
                if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
                    raise UnitError(f"{prefix}range.{k} must be a finite number, not {v!r}.")
                if isinstance(v, float) and not math.isfinite(v):
                    raise UnitError(
                        f"{prefix}range.{k} must be a finite number (omit the key for an open-ended bound)."
                    )
                if isinstance(v, Decimal) and not v.is_finite():
                    raise UnitError(
                        f"{prefix}range.{k} must be a finite number (omit the key for an open-ended bound)."
                    )
                parsed[k] = _to_fraction(v)
        if "min" in parsed and "max" in parsed and parsed["min"] > parsed["max"]:
            raise UnitError(
                f"{prefix}range.min ({range_spec['min']}) cannot exceed range.max ({range_spec['max']})."
            )


def check_bounds(
    value: Union[int, float, Decimal, Fraction],
    unit: Optional[Union[str, UnitSpec]] = None,
    *,
    bounds: Optional[str] = None,
    range_spec: Optional[dict[str, Any]] = None,
) -> Optional[str]:
    """Check a single numeric value against optional ``bounds`` and ``range_spec``.

    Returns an error description string on failure, or ``None`` if valid.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return f"value {value} is not finite (NaN/Inf fails bound check)"
    if isinstance(value, Decimal) and not value.is_finite():
        return f"value {value} is not finite (NaN/Inf fails bound check)"

    try:
        frac = _to_fraction(value)
    except (UnitError, TypeError, ValueError) as error:
        # A value that is no number ("n/a", a CSV's "nan") fails the bound; it never stops the check
        return f"value {value!r} is not a finite number, so it fails its bounds ({error})"
    spec = parse_unit(unit) if isinstance(unit, str) else unit

    if bounds is not None:
        if bounds == "nonnegative":
            if frac < 0:
                return f"value {as_stored(value)} violates bounds = 'nonnegative' (< 0)"
        elif bounds in ("probability", "correlation"):
            # Convert to base decimal ratio if a ratio unit is declared (e.g. pct -> [0, 100])
            base_val = frac * spec.scale if (spec is not None and spec.dimension == "ratio") else frac
            lo = Fraction(0) if bounds == "probability" else Fraction(-1)
            hi = Fraction(1)
            if base_val < lo or base_val > hi:
                unit_note = f" (stored as {as_stored(value)} {spec.canonical})" if spec is not None else ""
                return f"value {as_stored(value)}{unit_note} violates bounds = {bounds!r} (expected in [{lo}, {hi}])"

    if range_spec is not None:
        if "min" in range_spec and frac < _to_fraction(range_spec["min"]):
            return f"value {as_stored(value)} is below range.min ({range_spec['min']})"
        if "max" in range_spec and frac > _to_fraction(range_spec["max"]):
            return f"value {as_stored(value)} exceeds range.max ({range_spec['max']})"

    return None


# ---------------------------------------------------------------------------
# Prose number & date parsing + precision-aware comparison
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ParsedDate:
    """A date parsed from prose with its explicit granularity."""

    granularity: Literal["day", "month", "quarter", "year"]
    year: int
    month: Optional[int] = None
    day: Optional[int] = None
    quarter: Optional[int] = None


@dataclass(frozen=True)
class ParsedLabel:
    """Classification of a link label pointing at a claim ``#part``."""

    kind: Literal["prose", "numeric", "date", "mixed"]
    raw: str
    value: Optional[Decimal] = None
    decimals: Optional[int] = None
    unit: Optional[UnitSpec] = None
    approximate: bool = False
    parsed_date: Optional[ParsedDate] = None
    error: Optional[str] = None


@dataclass(frozen=True)
class MatchResult:
    """Result of comparing a prose label against a stored claim value."""

    ok: bool
    message: str = ""
    expected_display: Optional[str] = None
    #: What is worth saying of a match that holds, such as stars on a value whose p-value is past 0.10
    warnings: tuple[str, ...] = ()
    #: What is wrong, in a word, where it does not hold (:data:`FAULTS`)
    fault: Optional[str] = None
    #: The label with the stored value in place of what it wrote, in the same unit, places and markup:
    #: ``61 bps`` for a written ``79 bps``, ``March 31, 2026`` for ``December 31, 2025``. None where no
    #: number put in its place would be right (a way of writing that is not read, a unit that does not convert)
    expected_written: Optional[str] = None


#: What can be wrong with a cited value, in a word each
FAULTS = {
    "value": "the number is not the stored one, to the places written",
    "date": "the date is not the stored one",
    "sign": "a zero is written with a minus for a value that is positive",
    "text": "the text is not the stored text",
    "type": "a number is written for what is not one, or a date for what is no date",
    "unit": "the unit written does not convert from the stored one",
    "missing_unit": "the stored value has no unit, and the text needs one to be checked",
    "form": "the way the value is written is not one that is read",
    "query": "the ?tol=, ?as= or ?scale= of the link is not one that can be used there",
    "ref": "the reference is not one that names a value",
    "link": "the address is no link to a value, though it reads as one: nothing is checked",
    "key": "the claim has no such key, or the table no such row or column",
    "load": "the claim or the table could not be read",
    "unlisted": "the file that cites it is not in tex_files, no file there reads it in, and no file that is read has the same citation: nothing checks it",
}


#: One significance or note mark as tables write it: stars, plus, daggers, section and paragraph signs, #
_TEX_MARK = (
    r"(?:[*+†‡§¶#]|\\[#*]"
    r"|\\(?:ast|star|dagger|ddagger|dag|ddag|textdagger|textdaggerdbl|S|P|textsection|textparagraph)"
    r"(?![A-Za-z])(?:\s*\{\})?)"
)
#: What a regression table puts after a number: significance stars, daggers and a table note's mark.
#: ``^{...}`` is one only when it holds nothing else, so ``10^{-3}`` keeps its power.
_TEX_DECORATION_RE = re.compile(
    # \tnote{...} is a note's mark whatever it holds; \sym{...} and \textsuperscript{...} are one only when
    # they hold nothing, marks, or note letters (a, ab, b,c, A): 10\textsuperscript{3} is a power, never 10
    r"(?:\\tnote\s*\{[^{}]*\}"
    r"|\\(?:sym|textsuperscript)\s*\{(?:[\s$^]*(?:" + _TEX_MARK + r"[\s$^]*)+"
    r"|\s*[A-Za-z]{1,3}(?:\s*,\s*[A-Za-z]{1,3}){0,5}\s*|\s*)\}"
    r"|\$?\s*(?:\{\})?\^\s*\{?\s*(?:" + _TEX_MARK + r"\s*)+\}?\$?"
    r"|\\(?:ast|star|dagger|ddagger|dag|ddag|textdagger|textdaggerdbl|S|P|textsection|textparagraph)"
    r"(?![A-Za-z])(?:\s*\{\})?|\\#|§|¶"
    # a bare + is modelsummary's mark for p < 0.10, but only right after a number: 1e+ is no value
    r"|\*|†|‡|(?<=[\d.])\+|\$\s*\$|\{\s*\})\s*$"
)
#: The longest written value whose decorations are read: past it, the text is matched as it is
MAX_DECORATED = 200
_STARS_RE = re.compile(r"\*|\\ast|\\star|\\sym\s*\{\s*\*")


def strip_tex_decorations(raw: str) -> tuple[str, bool]:
    """*raw* with the significance stars, daggers and note marks after its number taken off, and whether stars were.

    Taken off one at a time from the end, as many as there are:
    ``-0.421\\sym{***}``, ``0.421$^{***}$``, ``0.421\\tnote{a}``, ``0.421**``.
    """
    s = raw.rstrip()
    stars = False
    if len(s) > MAX_DECORATED:
        return s, False  # no number written in a table is this long: read as it is
    for _ in range(32):
        m = _TEX_DECORATION_RE.search(s)
        if m is None or m.start() == 0:
            break
        stars = stars or bool(_STARS_RE.search(m.group(0)))
        s = s[: m.start()].rstrip()
    return s, stars


def _normalize_latex_value(raw: str) -> str:
    """Normalize common LaTeX numeric/unit escapes inside ``\\cbcheck{val}{ref}``."""
    s = raw.strip()
    # Math shifts are markup, wherever they are ($-5.02$\%, $14{,}200$); an escaped \$ is a dollar sign
    s = re.sub(r"(?<!\\)\$", "", s).strip()
    # Digit groups as LaTeX writes them: 14\,200 (a thin space), 14{,}200 (a comma in math)
    s = re.sub(r"(?<=\d)\\[,;:!](?=\d)", "", s)
    s = s.replace("{,}", ",")
    # siunitx's options are not the number: \num[round-precision=3]{0.421}
    s = re.sub(r"\\(num|tablenum)\s*\[[^\]]*\]", r"\\\1", s)
    # Unwrap formatting / unit wrappers like \mathbf{...}, \textbf{...}, \text{...}, \num{...}
    for _ in range(3):
        updated = re.sub(
            r"\\(?:text|mathrm|textrm|mathbf|textbf|mathit|textit|emph|num)\{([^{}]+)\}",
            r" \1 ",
            s,
        )
        if updated == s:
            break
        s = updated
    s = s.replace(r"\%", "%").replace(r"\$", "$").replace(r"\,", " ").replace("~", " ")
    s = re.sub(r"\\(?:approx|sim)\b", "~", s)
    s = s.replace("--", "-")
    # The braces siunitx's S columns read a cell's text in: {0.421}, {(0.083)}, {-}0.421
    s = re.sub(r"(?<!\\)[{}]", "", s)
    # A decimal written with no leading zero, as regression tables do: .421, -.421, (.083)
    s = re.sub(r"(?<![\d.])\.(?=\d)", "0.", s)
    return re.sub(r"\s+", " ", s).strip()


# Patterns for date recognition
_ISO_DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\Z")
_ISO_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})\Z")
_YEAR_RE = re.compile(r"^((?:19|20)\d{2})\Z")
_QUARTER_A_RE = re.compile(r"^(\d{4})\s*[- ]?Q([1-4])\Z", re.IGNORECASE)
_QUARTER_B_RE = re.compile(r"^Q([1-4])\s+(\d{4})\Z", re.IGNORECASE)
_NAMED_MDY_RE = re.compile(r"^([A-Za-z]+)\.?\s+(\d{1,2}),\s*(\d{4})\Z")
_NAMED_DMY_RE = re.compile(r"^(\d{1,2})\s+([A-Za-z]+)\.?,?\s+(\d{4})\Z")
_NAMED_MY_RE = re.compile(r"^([A-Za-z]+)\.?\s+(\d{4})\Z")
_SLASH_DATE_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}\Z")


def _try_parse_date(s: str) -> tuple[Optional[ParsedDate], Optional[str]]:
    """Attempt to parse a date label; returns ``(ParsedDate, error_msg)``."""
    if _SLASH_DATE_RE.match(s):
        return None, (
            f"Ambiguous slash date {s!r} is refused (month/day vs. day/month). "
            f"Use ISO format (e.g. '2026-04-05') or a named month ('April 5, 2026')."
        )

    m = _ISO_DAY_RE.match(s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            date(y, mo, d)
        except ValueError:
            return None, f"Invalid calendar date {s!r}."
        return ParsedDate("day", y, mo, d), None

    m = _ISO_MONTH_RE.match(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return ParsedDate("month", y, mo), None
        return None, f"Invalid month in date {s!r}."

    m = _QUARTER_A_RE.match(s)
    if m:
        return ParsedDate("quarter", int(m.group(1)), quarter=int(m.group(2))), None

    m = _QUARTER_B_RE.match(s)
    if m:
        return ParsedDate("quarter", int(m.group(2)), quarter=int(m.group(1))), None

    m = _NAMED_MDY_RE.match(s)
    if m and m.group(1).lower() in _MONTH_NAMES:
        mo = _MONTH_NAMES[m.group(1).lower()]
        d, y = int(m.group(2)), int(m.group(3))
        try:
            date(y, mo, d)
        except ValueError:
            return None, f"Invalid calendar date {s!r}."
        return ParsedDate("day", y, mo, d), None

    m = _NAMED_DMY_RE.match(s)
    if m and m.group(2).lower() in _MONTH_NAMES:
        mo = _MONTH_NAMES[m.group(2).lower()]
        d, y = int(m.group(1)), int(m.group(3))
        try:
            date(y, mo, d)
        except ValueError:
            return None, f"Invalid calendar date {s!r}."
        return ParsedDate("day", y, mo, d), None

    m = _NAMED_MY_RE.match(s)
    if m and m.group(1).lower() in _MONTH_NAMES:
        mo = _MONTH_NAMES[m.group(1).lower()]
        return ParsedDate("month", int(m.group(2)), mo), None

    return None, None


# Numeric literal pattern with optional approximate marker, sign, currency, number, scale/unit
# Linear: a digit, then anything up to the closing parenthesis. (Written as ``\d[\d,]*(?:\.\d+)?\s*[^)]*``
# it matched the same texts, and backtracked over each digit run twice: a written ``(111...`` of 500 KB took minutes.)
_ACCOUNTING_PARENS_RE = re.compile(r"^\(\s*(?:[+\-−$€£¥]\s*)?\d[^)]*\)\Z")
#: The longest label with a digit in it read as a value: a longer one is never a number someone wrote, and is refused unread
MAX_VALUE_CHARS = 256
_NUMERIC_LABEL_RE = re.compile(
    r"^(?P<approx>[~≈]\s*)?"
    r"(?:(?P<sign1>[+\-−])\s*)?"
    r"(?P<curr>[$€£¥])?"
    r"(?:(?P<sign2>[+\-−])\s*)?"
    # A thousands group never starts with 0: 0,500 is a European decimal, refused (below), never 500
    r"(?P<num>(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    r"(?P<tail>.*)\Z"
)


def parse_prose_value(label: str, *, latex: bool = False) -> ParsedLabel:
    """Classify and parse a prose link label targeting a claim ``#part``.

    Returns one of four kinds:
    - ``"prose"``: pure words with no digits (existence-only link)
    - ``"date"``: date literal with granularity
    - ``"numeric"``: numeric literal with written decimal precision and optional unit
    - ``"mixed"``: digits mixed with prose words, accounting parentheses, ambiguous
      currency/dates, etc. — always treated as a validation error.
    """
    if len(label) > MAX_VALUE_CHARS and any(ch.isdigit() for ch in label):  # long words with no digit stay prose
        return ParsedLabel(
            kind="mixed", raw=label[:MAX_VALUE_CHARS] + "…",
            error=f"The written value is {len(label)} characters long, more than the {MAX_VALUE_CHARS} a number may be.",
        )
    text = _normalize_latex_value(label) if latex else label.strip()
    if not text:
        return ParsedLabel(kind="mixed", raw=label, error="Empty link label.")

    # Pure prose: no digit, nor a number in one character, as ½ is. The ² of R² is no number
    if not any(ch.isdigit() or unicodedata.category(ch) == "No" for ch in re.sub(r"(?<=[^\W\d_])[\u00b2\u00b3\u00b9]", "", text)):
        return ParsedLabel(kind="prose", raw=label)

    # Refuse accounting parentheses explicitly so [(0.14%)](#alpha/se) is never silently negated
    if _ACCOUNTING_PARENS_RE.match(text):
        return ParsedLabel(
            kind="mixed",
            raw=label,
            error=(
                f"Accounting parentheses in {label!r} are refused (parentheses are ambiguous "
                f"between negative values and standard errors). Use a minus sign like '-$1.2B' "
                f"or place parentheses outside the link brackets: '([0.14%](#alpha/se))'."
            ),
        )

    # Check date formats (before numeric so 2026-10-30, October 2026, Q4 2026 parse as dates)
    parsed_date, date_err = _try_parse_date(text)
    if date_err:
        return ParsedLabel(kind="mixed", raw=label, error=date_err)
    if parsed_date is not None:
        return ParsedLabel(kind="date", raw=label, parsed_date=parsed_date)

    # Numeric literal
    m = _NUMERIC_LABEL_RE.match(text)
    if not m:
        return ParsedLabel(
            kind="mixed",
            raw=label,
            error=(
                f"Mixed digits and prose in link label {label!r}. Put only the number inside "
                f"brackets (e.g. 'rose [0.83 pp](...)') or use pure prose with no digits."
            ),
        )

    if re.match(r",\d", m.group("tail")):
        return ParsedLabel(
            kind="mixed",
            raw=label,
            error=(
                f"{label!r} is not a number ChartBook reads: digits grouped by commas start with 1 to 3 digits, "
                f"never 0, then groups of 3 (14,200), and a comma is never a decimal point. Write it with a "
                f"decimal point ('0.500') or with no comma."
            ),
        )

    approx = bool(m.group("approx"))
    sign1, sign2 = m.group("sign1"), m.group("sign2")
    if sign1 and sign2:
        return ParsedLabel(kind="mixed", raw=label, error=f"Duplicate sign in {label!r}.")
    sign = sign1 or sign2 or ""
    if sign == "−":
        sign = "-"

    curr_sym = m.group("curr")
    if curr_sym == "¥":
        return ParsedLabel(
            kind="mixed",
            raw=label,
            error="Currency symbol '¥' is ambiguous between JPY and CNY. Write 'JPY' or 'CNY' explicitly.",
        )

    num_str = m.group("num").replace(",", "")
    dec_part = num_str.split(".", 1)[1] if "." in num_str else ""
    decimals = len(dec_part)
    val = Decimal(f"{sign}{num_str}")

    tail = m.group("tail").strip()
    unit_spec: Optional[UnitSpec] = None

    if curr_sym:
        iso = _CURRENCY_SYMBOL_MAP[curr_sym]
        if not tail:
            unit_spec = parse_unit(iso)
        else:
            # Allow scale suffix ($14.25B) and optional /period ($14.25B/yr)
            scale_part, slash, period_part = tail.partition("/")
            scale_part = scale_part.strip()
            period_part = period_part.strip()
            unit_str = None
            if scale_part in _PROSE_SCALE_MAP:
                unit_str = f"{iso}:{_PROSE_SCALE_MAP[scale_part]}"
                if slash:
                    unit_str = f"{unit_str}/{period_part}"
            elif not scale_part and slash:
                unit_str = f"{iso}/{period_part}"
            if unit_str is not None:
                try:
                    unit_spec = parse_unit(unit_str)
                except UnitError as err:
                    return ParsedLabel(kind="mixed", raw=label, error=str(err))
                # $1.2/1.5 or $0.5B/q3 is not a unit ChartBook knows: never read it as a display-only one
                if unit_spec.custom:
                    return ParsedLabel(
                        kind="mixed",
                        raw=label,
                        error=(
                            f"{period_part!r} after the slash in link label {label!r} is not a period ChartBook "
                            f"knows (such as yr, qtr or mo). Put extra words outside the link brackets."
                        ),
                    )
            else:
                scale = next((s for s, spelled in _WORDS_OF_A_SCALE.items() if re.fullmatch(spelled, tail)), None)
                if scale is not None:
                    # "$8.1 billion" is how a report writes money: both ways that pass are said, the one that keeps its words too
                    said = f"{_in_quotes(label)} has a word in the link."
                    if label.strip().endswith(tail):  # and not in a group of LaTeX's, as in \textbf{\$8.1 billion}
                        said += f" Write the scale as a letter: {_in_quotes(label.strip()[:-len(tail)].rstrip() + scale)}."
                    if not sign:  # a minus belongs in the link, with its currency sign after it
                        number, query = m.group("num"), f"...?as={iso}:{scale}"
                        outside = f"\\cbcheck{{{number}}}{{{query}}}" if latex else f"[{number}]({query})"
                        said += f" To keep the word, put it and the sign outside: {chr(92) if latex and curr_sym == '$' else ''}{curr_sym}{outside} {tail}."
                    return ParsedLabel(kind="mixed", raw=label, error=said)
                return ParsedLabel(
                    kind="mixed",
                    raw=label,
                    error=(
                        f"Mixed digits and trailing text {tail!r} in link label {label!r}. "
                        f"Put extra words outside the link brackets."
                    ),
                )
    elif tail:
        if tail.startswith("/"):
            return ParsedLabel(
                kind="mixed", raw=label,
                error=f"{label!r} is no one number: write a fraction as its decimal ('0.5'), and a period after its unit ('0.34 pct/mo').",
            )
        # Must parse as a known built-in unit (not arbitrary prose words!)
        try:
            candidate = parse_unit(tail)
        except UnitError as err:
            return ParsedLabel(kind="mixed", raw=label, error=str(err))
        if candidate.custom or tail.partition("/")[0].strip() == "1":  # '5 1' is a stray digit, never a count
            return ParsedLabel(
                kind="mixed",
                raw=label,
                error=(
                    f"Unrecognized unit or extra prose {tail!r} inside numeric link {label!r}. "
                    f"Keep extra words outside link brackets (e.g. '[0.83](#key) points' or "
                    f"'[0.83 pp](#key)')."
                ),
            )
        unit_spec = candidate

    return ParsedLabel(
        kind="numeric",
        raw=label,
        value=val,
        decimals=decimals,
        unit=unit_spec,
        approximate=approx,
    )


def held_to_the_value(parsed: ParsedLabel) -> bool:
    """Whether a link's text is held to the stored value it names: every text but words alone.

    A number or a date is compared with the stored one; a text of digits
    and letters (``AR(1)``, a CUSIP) must be the stored text itself.
    """
    return parsed.kind != "prose"


def _coerce_stored_date(stored: Any) -> Optional[date]:
    """Coerce a stored TOML date, datetime, or ISO date string into a :class:`datetime.date`."""
    if isinstance(stored, datetime):
        return stored.date()
    if isinstance(stored, date):
        return stored
    if isinstance(stored, str):
        s = stored.strip()
        m = _ISO_DAY_RE.match(s)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                return None
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def _coerce_stored_year_month(stored: Any) -> Optional[tuple[int, int]]:
    """Support stored YYYY-MM strings like ``'2024-07'``."""
    if isinstance(stored, str):
        m = _ISO_MONTH_RE.match(stored.strip())
        if m:
            y, mo = int(m.group(1)), int(m.group(2))
            if 1 <= mo <= 12:
                return (y, mo)
    return None


def _fraction_to_decimal_quantized(value: Fraction, decimals: int, rounding: str) -> Decimal:
    """Round an exact :class:`Fraction` to *decimals* places using *rounding* (exact, no float drift).

    A negative value that rounds to zero is 0.0, with no minus: that is how it is offered to be written.
    """
    scale = 10**decimals
    scaled = value * scale
    # Exact integer division + remainder against scaled = q + r/d (0 <= r < d)
    num, den = scaled.numerator, scaled.denominator
    neg = num < 0
    anum = -num if neg else num
    q, r = divmod(anum, den)
    twice_r = 2 * r
    if twice_r > den:
        q += 1
    elif twice_r == den:
        if rounding == ROUND_HALF_UP:
            q += 1
        elif rounding == ROUND_HALF_EVEN:
            if q % 2 == 1:
                q += 1
    return Decimal(-q if neg else q).scaleb(-decimals)  # an int has no -0, so a zero comes without a minus


def _zero_with_sign(label: str, *, negative: bool, latex: bool) -> str:
    """The written zero *label* with its sign put right, its unit and currency kept: '-0.00%', '-$0.00', '0.0 pp'."""
    text = label.strip()
    digit = next((i for i, ch in enumerate(text) if ch.isdigit()), len(text))
    head, rest = text[:digit], text[digit:]
    while (sign := re.search(r"[+\-−]+", head)) is not None:
        head, _ = _without(head, sign.start(), sign.end(), latex=latex)
    if not negative:
        return head + rest
    # The minus goes right before the number, or before a currency sign there: about -0.0, (-0.00), -$0.00;
    # in LaTeX a bare $ is the math shift, so the minus goes inside it: $-0.00$\%, but -\$0.00
    currency = re.search(r"(?:\\\$|[€£¥])\s*$" if latex else r"[$€£¥]\s*$", head)
    cut = currency.start() if currency else len(head)
    return f"{head[:cut]}-{head[cut:]}{rest}"


def _without(text: str, start: int, end: int, *, latex: bool) -> tuple[str, int]:
    """*text* without what is from *start* to *end*, and where that was. In LaTeX the marks round it go too where they then hold nothing: a ``$-$`` leaves no ``$$``, which begins a display."""
    while latex and start and text[start - 1] + text[end: end + 1] in ("$$", "{}"):
        # Not the \$ of dollars, nor the braces of a command's argument
        if start > 1 and (text[start - 2] == "\\" or text[start - 1] == "{" and (text[start - 2].isalpha() or text[start - 2] in "]}")):
            break
        start, end = start - 1, end + 1
    return text[:start] + text[end:], start


def _text_written(label: str, *, latex: bool) -> str:
    """A label as the text a reader sees, with one space between words; in LaTeX ``S\\&P~500`` is ``S&P 500``."""
    text = re.sub(r"\\([&%$#_{}])", r"\1", label.replace("~", " ")) if latex else label
    return " ".join(text.split())


def _in_markdown(text: str) -> Optional[str]:
    """What to type in a link's label for a reader to see *text*: ``AR(2)\\*x\\*``, whose stars would else make the x italic. None where nothing does."""
    from chartbook.crosslinks import text_shown  # which reads numbers with this module

    if text_shown(text) == text and not re.search(r"[<\[\]]", text):
        return text
    typed = re.sub(r"([\\`*_<>&\[\]])", r"\\\1", text)
    return typed if text_shown(typed) == text else None


def _in_quotes(text: str) -> str:
    """A text as a message quotes it: on one line, as it is typed. One that a terminal would not print as it is (an escape) is written out."""
    text = " ".join(text.split())
    return f"'{text}'" if text.isprintable() else repr(text)


def _said_plainly(value: Any) -> str:
    """A stored value as a sentence names it: ``2026-03-31``, ``true``, ``4.37``, ``'AR(1)'``."""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, date):
        return value.isoformat()
    return _in_quotes(value) if isinstance(value, str) else as_stored(value)


_UNIT_IN_WORDS = {"pct": "percent", "pp": "percentage points", "bps": "basis points"}
_SCALE_IN_WORDS = {"k": "thousands", "M": "millions", "B": "billions", "T": "trillions"}


def _give_it_a_unit(value: Any, unit: UnitSpec, kept_in: Optional[tuple[str, str]]) -> str:
    """What to write beside a stored *value* that has no unit, for a text that writes it in *unit*: which one is the author's to say, so each that it may be in.

    Of an entry that holds more than the number (its ``se``, the other values
    of a vector), only what to add: a line that left the rest out would lose it.
    One of another pipeline (*kept_in* is ``("pipeline", its ID)``) is not this author's to change.
    """
    if kept_in is not None and kept_in[0] == "pipeline":
        return f"Write {_said_plainly(value)}, or have {kept_in[1]} store it with a unit."
    numerator, slash, period = unit.canonical.partition("/")
    name, _, scale = numerator.partition(":")
    ways = [("it is a share", "decimal")] if unit.dimension == "ratio" else []
    if scale:
        ways.append(("it is a plain count" if name == "count" else f"it is in {name}", name))
    if numerator != "decimal":
        in_words = f"{_SCALE_IN_WORDS[scale]}{'' if name == 'count' else f' of {name}'}" if scale else _UNIT_IN_WORDS.get(name, name)
        ways.append((f"it is in {in_words}", numerator))
    if abs(value) > 1 if unit.dimension == "ratio" else abs(value) < 1000:
        ways.reverse()  # the likelier first: 14.32 is no share, and 4.2 is no amount in dollars where the text says billions
    said = []
    for number, (when, its) in enumerate(ways):
        line = f'unit = "{its}{slash}{period}"'
        kind, held_by = kept_in or ("", "")
        if kind == "column":
            line = f'"{its}{slash}{period}"'
            line = f"give its column one: units = {{ {held_by} = {line} }}" if number == 0 else line
        elif number == 0:
            line = f"add {line} to {held_by}, beside its {kind}" if kind else f"store it with one: {{ value = {_said_plainly(value)}, {line} }}"
        said.append(f"If {when}, {line}." if number == 0 and len(ways) > 1 else f"{line[:1].upper()}{line[1:]}." if number == 0 else f"If {when}: {line}.")
    return " ".join(said)


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
_SIGN_BEFORE_NUMBER = re.compile(r"(?:--?|[+\u2212])(?=[\s$\u20ac\u00a3\u00a5{}\\]*$)")
_NUMBER_WRITTEN = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?|(?<![\d.])\.\d+")
_NUMBER_WRITTEN_TEX = re.compile(r"\d+(?:(?:,|\{,\}|\\[,;:!])\d{3})*(?:\.\d+)?|(?<![\d.])\.\d+")
_TEX_OPTIONS = re.compile(r"\\(?:num|tablenum)\s*\[[^\]]*\]")


def _number_as_written(label: str, value: Decimal, decimals: int, *, latex: bool) -> Optional[str]:
    """*label* with *value* in place of its number: the same places, digit groups, unit words and markup."""
    # siunitx's options hold digits that are no part of the number: \num[round-precision=2]{0.42}
    searched = _TEX_OPTIONS.sub(lambda m: " " * len(m.group(0)), label) if latex else label
    found = (_NUMBER_WRITTEN_TEX if latex else _NUMBER_WRITTEN).search(searched)
    if found is None:
        return None
    old = found.group(0)
    whole, _, places = f"{abs(value):.{decimals}f}".partition(".")
    grouped = re.search(r",|\{,\}|\\[,;:!]", old.partition(".")[0])
    if grouped is not None:
        parts = []
        while len(whole) > 3:
            parts.insert(0, whole[-3:])
            whole = whole[:-3]
        whole = grouped.group(0).join([whole, *parts])
    if old.startswith(".") and whole == "0":
        whole = ""  # .42 stays .38
    number = whole + ("." + places if places else "")
    head, rest = label[: found.start()], label[found.end():]
    negative = value < 0
    sign = _SIGN_BEFORE_NUMBER.search(head)
    if sign is not None:
        if sign.group(0) == "+" and not negative:
            return head + number + rest
        if not negative:
            return _without(head, sign.start(), sign.end(), latex=latex)[0] + number + rest
        at, head = sign.start(), head[: sign.start()] + head[sign.end():]
        minus = sign.group(0) if sign.group(0) != "+" else "-"
    else:
        # Before a currency sign: -$1.2B, and in LaTeX -\$1.2B, where a bare $ is the math shift
        currency = re.search(r"(?:\\\$|[\u20ac\u00a3\u00a5])\s*$" if latex else r"[$\u20ac\u00a3\u00a5]\s*$", head)
        at, minus = (currency.start() if currency else len(head)), "-"
    return head[:at] + (minus if negative else "") + head[at:] + number + rest


def _date_as_written(label: str, text: str, year: int, month: int, day: Optional[int]) -> Optional[str]:
    """*label* with the stored date in place of its own, in the form it is written: ``Mar 2026`` for ``Dec 2025``."""

    def named(word: str) -> str:
        name = _MONTHS[month - 1]
        if word.rstrip(".").lower() not in (one.lower() for one in _MONTHS):
            name = name[:3]  # Dec, Sept: an abbreviation
        return name.upper() if word.isupper() else name.lower() if word.islower() else name

    def digits(old: str, number: int) -> str:
        return f"{number:0{len(old)}d}" if old.startswith("0") or len(old) == 4 else str(number)

    def part_of(part: str, old: str, iso: bool) -> str:
        """The stored date's year, month, quarter or day, as *old* writes its own."""
        if part == "y":
            return f"{year:04d}"
        if part == "m":
            return f"{month:02d}"
        if part == "q":
            return str((month - 1) // 3 + 1)
        if part == "M":
            return named(old)
        return f"{day:02d}" if iso else digits(old, day or 0)

    pieces: Optional[list[tuple[str, Optional[str]]]] = None
    for pattern, order in (
        (_ISO_DAY_RE, "ymd"), (_ISO_MONTH_RE, "ym"), (_QUARTER_A_RE, "yq"), (_QUARTER_B_RE, "qy"),
        (_NAMED_MDY_RE, "Mdy"), (_NAMED_DMY_RE, "dMy"), (_NAMED_MY_RE, "My"), (_YEAR_RE, "y"),
    ):
        m = pattern.match(text)
        if m is None or ("M" in order and m.group(order.index("M") + 1).lower() not in _MONTH_NAMES):
            continue
        pieces = []
        for part, old in zip(order, m.groups()):
            if part == "d" and day is None:
                return None  # a day written, and a month stored
            pieces.append((old, part_of(part, old, order == "ymd")))
        break
    if pieces is None:
        return None
    at = 0
    for old, new in pieces:
        found = label.find(old, at)
        if found < 0:
            return None
        label = label[:found] + new + label[found + len(old):]
        at = found + len(new)
    return label


def check_prose_match(
    stored_value: Any,
    label: str,
    *,
    stored_unit: Optional[Union[str, UnitSpec]] = None,
    query: Optional[dict[str, str]] = None,
    latex: bool = False,
    kept_in: Optional[tuple[str, str]] = None,
) -> MatchResult:
    """Verify a prose link label against a stored claim value, unit, and optional query params.

    Supported *query* keys: ``as``, ``tol``, ``scale``.

    Where it does not hold, the result says what is wrong in a word
    (``fault``) and, where a number or a date put in place of the written
    one would be right, the label as it should read (``expected_written``).
    Its message then has that label in quotes, to be typed as it stands:
    ``the text says '0.0%', the data says '14.3%'``. Where there is none,
    it names the stored value, and never as what the data "says".

    A text in a unit (``12.0%``) for a stored number with none is offered no
    number: whether 0.1432 is 14.3% or 0.14% is what the unit would say. The
    message says to store it with one, and how.

    :param kept_in: Where the unit of a value goes that is no number by
        itself: ``("column", "rmse")`` of a CSV, or ``("value", "rise")`` and
        ``("values", "path")`` for an entry that holds more beside it.
    """
    return _prose_match(stored_value, label, stored_unit=stored_unit, query=query, latex=latex, kept_in=kept_in)


def _prose_match(
    stored_value: Any,
    label: str,
    *,
    stored_unit: Optional[Union[str, UnitSpec]] = None,
    query: Optional[dict[str, str]] = None,
    latex: bool = False,
    offer: bool = True,
    kept_in: Optional[tuple[str, str]] = None,
) -> MatchResult:
    """:func:`check_prose_match`; with no *offer*, only whether it holds: so is what would be written in place of a wrong value itself held to the check."""

    def wrong(fault: str, written: Optional[str], display: str, *, exactly: str = "", stored: str = "", more: str = "", held: Optional[str] = None) -> MatchResult:
        """A value written that is not the stored one, with *written* to put in its place where that is right, else with the *stored* one. *held*: what a reader sees of *written*, where it has marks."""
        if not offer:
            return MatchResult(ok=False, fault=fault)
        if written == label or written is not None and not _prose_match(
            stored_value, held or written, stored_unit=stored_unit, query=query, latex=latex, offer=False
        ).ok:
            written = None
        said = f"the text says {_in_quotes(label)}, "
        if written is not None:
            said += f"the data says {_in_quotes(written)}{f' (exactly {exactly})' if exactly else ''}."
        else:
            said += f"and the stored value is {stored or _said_plainly(stored_value)}."
        return MatchResult(ok=False, message=said + more, expected_display=display, fault=fault, expected_written=written)

    q = dict(query or {})
    unknown_q = set(q) - {"as", "tol", "scale"}
    if unknown_q:
        return MatchResult(
            ok=False,
            message=f"Unknown link query {'parameter' if len(unknown_q) == 1 else 'parameters'}: {', '.join(sorted(unknown_q))}. Allowed: as, tol, scale.",
            fault="query",
        )

    # A name that has a digit in it, "AR(1)" or the CUSIP 17275R10, is matched as the text it is, not read as a number
    written = _text_written(label, latex=latex)
    if isinstance(stored_value, str) and not q and written == " ".join(stored_value.split()):
        return MatchResult(ok=True, expected_display=stored_value)

    parsed = parse_prose_value(label, latex=latex)
    if not held_to_the_value(parsed):
        if q:
            return MatchResult(
                ok=False,
                message=f"Query {'parameter' if len(q) == 1 else 'parameters'} {sorted(q)} cannot be used on a pure-prose link label {label!r}.",
                fault="query",
            )
        return MatchResult(ok=True)
    if parsed.kind == "mixed":
        if isinstance(stored_value, str) and not q and any(ch.isalpha() for ch in stored_value):
            text = " ".join(stored_value.split())
            if latex:  # S&P is typed S\&P; a \, ~ or ^ is not the author's to type as it is
                typed = None if re.search(r"[\\~^]", text) else re.sub(r"([&%$#_{}])", r"\\\1", text)
            else:
                typed = _in_markdown(text)
            return wrong("text", typed if text.isprintable() else None, stored_value, held=None if latex else text)
        return MatchResult(ok=False, message=parsed.error or f"Invalid link label {label!r}.", fault="form")

    # Special case: bare 4-digit year like [2026](#peak_date) parses as numeric; if stored value is a date, treat as year date!
    stored_dt = _coerce_stored_date(stored_value)
    stored_ym = None if stored_dt is not None else _coerce_stored_year_month(stored_value)
    if parsed.kind == "numeric" and parsed.unit is None and parsed.decimals == 0 and (stored_dt is not None or stored_ym is not None):
        if parsed.value is not None and _YEAR_RE.match(str(parsed.value)):
            parsed = ParsedLabel(
                kind="date",
                raw=label,
                parsed_date=ParsedDate("year", int(parsed.value)),
            )

    # --- Date matching ---
    date_text = _normalize_latex_value(label) if latex else label.strip()
    if parsed.kind == "date":
        if q:
            return MatchResult(ok=False, message=f"Numeric query {'parameter' if len(q) == 1 else 'parameters'} {sorted(q)} cannot be used on date label {label!r}.", fault="query")
        pd = parsed.parsed_date
        assert pd is not None
        if stored_dt is not None:
            if pd.granularity == "day":
                ok = (stored_dt.year, stored_dt.month, stored_dt.day) == (pd.year, pd.month, pd.day)
            elif pd.granularity == "month":
                ok = (stored_dt.year, stored_dt.month) == (pd.year, pd.month)
            elif pd.granularity == "quarter":
                ok = (stored_dt.year, (stored_dt.month - 1) // 3 + 1) == (pd.year, pd.quarter)
            else:
                ok = stored_dt.year == pd.year
            if ok:
                return MatchResult(ok=True, expected_display=stored_dt.isoformat())
            return wrong(
                "date", _date_as_written(label, date_text, stored_dt.year, stored_dt.month, stored_dt.day), stored_dt.isoformat(),
                exactly="" if pd.granularity == "day" else stored_dt.isoformat(), stored=stored_dt.isoformat(),
            )
        if stored_ym is not None:
            sy, sm = stored_ym
            if pd.granularity == "day":
                return MatchResult(
                    ok=False,
                    message=f"the text says {_in_quotes(label)}, and the stored value has a month and no day: {stored_value.strip()}.",
                    fault="date",
                )
            elif pd.granularity == "month":
                ok = (sy, sm) == (pd.year, pd.month)
            elif pd.granularity == "quarter":
                ok = (sy, (sm - 1) // 3 + 1) == (pd.year, pd.quarter)
            else:
                ok = sy == pd.year
            if ok:
                return MatchResult(ok=True, expected_display=str(stored_value))
            return wrong(
                "date", _date_as_written(label, date_text, sy, sm, None), str(stored_value),
                exactly="" if pd.granularity == "month" else stored_value.strip(), stored=stored_value.strip(),
            )
        return MatchResult(
            ok=False,
            message=f"the text says {_in_quotes(label)}, a date, and the stored value is {'text' if isinstance(stored_value, str) else 'not one'}: {_said_plainly(stored_value)}.",
            fault="type",
        )

    # --- Numeric matching ---
    code = None
    if isinstance(stored_value, str) and stored_value.isascii() and stored_value.isdigit():
        # A code (01001): the same digits, or, as a paper from before codes were text has it, the same number
        if label.strip() == stored_value:
            return MatchResult(ok=True, expected_display=stored_value)
        code, stored_value = stored_value, int(stored_value)
    if isinstance(stored_value, bool) or not isinstance(stored_value, (int, float, Decimal, Fraction)):
        return MatchResult(
            ok=False,
            message=f"the text says {_in_quotes(label)}, a number, and the stored value is {'text' if isinstance(stored_value, str) else 'not one'}: {_said_plainly(stored_value)}.",
            fault="type",
        )

    if parsed.approximate and "tol" not in q:
        return MatchResult(
            ok=False,
            message=(
                f"Approximate label {label!r} requires an explicit tolerance query parameter, "
                f"e.g. '?tol=0.25'."
            ),
            fault="form",
        )

    try:
        src_spec = parse_unit(stored_unit) if isinstance(stored_unit, str) else stored_unit
    except UnitError as err:
        return MatchResult(ok=False, message=str(err), fault="unit")
    as_unit: Optional[UnitSpec] = None
    if "as" in q:
        try:
            as_unit = parse_unit(q["as"])
        except UnitError as err:
            return MatchResult(ok=False, message=str(err), fault="query")
        if src_spec is None:
            return MatchResult(
                ok=False,
                message=(
                    f"Cannot convert with '?as={q['as']}' because this value has no declared unit. "
                    f"Declare 'unit = ...' on the value, or use '?scale=<number>' for untyped scaling."
                ),
                fault="missing_unit",
            )

    if "scale" in q:
        if src_spec is not None and not src_spec.custom:
            return MatchResult(
                ok=False,
                message=(
                    f"Cannot use '?scale=' on a value with canonical unit {src_spec.canonical!r}. "
                    f"Use '?as=<unit>' for dimensional conversion instead."
                ),
                fault="query",
            )
        if "as" in q:
            return MatchResult(ok=False, message="Cannot specify both '?as=' and '?scale='.", fault="query")

    # Resolve target unit & expected exact Fraction
    try:
        if src_spec is not None:
            if as_unit is not None and parsed.unit is not None:
                # Both ?as= and inline unit symbol must agree
                if (
                    as_unit.dimension != parsed.unit.dimension
                    or as_unit.scale != parsed.unit.scale
                    or (parsed.unit.period is not None and as_unit.period != parsed.unit.period)
                ):
                    return MatchResult(
                        ok=False,
                        message=(
                            f"Conflicting display units: label {label!r} has unit {parsed.unit.canonical!r} "
                            f"but '?as={q['as']}' asks for {as_unit.canonical!r}."
                        ),
                        fault="unit",
                    )
            if as_unit is not None:
                expected = convert(stored_value, src_spec, as_unit, allow_strip_period=False)
                disp_unit = as_unit.canonical
            elif parsed.unit is not None:
                expected = convert(stored_value, src_spec, parsed.unit, allow_strip_period=True)
                disp_unit = parsed.unit.canonical
            else:
                # Bare number in brackets against a typed stored value: compare at scale 1 in stored unit,
                # or, where the unit is a label that nothing converts, by the ?scale= asked for
                expected = _to_fraction(stored_value) * (_to_fraction(q["scale"]) if "scale" in q else 1)
                disp_unit = src_spec.canonical
        else:
            # Untyped stored value: scale 1, or explicit ?scale=<k>
            expected = _to_fraction(stored_value)
            if "scale" in q:
                expected = expected * _to_fraction(q["scale"])
            disp_unit = parsed.unit.canonical if parsed.unit is not None else ""
    except UnitError as err:
        # a ?scale= that is no number, or a unit written that the stored one does not convert to
        if src_spec is None or not str(err).startswith(("Dimension", "Period", "Cannot convert")):
            return MatchResult(ok=False, message=str(err), fault="query")
        said = f"the text says {_in_quotes(label)}, and the stored value is {_said_plainly(stored_value)} {src_spec.canonical}. {err}"
        return MatchResult(ok=False, message=said, fault="unit")

    assert parsed.value is not None and parsed.decimals is not None
    number = Fraction(parsed.value)

    def wrong_number(fault: str, display: str, written: Optional[str] = "", more: str = "") -> MatchResult:
        """:func:`wrong` of a number: by default the stored one is offered, as the text writes its own."""
        if src_spec is None and parsed.unit is not None and "scale" not in q and offer:
            # In which unit the stored number is, nothing says: 0.1432 for 12.0% would be offered as 0.1%, and that would pass
            if code is not None:
                return MatchResult(ok=False, message=f"the text says {_in_quotes(label)}, a number with a unit, and the stored value is text: {_in_quotes(code)}.", fault="missing_unit")
            said = f"the text says {_in_quotes(label)}, and the stored value is {_said_plainly(stored_value)}, with no unit. "
            return MatchResult(ok=False, message=said + _give_it_a_unit(stored_value, parsed.unit, kept_in), fault="missing_unit")
        clean = _without_noise(stored_value)
        rounded = _fraction_to_decimal_quantized(expected, parsed.decimals, ROUND_HALF_UP)
        # The stored value whole, in its own unit; by the ?scale= asked for, in the text's
        its_unit = src_spec.canonical if src_spec is not None and src_spec.canonical not in ("decimal", "count") else ""
        if "scale" in q:
            scaled = _to_fraction(clean) * _to_fraction(q["scale"])
            whole = as_stored(float(scaled)) if abs(scaled) < 10**300 else _display_number(scaled)
        else:
            whole = f"{as_stored(clean)} {its_unit}".strip()
        # Beside what to write it is said only where it has more in it: digits, or the unit where that alone is wrong ($1.2 for $1.2T)
        says_more = bool(stored_value) and Fraction(rounded) != expected * _to_fraction(clean) / _to_fraction(stored_value)
        only_the_unit = parsed.unit is not None and src_spec is not None and expected != stored_value and abs(number - _to_fraction(clean)) <= Fraction(1, 2 * 10**parsed.decimals)
        says_more = says_more or only_the_unit
        if written == "":
            written = code if code is not None and label.strip().isdigit() else _number_as_written(label, rounded, parsed.decimals, latex=latex)
        return wrong(fault, written, display or f"{rounded} {disp_unit}".strip(), exactly=whole if says_more else "", stored=whole, more=more)

    if "tol" in q:
        try:
            tol = _to_fraction(q["tol"])
        except UnitError as err:
            return MatchResult(ok=False, message=f"Invalid '?tol={q['tol']}': {err}", fault="query")
        if tol < 0:
            return MatchResult(ok=False, message=f"Tolerance '?tol={q['tol']}' must be non-negative.", fault="query")
        diff = abs(number - expected)
        if diff <= tol:
            return MatchResult(ok=True, expected_display=f"{_display_number(expected)} {disp_unit}".strip())
        return wrong_number(
            "value", f"{_display_number(expected)} {disp_unit}".strip(), more=f" They are further apart than ?tol={q['tol']} allows.",
        )

    # Default rounding tolerance from written decimal places (accepting half-up AND half-to-even ties)
    half_ulp = Fraction(1, 2 * (10**parsed.decimals))
    diff = abs(number - expected)
    # A zero written for a value that rounds to it never gains a minus: -0.0 for 0.03 says the estimate is
    # negative when it is not. It may drop one: 0.0 and -0.0 are both right for -0.04, and no style
    # guide wants an outlook to print -0.0%
    if parsed.value == 0 and expected > 0 and diff <= half_ulp:
        if parsed.value.is_signed():
            wanted = _zero_with_sign(label, negative=False, latex=latex)
            unit_hint = f" {disp_unit}" if disp_unit else ""
            # the suggestion keeps the unit written; a bare number gets the value's
            display = wanted if parsed.unit is not None or not wanted[-1:].isdigit() else f"{wanted}{unit_hint}"
            return wrong_number("sign", display, wanted)
    # Within half a unit of the last place written, the half itself included: at an exact half either
    # neighbour is one that a program prints. 2.675 is 2.68 by hand and in Excel, and 2.67 from Python's
    # round() and f"{x:.2f}", from R, Stata and C, which round the binary number that is a hair under it.
    if diff <= half_ulp:
        return MatchResult(ok=True, expected_display=f"{_display_number(expected)} {disp_unit}".strip())

    meant = ""
    # A round figure, 2,000 for 2344, is meant to be near and not right to the last place: the tolerance says how near
    if not parsed.decimals and number != 0 and number == int(number):
        zeros = len(str(abs(int(number)))) - len(str(abs(int(number))).rstrip("0"))
        if zeros and diff <= Fraction(10**zeros, 2):
            meant = f" If {_in_quotes(label)} is a round figure, say how round it is: ?tol={10**zeros // 2} after the key."
    return wrong_number("value", "", more=meant)


#: The words after a number that are a unit, each with what :func:`parse_unit` calls it. No other word is read as one
_WORDS_OF_A_RATE = {"pct": r"%|(?i:per[-\s]?cent)|pct", "pp": r"(?i:percentage[-\s]points?)|pp", "bps": r"(?i:basis[-\s]points?)|bps?"}
_WORDS_OF_A_SCALE = {"k": "thousand", "M": "million|mn", "B": "billion|bn", "T": "trillion|trn|tn"}
_WORDS_AFTER = "|".join(
    rf"(?P<{name}>{words})" for name, words in {**_WORDS_OF_A_RATE, **_WORDS_OF_A_SCALE}.items()
)
#: What may stand between them: the end of bold or of a group, a hyphen alone ("- percent" after a space, or on the next line, is a dash or a list), spaces, the end of a line within a paragraph
_UNIT_AFTER = {
    False: re.compile(rf"[*_]{{0,3}}(?:-|(?:&nbsp;|[ \t\u00a0\u202f]|\n(?=[ \t]*\S))*)\\?(?:{_WORDS_AFTER})(?![A-Za-z])"),
    True: re.compile(
        rf"(?:\}}|\$|\\\)){{0,3}}(?:-|(?:~|\\[,;: ]|\{{\}}|[ \t\u00a0\u202f]|\n(?=[ \t]*\S))*)(?:\\(?=%)|(?!%))(?:{_WORDS_AFTER})(?![A-Za-z])"
    ),
}
#: A scale's letter is read only after an amount of money, and where nothing stands before it, ``$[8.1](#debt)M``:
#: after a space it is as well a word or a name, and after a count one of a formula, ``$2K$``
_LETTER_AFTER = {False: re.compile(r"[*_]{0,3}(?P<letter>[kKMBT])(?!\w)"), True: re.compile(r"(?:\}|\$|\\\)){0,3}(?P<letter>[kKMBT])(?!\w)")}
_SAID_IN_PROSE = {"pct": "percent", "pp": "percentage points", "bps": "basis points", "k": "thousand", "M": "million", "B": "billion", "T": "trillion"}
_SCALED = ("count", "oil_volume")


def unit_words_after(text: str, end: int, *, latex: bool = False) -> str:
    """The unit typed right after a number that ends at *end* of *text*: ``percent``, ``%``, ``billion``; "" for none."""
    after = _unit_after(text, end, latex)
    return after[1] if after is not None else ""


def _unit_after(text: str, end: int, latex: bool) -> Optional[tuple[str, str, int]]:
    """The unit typed right after *end* of *text*, as :func:`parse_unit` calls it, as it is typed, and where it ends; None for none."""
    after = _UNIT_AFTER[latex].match(text, end)
    if after is not None:
        name = str(after.lastgroup)
        return name, " ".join(after.group(name).split()), after.end()
    letter = _LETTER_AFTER[latex].match(text, end)
    return (_PROSE_SCALE_MAP[letter.group("letter")], letter.group("letter"), letter.end()) if letter is not None else None


@dataclass(frozen=True)
class OtherUnitAfter:
    """A cited number whose text goes on in another unit than the number's: ``[341.2](#hy) percent`` for a stored 341.2 bps."""

    #: What is wrong, as one clause
    said: str
    #: The unit's words that would be right after the number as it is written; None where the number is wrong too, or its unit has no word
    word: Optional[str]
    #: The unit to ask for with ``?as=`` for the words to be right, and the number to write with it (None where that is not known).
    #: With no such unit, the number has its own in it, ``$4.2B``, for the number and the words after it both
    as_unit: Optional[str]
    number: Optional[str]
    #: What is wrong in a word (:data:`FAULTS`)
    fault: str = "unit"
    #: What the link asks for after its key (``tol``, ``as``). A tolerance is read in the unit of the number: in another
    #: unit it is another tolerance, so no link is given to type then
    asked: tuple[str, ...] = ()

    def message(self, link: Optional[str]) -> str:
        """The clause, and what to do: *link* is the citation with the number and the ``?as=`` that make the words right."""
        if self.asked and self.as_unit is None and self.number is not None:
            also = " and ".join(["leave out ?as="] * ("as" in self.asked) + ["give ?tol= in that unit"] * ("tol" in self.asked))
            return f"{self.said} Put the unit after the number inside the link, as in {_in_quotes(self.number)}, and {also}."
        if self.as_unit is None:
            return self.said + (f" In place of the number and the unit after it, write {link}." if link else "")
        ways = [f"write {self.word} after it"] if self.word else []
        ways.append(link if ways and link else f"write {link}" if link else f"give the value in that unit, with ?as={self.as_unit} after the key{', and ?tol= in that unit too' if 'tol' in self.asked else ''}")
        todo = ", or ".join(ways)
        return f"{self.said}. {todo[0].upper()}{todo[1:]}."


def _unit_goes_inside(
    stored_value: Any, label: str, name: str, words: str, hyphened: bool, stored_unit: Optional[Union[str, UnitSpec]], query: dict[str, str], latex: bool, kept_in: Optional[tuple[str, str]]
) -> Optional[OtherUnitAfter]:
    """What is said of a wrong number whose unit is in part in the words after it: ``[$3.1](#usd) billion``, or any with no stored unit."""
    parsed = parse_prose_value(label, latex=latex)
    if parsed.kind != "numeric" or parsed.approximate and "tol" not in query or (name in _WORDS_OF_A_SCALE and hyphened and parsed.unit is None):
        return None  # "3 million-dollar grants" says nothing of the 3; "$3 billion-dollar" does
    currency = parsed.unit.currency if parsed.unit is not None and parsed.unit.scale == 1 else None
    if parsed.unit is not None and (currency is None or name not in _WORDS_OF_A_SCALE):
        return None  # a unit in the label is the one that is checked
    if parsed.unit is None and stored_unit is not None:
        return None  # by ?as=, or by the words that would be right after it
    if _prose_match(stored_value, label, stored_unit=stored_unit, query=query, latex=latex, offer=False).ok:
        return None
    # The text as it is read, the words with it
    whole = label + (("\\%" if latex else "%") if words == "%" else words if words in _PROSE_SCALE_MAP else f" {words}")
    said = f"the text says {_in_quotes(whole)}, and the stored value is {_said_plainly(stored_value)}"
    if stored_unit is None:
        base = f"{currency or 'count'}:{name}" if name in _WORDS_OF_A_SCALE else name
        unit = parse_unit(f"{base}/{parsed.unit.period}" if parsed.unit is not None and parsed.unit.period else base)
        do = f", with no unit. {_give_it_a_unit(stored_value, unit, kept_in)}" if not unit.custom else ", with no unit."
        return OtherUnitAfter(said=said + do, word=None, as_unit=None, number=None, fault="missing_unit")
    scaled = label.rstrip() + name
    number = _prose_match(stored_value, scaled, stored_unit=stored_unit, latex=latex).expected_written
    if number is None and _prose_match(stored_value, scaled, stored_unit=stored_unit, latex=latex, offer=False).ok:
        number = scaled  # the number is right in the unit after it, and the unit is not where it is checked
    try:
        stored = parse_unit(stored_unit) if isinstance(stored_unit, str) else stored_unit
        convert(stored_value, stored, parse_unit(currency or ""), allow_strip_period=True)
    except UnitError:
        return None  # $3.1 for a stored percent: said where the number is checked
    return OtherUnitAfter(said=f"{said} {stored.canonical}.", word=None, as_unit=None, number=number, asked=tuple(query))


def _is_money(label: Optional[str], stored_unit: Optional[Union[str, UnitSpec]], latex: bool) -> bool:
    """Whether a cited number is an amount of money, by the sign in its label or by the stored unit."""
    typed = parse_prose_value(label, latex=latex).unit if label is not None else None
    if typed is not None:
        return typed.currency is not None
    try:
        stored = parse_unit(stored_unit) if isinstance(stored_unit, str) else stored_unit
    except UnitError:
        return False
    return stored is not None and stored.currency is not None


def other_unit_after(
    stored_value: Any,
    label: Optional[str],
    text: str,
    end: int,
    *,
    stored_unit: Optional[Union[str, UnitSpec]] = None,
    query: Optional[dict[str, str]] = None,
    latex: bool = False,
    kept_in: Optional[tuple[str, str]] = None,
) -> Optional[OtherUnitAfter]:
    """Whether the unit typed right after a citation, at *end* of *text*, is another than the number's; None where it is not, or none is typed.

    A number with no unit in its label is held to the stored one as it is,
    and its reader takes its unit from the words after it: once the stored
    unit goes from percent to basis points, ``[341.2](#hy) percent`` has
    the stored number and says a hundred times too much. Only what converts
    is compared (percent, percentage points and basis points; thousands to
    trillions), and a unit that is a label of the project's own never is.

    Where the number is wrong, so is one offered with no look at those
    words: ``[$3.1](#usd) billion`` for a stored 4.2e9 USD, or ``[12.0](#share)
    percent`` for a stored 0.1432 with no unit. One that passes is left as it is.

    :param label: The number as written; None for the stored one itself, as ``\\cbval`` prints it.
    :param kept_in: As :func:`check_prose_match` has it.
    """
    if isinstance(stored_value, bool) or not isinstance(stored_value, (int, float, Decimal, Fraction)) or (stored_unit is None and label is None):
        return None
    after = _unit_after(text, end, latex)
    if after is None:
        return None
    name, words, ends = after
    if words in _PROSE_SCALE_MAP and not _is_money(label, stored_unit, latex):
        return None
    q = dict(query or {})
    if label is not None and not set(q) - {"tol", "as"}:
        inside = _unit_goes_inside(stored_value, label, name, words, text[ends:ends + 1] == "-", stored_unit, q, latex, kept_in)
        if inside is not None:
            return inside
    if stored_unit is None:
        return None
    try:
        stored = parse_unit(stored_unit) if isinstance(stored_unit, str) else stored_unit
        its = parse_unit(q["as"]) if "as" in q else stored
        if its.custom or stored.custom or "scale" in q:
            return None
        if name in _WORDS_OF_A_RATE:
            if its.dimension != "ratio":
                return None
            wanted = name
        else:
            # "3 million-dollar grants" says nothing of the 3
            if (its.dimension not in _SCALED and its.currency is None) or text[ends:ends + 1] == "-":
                return None
            wanted = f"{its.canonical.partition('/')[0].partition(':')[0]}:{name}"
        target = parse_unit(f"{wanted}/{its.period}" if its.period else wanted)
        if target.dimension != its.dimension or target.scale == its.scale:
            return None
        exact = convert(_without_noise(stored_value), stored, target)
        if not exact:
            return None  # zero is zero in every unit
    except UnitError:
        return None  # what is wrong with the unit, or with the ?as=, is said where the number is checked
    parsed = parse_prose_value(label, latex=latex) if label is not None else None
    if parsed is not None and (parsed.kind != "numeric" or parsed.unit is not None):
        return None  # a unit in the label is the one that is checked
    holds = label is None or _prose_match(stored_value, label, stored_unit=stored, query=q, latex=latex).ok
    number = None
    if "tol" not in q:
        # As exact as the number is written, in the other unit; the stored one itself, to four figures
        if parsed is not None and parsed.decimals is not None:
            moved = len(str(max(target.scale / its.scale, its.scale / target.scale).numerator)) - 1 if holds else 0
            decimals = max(0, parsed.decimals + (moved if target.scale > its.scale else -moved))
            number = _number_as_written(str(label), _fraction_to_decimal_quantized(exact, decimals, ROUND_HALF_UP), decimals, latex=latex)
        else:
            whole = len(str(abs(int(exact)))) if abs(exact) >= 1 else -(len(str(int(1 / abs(exact)))) - 1) if exact else 1
            decimals = max(0, 4 - whole)
            number = f"{_fraction_to_decimal_quantized(exact, decimals, ROUND_HALF_UP):.{decimals}f}"
            if "." in number:
                number = number.rstrip("0").rstrip(".")
        if number is not None and not _prose_match(stored_value, number, stored_unit=stored, query={"as": target.canonical}, latex=latex).ok:
            number = None
    asked = f", which ?as={q['as']} asks for in {its.canonical}" if "as" in q else ""
    in_words = _SAID_IN_PROSE.get(its.canonical.partition("/")[0].rpartition(":")[2])
    return OtherUnitAfter(
        said=f"the text after the number says {words}, and the stored value is {as_stored(stored_value)} {stored.canonical}{asked}",
        word=in_words if holds else None, as_unit=target.canonical, number=number, asked=tuple(q),
    )
