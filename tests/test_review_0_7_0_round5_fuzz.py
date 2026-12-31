"""Round 5 fuzz review of 0.7.0 (units, glob, TeX tables, hashing): a regression test for each fix.

Each test names its finding (B1 to B6).
"""

from __future__ import annotations

import glob
import os
import random
import time
from fractions import Fraction

import pytest

from chartbook import hashing, texir, units
from chartbook.utils import _could_begin, _matches, glob_files


# --- B1: huge or tiny written numbers in ?scale=, ?tol=, ?as= ----------------


@pytest.mark.parametrize(
    "stored, label, kwargs",
    [
        (1, "1", {"query": {"scale": "1e400"}}),
        (1e300, "1", {"query": {"scale": "1e300"}}),
        (1, "1", {"query": {"tol": "1e-5000000"}}),
        (1, "1", {"query": {"tol": "1e-999999999"}}),
        (1, "1", {"query": {"scale": "-1e-200"}}),
    ],
)
def test_b1_a_number_past_the_exponent_bound_is_a_plain_problem(stored, label, kwargs):
    began = time.monotonic()
    result = units.check_prose_match(stored, label, **kwargs)
    assert time.monotonic() - began < 8
    assert not result.ok
    assert "too large or too small" in result.message


def test_b1_to_fraction_refuses_with_unit_error():
    for text in ("1e400", "1e-101", "-5e999999999"):
        with pytest.raises(units.UnitError):
            units._to_fraction(text)
    assert units._to_fraction("1e100") == Fraction(10**100)
    assert units._to_fraction("0") == 0
    assert units._to_fraction("0e-999999") == 0  # zero has no size to refuse
    assert units._to_fraction(1e300) == Fraction(10**300)  # a stored float in range is a value, never refused


def test_b1_a_value_past_a_floats_range_is_shown_not_raised():
    result = units.check_prose_match(1e308, "1", stored_unit="USD:T", query={"as": "USD"})
    assert not result.ok
    assert result.message == "the text says '1', and the stored value is 1e+308 USD:T."  # 320 digits are nothing to type
    ok = units.check_prose_match(1e308, "1", stored_unit="USD:T", query={"as": "USD", "tol": "1e100"})
    assert not ok.ok and "1e+308 USD:T" in ok.message and "e+320" in ok.expected_display.lower()
    assert "e+309" in units.check_prose_match(1e308, "1", query={"scale": "10"}).message
    assert units._display_number(Fraction(10**400)) == "1.00000e+400"
    assert units._display_number(Fraction(-(10**400))) == "-1.00000e+400"
    assert units._display_number(Fraction(1, 3)) == "0.333333"


def test_b1_ordinary_scale_and_tol_still_work():
    assert units.check_prose_match(0.5, "50", query={"scale": "100"}).ok
    assert units.check_prose_match(1.04, "1", query={"tol": "0.05"}).ok
    assert not units.check_prose_match(1.2, "1", query={"tol": "0.05"}).ok


# --- B2: $<num>/<anything> --------------------------------------------------


@pytest.mark.parametrize(
    "stored, label",
    [(1.2, "$1.2/1.5"), (1.2, "$1.2/2024"), (3, "$3/yr 19.5"), (0.5, "$0.5B/q3"), (3, "$3/foo")],
)
def test_b2_currency_over_an_unknown_period_is_refused(stored, label):
    result = units.check_prose_match(stored, label)
    assert not result.ok
    assert units.parse_prose_value(label).kind == "mixed"


def test_b2_currency_over_a_known_period_still_works():
    assert units.check_prose_match(3, "$3/yr", stored_unit="USD/yr").ok
    assert units.check_prose_match(3e9, "$3B/yr", stored_unit="USD/yr").ok
    assert units.check_prose_match(2.5, "$2.5/mo", stored_unit="USD/mo").ok


# --- B3: repeated ** in a glob ----------------------------------------------


def _old_matches(names, wanted):
    if not wanted:
        return not names
    if wanted[0] == "**":
        if _old_matches(names, wanted[1:]):
            return True
        return bool(names) and not names[0].startswith(".") and _old_matches(names[1:], wanted)
    from chartbook.utils import _part_matches

    return bool(names) and _part_matches(names[0], wanted[0]) and _old_matches(names[1:], wanted[1:])


def _old_could_begin(names, wanted):
    from chartbook.utils import _part_matches

    if not names:
        return True
    if not wanted:
        return False
    if wanted[0] == "**":
        return (not names[0].startswith(".") and _old_could_begin(names[1:], wanted)) or _old_could_begin(names, wanted[1:])
    return _part_matches(names[0], wanted[0]) and _old_could_begin(names[1:], wanted[1:])


def test_b3_matching_agrees_with_the_plain_recursion():
    rng = random.Random(5)
    name_pool = ["a", "b", ".h", "ab", "x.toml"]
    part_pool = ["**", "*", "a", "?", ".*", "a*", "*.toml", "b"]
    for _ in range(4000):
        names = [rng.choice(name_pool) for _ in range(rng.randint(0, 5))]
        wanted = [rng.choice(part_pool) for _ in range(rng.randint(0, 5))]
        assert _matches(names, wanted) == _old_matches(names, wanted), (names, wanted)
        assert _could_begin(names, wanted) == _old_could_begin(names, wanted), (names, wanted)


def test_b3_repeated_double_star_is_fast(tmp_path):
    deep = tmp_path.joinpath(*[f"d{i}" for i in range(14)])
    deep.mkdir(parents=True)
    (deep / "file.txt").write_text("x", encoding="utf-8", newline="\n")
    began = time.monotonic()
    assert glob_files(tmp_path, "**/" * 14 + "nomatch.toml") == []
    assert glob_files(tmp_path, "**/" * 14 + "file.txt") == [str(deep / "file.txt")]
    assert glob_files(tmp_path, "/".join(["**", "d*"] * 8) + "/**/file.txt") == [str(deep / "file.txt")]
    assert time.monotonic() - began < 8


def test_b3_same_files_as_glob(tmp_path):
    for rel in ("a/b/c.toml", "a/c.toml", "c.toml", "a/.h/c.toml", "b/a/b/c.toml"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8", newline="\n")
    for pattern in ("**/c.toml", "**/**/c.toml", "a/**/**/c.toml", "**/b/**/c.toml", "**/*/**/c.toml", "*/**/**/*.toml"):
        # glob repeats a file that two ways of reading ** reach
        found = glob.glob(os.path.join(str(tmp_path), pattern), recursive=True)
        want = sorted({p for p in found if os.path.isfile(p)})
        assert glob_files(tmp_path, pattern) == want, pattern


# --- B4: an over-long math run in a TeX table ------------------------------------------


def test_b4_over_long_math_stays_well_formed():
    source = "\\begin{tabular}{c}$" + "a" * 1995 + "\\hrefx{javascript:alert(1)}{y}$\\end{tabular}"
    ir = texir.parse(source)
    assert texir.well_formed(ir)
    runs = ir["rows"][0]["cells"][0]["runs"]
    assert all(run["t"] != "math" for run in runs)
    assert texir.to_html(ir)


@pytest.mark.parametrize("pad", [1990, 1998, 1999, 2000, 2001, 2005])
def test_b4_a_cut_never_ends_in_a_lone_backslash_or_a_new_command(pad):
    for tail in ("\\\\", "\\hrefx{y}", "\\alpha\\beta", "\\href{y}{z}"):
        source = "\\begin{tabular}{c}$" + "a" * pad + tail + "$\\end{tabular}"
        ir = texir.parse(source)
        assert texir.well_formed(ir), (pad, tail)
        for run in ir["rows"][0]["cells"][0]["runs"]:
            if run["t"] == "math":
                assert not run["v"].endswith("\\") or run["v"].endswith("\\\\")


def test_b4_short_math_is_still_math():
    ir = texir.parse("\\begin{tabular}{c}$\\alpha$\\end{tabular}")
    assert ir["rows"][0]["cells"][0]["runs"] == [{"t": "math", "v": "\\alpha"}]


# --- B5: a stray 1 after a number ---------------------------------------------


@pytest.mark.parametrize("stored, label", [(5, "5 1"), (82945, "82945 1"), (5, "5 1/yr")])
def test_b5_a_stray_one_is_never_a_unit(stored, label):
    assert not units.check_prose_match(stored, label).ok


def test_b5_count_and_the_unit_alias_still_work():
    assert units.check_prose_match(5, "5 count").ok
    assert units.parse_unit("1").canonical == "count"  # a unit spec may still say 1


# --- B6: a manifest path part too long to look up ------------------------------


def test_b6_a_name_too_long_is_not_a_file(tmp_path):
    long_name = "x" * 300 + ".md"
    assert hashing._is_file(tmp_path / long_name) is False
    entry = {"docs_path": long_name, "data_path": long_name, "format": "toml"}
    defn = hashing.table_definition_dict({"docs_path": long_name}, tmp_path)
    assert "docs" not in defn
    hashing.claim_definition_dict(entry, tmp_path)
    hashing.claim_bundle_files(entry, tmp_path)
    hashing.table_bundle_files({"data_path": long_name}, tmp_path)
    for kind in ("claim", "table"):
        try:
            hashing.asset_spec_dict(kind, dict(entry), tmp_path)
        except (KeyError, ValueError):
            pass  # an entry this thin may be refused, but never over the name's length


def test_b6_a_real_file_is_still_read(tmp_path):
    (tmp_path / "notes.md").write_text("Hello", encoding="utf-8", newline="\n")
    assert hashing.table_definition_dict({"docs_path": "notes.md"}, tmp_path)["docs"].strip() == "Hello"

