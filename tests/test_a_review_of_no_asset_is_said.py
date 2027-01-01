"""A review of an asset that there is not is said, with its file: one of a dependency's too.

``up:claim/levle``, a typo for a dependency's claim, or one that its owner
has renamed since, counted for nothing and nobody was told: ``chartbook
audit``, ``chartbook review ls`` and ``chartbook run --check`` said it of
this pipeline's own assets only.
"""

from __future__ import annotations

import json
import subprocess

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main


def _git(folder, *args):
    subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)


def _project(folder, **tables):
    folder.mkdir()
    (folder / "README.md").write_text("# A project\n", encoding="utf-8", newline="\n")
    (folder / "chartbook.toml").write_text(tomli_w.dumps(tables), encoding="utf-8", newline="\n")
    for args in (["init", "--quiet", "-b", "main"], ["add", "-A"], ["commit", "--quiet", "-m", "It"]):
        _git(folder, *args)
    return folder


def _claim(name):
    return {name: {"name": name.title(), "body": f"It is [4.2 pct](#{name}).", "data": {name: {"value": 4.2, "unit": "pct"}}}}


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    _project(tmp_path / "up", project={"id": "ann/up", "name": "Up", "description": "Upstream."}, claims=_claim("level"))
    folder = _project(
        tmp_path / "paper", project={"id": "ann/paper", "name": "Paper", "description": "A paper."}, claims=_claim("slope"),
        dependencies={"up": {"path": "../up", "mode": "results"}},
    )
    assert _run(folder, "lock", "inputs").exit_code == 0
    for asset in ("claim/slope", "up:claim/level"):
        assert _run(folder, "review", "add", asset, "--scope", "text", "--verdict", "approved", "--set", "reviewer=bob").exit_code == 0
    return folder


def _run(folder, *arguments):
    return CliRunner().invoke(main, [*arguments, "--project-dir", str(folder)], catch_exceptions=False)


def _misspell(folder, name, was, now):
    file = folder / "reviews" / f"{name}.toml"
    text = file.read_text(encoding="utf-8")
    assert f'asset = "{was}"' in text
    file.write_text(text.replace(f'asset = "{was}"', f'asset = "{now}"'), encoding="utf-8", newline="\n")


FOR_NOTHING = "so this review counts for nothing."


@pytest.mark.parametrize(("name", "was", "now", "said"), [
    ("slope", "claim/slope", "claim/slop", "asset 'claim/slop' is not an asset ann/paper declares"),
    ("level", "up:claim/level", "up:claim/levle", "asset 'up:claim/levle' is not an asset chartbook.lock pins from up"),
    ("level", "up:claim/level", "ann/up:claim/levle", "asset 'up:claim/levle' is not an asset chartbook.lock pins from up"),
    ("level", "up:claim/level", "ann/other:claim/level", "asset 'ann/other:claim/level' is of ann/other, which is no dependency of ann/paper"),
])
def test_a_review_of_no_asset_is_said_with_its_file(paper, name, was, now, said):
    assert _run(paper, "audit").exit_code == 0
    _misspell(paper, name, was, now)
    line = f"reviews/{name}.toml: {said}, {FOR_NOTHING}"
    audited, listed = _run(paper, "audit"), _run(paper, "review", "ls")
    assert audited.exit_code == 1 and audited.output.count(line) == 1, audited.output
    what = "If it was renamed, correct the `asset` line. If it is gone, delete the file."
    assert f"Reviews of 1 asset that is not there:\n  ! {line} {what}\n" in listed.output, listed.output
    assert f"{said}, {FOR_NOTHING}" in _run(paper, "run", "--check").output
    for command in (["audit"], ["review", "ls"]):
        assert json.loads(_run(paper, *command, "--json").stdout)["result"]["problems"] == [{"message": f"{line} {what}"}]
    # The audit of one claim is of that claim and what it rests on
    assert FOR_NOTHING not in _run(paper, "audit", "claim/slope").output


@pytest.mark.parametrize("what", ["renamed", "deleted"])
def test_the_reviews_of_one_asset_are_one_line_and_what_it_says_to_do_is_enough(paper, what):
    """Each review of a renamed claim was a line of its own, and none said what to do."""
    for who in ("cy", "di"):
        assert _run(paper, "review", "add", "claim/slope", "--scope", "text", "--verdict", "approved", "--set", f"reviewer={who}").exit_code == 0
    manifest, file = paper / "chartbook.toml", paper / "reviews" / "slope.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("[claims.slope", "[claims.incline"), encoding="utf-8", newline="\n")
    said = "asset 'claim/slope' is not an asset ann/paper declares, so its 3 reviews count for nothing. If it was renamed, correct the `asset` lines. If it is gone, delete the file."
    for command in (["audit"], ["run", "--check"], ["review", "ls"]):
        assert _run(paper, *command).output.count(said) == 1, command
    if what == "renamed":
        file.write_text(file.read_text(encoding="utf-8").replace('"claim/slope"', '"claim/incline"'), encoding="utf-8", newline="\n")
    else:
        file.unlink()
    audited = _run(paper, "audit")
    assert audited.exit_code == 0 and "for nothing" not in audited.output and ("text reviewed by" in audited.output) == (what == "renamed"), audited.output


def test_a_file_with_reviews_of_another_asset_too_is_not_to_be_deleted(paper):
    file = paper / "reviews" / "slope.toml"
    file.write_text(file.read_text(encoding="utf-8") + file.read_text(encoding="utf-8").replace("claim/slope", "claim/old"), encoding="utf-8", newline="\n")
    said = _run(paper, "audit").output
    assert "delete its `[[review]]` entry." in said and "delete the file" not in said, said


def test_a_claim_its_owner_renamed_leaves_a_review_of_nothing(paper):
    up = paper.parent / "up"
    text = (up / "chartbook.toml").read_text(encoding="utf-8")
    (up / "chartbook.toml").write_text(text.replace("[claims.level", "[claims.height"), encoding="utf-8", newline="\n")
    _git(up, "commit", "--quiet", "-am", "Renamed")
    assert FOR_NOTHING not in _run(paper, "audit").output  # what is pinned is there as it was
    assert _run(paper, "lock", "inputs", "--update").exit_code == 0
    assert f"reviews/level.toml: asset 'up:claim/level' is not an asset chartbook.lock pins from up, {FOR_NOTHING}" in _run(paper, "audit").output


def test_of_a_dependency_that_nothing_pins_nothing_is_said(paper):
    _misspell(paper, "level", "up:claim/level", "up:claim/levle")
    (paper / "chartbook.lock").unlink()
    said = _run(paper, "audit").output
    assert "chartbook.lock does not exist" in said and FOR_NOTHING not in said, said


def test_a_review_of_the_whole_dependency_is_of_no_one_asset(paper):
    assert _run(paper, "review", "add", "ann/up", "--verdict", "approved", "--set", "reviewer=cy").exit_code == 0
    said = _run(paper, "audit")
    assert said.exit_code == 0 and FOR_NOTHING not in said.output, said.output
