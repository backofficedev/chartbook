"""Two branches of one project that each moved a pin, and the merge of the two."""

import itertools
import os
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


@pytest.fixture(autouse=True)
def _each_snapshot_in_a_second_of_its_own(monkeypatch):
    """Two commits with a snapshot in one second are in the order of their hashes, and a fast computer makes several here."""
    from datetime import datetime, timedelta, timezone

    seconds = itertools.count()
    began = datetime.now(timezone.utc) - timedelta(hours=1)
    monkeypatch.setattr(snapshot, "_now", lambda: (began + timedelta(seconds=next(seconds))).strftime("%Y-%m-%dT%H:%M:%SZ"))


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

    @pytest.mark.parametrize("how", ["merge", "rebase"])
    @pytest.mark.parametrize("typed", ["lock --check", "lock inputs --check", "run --check", "run --frozen"])
    def test_a_check_before_it_is_joined_fails_and_names_the_line(self, merged, monkeypatch, how, typed):
        """Each of them said OK, with the colleague's pin back at the old one."""
        folder, new = merged
        _conflict(folder, "theirs", how)
        _git(folder, "checkout", "--ours", lock.LOCK_FILE)
        had = _pinned(folder)
        monkeypatch.chdir(folder)
        done = CliRunner().invoke(main, typed.split())
        back = next(name for name in new if had[name] != new[name])
        said = " ".join(done.output.split())
        assert done.exit_code == 1 and f"the other side of the merge alone changed its pin, to {new[back][:7]}" in said, done.output
        assert f"acme/{back}" in said and "chartbook lock inputs" in _typed(done.output), done.output
        _say_in(folder, monkeypatch, "lock inputs")
        assert _pinned(folder) == new
        assert "the merge" not in _say_in(folder, monkeypatch, "lock inputs --check")

    def test_json_of_that_check_names_the_dependency(self, merged, monkeypatch):
        import json

        folder, new = merged
        _conflict(folder, "theirs")
        _git(folder, "checkout", "--ours", lock.LOCK_FILE)
        monkeypatch.chdir(folder)
        found = json.loads(CliRunner().invoke(main, ["lock", "--check", "--json"]).stdout)["result"]["inputs_check"]
        assert not found["passed"]
        assert [(one["status"], one["dependency"]) for one in found["problems"]] == [("other_side", "acme/b")] and "chartbook lock inputs" in found["problems"][0]["message"]

    @pytest.mark.parametrize("committed", [False, True])
    def test_once_git_has_forgotten_the_sides_the_older_pin_is_said_and_fails_nothing(self, merged, monkeypatch, committed):
        """It may have been chosen, so it is no failure; and it is no news once there is a later commit."""
        folder, new = merged
        old = _pinned(folder)["b"]
        _conflict(folder, "theirs")
        _git(folder, "checkout", "--ours", lock.LOCK_FILE)
        _git(folder, "add", "-A")
        (folder / "_o" / "out.parquet").unlink()  # what it built itself is the other branch's, and not what is asked here
        if committed:
            _git(folder, "commit", "-q", "-m", "merged")
        for typed in ("lock inputs --check", "run --check"):
            said = " ".join(_say_in(folder, monkeypatch, typed).split())
            assert f"the merge kept its pin at {old[:7]}, and the branch that alone had moved it has {new['b'][:7]}" in said, said
        _git(folder, "commit", "-q", "--allow-empty", "-m", "later")
        if committed:
            assert "the merge" not in _say_in(folder, monkeypatch, "lock inputs --check")

    def test_a_merge_that_git_or_chartbook_joined_is_not_mentioned(self, merged, monkeypatch):
        folder, new = merged
        _conflict(folder, "theirs")
        _git(folder, "checkout", "--ours", lock.LOCK_FILE)
        _say_in(folder, monkeypatch, "lock inputs")
        _git(folder, "add", "-A")
        assert "the merge" not in _say_in(folder, monkeypatch, "lock inputs --check")
        _git(folder, "commit", "-q", "-m", "merged")
        assert "the merge" not in _say_in(folder, monkeypatch, "lock inputs --check")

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
        said = " ".join(_say_in(folder, monkeypatch, "lock inputs --check").split())
        assert f"acme/a: both sides of the merge changed its pin. It is at {here[:7]} here, and at {there[:7]} on the other side." in said, "a choice, and no failure"


def test_what_to_do_about_several_problems_of_one_cause_is_said_once():
    advice = "To put it back:\n  chartbook lock inputs"
    assert _say.advice_once([f"a: no\n{advice}", "b: wrong", f"c: no\n{advice}", "d\nother"]) == ["a: no", "b: wrong", f"c: no\n{advice}", "d\nother"]


class TestASnapshotThatTakesALaterOnesPlace:
    """Whoever depends on the pipeline moves to the newest snapshot: made of an old commit for a pin, or of a feature branch, it took that place and nothing was said."""

    def _again(self, folder: Path, value: int, monkeypatch) -> tuple:
        import json

        (folder / "v.txt").write_text(str(value), encoding="utf-8")
        pl.DataFrame({"a": [value]}).write_parquet(folder / "_o" / "d.parquet")
        monkeypatch.chdir(folder)
        done = CliRunner().invoke(main, ["snapshot", "--as-is", "--json"])
        assert done.exit_code == 0, done.output
        return done.stderr, json.loads(done.stdout)["result"]

    def test_an_old_commit(self, work, monkeypatch):
        for value in (1, 2, 3):
            later = _upstream(work, "a", value)
        folder = work / "a"
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "other"))
        snapshot.make(folder)  # a store that has the newest alone, as after `store gc`
        _git(folder, "checkout", "-q", "--detach", "HEAD~1")
        said, answer = self._again(folder, 2, monkeypatch)
        assert f"The newest was one of {later[:7]}" in said and "a later commit. `chartbook snapshot` there puts that one first again." in said
        assert answer["replaced_snapshot"]["commit"] == answer["compared_to"]["commit"] == later and answer["newest_snapshot"]["commit"] == answer["commit"]
        assert answer["rows_changed"][0]["id"] == "acme/a:dataframe/d"

    def test_a_feature_branch_and_then_main_again(self, work, monkeypatch):
        of_main = _upstream(work, "a", 1)
        folder = work / "a"
        _git(folder, "checkout", "-q", "-b", "feature")
        (folder / "v.txt").write_text("2", encoding="utf-8")
        _commit(folder)
        said, answer = self._again(folder, 2, monkeypatch)
        assert "a commit of the main branch, which this folder is not on" in said and answer["replaced_snapshot"]["commit"] == of_main
        (folder / "v.txt").write_text("3", encoding="utf-8")
        _commit(folder)
        said, answer = self._again(folder, 3, monkeypatch)
        assert "This is the newest snapshot now" not in said and answer["replaced_snapshot"] is None, "the branch's own came before it"

    def test_the_next_commit_of_main_is_no_news(self, work, monkeypatch):
        _upstream(work, "a", 1)
        (work / "a" / "v.txt").write_text("2", encoding="utf-8")
        _commit(work / "a")
        said, answer = self._again(work / "a", 2, monkeypatch)
        assert "This is the newest snapshot now" not in said and answer["replaced_snapshot"] is None
        assert answer["newest_snapshot"]["commit"] == answer["commit"]


def test_json_says_how_the_rows_of_a_moved_pin_differ(work, monkeypatch):
    """`moved`, and two hashes: that earlier rows had changed was told to a person alone."""
    import json

    _upstream(work, "a", 1)
    folder = _reader(work, ("a",))
    _upstream(work, "a", 2)
    monkeypatch.chdir(folder)
    done = CliRunner().invoke(main, ["lock", "inputs", "--update", "--json"])
    moved = [one for one in json.loads(done.stdout)["result"]["events"] if one["status"] == "moved"]
    assert [one["id"] for one in moved] == ["acme/a:dataframe/d"] and moved[0]["what_changed"] and all(said in done.stderr for said in moved[0]["what_changed"])


def test_a_pinned_commit_that_nobody_pushed_has_a_next_step(work, monkeypatch):
    """`git fetch`, `git checkout`, and git's "pathspec did not match any file(s)": no line said whom to ask."""
    address = "https://example.org/acme/a.git"
    (work / "gitconfig").write_text(f'[url "{(work / "origin").as_posix()}/"]\n\tinsteadOf = https://example.org/acme/\n', encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(work / "gitconfig"))
    monkeypatch.setenv(config.GIT_CACHE_ENV_VAR, str(work / "git-cache"))
    ann = work / "ann"
    ann.mkdir()
    _upstream(ann, "a", 1)
    _git(ann / "a", "remote", "add", "origin", address)
    snapshot.make(ann / "a")
    _git(work, "clone", "-q", "--bare", str(ann / "a"), str(work / "origin" / "a.git"))
    _git(work, "clone", "-q", address, str(work / "a"))
    unpushed = _upstream(ann, "a", 2)
    folder = _reader(work, ("a",))
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "mine"))
    said = _say_in(folder, monkeypatch, "run", code=1)
    asks = "If git lacks the commit after a fetch, ask whoever made it to push it"
    assert f"checkout {unpushed[:7]}" in said and said.count(asks) == 1, said
    _git(ann / "a", "push", "-q", "origin", "main")
    _git(work / "a", "fetch", "-q")
    said = _say_in(folder, monkeypatch, "run", code=1)
    assert "checkout" in said and asks not in said, said


@pytest.mark.parametrize("wrote, answer", [("5", "OK"), ("6", "FAILED")])
def test_the_audit_of_a_report_that_cites_its_dependencies_alone(work, monkeypatch, wrote, answer):
    """`Nothing to audit`, though each number of the paper was checked."""
    import json

    _upstream(work, "a", 1)
    (work / "a" / "peak.toml").write_text("y = 5\n", encoding="utf-8")
    manifest = work / "a" / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[claims.peak]\nbody = "[5](#y)"\ndata_path = "./peak.toml"\n', encoding="utf-8")
    _commit(work / "a")
    snapshot.make(work / "a")
    folder = _reader(work, ("a",))
    said = _say_in(folder, monkeypatch, "audit")
    assert said.startswith("Nothing to audit: acme/r declares no claim and no table.")
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('id = "acme/r"', 'id = "acme/r"\ntex_files = ["paper.tex"]'), encoding="utf-8")
    (folder / "paper.tex").write_text("Peak \\cbcheck{" + wrote + "}{acme/a:claim/peak#y}.\n", encoding="utf-8")
    _commit(folder)
    said = _say_in(folder, monkeypatch, "audit", code=int(answer != "OK"))
    assert said.startswith(f"Audit of acme/r: {answer} (1 \\cbcheck citation, and no claim or table of its own)"), said
    done = CliRunner().invoke(main, ["audit", "--json"])
    assert json.loads(done.stdout)["result"]["citation_count"] == 1


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a folder that its own user may not write in")
def test_a_snapshot_into_a_store_that_may_only_be_read_says_so(work, monkeypatch):
    """`Tried reflink: [Errno 13] Permission denied: ....part; copy: [Errno 13] ...`, and nothing to do about it."""
    _upstream(work, "a", 1)
    folder = work / "a"
    pl.DataFrame({"a": [2]}).write_parquet(folder / "_o" / "d.parquet")
    from chartbook import backends

    home = work / "home"
    home.mkdir()
    for module in (config, backends):
        monkeypatch.setattr(module, "get_global_config_dir", lambda: home)
    team = {"project": {"name": "Catalog"}, "stores": {"team": {"url": str(work / "store")}}}
    (home / "catalog.toml").write_text(tomli_w.dumps(team), encoding="utf-8")
    folders = [work / "store", *(one for one in (work / "store").rglob("*") if one.is_dir())]
    for one in folders:
        one.chmod(0o555)
    try:
        alone = _say_in(folder, monkeypatch, "snapshot --as-is", code=1)
        monkeypatch.delenv(config.STORE_ENV_VAR)
        said = _say_in(folder, monkeypatch, "snapshot --as-is", code=1)
    finally:
        for one in folders:
            one.chmod(0o755)
    assert f"The store at {work / 'store'} is read-only for you." in " ".join(alone.split()) and "Errno" not in alone
    # One of a catalog's is said by its name, and what makes it stay so
    assert "You cannot write to team, so no snapshot goes into it." in said and "read_only = true" in said and "Errno" not in said, said
    assert "or set CHARTBOOK_STORE to the folder of a store of yours." in alone and not _typed(alone), "a store added is not seen while it is set"
    assert _typed(said) == [f"chartbook store add default {shlex.quote(str(home / 'store'))}"]
    (work / "mine").mkdir()
    _say_in(folder, monkeypatch, f"store add mine {shlex.quote(str(work / 'mine'))}")
    assert "Snapshot made: acme/a" in _say_in(folder, monkeypatch, "snapshot --as-is --store mine")


class TestADependencyThatIsListedOtherwiseThanItIsPinned:
    """With `commit = "..."` taken out, `lock --check` said "pinned from acme/a, from the store and [dependencies] now says acme/a, from the store"."""

    @pytest.mark.parametrize("more", [{}, {"mode": "results"}])
    @pytest.mark.parametrize("key, value", [("commit", "d07ccdb"), ("rev", "v1"), (None, None)])
    @pytest.mark.parametrize("held", [{"_store": "acme/a"}, {"_from_id": "acme/a"}, {"git": "../a"}])
    def test_each_thing_taken_out_is_said(self, held, key, value, more):
        if key == "commit" and "_store" not in held or not (key or more):
            return
        was = lock._dependency_entry("acme/a", {**held, **more, **({key: value} if key else {})})
        now = lock._dependency_entry("acme/a", held)
        assert lock._declared_elsewhere(was, now)
        gone = [f"`{one}`" for one in (key, *more) if one]
        said = lock._described_now(was, now)
        assert said.startswith(lock._describe_entry(now)) and said.endswith(f" (its {' and its '.join(gone)} {'was' if len(gone) == 1 else 'were'} taken out)")
        assert lock._described_now(now, was) == lock._describe_entry(was) != lock._describe_entry(now), "what is put in is there to read"

    def test_a_commit_that_was_taken_out(self, work, monkeypatch):
        first = _upstream(work, "a", 1)
        folder = _reader(work, ("a",))
        toml = (folder / "chartbook.toml").read_text(encoding="utf-8")
        (folder / "chartbook.toml").write_text(toml.replace('[dependencies."acme/a"]', f'[dependencies."acme/a"]\ncommit = "{first[:7]}"'), encoding="utf-8")
        _say_in(folder, monkeypatch, "lock inputs --update acme/a")
        _say_in(folder, monkeypatch, "lock --check")
        (folder / "chartbook.toml").write_text(toml, encoding="utf-8")
        wanted = "[dependencies] now says acme/a, from the store (its `commit` was taken out)"
        said = " ".join(_say_in(folder, monkeypatch, "lock --check", code=1).split())
        assert f"is pinned from acme/a at {first[:7]}, from the store and {wanted}. `chartbook lock inputs --update acme/a` follows it." in said, said
        assert f"{wanted}, and it stays pinned where it was. To follow it:" in _say_in(folder, monkeypatch, "lock inputs")
        _say_in(folder, monkeypatch, "lock inputs --update acme/a")
        _say_in(folder, monkeypatch, "lock --check")
