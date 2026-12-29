"""Tests for ChartBook's gradual dimensional unit and type system (Slice 1)."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import jsonschema
import polars as pl
import pytest

from chartbook import check, index
from chartbook.manifest import load_manifest
from chartbook.units import (
    UnitError,
    UnitSpec,
    check_bounds,
    check_prose_match,
    convert,
    parse_prose_value,
    parse_unit,
    validate_bounds_spec,
)

SCHEMAS = Path(__file__).parent.parent / "src" / "chartbook" / "schemas" / "chartbook" / "v1"


# --- Unit parsing & conversions ----------------------------------------------


def test_builtin_ratio_and_aliases():
    assert parse_unit("decimal") == UnitSpec("decimal", "ratio", 1, 1, None, None, "decimal", False)
    assert parse_unit("Percent").canonical == "pct"
    assert parse_unit("Percentage points").canonical == "pp"
    assert parse_unit("Percentage points").display == "pp"
    assert parse_unit("Percentage points").scale == Fraction(1, 100)
    assert parse_unit("basis points").canonical == "bps"
    assert parse_unit("bp").scale == Fraction(1, 10_000)


def test_currencies_energy_oil_duration_and_stat():
    assert parse_unit("USD:M") == UnitSpec("USD:M", "currency:USD", 10**6, 1, "USD", None, "USD:M", False)
    assert parse_unit("EUR:B").dimension == "currency:EUR"
    assert parse_unit("MWh").scale == Fraction(10**6, 1)
    assert parse_unit("kbbl").canonical == "bbl:k"
    assert parse_unit("MMbbl").canonical == "bbl:M"
    assert parse_unit("min").dimension == "duration"
    assert parse_unit("mo").dimension == "duration_calendar"
    assert parse_unit("yr").scale == Fraction(12, 1)
    assert parse_unit("t_stat").canonical == "stat"


def test_bare_mbbl_is_refused():
    with pytest.raises(UnitError, match=r"Mbbl.*ambiguous.*bbl:k.*bbl:M"):
        parse_unit("Mbbl")


def test_custom_display_only_units():
    spec = parse_unit("Index 1982-84=100")
    assert spec.custom is True
    assert spec.canonical == "Index 1982-84=100"
    # Multi-word slash labels on legacy charts/series degrade cleanly to custom
    dual = parse_unit("Billions of Dollars / Percent")
    assert dual.custom is True


def test_fred_vs_crsp_exact_conversions():
    # FRED stores 4.9412 in pct; displaying in pct -> x1; in bps -> x100; in decimal -> /100
    assert convert(4.9412, "pct", "pct") == Fraction(Decimal("4.9412"))
    assert convert(4.9412, "pct", "bps") == Fraction(Decimal("494.12"))
    assert convert(4.9412, "pct", "decimal") == Fraction(Decimal("0.049412"))
    # CRSP stores -0.00341 in decimal; displaying in pct -> x100; in bps -> x10000
    assert convert(-0.00341, "decimal", "pct") == Fraction(Decimal("-0.341"))
    assert convert(-0.00341, "decimal", "bps") == Fraction(Decimal("-34.1"))
    # Scaled currency
    assert convert(14250.0, "USD:M", "USD:B") == Fraction(Decimal("14.25"))
    # Exact sexagesimal & calendar conversions
    assert convert(90, "min", "hr") == Fraction(3, 2)
    assert convert(2, "yr", "mo") == Fraction(24, 1)
    assert convert(4, "qtr", "yr") == Fraction(1, 1)


def test_incompatible_dimensions_currencies_and_periods_fail():
    with pytest.raises(UnitError, match="Dimension mismatch"):
        convert(14.25, "USD:M", "pct")
    with pytest.raises(UnitError, match="Dimension mismatch"):
        convert(100, "USD", "EUR")
    with pytest.raises(UnitError, match="Dimension mismatch"):
        convert(30, "day", "mo")
    with pytest.raises(UnitError, match="Period mismatch"):
        convert(-0.34, "pct/mo", "pct/yr")
    with pytest.raises(UnitError, match="custom display-only"):
        convert(100, "Index 2015=100", "pct")


def test_per_period_same_period_converts_and_strip_period_opt_in():
    assert convert(-0.0034, "decimal/mo", "pct/mo") == Fraction(Decimal("-0.34"))
    assert convert(-0.34, "pct/mo", "bps/mo") == Fraction(-34, 1)
    # Bare numerator display allowed only when allow_strip_period=True
    with pytest.raises(UnitError, match="Period mismatch"):
        convert(-0.34, "pct/mo", "pct", allow_strip_period=False)
    assert convert(-0.34, "pct/mo", "pct", allow_strip_period=True) == Fraction(Decimal("-0.34"))


# --- Domain bounds & range validation ----------------------------------------


def test_validate_bounds_spec_rejects_bad_combinations():
    validate_bounds_spec("pct", bounds="probability")
    validate_bounds_spec("USD:M", bounds="nonnegative", range_spec={"min": 0})
    validate_bounds_spec("USD:M", range_spec={"min": 0, "max": 100})
    with pytest.raises(UnitError, match="requires a dimensionless ratio"):
        validate_bounds_spec("USD:M", bounds="probability")
    with pytest.raises(UnitError, match="requires a dimensionless ratio"):
        validate_bounds_spec("stat", bounds="correlation")
    with pytest.raises(UnitError, match="cannot exceed"):
        validate_bounds_spec("pct", range_spec={"min": 10, "max": 5})
    with pytest.raises(UnitError, match="finite number"):
        validate_bounds_spec("pct", range_spec={"min": 0, "max": math.inf})
    with pytest.raises(UnitError, match="at least one"):
        validate_bounds_spec("pct", range_spec={})


def test_check_bounds_respects_units_and_rejects_nan():
    # probability in pct means [0, 100]
    assert check_bounds(99.5, "pct", bounds="probability") is None
    assert check_bounds(100.5, "pct", bounds="probability") is not None
    assert check_bounds(-0.1, "decimal", bounds="nonnegative") is not None
    assert check_bounds(float("nan"), "pct", bounds="nonnegative") is not None
    assert check_bounds(float("inf"), "pct", range_spec={"min": 0}) is not None


# --- Prose parsing, rounding, ?as=, ?tol=, ?scale=, dates, LaTeX ------------


def test_prose_matching_fred_crsp_and_currency():
    assert check_prose_match(4.9412, "4.94%", stored_unit="pct").ok
    assert check_prose_match(-0.00341, "−0.34%", stored_unit="decimal").ok
    assert check_prose_match(-0.00341, "−34.1 bps", stored_unit="decimal").ok
    assert check_prose_match(-0.00341, "−34.1", stored_unit="decimal", query={"as": "bps"}).ok
    assert check_prose_match(14250.0, "$14.25B", stored_unit="USD:M").ok
    assert check_prose_match(-1200.0, "-$1.2B", stored_unit="USD:M").ok
    assert check_prose_match(-1200.0, "$-1.2B", stored_unit="USD:M").ok
    assert check_prose_match(14200, "14,200").ok
    # Dimension mismatch fails loudly
    res = check_prose_match(14250.0, "14.25%", stored_unit="USD:M")
    assert not res.ok and "Dimension mismatch" in res.message


def test_per_period_prose_and_as_rules():
    # Display shorthand strips /mo in brackets
    assert check_prose_match(-0.34, "−0.34%", stored_unit="pct/mo").ok
    # Conflicting period in brackets fails
    assert not check_prose_match(-0.34, "−0.34%/yr", stored_unit="pct/mo").ok
    # ?as= MUST specify period explicitly
    assert not check_prose_match(-0.34, "−34", stored_unit="pct/mo", query={"as": "bps"}).ok
    assert check_prose_match(-0.34, "−34", stored_unit="pct/mo", query={"as": "bps/mo"}).ok


def test_a_value_exactly_half_way_passes_both_ways():
    # 0.145 rounded to 2 decimals: 0.14 (half-even) and 0.15 (half-up) both pass; 0.13 and 0.16 fail
    assert check_prose_match(0.145, "0.14").ok
    assert check_prose_match(0.145, "0.15").ok
    assert not check_prose_match(0.145, "0.13").ok
    assert not check_prose_match(0.145, "0.16").ok
    # 0.155: 0.16 by hand, and 0.15 from Python's round(0.155, 2), which rounds the binary number just under it
    assert check_prose_match(0.155, "0.16").ok
    assert check_prose_match(0.155, "0.15").ok
    assert not check_prose_match(0.155, "0.14").ok and not check_prose_match(0.155, "0.17").ok


def test_approximate_tol_untyped_as_and_scale_rules():
    # ~ without ?tol= fails
    assert not check_prose_match(3.12, "~3%", stored_unit="pct").ok
    assert check_prose_match(3.12, "~3%", stored_unit="pct", query={"tol": "0.25"}).ok
    # ?as= on untyped fails
    res = check_prose_match(-0.00341, "-34.1", query={"as": "bps"})
    assert not res.ok and "no declared unit" in res.message
    # ?scale= works on untyped, refused on canonical typed
    assert check_prose_match(-0.00341, "-34.1", query={"scale": "10000"}).ok
    assert not check_prose_match(-0.00341, "-34.1", stored_unit="decimal", query={"scale": "10000"}).ok
    # Untyped with % compares at scale 1 (never secretly multiplies by 100)
    assert check_prose_match(4.98, "4.98%").ok
    assert not check_prose_match(0.0498, "4.98%").ok


def test_pure_prose_and_mixed_digit_word_refusals():
    assert check_prose_match(4.98, "the peak yield", stored_unit="pct").ok
    # Mixed words + digits must fail loudly
    assert not check_prose_match(0.83, "rose 0.83 points", stored_unit="pp").ok
    assert not check_prose_match(4.98, "peak of 4.98%", stored_unit="pct").ok
    # Accounting parentheses refused (never silently negates finance SEs)
    res = check_prose_match(-1.2, "($1.2B)", stored_unit="USD:B")
    assert not res.ok and "Accounting parentheses" in res.message
    # Bare yen refused
    res_yen = check_prose_match(100, "¥100", stored_unit="JPY")
    assert not res_yen.ok and "ambiguous" in res_yen.message


def test_date_granularity_and_slash_date_refusal():
    d = date(2026, 10, 30)
    assert check_prose_match(d, "2026-10-30").ok
    assert check_prose_match(d, "October 30, 2026").ok
    assert check_prose_match(d, "30 Oct 2026").ok
    assert check_prose_match(d, "October 2026").ok
    assert check_prose_match(d, "2026-10").ok
    assert check_prose_match(d, "2026 Q4").ok
    assert check_prose_match(d, "Q4 2026").ok
    assert check_prose_match(d, "2026").ok
    assert not check_prose_match(d, "September 2026").ok
    assert not check_prose_match(d, "10/30/2026").ok
    assert parse_prose_value("04/05/2026").kind == "mixed"
    # Stored YYYY-MM string
    assert check_prose_match("2024-07", "July 2024").ok
    assert not check_prose_match("2024-07", "July 15, 2024").ok


def test_latex_escape_normalization():
    assert check_prose_match(-0.00341, r"$-0.34\%$", stored_unit="decimal", latex=True).ok
    assert check_prose_match(14250.0, r"\$14.25\text{B}", stored_unit="USD:M", latex=True).ok
    assert check_prose_match(3.12, r"\approx 3\%", stored_unit="pct", query={"tol": "0.25"}, latex=True).ok


# --- Manifest, Series.json schema & DataFrame bounds integration -------------


def test_series_unit_and_bounds_in_manifest_index_and_checks(pipeline_project):
    df_path = pipeline_project / "_data" / "test_pipeline" / "dataframe_0.parquet"
    pl.DataFrame(
        {
            "date": [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)],
            "dgs10": [4.50, None, 4.94],  # Polars null should be skipped cleanly
            "ret": [-0.01, 0.02, 0.03],
        }
    ).write_parquet(df_path)

    toml_path = pipeline_project / "chartbook.toml"
    toml_path.write_text(
        toml_path.read_text(encoding="utf-8")
        + """
[dataframes.dataframe_0.series.dgs10]
name = "10-Year Yield"
unit = "pct"
bounds = "nonnegative"
range = { min = 0, max = 20 }

[dataframes.dataframe_0.series.ret]
name = "Daily Return"
units = "decimal"
""",
        encoding="utf-8",
    )

    manifest = load_manifest(pipeline_project)
    built = index.build_index(manifest)
    schema = json.loads((SCHEMAS / "Series.json").read_text(encoding="utf-8"))
    series_by_col = {r["column"]: r for r in built["records"] if r["kind"] == "Series"}

    jsonschema.validate(series_by_col["dgs10"], schema)
    jsonschema.validate(series_by_col["ret"], schema)
    assert series_by_col["dgs10"]["unit"] == "pct"
    assert series_by_col["dgs10"]["unit_spec"]["scale_den"] == 100
    assert series_by_col["ret"]["unit"] == "decimal"
    assert series_by_col["ret"]["units"] == "decimal"

    # Bounds pass with Polars null present
    assert check.check_series_bounds(manifest, pipeline_project) == []

    # Introduce negative yield -> bounds check fails
    pl.DataFrame(
        {"date": [date(2026, 1, 1)], "dgs10": [-0.5], "ret": [0.01]}
    ).write_parquet(df_path)
    problems = check.check_series_bounds(manifest, pipeline_project)
    assert len(problems) == 1 and "nonnegative" in problems[0].message

    # Introduce IEEE NaN -> bounds check fails
    pl.DataFrame(
        {"date": [date(2026, 1, 1)], "dgs10": [float("nan")], "ret": [0.01]}
    ).write_parquet(df_path)
    problems_nan = check.check_series_bounds(manifest, pipeline_project)
    assert len(problems_nan) == 1 and "NaN" in problems_nan[0].message


def test_series_declaring_both_unit_and_units_fails(pipeline_project):
    toml_path = pipeline_project / "chartbook.toml"
    toml_path.write_text(
        toml_path.read_text(encoding="utf-8")
        + """
[dataframes.dataframe_0.series.dgs10]
unit = "pct"
units = "Percent"
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="both 'unit' and 'units'"):
        load_manifest(pipeline_project)


def test_a_long_written_value_is_refused_quickly():
    """Round 3 review, 2026-12-12: ``\\cbcheck{(111...}`` reached the accounting-parentheses pattern on every build, quadratic."""
    import time

    from chartbook import units

    started = time.monotonic()
    for text in ("(" + "1" * 512 * 1024, "(" + " " * 512 * 1024 + "1", "(1" + " " * 512 * 1024):
        assert parse_prose_value(text).kind == "mixed"
        assert parse_prose_value(text, latex=True).kind == "mixed"
        units._ACCOUNTING_PARENS_RE.match(text)
    assert time.monotonic() - started < 8  # roomy for a slow CI runner: the quadratic versions took tens of seconds
    # long words with no digit are still prose; the pattern still says what it said
    assert parse_prose_value("word " * 200).kind == "prose"
    assert "Accounting parentheses" in parse_prose_value("(0.14%)").error
    assert "Accounting parentheses" in parse_prose_value("($ 1,200.5 bn)").error
    assert "Accounting parentheses" in parse_prose_value("(- 3)").error
    assert parse_prose_value("0.14%").kind == "numeric"
