"""The audit fails a claim whose text has a link that cannot be read, as ``chartbook run --check`` does.

``[9.99%](cb:claims/slope#slope)`` (the kind in the plural) and
``[9.99%](cb:rate:claim/slope#slope)`` (a pipeline that is no dependency)
name no value, so the number is held to nothing. ``chartbook run --check``
said so and failed; ``chartbook audit`` answered ``OK``, with ``numbers
match`` on the claim's line, and exit code 0.
"""

from __future__ import annotations

import json
import subprocess

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main

UNREAD = {
    "[9.99%](cb:claims/slope#slope)": "Unknown kind 'claims'",
    "[9.99%](cb:slope#slope)": "must include an explicit asset kind",
    "[9.99%](cb:rate:claim/slope#slope)": "Pipeline 'rate' referenced by 'cb:rate:claim/slope#slope' is not declared in [dependencies]",
    "[9.99%](cb:ann/other:claim/slope#slope)": "is not declared in [dependencies]",
    "[9.99%](#slope#x)": "has an invalid part after '#'",
}


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))

    def made(link: str):
        folder = tmp_path / "paper"
        folder.mkdir(exist_ok=True)
        (folder / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
        (folder / "chartbook.toml").write_text(tomli_w.dumps({
            "project": {"id": "ann/rates", "name": "Rates", "description": "A small paper project.", "readme": "README.md"},
            "claims": {"slope": {"name": "Slope", "body": f"A {link} positive slope.", "data": {"slope": {"value": 79.0, "unit": "bps"}}}},
        }), encoding="utf-8", newline="\n")
        if not (folder / ".git").exists():
            for args in (["init", "--quiet", "-b", "main"], ["add", "-A"], ["commit", "--quiet", "-m", "The paper"]):
                subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)
        return folder

    return made


def _run(folder, *arguments):
    return CliRunner().invoke(main, [*arguments, "--project-dir", str(folder)], catch_exceptions=False)


@pytest.mark.parametrize("link", UNREAD)
def test_the_audit_fails_where_the_check_does(paper, link):
    folder = paper(link)
    checked = _run(folder, "run", "--check")
    assert checked.exit_code == 1 and UNREAD[link] in checked.output, checked.output
    audited = _run(folder, "audit")
    assert audited.exit_code == 1, audited.output
    assert "Audit of ann/rates: FAILED" in audited.output and "✗ claim/slope" in audited.output and "numbers match" not in audited.output, audited.output
    assert UNREAD[link] in audited.output, audited.output
    answer = json.loads(_run(folder, "audit", "--json").output)
    (claim,) = answer["result"]["assets"]
    assert (answer["ok"], answer["result"]["passed"], claim["passed"], claim["inline_passed"]) == (False, False, False, False), answer
    assert any(UNREAD[link] in said for said in claim["inline_errors"]), claim["inline_errors"]


def test_a_claim_whose_links_are_read_still_passes(paper):
    audited = _run(paper("[79 bps](#slope)"), "audit")
    assert audited.exit_code == 0 and "numbers match" in audited.output, audited.output


def test_a_link_to_a_claim_that_is_not_there_is_said_once(paper):
    audited = _run(paper("[9.99%](cb:claim/slop#slope)"), "audit")
    assert audited.exit_code == 1, audited.output
    assert audited.output.count("cb:claim/slop#slope") == 1, audited.output
