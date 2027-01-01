"""An approval that comes with changes or conditions meets no rule, whichever word it starts with.

``approved with changes`` was known for no approval, and ``accepted with
changes``, ``approved with minor changes`` and ``passed with conditions``
counted as one: a ``[[policy.reviews]]`` rule was met, and the audit gave
the claim its ``✓``. And ``Approved.``, with its full stop, counted for
nothing.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, reviews
from chartbook.cli import main

WITH_CHANGES = [
    "approved with changes", "accepted with changes", "accept with minor revisions", "approve with changes", "approved with minor changes",
    "Approved with a few changes", "approved_with_comments", "passed with conditions", "pass with major revisions", "ok with changes",
    "signed off with reservations", "verified with caveats", "approved but needs changes", "approved pending the fix",
    "approved subject to the correction of table 2", "approved conditionally", "accepted if the unit is fixed", "Approved with changes.",
]
APPROVALS = [
    "approved", "Approved.", "LGTM!", "approved with thanks", "approved with no changes", "accepted by the committee", "signed-off",
    "approved after the revisions", "passed",
]


@pytest.mark.parametrize("verdict", WITH_CHANGES)
def test_a_verdict_with_changes_is_no_approval(verdict):
    assert not reviews.approves(verdict)
    assert reviews.objects(verdict)  # so that it is known where it stands under another name than `verdict`


@pytest.mark.parametrize("verdict", APPROVALS)
def test_an_approval_in_other_words_is_one(verdict):
    assert reviews.approves(verdict)
    assert not reviews.objects(verdict)


def test_the_site_reads_a_verdict_as_python_does():
    words = (Path(__file__).parents[1] / "web" / "src" / "snapshotWords.ts").read_text(encoding="utf-8")
    assert f"const QUALIFIES = /{reviews._QUALIFIES}/;" in words
    # the marks that set a comment off, the full stop at its end among them, as _parts
    assert f"const MARKS = /{reviews._MARKS}/g;" in words and "." in reviews._MARKS


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    folder = tmp_path / "paper"
    folder.mkdir()
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text(tomli_w.dumps({
        "project": {"id": "ann/rates", "name": "Rates", "description": "A small paper project.", "readme": "README.md"},
        "claims": {"slope": {"name": "Slope", "body": "A [79 bps](#slope) positive slope.", "data": {"slope": {"value": 79.0, "unit": "bps"}}}},
        "policy": {"reviews": [{"label": "The numbers are approved", "kinds": ["claim"], "scope": "value", "min_count": 1}]},
    }), encoding="utf-8", newline="\n")
    for args in (["init", "--quiet", "-b", "main"], ["add", "-A"], ["commit", "--quiet", "-m", "The paper"]):
        subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)
    return folder


def _run(folder, *arguments):
    return CliRunner().invoke(main, [*arguments, "--project-dir", str(folder)], catch_exceptions=False)


@pytest.mark.parametrize("verdict", ["accepted with changes", "approved with minor changes", "passed with conditions"])
def test_a_rule_is_not_met_by_an_approval_with_changes(paper, verdict):
    assert _run(paper, "review", "add", "claim/slope", "--scope", "text", "--verdict", verdict, "--set", "reviewer=bob").exit_code == 0
    checked = _run(paper, "run", "--check")
    assert checked.exit_code == 1 and "claim/slope needs a text review." in checked.output, checked.output
    assert f"claim/slope   bob (ai) says “{verdict}”" in _run(paper, "review", "ls").output
    audited = _run(paper, "audit")
    assert audited.exit_code == 1 and "✗ claim/slope" in audited.output, audited.output


def test_a_rule_is_met_by_an_approval_with_a_full_stop(paper):
    assert _run(paper, "review", "add", "claim/slope", "--scope", "text", "--verdict", "Approved.", "--set", "reviewer=bob").exit_code == 0
    checked = _run(paper, "run", "--check")
    assert checked.exit_code == 0, checked.output
    audited = _run(paper, "audit")
    assert audited.exit_code == 0 and "✓ claim/slope" in audited.output, audited.output
