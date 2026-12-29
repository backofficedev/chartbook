"""The audit names what a review is of, and does not say of a dependency's asset what it does not know.

A chart has no numbers of its own: its page said that a review was "of its
file", and ``chartbook audit`` and ``chartbook review ls`` that "the review of
its numbers is out of date". A claim of words alone was said to have "numbers
match". And an asset of a dependency was "not reviewed" where its owner had
reviewed it, since a project reads those reviews only where its policy adopts
them.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.audit import AssetReviewSummary, _reviews_said
from chartbook.cli import main
from chartbook.refs import KIND_TABLES
from chartbook.reviewed import numbers_or_file

UP = """\
[project]
id = "acme/up"
name = "Up"

[claims.peak]
body = "It peaked at [4.31%](#peak)."

[claims.peak.data]
peak = { value = 4.31, unit = "pct" }
"""
DOWN = """\
[project]
id = "acme/down"
name = "Down"

[dependencies]
"acme/up" = {}

[charts.curve]
name = "Curve"
path = "./curve.html"

[claims.risk]
body = "The risk is to the upside."

[claims.spread]
body = "The spread was [1.0%](#s)."
depends_on = ["acme/up:claim/peak"]

[claims.spread.data]
s = { value = 1.0, unit = "pct" }
"""


def _commit(folder: Path, *first: str) -> None:
    for words in (*([one] for one in first), ["add", "-A"], ["commit", "-qm", "work"]):
        subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *words], cwd=folder, check=True, capture_output=True)


def _run(folder: Path, *typed: str) -> str:
    return CliRunner().invoke(main, [*typed, "--project-dir", str(folder)], catch_exceptions=False).output


def _write(file: Path, text: str) -> None:
    file.parent.mkdir(exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")


def _review(folder: Path, ref: str) -> None:
    word = "file" if ref.startswith("chart/") else "numbers"
    assert f"Added a review of the {word} of " in _run(folder, "review", "add", ref, "--verdict", "approved", "--set", "reviewer=Ann")
    assert list((folder / "reviews").glob("*.toml"))


@pytest.fixture
def down(tmp_path, monkeypatch) -> Path:
    """A project whose claim rests on one of a dependency, which its owner has reviewed."""
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    for name, manifest in (("up", UP), ("down", DOWN)):
        folder = tmp_path / name
        _write(folder / "chartbook.toml", manifest)
        _write(folder / "README.md", "# A project\n")
        _write(folder / "curve.html", "<div>one</div>\n")
        _commit(folder, "init")
        _review(folder, "claim/peak" if name == "up" else "chart/curve")
        _commit(folder)
        if name == "up":
            _run(folder, "snapshot", "--as-is")
    _run(folder, "lock", "inputs")
    return folder


def test_a_review_of_a_chart_is_of_its_file(down):
    assert "chart/curve    file reviewed by Ann (approved)" in _run(down, "review", "ls")
    _write(down / "curve.html", "<div>two</div>\n")
    for typed in (["review", "ls"], ["audit"], ["audit", "chart/curve"]):
        said = _run(down, *typed)
        assert "the review of its file is out of date: it changed since" in said and "of its numbers" not in said, said


def test_a_claim_of_words_alone_has_no_numbers_that_match(down):
    said = _run(down, "audit")
    (risk,), (spread,) = ([line for line in said.splitlines() if f" claim/{name} " in line] for name in ("risk", "spread"))
    assert risk.endswith("checks pass; not reviewed") and spread.endswith("numbers match; not reviewed"), said


def test_a_dependencys_asset_is_not_said_to_be_unreviewed_by_everyone(down):
    assert "1 asset upstream is not reviewed here either: acme/up:claim/peak" in _run(down, "audit")
    _review(down, "claim/risk")
    assert "- upstream, not reviewed here: acme/up:claim/peak" in _run(down, "audit")
    assert "· not reviewed here" in _run(down, "audit", "claim/spread")
    # Where the policy adopts them, the owner's review is read, and said
    _write(down / "chartbook.toml", DOWN + '\n[policy.dependencies]\nreviews = "adopt"\n')
    assert "upstream, not reviewed" not in (said := _run(down, "audit")), said
    assert "✓ numbers reviewed by Ann (approved)" in _run(down, "audit", "claim/spread")


@pytest.mark.parametrize("kind", sorted(KIND_TABLES))
def test_every_kind_of_asset_is_said_by_the_word_its_page_uses(kind):
    """The words are chosen by the kind alone, in one place, whichever way the kind is written."""
    word = numbers_or_file(kind)
    assert word == ("numbers" if kind in ("claim", "table", "model", "dataframe") else "file") == numbers_or_file(kind.capitalize())
    of = AssetReviewSummary(asset_id=f"acme/x:{kind}/one", kind=kind.capitalize(), stale_value=[{"asset": "one", "fields": {}}])
    assert _reviews_said(of).startswith(f"the review of its {word} is out of date")
