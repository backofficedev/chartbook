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
    added = _run(folder, "review", "add", "acme/up:claim/peak", "--scope", "text", "--verdict", "approved", "--set", "reviewer=Ann")
    assert added.exit_code == 0, added.output
    _commit(folder)
    return folder


def test_it_is_neither_held_nor_out_of_date(down):
    held = _run(down, "audit", "claim/spread").output
    assert "text reviewed by Ann (ai, approved)" in held, held
    (down / "chartbook.lock").unlink()
    for typed in (["audit"], ["audit", "claim/spread"]):
        said = " ".join(_run(down, *typed).output.split())
        assert "so nothing is pinned" in said, said
        assert "changed since" not in said and "out of date" not in said and "upstream, not reviewed" not in said, said
        if "path" in (down / "chartbook.toml").read_text(encoding="utf-8"):  # by its ID, all that rests on it is said to be unchecked, once
            assert "with a review that cannot be checked until it is built or pinned: acme/up:claim/peak" in said, said
    assert "the review by Ann (ai, approved) cannot be checked until this is built or pinned" in said, said
    ran = _run(down, "audit", "--json").stdout
    (claim,) = json.loads(ran[ran.index("{"):])["result"]["assets"]
    (upstream,) = [one for one in claim["cone"] if one["id"] == "acme/up:claim/peak"]
    assert (len(upstream["unbuilt"]), upstream["stale_text"], upstream["current_text"]) == (1, [], []), upstream


def test_one_that_did_change_is_still_out_of_date(down):
    """The pin moved to a snapshot where the number is another: that is known, and said."""
    up = down.parent / "up"
    (up / "chartbook.toml").write_text(UP.replace("4.31", "4.40"), encoding="utf-8", newline="\n")
    _commit(up)
    assert _run(up, "snapshot", "--as-is").exit_code == 0
    assert _run(down, "lock", "inputs", "--update").exit_code == 0
    said = _run(down, "audit").output
    assert "acme/up:claim/peak   the review of its text is out of date: it changed since" in said, said


#: `chartbook.lock` pins a model by its file's hash, and has no hash of its definition, as of a dataframe
MODEL = """
[models.trend]
name = "Trend"
path = "./trend.json"
docs = "A straight line."
"""


@pytest.fixture(params=["{}", '{ path = "../up" }'], ids=["by its ID", "by a path"])
def adopting(tmp_path, monkeypatch, request) -> Path:
    """A project that adopts the reviews of what it reads, where the owner reviewed how a model is defined."""
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    up = _project(tmp_path / "up", UP + MODEL)
    (up / "trend.json").write_text('{"slope": 1}\n', encoding="utf-8", newline="\n")
    added = _run(up, "review", "add", "model/trend", "--scope", "method", "--verdict", "approved", "--set", "reviewer=Bea")
    assert added.exit_code == 0, added.output
    _commit(up)
    assert _run(up, "snapshot", "--as-is").exit_code == 0
    adopts = '\n[policy.dependencies]\nreviews = "adopt"\n'
    folder = _project(tmp_path / "down", DOWN.replace("{}", request.param).replace("claim/peak", "model/trend") + adopts)
    assert _run(folder, "lock", "inputs").exit_code == 0
    return folder


def test_a_pinned_asset_is_not_said_to_be_unpinned(adopting):
    """Its owner's review of its definition is there to read, and the snapshot that is pinned says whether it holds."""
    for typed in (["audit"], ["audit", "claim/spread"]):
        said = " ".join(_run(adopting, *typed).output.split())
        assert "built or pinned" not in said and "out of date" not in said, said
    if "path" not in (adopting / "chartbook.toml").read_text(encoding="utf-8"):
        assert "method reviewed by Bea (ai, approved)" in said, said


def test_a_definition_that_changed_upstream_is_out_of_date_here_as_there(adopting):
    up = adopting.parent / "up"
    text = (up / "chartbook.toml").read_text(encoding="utf-8").replace("A straight line.", "A curve.")
    (up / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
    _commit(up)
    assert _run(up, "snapshot", "--as-is").exit_code == 0
    assert "model/trend   the review of its method is out of date: it changed since" in _run(up, "audit").output
    assert _run(adopting, "lock", "inputs", "--update").exit_code == 0
    said = _run(adopting, "audit").output
    assert "built or pinned" not in said, said
    if "path" not in (adopting / "chartbook.toml").read_text(encoding="utf-8"):
        assert "acme/up:model/trend   the review of its method is out of date: it changed since" in said, said


CHART = """
[dataframes.daily]
name = "Daily"
path = "./daily.csv"

[charts.trend]
name = "Trend"
path = "./trend.html"
depends_on = ["dataframe/daily"]
"""


@pytest.mark.parametrize("declared", ['id = "acme/up"', 'path = "../up"'], ids=["by its ID", "by a path"])
def test_what_a_chart_is_made_from_goes_by_the_name_that_this_project_has_for_the_dependency(tmp_path, monkeypatch, declared):
    """No lockfile pins a chart: what it is made from is read from its snapshot, which has the dependency's own ID."""
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    up = _project(tmp_path / "up", UP + CHART)
    (up / "daily.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    (up / "trend.html").write_text("<p>up</p>\n", encoding="utf-8", newline="\n")
    _commit(up)
    assert _run(up, "snapshot", "--as-is").exit_code == 0
    named = DOWN.replace('[dependencies]\n"acme/up" = {}', f"[dependencies.rates]\n{declared}").replace("acme/up:claim/peak", "rates:chart/trend")
    folder = _project(tmp_path / "down", named)
    assert _run(folder, "lock", "inputs").exit_code == 0
    ran = _run(folder, "audit", "claim/spread")
    assert ran.exit_code == 0 and "rates:chart/trend at " in ran.output and "rates:dataframe/daily at " in ran.output, ran.output
