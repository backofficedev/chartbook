"""Two branches of one project that each moved a pin, and the merge of the two."""

import shlex
import subprocess
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import _say, config, lock, snapshot
from chartbook.cli import main
from tests.test_lock_by_kind import _git


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    return tmp_path.resolve()


def _upstream(work: Path, name: str, value: int) -> str:
    """A new snapshot of a pipeline, all of whose rows are other ones; its commit."""
    folder = work / name
    if not folder.exists():
        folder.mkdir()
        _git(folder, "init", "-q", "-b", "main")
        (folder / "chartbook.toml").write_text(tomli_w.dumps({
            "project": {"id": f"acme/{name}", "lock_outputs": False},
            "dataframes": {"d": {"path": "./_o/d.parquet", "docs": "D"}},
        }), encoding="utf-8")
        (folder / "README.md").write_text("# U\n", encoding="utf-8")
        (folder / ".gitignore").write_text("/_o/\n", encoding="utf-8")
        (folder / "_o").mkdir()
    (folder / "v.txt").write_text(str(value), encoding="utf-8")
    pl.DataFrame({"a": [value]}).write_parquet(folder / "_o" / "d.parquet")
    commit = _commit(folder)
    snapshot.make(folder)
    return commit


def _commit(folder: Path) -> str:
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", "c")
    return _git(folder, "rev-parse", "HEAD").strip()


def _say_in(folder: Path, monkeypatch, line: str, code: int = 0) -> str:
    monkeypatch.chdir(folder)
    done = CliRunner().invoke(main, shlex.split(line))
    assert done.exit_code == code, done.output
    return done.output


def _reads(folder: Path, names: tuple) -> None:
    (folder / "chartbook.toml").write_text(
        tomli_w.dumps({
            "project": {"id": "acme/r"}, "scripts": {"build": "git --version"}, "dependencies": {f"acme/{name}": {} for name in names},
            "dataframes": {"out": {"path": "./_o/out.parquet", "docs": "O"}},
        }), encoding="utf-8")


def _built(folder: Path, value: int) -> None:
    """Its own output, locked: made from what it reads, it is another one on each branch, and there git cannot join the lockfile."""
    (folder / "_o").mkdir(exist_ok=True)
    pl.DataFrame({"a": [value]}).write_parquet(folder / "_o" / "out.parquet")
    lock.lock_outputs(folder, update=True, as_is=True)


def _reader(work: Path, names: tuple = ("a", "b")) -> Path:
    folder = work / "r"
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "main")
    (folder / "README.md").write_text("# R\n", encoding="utf-8")
    (folder / ".gitignore").write_text("/_o/\n", encoding="utf-8")
    _reads(folder, names)
    lock.pin(folder)
    _built(folder, 0)
    _commit(folder)
    return folder


def _pinned(folder: Path) -> dict:
    return {entry["id"].removeprefix("acme/"): entry["location"]["commit"] for entry in lock.read_lock(folder).dependencies}


def _on_a_branch(folder: Path, name: str, *moved: str) -> None:
    _git(folder, "checkout", "-q", "-b", name, "main")
    if moved:
        lock.update(folder, moved)
    _built(folder, len(name))
    _commit(folder)


def _conflict(folder: Path, branch: str, how: str = "merge") -> None:
    done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", how, branch], capture_output=True, text=True)
    assert done.returncode, "git joined them"
    assert (folder / lock.LOCK_FILE).read_text(encoding="utf-8").count("<<<<<<<"), done.stdout + done.stderr


def _typed(said: str) -> list:
    return [line.strip() for line in said.splitlines() if line.startswith("  ") and line.strip().startswith(("git ", "chartbook "))]


class TestEachSideMovedAnotherPin:
    """`git checkout --ours chartbook.lock` let the pin that a colleague had moved fall back to the old one, and every check said OK."""

    @pytest.fixture
    def merged(self, work):
        for name in ("a", "b"):
            _upstream(work, name, 1)
        folder = _reader(work)
        new = {name: _upstream(work, name, 2) for name in ("a", "b")}
        _on_a_branch(folder, "mine", "acme/a")
        _on_a_branch(folder, "theirs", "acme/b")
        _git(folder, "checkout", "-q", "mine")
        return folder, new

    @pytest.mark.parametrize("how", ["merge", "rebase", "cherry-pick"])
    @pytest.mark.parametrize("side", ["--ours", "--theirs"])
    @pytest.mark.parametrize("typed", ["lock inputs", "run"])
    def test_both_moves_stay(self, merged, monkeypatch, how, side, typed):
        folder, new = merged
        _conflict(folder, "theirs", how)
        _git(folder, "checkout", side, lock.LOCK_FILE)
        assert _pinned(folder) != new, "one side of the file has the move of one"
        said = _say_in(folder, monkeypatch, typed)
        assert _pinned(folder) == new
        assert said.count("From the other side of the merge, which alone changed it: now at ") == 1
        again = _say_in(folder, monkeypatch, "lock inputs")
        assert "other side" not in again and _pinned(folder) == new

    def test_in_a_worktree(self, merged, work, monkeypatch):
        folder, new = merged
        _git(folder, "worktree", "add", "-q", str(work / "tree"), "-b", "in_tree", "mine")
        _conflict(work / "tree", "theirs")
        _git(work / "tree", "checkout", "--ours", lock.LOCK_FILE)
        _say_in(work / "tree", monkeypatch, "lock inputs")
        assert _pinned(work / "tree") == new

    def test_the_lines_that_are_printed_do_it(self, merged, monkeypatch):
        folder, new = merged
        _conflict(folder, "theirs")
        said = _say_in(folder, monkeypatch, "lock inputs", code=1)
        lines = _typed(said)
        assert [line.split()[0] for line in lines] == ["git", "chartbook", "chartbook", "chartbook", "git"], said
        for line in lines[:2]:
            program, *rest = shlex.split(line)
            if program == "git":
                _git(folder, *rest)
            else:
                _say_in(folder, monkeypatch, shlex.join(rest))
        assert _pinned(folder) == new

    def test_json_has_what_is_said(self, merged, monkeypatch):
        import json

        folder, new = merged
        _conflict(folder, "theirs")
        _git(folder, "checkout", "--ours", lock.LOCK_FILE)
        monkeypatch.chdir(folder)
        events = json.loads(CliRunner().invoke(main, ["lock", "inputs", "--json"]).stdout)["result"]["events"]
        assert [(one["dependency"], one["detail"]) for one in events if one["status"] == "other_side"] == [("acme/b", new["b"])]

    def test_with_the_merge_done_nothing_is_taken(self, merged, monkeypatch):
        folder, _ = merged
        _conflict(folder, "theirs")
        _git(folder, "checkout", "--ours", lock.LOCK_FILE)
        before = _pinned(folder)
        _commit(folder)
        assert "other side" not in _say_in(folder, monkeypatch, "lock inputs")
        assert _pinned(folder) == before


def test_a_dependency_that_only_the_other_side_has_is_pinned_as_there(work, monkeypatch):
    """It was pinned anew, from a newest snapshot that nobody had looked at."""
    for name in ("a", "b"):
        _upstream(work, name, 1)
    folder = _reader(work, ("a",))
    _git(folder, "checkout", "-q", "-b", "theirs")
    _reads(folder, ("a", "b"))
    lock.pin(folder)
    _built(folder, 9)
    _commit(folder)
    as_there = _pinned(folder)["b"]
    _upstream(work, "a", 2)
    _on_a_branch(folder, "mine")
    _upstream(work, "b", 2)
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", "merge", "theirs"], capture_output=True)
    _git(folder, "checkout", "--ours", lock.LOCK_FILE)
    _reads(folder, ("a", "b"))
    said = _say_in(folder, monkeypatch, "lock inputs")
    assert _pinned(folder)["b"] == as_there, said


def test_a_pin_that_both_sides_moved_is_kept_and_the_other_is_named(work, monkeypatch):
    _upstream(work, "a", 1)
    folder = _reader(work, ("a",))
    mine = _upstream(work, "a", 2)
    _on_a_branch(folder, "mine", "acme/a")
    theirs = _upstream(work, "a", 3)
    _on_a_branch(folder, "theirs", "acme/a")
    _git(folder, "checkout", "-q", "mine")
    _conflict(folder, "theirs")
    for side, here, there in (("--ours", mine, theirs), ("--theirs", theirs, mine)):
        _git(folder, "checkout", side, lock.LOCK_FILE)
        said = _say_in(folder, monkeypatch, "lock inputs")
        assert f"kept at {here[:7]}, and the other side has {there[:7]}" in said and _pinned(folder) == {"a": here}
        other = "--theirs" if side == "--ours" else "--ours"
        assert f"    git checkout {other} chartbook.lock\n    chartbook lock inputs\n" in said


def test_what_to_do_about_several_problems_of_one_cause_is_said_once():
    advice = "To put it back:\n  chartbook lock inputs"
    assert _say.advice_once([f"a: no\n{advice}", "b: wrong", f"c: no\n{advice}", "d\nother"]) == ["a: no", "b: wrong", f"c: no\n{advice}", "d\nother"]
