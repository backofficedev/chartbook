"""Bugs a second pass over 0.7.0 (claims, units, cb: links, reviews, the audit, the upgrade) found.

Each test is named for what it holds; its docstring says what went wrong before.
"""

from __future__ import annotations

import subprocess
from decimal import Decimal
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import tomli_w

from chartbook import audit, built, check, claims, crosslinks, hashing, reviews, units
from chartbook.errors import AssetNotDeclaredError
from chartbook.manifest import load_manifest


def _git(directory: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "core.autocrlf=false", *args],
        cwd=directory, capture_output=True, text=True, check=True, encoding="utf-8",
    ).stdout.strip()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _pipeline(base: Path, table: dict) -> Path:
    _write(base / "README.md", "# P\n")
    table = {"project": {"id": "acme/p", "name": "P", "description": "d", **table.pop("project", {})}, **table}
    _write(base / "chartbook.toml", tomli_w.dumps(table))
    return base


def _messages(problems) -> list[str]:
    return [p.message for p in problems]


# Claims: values, files, the CLI ------------------------------------------------


def test_a_claims_hash_is_the_same_with_windows_line_endings():
    """A CRLF checkout (Git for Windows' default) gave a claim another hash, and its reviews went stale."""
    entry = {"body": "x", "data_path": "./d.toml"}
    lf = hashing.claim_bundle_files(entry, body_text="x", payload_bytes=b"a = 1\nb = 2\n")
    crlf = hashing.claim_bundle_files(entry, body_text="x", payload_bytes=b"a = 1\r\nb = 2\r\n")
    assert lf == crlf


def test_numpy_and_decimal_values_are_written_as_plain_numbers():
    """A np.float64 was written into the TOML as its repr, which no reader could read back."""
    text = claims.serialize_toml_payload({
        "a": claims.ClaimValue(np.float64(4.98142), unit="pct"),
        "n": claims.ClaimValue(np.int64(7)),
        "d": claims.ClaimValue(Decimal("1.5")),
    })
    assert "4.98142" in text and "np." not in text and "Decimal" not in text
    parsed = claims.parse_toml_payload(__import__("tomli").loads(text), where="t")
    assert parsed["a"].value == pytest.approx(4.98142)
    assert parsed["n"].value == 7 and isinstance(parsed["n"].value, int)


def test_text_under_a_unit_is_refused():
    """'1,234' under pct was stored as text, and every citation of it then failed as no number."""
    with pytest.raises(ValueError):
        claims.ClaimValue("1,234", unit="pct")


def test_a_csv_cell_of_text_in_a_column_with_a_unit_is_refused():
    with pytest.raises(ValueError):
        claims._coerce_csv_cell("1%", is_key_col=False, has_unit=True)


def test_the_missing_claim_hint_says_data_path(tmp_path):
    """The hint told you to write `path = ...`, which a claim does not take."""
    error = AssetNotDeclaredError("peek", tmp_path / "chartbook.toml", {"claims": ["peak"]}, kind="claim",
                                  example_path="./claims/data/peek.toml")
    assert 'data_path = "./claims/data/peek.toml"' in str(error)
    assert '\n    path = ' not in str(error)


def test_a_tex_input_without_braces_is_followed(tmp_path):
    r"""`\input sub` is LaTeX as much as `\input{sub}`: its citations were never checked."""
    _write(tmp_path / "sub.tex", "\\cbcheck{5}{p#v}\n")
    main = _write(tmp_path / "main.tex", "\\input sub\n")
    hits = claims.scan_tex_cbchecks([main], root_dir=tmp_path)
    assert [h.raw_ref for h in hits] == ["p#v"]


def test_a_tex_file_globbed_and_input_is_scanned_once(tmp_path):
    sub = _write(tmp_path / "sub.tex", "\\cbcheck{5}{p#v}\n")
    main = _write(tmp_path / "main.tex", "\\input{sub}\n")
    assert len(claims.scan_tex_cbchecks([main, sub], root_dir=tmp_path)) == 1


def test_a_latin1_tex_file_is_read(tmp_path):
    main = tmp_path / "main.tex"
    main.write_bytes(b"Caf\xe9 \\cbcheck{5}{p#v}\r\n")
    assert [h.raw_ref for h in claims.scan_tex_cbchecks([main], root_dir=tmp_path)] == ["p#v"]


@pytest.mark.parametrize("label", ["$4{,}980$", "4\\,980", "\\$4,980"])
def test_latex_number_spellings_match(label):
    assert units.check_prose_match(4980, label, latex=True).ok, label


def test_a_body_that_is_not_utf8_is_a_problem_not_a_traceback(tmp_path):
    """`run --check` stopped with a UnicodeDecodeError on a Latin-1 body_path."""
    base = _pipeline(tmp_path, {"claims": {"p": {"body_path": "./p.md"}}})
    (base / "p.md").write_bytes(b"Caf\xe9 [5](cb:nope)\n")
    manifest = load_manifest(base)
    found = _messages(check.check_crosslinks(manifest, base))
    assert any("is not UTF-8" in m for m in found)
    check.check_claims(manifest, base, allow_untracked=True)  # says nothing more, and does not raise


# Units and bounds ---------------------------------------------------------------


@pytest.mark.parametrize("text", ["ROE", "GDP", "EPS"])
def test_three_capitals_that_are_no_currency_are_a_label(text):
    """Any three capital letters were read as a currency, so ROE with bounds was refused."""
    spec = units.parse_unit(text)
    assert spec.custom and spec.currency is None


@pytest.mark.parametrize("text", ["USD", "EUR", "JPY", "USD:B", "XAU"])
def test_iso_currencies_stay_currencies(text):
    assert units.parse_unit(text).currency == text.split(":")[0]


@pytest.mark.parametrize("unit", ["Probability", "ROE"])
def test_a_label_takes_bounds(unit):
    units.validate_bounds_spec(unit, bounds="probability")


def test_converting_to_an_unknown_unit_blames_it():
    """The message called the valid stored unit 'custom display-only', not the target that is."""
    with pytest.raises(units.UnitError) as error:
        units.convert(1, "USD:B", "USD_B")
    assert "'USD_B' is not a unit chartbook knows" in str(error.value)
    assert "'USD:B'" in str(error.value)


def _bounded(base: Path, frame: pl.DataFrame, series: dict, *, file: str = "a.parquet") -> Path:
    _pipeline(base, {"dataframes": {"a": {"name": "A", "description": "d", "docs": "x", "path": f"./_data/{file}",
                                           "series": series}}})
    (base / "_data").mkdir(exist_ok=True)
    if frame is not None:
        frame.write_parquet(base / "_data" / file)
    return base


def test_a_bounded_column_missing_from_the_data_is_said(tmp_path):
    base = _bounded(tmp_path, pl.DataFrame({"x": [0.5]}), {"ten": {"column": "dgs10", "bounds": "probability"}})
    found = _messages(check.check_series_bounds(load_manifest(base), base))
    assert any("'dgs10' is not in" in m for m in found)


def test_a_data_file_that_cannot_be_read_fails_its_bounds(tmp_path):
    base = _bounded(tmp_path, None, {"x": {"bounds": "probability"}})
    (base / "_data" / "a.parquet").write_bytes(b"not parquet")
    found = _messages(check.check_series_bounds(load_manifest(base), base))
    assert any("cannot be read" in m for m in found)


def test_a_float32_value_at_its_limit_is_within_it(tmp_path):
    frame = pl.DataFrame({"w": [0.05, 0.1]}, schema={"w": pl.Float32})
    base = _bounded(tmp_path, frame, {"w": {"unit": "decimal", "range": {"min": 0, "max": 0.1}}})
    assert check.check_series_bounds(load_manifest(base), base) == []


def test_a_float32_value_past_its_limit_still_fails(tmp_path):
    frame = pl.DataFrame({"w": [0.05, 0.1001]}, schema={"w": pl.Float32})
    base = _bounded(tmp_path, frame, {"w": {"unit": "decimal", "range": {"min": 0, "max": 0.1}}})
    assert check.check_series_bounds(load_manifest(base), base)


def test_a_series_error_names_its_file(tmp_path):
    base = _pipeline(tmp_path, {"dataframes": {"d": {"name": "D", "description": "d", "docs": "x", "path": "./d.parquet",
                                                     "series": {"v": {"unit": "pct", "units": "pct"}}}}})
    with pytest.raises(ValueError) as error:
        load_manifest(base)
    assert "chartbook.toml" in str(error.value)


# cb: links ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "use `<!--` to start one. See [data](cb:yeilds).",
        "see [the [10y] data](cb:yeilds).",
        "see [yeilds].\n\n[yeilds]: cb:yeilds\n",
    ],
)
def test_links_the_scan_missed_are_found(text):
    found = crosslinks.extract_links(text)
    assert [link.raw_href for link in found] == ["cb:yeilds"]


def test_a_link_in_angle_brackets_is_found_once():
    """`[x](<cb:y>)` was found as an inline link and again as an autolink, and said twice."""
    found = crosslinks.extract_links("see [x](<cb:yeilds>) and <cb:claim/p> too")
    assert [(link.raw_href, link.style) for link in found] == [("cb:yeilds", "inline"), ("cb:claim/p", "autolink")]


def test_a_link_markdown_percent_encodes_is_found():
    found = crosslinks.extract_links("see [data](cb:donnees_\u00e9).")
    assert len(found) == 1 and found[0].error


def test_a_query_on_a_link_to_no_value_is_said(tmp_path):
    base = _pipeline(tmp_path, {"claims": {"peak": {"body": "x", "data": {"v": 5}}},
                                "notes": {"n": {"name": "N", "description": "d", "path": "./n.md"}}})
    _write(base / "n.md", "# N\n\n[999 bps](cb:claim/peak?as=bps).\n")
    found = _messages(check.check_claims(load_manifest(base), base, allow_untracked=True))
    assert any("?as checks a claim's, a table's or a chart's value" in m for m in found)


def test_a_part_on_a_note_is_said(tmp_path):
    base = _pipeline(tmp_path, {"notes": {"m": {"name": "M", "description": "d", "path": "./m.md"},
                                          "n": {"name": "N", "description": "d", "path": "./n.md"}}})
    _write(base / "m.md", "# M\n")
    _write(base / "n.md", "# N\n\n[x](cb:note/m#nothing).\n")
    found = _messages(check.check_crosslinks(load_manifest(base), base))
    assert any("a note has none of these" in m for m in found)


# Reviews and the audit ----------------------------------------------------------


def test_an_unknown_verifier_tool_is_refused(tmp_path):
    """`tool = "pytst"` was skipped, and `--check` passed."""
    base = _pipeline(tmp_path, {"claims": {"c": {"body": "x", "verified_by": [{"tool": "pytst", "target": "t.py::x"}]}}})
    with pytest.raises(ValueError) as error:
        load_manifest(base)
    assert "did you mean 'pytest'" in str(error.value)


def test_a_dependency_named_without_its_scope_is_the_same_asset():
    deps = {"acme/rates": {"path": "../up"}}
    short = reviews.canonical_asset_id("rates:claim/peak", "acme/down", deps)
    long = reviews.canonical_asset_id("acme/rates:claim/peak", "acme/down", deps)
    assert short == long == "acme/rates:claim/peak"


def test_impact_on_an_asset_that_is_not_declared_is_refused(tmp_path):
    """A typo was told nothing depends on it: safe to change."""
    base = _pipeline(tmp_path, {"claims": {"peak": {"body": "x", "data": {"v": 5}}}})
    with pytest.raises(ValueError) as error:
        audit.impact_analysis(base, "claim/paek")
    assert "did you mean" in str(error.value)


def test_a_review_file_is_no_source_of_the_build(tmp_path):
    """Recording a review made `chartbook snapshot` ask for the build again."""
    base = _pipeline(tmp_path, {})
    _write(base / "reviews" / "peak.toml", "[[review]]\n")
    _write(base / "src" / "make.py", "print(1)\n")
    _git(base, "init", "--quiet", "-b", "main")
    sources = built.source_files(base)
    assert sources is not None
    assert "src/make.py" in sources and "chartbook.toml" in sources
    assert "reviews/peak.toml" not in sources
