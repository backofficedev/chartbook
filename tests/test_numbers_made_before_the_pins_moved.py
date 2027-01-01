"""Pins that moved and no build since: the numbers in git are of the data before, and are not answered for as today's.

``chartbook lock inputs --update`` moves the pins. The claims' data files stay as the last build wrote them, and match the
text, so ``chartbook run --check`` and ``chartbook audit`` said OK, with the reviews that approved them, and
``chartbook audit claim/NAME`` named the new snapshot as what the old number rests on.
"""

from __future__ import annotations

import os
import json
import subprocess
import sys

import pytest
from click.testing import CliRunner

from chartbook import snapshot
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.fixtures import use_site

UP = """\
[project]
id = "acme/up"

[dataframes.series]
path = "series.csv"

[dataframes.other]
path = "other.csv"
"""
PAPER = """\
[project]
id = "acme/paper"

[scripts]
build = '"PYTHON" build.py'

[dependencies]
"acme/up" = {}

[claims.level]
name = "The level"
body = "The level is [LEVEL](#level)."
depends_on = ["acme/up:dataframe/series"]
data_path = "claims/level.toml"

[claims.other]
name = "Another"
body = "The other is [5](#level)."
depends_on = ["acme/up:dataframe/other"]
data_path = "claims/other.toml"
"""
BUILD = """\
from pathlib import Path

from chartbook import claims, data

for claim, frame in (("level", "series"), ("other", "other")):
    claims.write(claim, {"level": data.load(f"acme/up:{frame}").collect()["x"][-1]})
"""


def _put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _commit(folder, said):
    for words in (["init", "--quiet"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "--quiet", "--allow-empty", "-m", said]):
        subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True)


def _typed(*words):
    return CliRunner().invoke(main, list(words))


@pytest.fixture()
def work(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setenv("CHARTBOOK_STORE", str(root / "store"))
    monkeypatch.setenv("CHARTBOOK_CACHE", str(root / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    _put(root / "up" / "chartbook.toml", UP)
    _put(root / "up" / "other.csv", "x\n5\n")
    _upstream(root, 14)
    _put(root / "paper" / "chartbook.toml", PAPER.replace("PYTHON", sys.executable).replace("LEVEL", "14"))
    _put(root / "paper" / "build.py", BUILD)
    _put(root / "paper" / "README.md", "# Paper\n")
    monkeypatch.chdir(root / "paper")
    _commit(root / "paper", "Paper")
    assert _typed("run").exit_code == 0
    assert _typed("review", "add", "claim/level", "--scope", "text", "--verdict", "approved", "--set", "reviewer=carol").exit_code == 0
    _commit(root / "paper", "Built")
    return root


def _upstream(root, level):
    _put(root / "up" / "series.csv", f"x\n1\n{level}\n")
    _commit(root / "up", f"Level {level}")
    snapshot.make(root / "up", FolderStore(root / "store"), ask=False)


def _text(result):
    return " ".join(result.output.split())


def test_numbers_of_the_pins_before_fail_the_check_and_the_audit_until_the_build(work):
    assert _typed("run", "--check").exit_code == 0 and _typed("audit").exit_code == 0
    _upstream(work, 15)
    assert _typed("run", "--check").exit_code == 0  # the pin has not moved: the numbers are those of what is pinned
    assert _typed("lock", "inputs", "--update").exit_code == 0

    said = "the pins moved after the last build here (acme/up:dataframe/series), and the numbers of 1 claim are still the ones made before that"
    checked = _typed("run", "--check")
    assert checked.exit_code == 1 and f"{said}: claim/level. To build with the pins as they are now: chartbook run" in _text(checked), checked.output
    audited = _typed("audit")
    assert audited.exit_code == 1 and f"T{said[1:]}. To build" in _text(audited), audited.output
    assert "✗ claim/level made before the pins moved; text reviewed by carol (ai, approved)" in _text(audited)
    # What rests on a pin that did not move is as it was
    assert "claim/other numbers match" in _text(audited)
    assert _typed("audit", "claim/level").exit_code == 1 and _typed("audit", "claim/other").exit_code == 0
    assets = json.loads(_typed("audit", "--json").stdout)["result"]["assets"]
    assert [(one["id"], one["passed"], len(one["lock_errors"])) for one in assets] == [("acme/paper:claim/level", False, 1), ("acme/paper:claim/other", True, 0)]

    # The line it prints: the build finds the number that is wrong now
    built = _typed("run")
    assert "the text says '14', the data says '15'." in _text(built), built.output
    _put(work / "paper" / "chartbook.toml", (work / "paper" / "chartbook.toml").read_text(encoding="utf-8").replace("[14]", "[15]"))
    assert _typed("run").exit_code == 0
    assert _typed("run", "--check").exit_code == 0 and _typed("audit").exit_code == 0


def test_a_site_of_those_numbers_is_built_with_the_audits_words(work):
    """`chartbook docs build` said only `Built the site`, of a site whose numbers the audit fails."""
    use_site(writer="react")
    said = "Warning: acme/paper: the pins moved after the last build here (acme/up:dataframe/series), and the numbers of 1 claim are still the ones made before that: claim/level."
    _upstream(work, 15)
    assert "Warning" not in _text(_typed("docs", "build"))  # the pin has not moved
    assert _typed("lock", "inputs", "--update").exit_code == 0
    built = _typed("docs", "build")
    assert built.exit_code == 0 and said in _text(built), built.output


def test_a_colleagues_build_that_was_pulled_is_not_taken_for_ones_own_old_numbers(work):
    """Its commit has the new pins and the new numbers, and no build ran here: nothing says that the two are not of each other."""
    _upstream(work, 15)
    assert _typed("lock", "inputs", "--update").exit_code == 0
    pulled = work / "paper" / "claims" / "level.toml"
    _put(pulled, "level = 15\n")
    later = pulled.stat().st_mtime + 60  # git does not track it here, so its size and its second are what tell it from the build's
    os.utime(pulled, (later, later))
    _put(work / "paper" / "chartbook.toml", (work / "paper" / "chartbook.toml").read_text(encoding="utf-8").replace("[14]", "[15]"))
    assert _typed("run", "--check").exit_code == 0 and _typed("audit").exit_code == 0


def test_a_file_written_again_with_the_same_rows_is_no_new_number(work):
    _put(work / "up" / "series.csv", 'x\n"1"\n"14"\n')
    _commit(work / "up", "The same rows")
    snapshot.make(work / "up", FolderStore(work / "store"), ask=False)
    assert "moved" in _typed("lock", "inputs", "--update").output
    assert _typed("run", "--check").exit_code == 0 and _typed("audit").exit_code == 0


def test_a_claim_that_says_nothing_of_what_it_rests_on_may_be_one_of_them(work):
    manifest = work / "paper" / "chartbook.toml"
    _put(manifest, manifest.read_text(encoding="utf-8").replace('depends_on = ["acme/up:dataframe/other"]\n', ""))
    assert _typed("run").exit_code == 0
    _upstream(work, 15)
    assert _typed("lock", "inputs", "--update").exit_code == 0
    assert "the numbers of 2 claims are still the ones made before that: claim/level, claim/other." in _text(_typed("run", "--check"))
