"""What a team of several projects, one store and one repository is told, each of it once said wrong or not at all."""

import json
import shlex
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import lock, snapshot
from chartbook.cli import main
from tests.test_a_teams_lockfile import _commit, _reader, _say_in, _typed, _upstream, work  # noqa: F401 - the fixture
from tests.test_lock_by_kind import _git


def _json(folder: Path, monkeypatch, line: str) -> dict:
    monkeypatch.chdir(folder)
    return json.loads(CliRunner().invoke(main, [*shlex.split(line), "--json"]).stdout)


class TestOnePipelineReadAtTwoVersions:
    """`chartbook lineage --check` showed both commits, each in its branch of the tree, and ended "No gaps"."""

    @staticmethod
    def _built_on(work: Path, name: str, of: str, value: int) -> Path:  # noqa: F811
        folder = work / name
        if not folder.exists():
            folder.mkdir()
            _git(folder, "init", "-q", "-b", "main")
            (folder / "chartbook.toml").write_text(tomli_w.dumps({
                "project": {"id": f"acme/{name}", "lock_outputs": False}, "dependencies": {f"acme/{of}": {}},
                "dataframes": {"d": {"path": "./_o/d.parquet", "docs": "D"}},
            }), encoding="utf-8")
            (folder / "README.md").write_text("# S\n", encoding="utf-8")
            (folder / ".gitignore").write_text("/_o/\n", encoding="utf-8")
            (folder / "_o").mkdir()
        lock.update(folder)
        pl.DataFrame({"a": [value]}).write_parquet(folder / "_o" / "d.parquet")
        _commit(folder)
        snapshot.make(folder)
        return folder

    def test_is_said_with_what_brings_them_together(self, work, monkeypatch):  # noqa: F811
        old = _upstream(work, "rates", 1)
        spreads = self._built_on(work, "spreads", "rates", 10)
        folder = _reader(work, ("rates", "spreads"))
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage --check")
        assert _json(folder, monkeypatch, "lineage")["result"]["versions_apart"] == []

        new = _upstream(work, "rates", 2)
        _say_in(folder, monkeypatch, "lock inputs --update acme/rates")
        said = _say_in(folder, monkeypatch, "lineage --check")
        assert f"acme/rates is read at 2 versions: {old[:7]} by acme/spreads, and {new[:7]} by this pipeline." in said, said
        assert "No gaps" in said, "it can be meant, and is no failure"
        assert f"acme/spreads first needs a new snapshot, built on {new[:7]} or later." in " ".join(said.split())
        found = _json(folder, monkeypatch, "lineage --check")
        [apart] = found["result"]["versions_apart"]
        assert found["ok"] and apart["pipeline"] == "acme/rates" and apart["hint"].splitlines()[-1] == _typed(said)[-1]
        assert [(one["reader"], one["commit"]) for one in apart["read_by"]] == [("acme/spreads", old), ("acme/r", new)]

        self._built_on(work, "spreads", "rates", 11)
        assert spreads.is_dir()
        _say_in(folder, monkeypatch, _typed(said)[-1].removeprefix("chartbook "))
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage --check")

    def test_where_this_pipeline_is_the_one_behind_one_line_is_enough(self, work, monkeypatch):  # noqa: F811
        _upstream(work, "rates", 1)
        folder = _reader(work, ("rates",))
        new = _upstream(work, "rates", 2)
        self._built_on(work, "spreads", "rates", 10)
        manifest = folder / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[dependencies."acme/spreads"]\n', encoding="utf-8")
        _say_in(folder, monkeypatch, "lock inputs")
        said = _say_in(folder, monkeypatch, "lineage")
        assert f"and {new[:7]} by acme/spreads" in said and "To read the later one here too:" in said
        assert _typed(said) == ["chartbook lock inputs --update acme/rates"]
        _say_in(folder, monkeypatch, _typed(said)[0].removeprefix("chartbook "))
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage")

    def test_two_commits_with_the_same_data_are_not_mentioned(self, work, monkeypatch):  # noqa: F811
        _upstream(work, "rates", 1)
        self._built_on(work, "spreads", "rates", 10)
        folder = _reader(work, ("rates", "spreads"))
        (work / "rates" / "README.md").write_text("# Another word\n", encoding="utf-8")
        _commit(work / "rates")
        snapshot.make(work / "rates")
        _say_in(folder, monkeypatch, "lock inputs --update acme/rates")
        assert "is read at" not in _say_in(folder, monkeypatch, "lineage")

    def test_the_later_one_is_the_later_where_builds_of_your_own_stand_in(self, work, monkeypatch):  # noqa: F811
        """Built again on another computer in the order of the list, the older commit was the later made, and the line to type moved a pin back."""
        old = _upstream(work, "rates", 1)
        self._built_on(work, "spreads", "rates", 10)
        folder = _reader(work, ("rates", "spreads"))
        new = _upstream(work, "rates", 2)
        _say_in(folder, monkeypatch, "lock inputs --update acme/rates")
        monkeypatch.setenv("CHARTBOOK_STORE", str(work / "mine"))
        for name, commit, value in (("rates", new, 2), ("rates", old, 1)):
            _git(work / name, "checkout", "-q", commit)
            pl.DataFrame({"a": [value]}).write_parquet(work / name / "_o" / "d.parquet")
            snapshot.make(work / name)
        snapshot.make(work / "spreads")
        said = _say_in(folder, monkeypatch, "lineage")
        assert "stands in" in said and f"{old[:7]} by acme/spreads, and {new[:7]} by this pipeline." in said, said
        assert _typed(said) == ["chartbook lock inputs --update acme/spreads"]

    def test_the_audit_says_it_of_the_claims_that_are_made_from_both(self, work, monkeypatch):  # noqa: F811
        """After a refresh of one of its two pins a claim compared January with a spread of December, and the audit answered OK."""
        old = _upstream(work, "rates", 1)
        spreads = self._built_on(work, "spreads", "rates", 10)
        folder = _reader(work, ("rates", "spreads"))
        manifest = folder / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + "".join(
            f'\n[claims.{name}]\nbody = "It rose."\ndepends_on = {json.dumps([f"acme/{one}:dataframe/d" for one in of])}\n'
            for name, of in (("both", ("rates", "spreads")), ("one", ("rates",)))
        ), encoding="utf-8")
        assert "is read at" not in _say_in(folder, monkeypatch, "audit")
        new = _upstream(work, "rates", 2)
        _say_in(folder, monkeypatch, "lock inputs --update acme/rates")

        said = _say_in(folder, monkeypatch, "audit")
        assert f"acme/rates is read at 2 versions: {old[:7]} by acme/spreads, and {new[:7]} by this pipeline. claim/both may rest on data that differ." in said, said
        assert _typed(said)[0] == "chartbook lock inputs --update acme/spreads"
        assert "is read at" in _say_in(folder, monkeypatch, "audit claim/both")
        assert "is read at" not in _say_in(folder, monkeypatch, "audit claim/one"), "it is made from one of them"
        found = _json(folder, monkeypatch, "audit")
        [apart] = found["result"]["versions_apart"]
        assert found["ok"] and apart["shared_by"] == ["acme/r:claim/both"]
        cone = {one["id"]: one["commit"] for asset in found["result"]["assets"] for one in asset["cone"]}
        assert cone["acme/rates:dataframe/d"] == new, "the tree has the commit, and JSON had none"
        assert spreads.is_dir()


class TestARunThatBuiltAndDoesNotPass:
    def test_json_has_each_number_to_correct(self, tmp_path, monkeypatch):
        """Its `message` ended in a colon, and what was wrong stood in `hint`, five at most, as text."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "chartbook.toml").write_text(tomli_w.dumps({
            "project": {"id": "acme/r", "lock_outputs": False}, "scripts": {"build": "echo done"},
            "claims": {"c": {"body": "It is [1.0%](#v) and [2.0%](#v) and [3.0%](#v), or [1.5%](#v), [1.6%](#v), [1.7%](#v).", "data_path": "c.toml"}},
        }), encoding="utf-8")
        (tmp_path / "README.md").write_text("# R\n", encoding="utf-8")
        (tmp_path / "c.toml").write_text('v = { value = 9.0, unit = "pct" }\n', encoding="utf-8")
        found = _json(tmp_path, monkeypatch, "run")
        error = found["error"]
        assert not found["ok"] and error["code"] == "check_failed"
        assert error["message"] == "acme/r: the build ran, and the check after it found 6 problems."
        assert error["hint"] == "chartbook run --check"
        assert [one["expected"] for one in error["problems"]] == ["9.0%"] * 6
        assert error["problems"] == _json(tmp_path, monkeypatch, error["hint"].removeprefix("chartbook "))["result"]["problems"]


@pytest.fixture
def unpushed(work, monkeypatch):  # noqa: F811
    """A report pinned to a commit of ann's that is in her clone alone, and a store that does not have the snapshot; the full commit."""
    from chartbook import config, identity

    address = "https://example.org/acme/a.git"
    (work / "gitconfig").write_text(f'[url "{(work / "origin").as_posix()}/"]\n\tinsteadOf = https://example.org/acme/\n', encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(work / "gitconfig"))
    monkeypatch.setenv(config.GIT_CACHE_ENV_VAR, str(work / "git-cache"))
    ann = work / "ann"
    ann.mkdir()
    _upstream(ann, "a", 1)
    _git(ann / "a", "remote", "add", "origin", address)
    identity._git_remote_cache.clear()  # asked before it had one, by this same process
    snapshot.make(ann / "a")
    _git(work, "clone", "-q", "--bare", str(ann / "a"), str(work / "origin" / "a.git"))
    commit = _upstream(ann, "a", 2)
    _reader(work, ("a",))
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "mine"))
    return commit


class TestACommitThatNobodyPushed:
    """`chartbook lock --check` said `git checkout 1f2e3d4`, and git: "pathspec '1f2e3d4' did not match any file(s)"."""

    ASKS = "ask whoever made it to push it or to share the store."

    @pytest.mark.parametrize("typed", ["lock --check", "lock inputs --check"])
    def test_a_check_which_fetches_nothing_says_whom_to_ask_if_git_lacks_it(self, unpushed, work, monkeypatch, typed):  # noqa: F811
        said = " ".join(_say_in(work / "r", monkeypatch, typed, code=1).split())
        assert f"git fetch origin {unpushed} git checkout {unpushed[:7]}" in said, said
        assert said.count(f"If git lacks the commit after a fetch, {self.ASKS}") == 1, said

    def test_a_run_which_fetched_the_repository_gives_no_lines_that_cannot_work(self, unpushed, work, monkeypatch):  # noqa: F811
        """`git clone`, `git checkout` of a commit that it had just seen is not there, and `chartbook run --snapshot`."""
        said = _say_in(work / "r", monkeypatch, "run", code=1)
        assert "That commit is not in its repository: it was never pushed, or a rebase replaced it. Ask whoever made" in " ".join(said.split()), said
        assert "git clone" not in said and "checkout" not in said and [line.split(" --")[0] for line in _typed(said)] == ["chartbook run"], said
        # Once it is pushed, the last line gives all there is to type
        _git(work / "ann" / "a", "push", "-q", "origin", "main")
        assert f"checkout {unpushed[:7]}" in _say_in(work / "r", monkeypatch, "run", code=1)

    @pytest.mark.parametrize("clone_is_here", [False, True])
    def test_a_commit_of_a_branch_that_was_squashed_and_deleted_is_fetched_by_its_hash(self, unpushed, work, monkeypatch, clone_is_here):  # noqa: F811
        """The host has it, and ChartBook had just read it there; the `git clone` or `git fetch`, and `git checkout`, that it said to type did not find it."""
        ann, address = work / "ann" / "a", "https://example.org/acme/a.git"
        _git(ann, "push", "-q", "origin", f"{unpushed}:refs/heads/hers")
        if clone_is_here:
            _git(work, "clone", "-q", "--no-local", "--single-branch", "--branch", "main", address, str(work / "a"))
        _git(ann, "push", "-q", "origin", "--delete", "hers")
        lines = _typed(_say_in(work / "r", monkeypatch, "run", code=1))
        typed = [shlex.split(line) for line in lines if line.startswith("git ")]
        assert [line[1] for line in typed] == [*(() if clone_is_here else ("clone",)), "-C", "-C"], lines
        for line in typed:
            _git(work, *line[1:])
        assert _git(work / "a", "rev-parse", "HEAD").strip() == unpushed

    def test_a_folder_that_has_the_commit_needs_no_such_line(self, work, monkeypatch):  # noqa: F811
        from chartbook import config

        _upstream(work, "a", 1)
        folder = _reader(work, ("a",))
        manifest = folder / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace('[dependencies."acme/a"]', '[dependencies."acme/a"]\npath = "../a"'), encoding="utf-8")
        _say_in(folder, monkeypatch, "lock inputs --update acme/a")
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "mine"))
        said = _say_in(folder, monkeypatch, "lock --check", code=1)
        assert "git checkout" in said and self.ASKS not in said, said

    def test_json_of_a_refused_run_has_the_list_as_data(self, unpushed, work, monkeypatch):  # noqa: F811
        """It was one text, `hint`, that an agent had to take apart, where `lock inputs --json` has `to_build`."""
        found = _json(work / "r", monkeypatch, "run")
        assert not found["ok"] and found["error"]["code"] == "not_in_store"
        [first] = found["error"]["to_build"]
        assert (first["pipeline"], first["repository"], first["folder"]) == ("acme/a", "https://example.org/acme/a", None)
        assert unpushed.startswith(first["commit"]) and "Ask whoever made the snapshot to push it" in found["error"]["hint"]

    def test_json_of_pins_that_could_not_be_made_has_what_to_type(self, unpushed, work, monkeypatch):  # noqa: F811
        """`to_build` had what has to be built, and nothing in the answer said how."""
        (work / "r" / "chartbook.lock").unlink()
        found = _json(work / "r", monkeypatch, "lock inputs")
        assert not found["ok"] and [one["pipeline"] for one in found["result"]["to_build"]] == ["acme/a"]
        assert "chartbook run --snapshot" in found["result"]["hint"] and "chartbook lock inputs --project-dir" in found["result"]["hint"], found


class TestAPageThatAMergeLeftUnfinished:
    """Both sides of the text went on the site, one under the other between git's marks, and every check said OK."""

    MARKED = "<<<<<<< HEAD\nIt fell.\n=======\nIt rose.\n>>>>>>> ben\n"

    def _project(self, folder: Path) -> Path:
        (folder / "chartbook.toml").write_text(tomli_w.dumps({
            "project": {"id": "acme/r", "tex_files": ["paper.tex"]},
            "claims": {"c": {"body_path": "c.md"}}, "notes": {"n": {"path": "n.md"}},
        }), encoding="utf-8")
        for name in ("README.md", "c.md", "n.md", "paper.tex"):
            (folder / name).write_text("It rose.\n", encoding="utf-8")
        return folder

    @pytest.mark.parametrize("name", ["README.md", "c.md", "n.md", "paper.tex"])
    def test_fails_the_check_and_the_audit_at_its_line(self, tmp_path, monkeypatch, name):
        folder = self._project(tmp_path)
        assert "conflict" not in _say_in(folder, monkeypatch, "run --check") + _say_in(folder, monkeypatch, "audit")
        (folder / name).write_text(f"One.\n\n{self.MARKED}", encoding="utf-8")
        for command in ("run --check", "audit"):
            said = _say_in(folder, monkeypatch, command, code=1)
            assert said.count(f"{name}:3: Git's conflict marks are in it") == 1, said

    def test_a_text_about_git_has_none(self, tmp_path, monkeypatch):
        folder = self._project(tmp_path)
        (folder / "n.md").write_text(f"Git writes:\n\n```\n{self.MARKED}```\n\nTitle\n=======\n", encoding="utf-8")
        _say_in(folder, monkeypatch, "run --check")


class TestASnapshotOfACommitNobodyElseHas:
    """A colleague was handed data and no code: `git checkout` of the commit it names failed, and its owner had been told nothing."""

    @pytest.fixture
    def pushed(self, work, tmp_path, monkeypatch):  # noqa: F811
        """acme/rates, with a remote that has its first commit, and one more commit here."""
        _upstream(work, "rates", 1)
        folder = work / "rates"
        _git(tmp_path, "init", "-q", "--bare", "there.git")
        _git(folder, "remote", "add", "origin", str(tmp_path / "there.git"))
        _git(folder, "push", "-q", "-u", "origin", "HEAD")
        _upstream(work, "rates", 2)
        return folder

    @staticmethod
    def _made(folder: Path, monkeypatch) -> str:
        frame = next(folder.rglob("*.parquet"))
        pl.DataFrame({"a": [*pl.read_parquet(frame)["a"], 7]}).write_parquet(frame)  # a row more each time
        said = _say_in(folder, monkeypatch, "snapshot --as-is")
        assert "Snapshot made" in said, said
        return " ".join(said.split())

    @staticmethod
    def _used_by(person: str) -> None:
        from chartbook.store import default_store

        default_store().add_root("/hw2/chartbook.lock", [], [], machine="its-computer", project="course/hw2", person=person, last_used="2026-12-23")

    def test_is_said_where_others_use_the_store_until_it_is_pushed(self, pushed, monkeypatch):
        self._used_by("lee@example.invalid")
        said = self._made(pushed, monkeypatch)
        assert "Others use this store, and the commit is not pushed" in said and said.count("git push") == 1
        _git(pushed, "push", "-q")
        assert "not pushed" not in self._made(pushed, monkeypatch)

    @pytest.mark.parametrize("first, then", [("", ""), ("", "ben@example.invalid"), ("Ben@example.invalid", "ben@example.invalid")])
    def test_ones_own_notes_are_no_other_person(self, pushed, tmp_path, monkeypatch, first, then):
        """Where git had no email, a note names the login, which was taken for somebody else: "Others use this store", of one's own."""
        from chartbook.config import get_person, get_person_said
        from chartbook.store import default_store

        def git_knows(email: str) -> None:
            (tmp_path / "who").write_text(f"[user]\n\tname = Ben\n{f'{chr(9)}email = {email}' if email else ''}\n", encoding="utf-8")
            monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "who"))
            monkeypatch.chdir(tmp_path)
            assert get_person() == email

        git_knows(first)
        self._used_by(get_person_said())
        git_knows(then)
        assert [root.person for root in default_store().roots()] != []
        assert "Others use this store" not in self._made(pushed, monkeypatch)
        self._used_by("lee@example.invalid")
        assert "Others use this store" in self._made(pushed, monkeypatch)

    def test_a_branch_never_pushed_is_told_where_to_go(self, pushed, monkeypatch):
        """git refuses a plain ``git push`` of a new branch, which is what a worktree has."""
        self._used_by("lee@example.invalid")
        _git(pushed, "switch", "-q", "-c", "lee/shorter-sample")
        _git(pushed, "commit", "-q", "--allow-empty", "-m", "On a branch")
        assert "git push -u origin lee/shorter-sample" in self._made(pushed, monkeypatch)
        _git(pushed, "push", "-q", "-u", "origin", "lee/shorter-sample")
        assert "not pushed" not in self._made(pushed, monkeypatch)

    def test_is_no_matter_in_a_store_of_ones_own(self, pushed, monkeypatch):
        from chartbook.config import get_person

        self._used_by(get_person())
        assert "not pushed" not in self._made(pushed, monkeypatch)

    def test_nor_where_there_is_no_remote_to_push_to(self, pushed, monkeypatch):
        self._used_by("lee@example.invalid")
        _git(pushed, "remote", "remove", "origin")
        assert "not pushed" not in self._made(pushed, monkeypatch)
