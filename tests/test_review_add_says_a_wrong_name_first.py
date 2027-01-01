"""``chartbook review add`` says a wrong asset name before it asks for a verdict.

``chartbook review add claim/slop`` answered that the review has no verdict,
with the line to type: ``chartbook review add claim/slop --scope text --verdict approved``.
Typed, that line then said that ``claim/slop`` is no asset.
"""

from __future__ import annotations

import json

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    folder = tmp_path / "paper"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(tomli_w.dumps({
        "project": {"id": "ann/rates"},
        "claims": {"slope": {"body": "A [79 bps](#slope) positive slope.", "data": {"slope": {"value": 79.0, "unit": "bps"}}}},
    }), encoding="utf-8", newline="\n")
    return folder


def _run(folder, *arguments):
    return CliRunner().invoke(main, ["review", "add", *arguments, "--project-dir", str(folder)], catch_exceptions=False)


NO_ASSET = "'ann/rates:claim/slop' is no asset of this project"


@pytest.mark.parametrize("more", [[], ["--set", "reviewer=bob"], ["--verdict", "approved"], ["--verdict", "approved", "--set", "reviewer=bob"]])
def test_a_wrong_name_is_said_whatever_else_the_review_lacks(paper, more):
    said = _run(paper, "claim/slop", *more)
    assert said.exit_code == 1 and NO_ASSET in said.output and "no verdict" not in said.output and "git has no name" not in said.output, said.output


def test_a_wrong_name_is_the_error_in_json(paper):
    said = _run(paper, "claim/slop", "--json")
    answer = json.loads(said.stdout or said.stderr)
    assert not answer["ok"] and NO_ASSET in answer["error"]["message"], answer


def test_a_name_with_no_kind_is_said_before_the_verdict(paper):
    said = _run(paper, "slope")
    assert said.exit_code == 1 and "write 'claim/slope'" in said.output and "no verdict" not in said.output, said.output


def test_a_right_name_is_asked_for_its_verdict_and_then_for_its_reviewer(paper):
    said = _run(paper, "claim/slope", "--scope", "text")
    assert said.exit_code == 1 and "this one has no verdict" in said.output and "  chartbook review add claim/slope " in said.output, said.output
    said = _run(paper, "claim/slope", "--scope", "text", "--verdict", "approved")
    assert said.exit_code == 1 and "git has no name for you here" in said.output, said.output
    assert _run(paper, "claim/slope", "--scope", "text", "--verdict", "approved", "--set", "reviewer=bob").exit_code == 0
