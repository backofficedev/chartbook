"""A verdict approves when it begins with a word of approval and nothing in it negates or qualifies that.

``approved in principle``, ``checked and wrong`` and ``verified incorrect``
counted as approvals: a ``[[policy.reviews]]`` rule was met by them, and
the audit gave the claim its ``✓``. ``Approved: all good`` counted for
nothing. What follows a colon, a dash or a comma, or stands in brackets,
is a comment, and is read by the same rule.

``web/test/verdict_cases.json`` is one table of cases, read here and by the
site's tests (``web/test/snapshotWords.test.ts``), so that the two cannot
drift.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, reviews
from chartbook.cli import main

WEB = Path(__file__).parents[1] / "web"
CASES = json.loads((WEB / "test" / "verdict_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[case["verdict"] or "(empty)" for case in CASES])
def test_a_verdict_is_read_as_the_table_says(case):
    verdict = case["verdict"]
    assert reviews.approves(verdict) is case["approves"]
    assert reviews.taken_back_by(verdict) == case["taken_back_by"]
    # The colour a site gives it, by the same rule: an approval taken back is told from a word nothing knows
    assert case["approves"] is (case["tone"] == "good")
    assert (case["taken_back_by"] is not None) <= (case["tone"] == "warn")
    assert reviews.objects(verdict) is (case["tone"] in ("warn", "bad"))


def test_the_table_has_the_cases_that_were_read_wrongly():
    said = {case["verdict"]: case["approves"] for case in CASES}
    assert [said[v] for v in ("approved in principle", "checked and wrong", "verified incorrect", "Approved: but fix the unit", "approved - not the footnote")] == [False] * 5
    assert said["Approved: all good"] and said["approved (second pass)"]



def test_changes_asked_for_and_faults_found_are_no_approval():
    """Found by a review: these met a rule, and were said nowhere."""
    said = {case["verdict"]: case["taken_back_by"] for case in CASES}
    assert said["approved; changes requested"] == "changes requested" and said["checked, problems in row 3"] == "problems"
    # "no" at the end of a sentence says no, and asks for nothing only in one breath with what it asks nothing of
    assert said["Verified: no. Errors in table 2"] == "no" and said["approved, no problems, no errors"] is None


def test_what_is_no_text_approves_nothing():
    assert not any(map(reviews.approves, [None, 3, True, ["approved"], {"verdict": "approved"}]))
    assert all(reviews.taken_back_by(value) is None for value in (None, 3, True, ["approved"]))


def test_the_site_reads_a_verdict_by_the_same_patterns():
    words = (WEB / "src" / "snapshotWords.ts").read_text(encoding="utf-8")
    for name, pattern, flags in (("APPROVES", reviews._APPROVES, ""), ("ASKS_NOTHING", reviews._ASKS_NOTHING, "g"), ("NEGATES", reviews._NEGATES, ""), ("QUALIFIES", reviews._QUALIFIES, ""),
                                 ("MARKS", reviews._MARKS, "g"), ("BLANKS", reviews._BLANKS, "g")):
        assert f"const {name} = /{pattern}/{flags};" in words, name
    assert f"const REFUSES = /{reviews._OBJECTS.partition('|^(')[0]}/;" in words
    assert f"const ASKS = /^({reviews._OBJECTS.partition('|^(')[2]}/;" in words


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    folder = tmp_path / "paper"
    folder.mkdir()
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    claim = {"name": "Slope", "body": "A [79 bps](#slope) positive slope.", "data": {"slope": {"value": 79.0, "unit": "bps"}}}
    (folder / "chartbook.toml").write_text(tomli_w.dumps({
        "project": {"id": "ann/rates", "name": "Rates", "description": "A small paper project.", "readme": "README.md"},
        "claims": {"slope": claim, "level": {**claim, "name": "Level"}, "curve": {**claim, "name": "Curve"}},
        "policy": {"reviews": [{"label": "The numbers are approved", "kinds": ["claim"], "scope": "value", "min_count": 1}]},
    }), encoding="utf-8", newline="\n")
    for args in (["init", "--quiet", "-b", "main"], ["add", "-A"], ["commit", "--quiet", "-m", "The paper"]):
        subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)
    return folder


def _run(folder, *arguments):
    return CliRunner().invoke(main, [*arguments, "--project-dir", str(folder)], catch_exceptions=False)


def _review(folder, claim, verdict, reviewer="bob"):
    assert _run(folder, "review", "add", f"claim/{claim}", "--scope", "text", "--verdict", verdict, "--set", f"reviewer={reviewer}").exit_code == 0


SAID = [
    "2 verdicts begin as an approval and are not counted as one. A plain approval counts: `--verdict approved`.",
    '  ! "approved in principle": "in principle" takes it back (2 reviews)',
    '  ! "checked and wrong": "wrong" takes it back (1 review)',
]


def test_an_approval_taken_back_meets_no_rule_and_is_said_once_for_each_verdict(paper):
    _review(paper, "slope", "approved in principle")
    _review(paper, "level", "Approved in principle")  # the same cause, on another asset: one line
    _review(paper, "curve", "checked and wrong", "cy")
    audited = _run(paper, "audit")
    assert audited.exit_code == 1 and "✗ claim/slope" in audited.output and "✓" not in audited.output, audited.output
    assert "\n".join(SAID) in audited.output, audited.output
    assert audited.output.count("takes it back") == 2
    listed = _run(paper, "review", "ls")
    assert "\n".join(SAID) in listed.output and "✓" not in listed.output, listed.output
    for command in (["audit"], ["review", "ls"]):
        answer = json.loads(_run(paper, *command, "--json").output)["result"]
        assert answer["verdicts_not_counted"] == [
            {"verdict": "approved in principle", "taken_back_by": "in principle", "review_count": 2},
            {"verdict": "checked and wrong", "taken_back_by": "wrong", "review_count": 1},
        ], command


def test_an_approval_with_a_comment_meets_a_rule_and_nothing_is_said_of_it(paper):
    for claim, verdict in (("slope", "Approved: all good"), ("level", "approved (second pass)"), ("curve", "approved, no comments")):
        _review(paper, claim, verdict)
    audited = _run(paper, "audit")
    assert audited.exit_code == 0 and audited.output.count("✓") == 3 and "not counted" not in audited.output, audited.output
    assert json.loads(_run(paper, "review", "ls", "--json").output)["result"]["verdicts_not_counted"] == []
    assert "not counted" not in _run(paper, "review", "ls").output


def test_the_audit_says_it_of_an_asset_no_claim_rests_on(paper):
    (paper / "net.bin").write_bytes(b"weights")
    with (paper / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as manifest:
        manifest.write('\n[models.net]\nname = "Net"\npath = "./net.bin"\ndocs = "A model."\n')
    assert _run(paper, "review", "add", "model/net", "--verdict", "approved in principle", "--set", "reviewer=bob").exit_code == 0
    said = [SAID[0].replace("2 verdicts begin", "1 verdict begins").replace("are not counted", "is not counted"), SAID[1].replace("2 reviews", "1 review")]
    assert "\n".join(said) in _run(paper, "audit").output, _run(paper, "audit").output
    assert json.loads(_run(paper, "audit", "--json").output)["result"]["verdicts_not_counted"] == [
        {"verdict": "approved in principle", "taken_back_by": "in principle", "review_count": 1},
    ]
    assert "takes it back" not in _run(paper, "audit", "claim/slope").output  # an audit of one claim is of that claim
