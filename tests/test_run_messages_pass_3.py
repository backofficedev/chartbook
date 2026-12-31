"""Run and snapshot messages found by the third overnight pass (2026-12-05).

- A build that writes to its own source was told "built", and every snapshot after it refused.
- The "not committed" refusals said nothing of .gitignore.
- `run --snapshot` in a pipeline that declares nothing built first, then said its ID twice.
- `chartbook run ''` gave a nonsense hint.
"""

import os

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from tests.fixtures import _git
from tests.test_run_builds_and_snapshot_is_typed import (  # noqa: F401 - fixtures among them
    DEMO,
    _committed,
    _folder,
    _run,
    _snapshot,
    store,
    work,
)

posix = pytest.mark.posix


@posix
def test_a_build_that_changes_its_own_source_is_told_so(work, store, monkeypatch):
    demo = _folder(work / "demo", {**DEMO, "scripts": {"build": "echo a,b > out.csv; date +%s%N >> stamp.txt"}})
    (demo / "stamp.txt").write_text("0\n", encoding="utf-8")
    _committed(demo)
    monkeypatch.chdir(demo)
    result = _run()
    assert result.exit_code == 0, result.output
    assert "acme/demo: its build changed source files: stamp.txt." in result.output
    assert "add them to .gitignore" in result.output
    assert "Commit, then build once more and put it in your catalog" in result.output


@posix
def test_after_one_more_build_that_changes_nothing_the_snapshot_is_taken(work, store, monkeypatch):
    """The run ended with `chartbook snapshot`, which was then refused."""
    demo = _folder(work / "demo", {**DEMO, "scripts": {"build": "echo a,b > out.csv; cp out.csv picture.txt"}})
    (demo / "picture.txt").write_text("old\n", encoding="utf-8")
    _committed(demo)
    monkeypatch.chdir(demo)
    said = _run().output
    assert said.index("  chartbook run\n") < said.index("  chartbook snapshot\n")
    _git(demo, "commit", "-qam", "The picture")
    assert _run().exit_code == 0
    result = _snapshot()
    assert result.exit_code == 0, result.output


@posix
def test_a_build_that_leaves_its_source_alone_is_told_nothing_of_it(work, store, monkeypatch):
    demo = _committed(_folder(work / "demo"))
    monkeypatch.chdir(demo)
    result = _run()
    assert result.exit_code == 0 and "changed source files" not in result.output


@posix
def test_not_committed_refusals_name_gitignore(work, store, monkeypatch):
    demo = _committed(_folder(work / "demo", ignored=""))
    monkeypatch.chdir(demo)
    result = _run("--snapshot")
    assert result.exit_code == 1
    assert "add them to .gitignore; then `chartbook run --snapshot` again" in result.output, result.output
    result = _snapshot()
    assert result.exit_code == 1 and "belongs in .gitignore" in result.output, result.output


@posix
def test_the_lockfile_alone_gets_no_gitignore_hint(work, store, monkeypatch):
    from chartbook.snapshot import _ignore_hint

    assert _ignore_hint(["?? chartbook.lock"]) == ""
    assert _ignore_hint([" M make.py"]) == ""
    assert "belongs in .gitignore" in _ignore_hint(["?? build.log"])


@posix
def test_run_snapshot_of_a_pipeline_that_declares_nothing_builds_nothing(work, store, monkeypatch):
    demo = _committed(_folder(work / "demo", {"project": {"id": "acme/z"}, "scripts": {"build": "echo ran >> build.log"}}))
    monkeypatch.chdir(demo)
    result = _run("--snapshot")
    assert result.exit_code == 1
    assert "declares nothing with a path, so `--snapshot` has nothing to take a snapshot of" in result.output
    assert not (demo / "build.log").exists()
    assert "acme/z: acme/z" not in result.output


def test_an_empty_script_name_is_refused(work, store, monkeypatch):
    demo = _committed(_folder(work / "demo"))
    monkeypatch.chdir(demo)
    result = CliRunner().invoke(main, ["run", ""])
    assert result.exit_code == 2 and "The script's name is empty" in result.output
