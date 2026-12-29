"""A review of a dependency's claim, where nothing pins the dependency, is compared with nothing: it is neither held nor out of date.

With no ``chartbook.lock``, ``chartbook audit`` said that nothing is pinned,
and three lines below that the numbers of ``acme/up:claim/peak`` "changed
since" their review. Nobody could know that: they had not changed.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main

UP = """\
[project]
id = "acme/up"
name = "Up"

[claims.peak]
name = "Peak"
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

[claims.spread]
name = "Spread"
body = "The spread was [1.0%](#s)."
depends_on = ["acme/up:claim/peak"]

[claims.spread.data]
s = { value = 1.0, unit = "pct" }
"""


def _project(folder: Path, manifest: str) -> Path:
    folder.mkdir()
    (folder / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# A project\n", encoding="utf-8", newline="\n")
    _commit(folder, new=True)
    return folder


def _commit(folder: Path, new: bool = False) -> None:
    for words in ([["init", "-q"]] if new else []) + [["add", "-A"], ["commit", "-qm", "work"]]:
        subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *words], cwd=folder, check=True, capture_output=True)


def _run(folder: Path, *typed: str):
    return CliRunner().invoke(main, [*typed, "--project-dir", str(folder)], catch_exceptions=False)


@pytest.fixture(params=["{}", '{ path = "../up" }'], ids=["by its ID", "by a path"])
def down(tmp_path, monkeypatch, request) -> Path:
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    up = _project(tmp_path / "up", UP)
    assert _run(up, "snapshot", "--as-is").exit_code == 0
    folder = _project(tmp_path / "down", DOWN.replace("{}", request.param))
    assert _run(folder, "lock", "inputs").exit_code == 0
    added = _run(folder, "review", "add", "acme/up:claim/peak", "--verdict", "approved", "--set", "reviewer=Ann")
    assert added.exit_code == 0, added.output
    _commit(folder)
    return folder


def test_it_is_neither_held_nor_out_of_date(down):
    held = _run(down, "audit", "claim/spread").output
    assert "numbers reviewed by Ann (approved)" in held, held
    (down / "chartbook.lock").unlink()
    for typed in (["audit"], ["audit", "claim/spread"]):
        said = " ".join(_run(down, *typed).output.split())
        assert "so nothing is pinned" in said, said
        assert "changed since" not in said and "out of date" not in said and "upstream, not reviewed" not in said, said
        if "path" in (down / "chartbook.toml").read_text(encoding="utf-8"):  # by its ID, all that rests on it is said to be unchecked, once
            assert "with a review that cannot be checked until it is built or pinned: acme/up:claim/peak" in said, said
    assert "the review by Ann (approved) cannot be checked until this is built or pinned" in said, said
    ran = _run(down, "audit", "--json").stdout
    (claim,) = json.loads(ran[ran.index("{"):])["result"]["assets"]
    (upstream,) = [one for one in claim["cone"] if one["id"] == "acme/up:claim/peak"]
    assert (len(upstream["unbuilt"]), upstream["stale_value"], upstream["current_value"]) == (1, [], []), upstream


def test_one_that_did_change_is_still_out_of_date(down):
    """The pin moved to a snapshot where the number is another: that is known, and said."""
    up = down.parent / "up"
    (up / "chartbook.toml").write_text(UP.replace("4.31", "4.40"), encoding="utf-8", newline="\n")
    _commit(up)
    assert _run(up, "snapshot", "--as-is").exit_code == 0
    assert _run(down, "lock", "inputs", "--update").exit_code == 0
    said = _run(down, "audit").output
    assert "acme/up:claim/peak   the review of its numbers is out of date: they changed since" in said, said
