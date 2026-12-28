"""The life of a project over months in git: dependencies that get another name, branches switched between, and what is not to be lost on the way."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import tomli_w

from chartbook import config, lock
from tests.test_two_coauthors import _chartbook, _commit, _csv, _project


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv(config.GIT_CACHE_ENV_VAR, str(tmp_path / "git"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    return tmp_path.resolve()


class TestADependencyByAnotherName:
    """The key is this project's name for another one: naming it anew moves no pin."""

    @pytest.fixture
    def down(self, work) -> Path:
        """A project pinned at the first of two snapshots of ``acme/up``."""
        up = _project(work / "up", {
            "project": {"id": "acme/up", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv", "date_col": "date"}},
            "models": {"m": {"path": "./_o/m.bin", "aliases": {}}}, "scripts": {"build": "echo built > built.log"},
        }, "/_o/\n*.log\n")
        (up / "_o" / "d.csv").write_text(_csv(3), encoding="utf-8")
        (up / "_o" / "m.bin").write_bytes(b"one")
        _commit(up)
        assert _chartbook(up, "snapshot", "--as-is").exit_code == 0
        down = _project(work / "down", {"project": {"id": "acme/down"}, "dependencies": {"acme/up": {}}})
        assert _chartbook(down, "lock", "inputs").exit_code == 0
        _commit(down)
        (up / "_o" / "d.csv").write_text(_csv(3, "z"), encoding="utf-8")
        (up / "more.txt").write_text("more", encoding="utf-8")
        _commit(up)
        assert _chartbook(up, "snapshot", "--as-is").exit_code == 0
        return down

    def _name(self, down: Path, **dependencies) -> None:
        (down / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "acme/down"}, "dependencies": dependencies}), encoding="utf-8", newline="\n"
        )

    @staticmethod
    def _pins(down: Path) -> dict:
        locked = lock.read_lock(down)
        assert locked is not None
        assert all(not lock.mixed_said(entry, locked.assets_of(entry["id"]).values()) for entry in locked.dependencies)
        return {entry["id"]: (entry["location"].get("commit"), {r["ref"]["name"]: r["content_hash"] for r in locked.assets_of(entry["id"]).values()})
                for entry in locked.dependencies}

    @pytest.mark.parametrize("entry", [{"id": "acme/up"}, {"path": "../up"}], ids=["by its ID", "by its folder"])
    def test_its_pins_go_with_it(self, down, entry):
        had = self._pins(down)["acme/up"]
        self._name(down, rates=entry)
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 0, told.output
        assert "It was acme/up in chartbook.lock: the pins are the ones it had." in told.output
        assert self._pins(down) == {"rates": had}
        assert "chartbook.lock is unchanged." in _chartbook(down, "lock", "inputs").output
        assert _chartbook(down, "lock", "inputs", "--update").exit_code == 0
        assert self._pins(down)["rates"] != had

    def test_the_answer_for_a_program_says_so(self, down):
        self._name(down, rates={"id": "acme/up"})
        events = json.loads(_chartbook(down, "lock", "inputs", "--json").stdout)["result"]["events"]
        assert {"status": "renamed", "dependency": "rates", "detail": "acme/up"}.items() <= events[0].items()

    def test_a_first_read_after_it_reads_the_pin(self, down, monkeypatch):
        from chartbook import data

        self._name(down, rates={"id": "acme/up"})
        monkeypatch.chdir(down)
        assert data.load("rates:d").collect().columns == ["date", "y"]

    def test_a_slip_in_the_name_lets_no_pin_go(self, down):
        had = self._pins(down)["acme/up"]
        self._name(down, **{"acme/upp": {}})
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 1 and "acme/up: no longer a dependency; its pins stay until acme/upp can be pinned" in told.output
        self._name(down, **{"acme/up": {}})
        assert _chartbook(down, "lock", "inputs").exit_code == 0
        assert self._pins(down) == {"acme/up": had}

    @pytest.mark.parametrize("slip, right", [
        ({"acme/upp": {}}, {"acme/up": {}}), ({"rates": {"id": "acme/upp"}}, {"rates": {"id": "acme/up"}}),
    ], ids=["in the key", "in the ID behind a key"])
    def test_nor_does_one_that_is_run_twice(self, down, slip, right):
        """The second run found the slip in the lockfile already, and let the pins go."""
        had = self._pins(down)["acme/up"]
        self._name(down, **slip)
        for _ in range(2):
            assert "its pins stay until" in _chartbook(down, "lock", "inputs").output
        self._name(down, **right)
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 0 and "let go" not in told.output, told.output
        assert self._pins(down) == {next(iter(right)): had}

    def test_the_check_does_not_say_that_the_newest_will_be_pinned(self, down):
        self._name(down, rates={"id": "acme/up"})
        assert "not pinned yet" not in _chartbook(down, "run", "--check").output

    def test_two_that_are_swapped_or_moved_along_keep_each_its_own(self, down, work):
        """A key that named one pipeline and names another now kept the first one's data under the second one's name."""
        other = _project(work / "other", {"project": {"id": "acme/other", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv", "date_col": "date"}}})
        (other / "_o" / "d.csv").write_text(_csv(5), encoding="utf-8")
        _commit(other)
        assert _chartbook(other, "snapshot", "--as-is").exit_code == 0
        names = {"a": {"id": "acme/up"}, "b": {"id": "acme/other"}}
        self._name(down, **names)
        assert _chartbook(down, "lock", "inputs").exit_code == 0
        had = self._pins(down)
        self._name(down, a=names["b"], b=names["a"])
        held = _chartbook(down, "lock", "--check").output
        assert "a: names what b is in the lockfile" in held and "--update" not in held, "an update would move both to the newest"
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 0 and "It was b in chartbook.lock" in told.output and "It was a in chartbook.lock" in told.output, told.output
        assert self._pins(down) == {"a": had["b"], "b": had["a"]}
        self._name(down, b=names["b"], c=names["a"])
        assert _chartbook(down, "lock", "inputs").exit_code == 0
        assert self._pins(down) == {"b": had["b"], "c": had["a"]}
        self._name(down, b=names["a"])
        assert _chartbook(down, "lock", "inputs").exit_code == 0
        assert self._pins(down) == {"b": had["a"]}

    def test_one_taken_out_is_let_go(self, down):
        self._name(down)
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 0 and "its pins are let go" in told.output and lock.read_lock(down) is None

    def test_a_repository_whose_pin_is_a_snapshots_is_not_built(self, down):
        """Its pins are in the store and stay: a build of it, which may cost much, would be read by nothing."""
        (down / "chartbook.toml").write_text(tomli_w.dumps({
            "project": {"id": "acme/down"}, "dependencies": {"acme/up": {"git": "../up"}}, "scripts": {"build": "echo ok"},
        }), encoding="utf-8", newline="\n")
        told = _chartbook(down, "run")
        assert told.exit_code == 0 and "acme/up: build" not in told.output, told.output
        assert "it stays pinned where it was" in told.output


def _git(folder: Path, *words: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t.t", *words], capture_output=True, text=True, check=True)
    return done.stdout.strip()


class _Builds:
    """A project whose build makes what is not there."""

    BUILD = (
        "import pathlib\n"
        "made = pathlib.Path('_o'); made.mkdir(exist_ok=True)\n"
        "for name in ('m.bin', 'd.csv'):\n"
        "    if not (made / name).exists():\n"
        "        (made / name).write_bytes(pathlib.Path(name + '.txt').read_bytes())\n"
    )

    def _built(self, folder: Path, model: str, rows: str) -> None:
        (folder / "m.bin.txt").write_text(model, encoding="utf-8", newline="\n")
        (folder / "d.csv.txt").write_text(_csv(3, rows), encoding="utf-8", newline="\n")
        for name in ("m.bin", "d.csv"):
            (folder / "_o" / name).unlink(missing_ok=True)
        _commit(folder)
        for typed in (["run", "--remake"], ["lock", "outputs", "--update"]):
            told = _chartbook(folder, *typed)
            assert told.exit_code == 0, told.output
        _git(folder, "add", "-A")
        _git(folder, "commit", "--allow-empty", "-qm", "lock")
        told = _chartbook(folder, "snapshot")
        assert told.exit_code == 0, told.output


class TestAKeptOutputOfAnotherBranch(_Builds):
    """A build leaves a kept output that is there, so after a switch of branches it is the other branch's: said, and no commit is said to have made it."""

    def _project(self, work: Path, **tables) -> Path:
        """On ``main``, with the kept files that ``side`` made: each branch has a snapshot of its own."""
        folder = _project(work / "p", {
            "project": {"id": "acme/p"}, "scripts": {"build": f'"{Path(sys.executable).as_posix()}" build.py'}, **tables,
        }, "/_o/\n")
        (folder / "build.py").write_text(self.BUILD, encoding="utf-8", newline="\n")
        _git(folder, "branch", "-M", "main")
        self._built(folder, "one", "y")
        _git(folder, "checkout", "-qb", "side")
        self._built(folder, "two", "z")
        _git(folder, "checkout", "-q", "main")
        return folder

    @pytest.fixture
    def model(self, work) -> Path:
        return self._project(work, models={"m": {"path": "./_o/m.bin", "keep": True, "aliases": {}}})

    def test_the_run_says_so_and_what_it_prints_puts_it_back(self, model):
        main, side = _git(model, "rev-parse", "--short=7", "main"), _git(model, "rev-parse", "--short=7", "side")
        told = _chartbook(model, "run")
        assert told.exit_code == 0, told.output
        assert f"model/m is kept, and what is on disk is the version of {side}, a commit of another branch." in told.output
        assert f"To have the version of {main} back, delete ./_o/m.bin, then:\n  chartbook restore" in told.output
        (model / "_o" / "m.bin").unlink()
        assert _chartbook(model, "restore").exit_code == 0
        assert (model / "_o" / "m.bin").read_text(encoding="utf-8") == "one"
        assert "is kept" not in _chartbook(model, "run").output
        assert _chartbook(model, "snapshot").exit_code == 0

    @pytest.mark.parametrize("typed", [["snapshot"], ["run", "--snapshot"]], ids=" ".join)
    def test_no_snapshot_says_this_commit_made_it(self, model, typed):
        assert _chartbook(model, "run").exit_code == 0
        (model / "more.txt").write_text("more", encoding="utf-8")
        _commit(model)
        assert _chartbook(model, "run").exit_code == 0
        told = _chartbook(model, *typed)
        assert told.exit_code == 1 and "a commit of another branch, so no snapshot was made" in told.output, told.output
        for command in ("restore", "run", "snapshot --as-is"):
            assert f"\n  chartbook {command}" in told.output
        taken = _chartbook(model, "snapshot", "--as-is")
        assert taken.exit_code == 0, taken.output
        assert "is kept" not in _chartbook(model, "run").output, "it is this branch's now"
        assert _chartbook(model, "snapshot").exit_code == 0

    def test_a_merge_makes_it_this_branchs(self, model):
        _git(model, "merge", "-q", "side")
        assert "is kept" not in _chartbook(model, "run").output
        assert _chartbook(model, "snapshot").exit_code == 0

    def test_a_branch_squashed_into_this_one_changed_on_the_way_and_deleted_stops_no_snapshot(self, model):
        _git(model, "merge", "-q", "--squash", "side")
        (model / "m.bin.txt").write_text("two and a half", encoding="utf-8")
        _git(model, "commit", "-qam", "side")
        _git(model, "branch", "-D", "side")
        assert "a commit no branch has now" in _chartbook(model, "run").output
        told = _chartbook(model, "snapshot")
        assert told.exit_code == 0, told.output

    @pytest.mark.parametrize("how", ["squashed", "cherry-picked"])
    @pytest.mark.parametrize("main_went_on", [False, True])
    def test_what_came_with_its_branchs_work_is_this_branchs(self, model, how, main_went_on):
        """A person who squashes and deletes no branch was refused after each merge, and told to put the old model back beside the new code."""
        if main_went_on:
            (model / "more.txt").write_text("more", encoding="utf-8")
            _commit(model)
        if how == "squashed":
            _git(model, "merge", "-q", "--squash", "side")
            _git(model, "commit", "-qm", "side")
        else:
            _git(model, "cherry-pick", "main..side", "--allow-empty")
        assert "is kept" not in _chartbook(model, "run").output
        told = _chartbook(model, "snapshot")
        assert told.exit_code == 0, told.output

    def test_a_switch_to_a_branch_that_is_ahead_is_told_too(self, model):
        """The version on disk was of `main`, which `side` came from, and `side`'s next snapshot held it as its own."""
        (model / "_o" / "m.bin").unlink()
        assert _chartbook(model, "restore").exit_code == 0
        _git(model, "checkout", "-q", "side")
        told = _chartbook(model, "run")
        assert f"the version of {_git(model, 'rev-parse', '--short=7', 'main')}, an older commit of this branch" in told.output, told.output
        refused = _chartbook(model, "snapshot")
        assert refused.exit_code == 1 and "back, delete ./_o/m.bin, then:\n  chartbook restore" in refused.output, refused.output
        (model / "_o" / "m.bin").unlink()
        for typed in ("restore", "run", "snapshot"):
            told = _chartbook(model, typed)
            assert told.exit_code == 0 and "is kept" not in told.output, told.output
        assert (model / "_o" / "m.bin").read_text(encoding="utf-8") == "two"

    def test_the_older_one_is_right_where_what_made_the_newer_was_taken_back(self, model):
        (model / "_o" / "m.bin").unlink()
        assert _chartbook(model, "restore").exit_code == 0
        _git(model, "checkout", "-q", "side")
        _git(model, "checkout", "main", "--", "m.bin.txt", "d.csv.txt")
        _git(model, "commit", "-qm", "back")
        assert "is kept" not in _chartbook(model, "run").output
        assert _chartbook(model, "snapshot").exit_code == 0

    def test_nothing_is_hashed_where_no_version_is_of_its_size(self, model, monkeypatch):
        from chartbook import hashing, snapshot

        (model / "_o" / "m.bin").write_text("a third one", encoding="utf-8")
        monkeypatch.setattr(hashing, "hash_path", lambda *_, **__: pytest.fail("hashed"))
        assert snapshot.kept_otherwise(model) == []

    def test_one_that_does_not_change_is_hashed_once(self, model, monkeypatch):
        """Every version of a model may be of one size, and a run is not to read gigabytes each time."""
        from chartbook import hashing, snapshot

        assert len(snapshot.kept_otherwise(model)) == 1
        monkeypatch.setattr(hashing, "_file_hex", lambda *_, **__: pytest.fail("read again"))
        assert len(snapshot.kept_otherwise(model)) == 1

    @pytest.mark.parametrize("on_disk", ["the other branch's", "half written"])
    def test_a_locked_one_names_the_way_back(self, work, on_disk):
        folder = self._project(work, dataframes={"d": {"path": "./_o/d.csv", "date_col": "date", "keep": True}})
        file = folder / "_o" / "d.csv"
        if on_disk == "half written":
            file.write_text(_csv(1, "y"), encoding="utf-8")
        told = _chartbook(folder, "run")
        assert "d is kept, and what is on disk is not the version chartbook.lock has." in told.output, told.output
        # Not to delete it: what does not pass the lock may be a costly output that was just made, and is in no snapshot
        assert "move ./_o/d.csv to another folder, then:\n  chartbook restore" in told.output
        refused = _chartbook(folder, "snapshot")
        assert refused.exit_code == 1 and "move ./_o/d.csv to another folder, then:\n  chartbook restore" in refused.output, refused.output
        file.unlink()
        assert _chartbook(folder, "restore").exit_code == 0
        assert "is kept" not in _chartbook(folder, "run").output
        assert _chartbook(folder, "snapshot").exit_code == 0

    def test_restore_of_one_that_is_on_disk_says_how(self, model):
        told = _chartbook(model, "restore", "model/m")
        assert "move the file to another folder or delete it, and type this again" in told.output, told.output


class TestAKeptOutputByAnotherName(_Builds):
    """The store has a costly output under the name it was made by: one that is renamed, and is not on disk, is not made again."""

    @pytest.fixture
    def renamed(self, work):
        """A clone made after a kept output was renamed, by its name, its path or both; nothing was snapshotted since."""
        def make(table: str, name: str, now: str, path: str) -> Path:
            folder = _project(work / "p", {
                "project": {"id": "acme/p"}, "scripts": {"build": f'"{Path(sys.executable).as_posix()}" build.py'},
                table: {name: {"path": f"./_o/{path}", "keep": True, **({"aliases": {}} if table == "models" else {})}},
            }, "/_o/\n")
            (folder / "build.py").write_text(self.BUILD, encoding="utf-8", newline="\n")
            self._built(folder, "one", "y")
            text = (folder / "chartbook.toml").read_text(encoding="utf-8")
            (folder / "chartbook.toml").write_text(text.replace(f"{table}.{name}", f"{table}.{now}"), encoding="utf-8", newline="\n")
            told = _chartbook(folder, "run")
            assert told.exit_code == 0, told.output
            assert _chartbook(folder, "lock", "outputs", "--update").exit_code == 0
            _commit(folder)
            clone = work / "clone"
            subprocess.run(["git", "clone", "-q", str(folder), str(clone)], check=True, capture_output=True)
            return clone
        return make

    @pytest.mark.parametrize("table, name, now, path", [("models", "m", "forecaster", "m.bin"), ("dataframes", "d", "rates", "d.csv")])
    def test_the_run_stops_and_restore_puts_it_back(self, renamed, table, name, now, path):
        clone = renamed(table, name, now, path)
        old, new = (f"model/{name}", f"model/{now}") if table == "models" else (name, now)
        told = _chartbook(clone, "run")
        assert told.exit_code == 1 and f"{new} is kept, and is not on disk" in told.output, told.output
        assert f"It is called {old} there, its name before." in told.output
        assert not (clone / "_o").exists()
        back = _chartbook(clone, "restore")
        assert back.exit_code == 0 and f"It is called {old} there, its name before." in back.output, back.output
        assert (clone / "_o" / path).exists()
        assert _chartbook(clone, "run").exit_code == 0
        assert _chartbook(clone, "snapshot").exit_code == 0

    def test_one_of_another_path_is_found_by_the_lock(self, renamed):
        clone = renamed("dataframes", "d", "rates", "d.csv")
        text = (clone / "chartbook.toml").read_text(encoding="utf-8")
        (clone / "chartbook.toml").write_text(text.replace("d.csv", "rates.csv"), encoding="utf-8", newline="\n")
        assert _chartbook(clone, "restore").exit_code == 0
        assert (clone / "_o" / "rates.csv").exists()

    @pytest.mark.parametrize("was, now, project", [(".", "pipelines/p", {"id": "acme/p"}), ("a", "b/c", {"id": "acme/p"}), ("a", "b/c", {"name": "P"})])
    def test_a_folder_that_moved_in_its_repository_has_its_versions(self, work, was, now, project):
        top = work / "mono"
        folder = top / was
        folder.mkdir(parents=True)
        _git(top, "init", "-q")
        (folder / "chartbook.toml").write_text(tomli_w.dumps({
            "project": project, "scripts": {"build": f'"{Path(sys.executable).as_posix()}" build.py'},
            "models": {"m": {"path": "./_o/m.bin", "keep": True, "aliases": {}}},
        }), encoding="utf-8", newline="\n")
        (folder / ".gitignore").write_text("_o/\n", encoding="utf-8")
        (folder / "build.py").write_text(self.BUILD, encoding="utf-8", newline="\n")
        (folder / "_o").mkdir()
        self._built(folder, "one", "y")
        (top / now).mkdir(parents=True)
        for file in ("chartbook.toml", ".gitignore", "build.py", "m.bin.txt", "d.csv.txt"):
            _git(top, "mv", f"{was}/{file}", f"{now}/{file}")
        _git(top, "commit", "-qm", "moved")
        subprocess.run(["git", "clone", "-q", str(top), str(work / "clone")], check=True, capture_output=True)
        clone = work / "clone" / now
        told = _chartbook(clone, "run")
        assert told.exit_code == 1 and "model/m is kept, and is not on disk" in told.output, told.output
        assert _chartbook(clone, "restore").exit_code == 0
        assert (clone / "_o" / "m.bin").read_text(encoding="utf-8") == "one"

    def test_one_that_is_new_is_made(self, renamed):
        clone = renamed("models", "m", "forecaster", "m.bin")
        text = (clone / "chartbook.toml").read_text(encoding="utf-8")
        (clone / "chartbook.toml").write_text(text.replace("./_o/m.bin", "./_o/other.bin"), encoding="utf-8", newline="\n")
        assert "is kept, and is not on disk" not in _chartbook(clone, "run").output
