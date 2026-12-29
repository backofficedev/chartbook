"""What two people who write one paper met: each on a clone of their own, with one store between them."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import built, config, missing, snapshot, standins, tomlfile
from chartbook.cli import main
from chartbook.store import default_store
from tests.test_lock_by_kind import _git


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    return tmp_path.resolve()


def _project(folder: Path, manifest: dict, ignored: str = "/_o/\n") -> Path:
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("# P\n", encoding="utf-8")
    (folder / ".gitignore").write_text(ignored, encoding="utf-8")
    (folder / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8")
    (folder / "_o").mkdir()
    _git(folder, "init", "-q", "-b", "main")
    return folder


def _commit(folder: Path) -> str:
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", "c")
    return _git(folder, "rev-parse", "HEAD").strip()


def _chartbook(folder: Path, *args: str):
    return CliRunner().invoke(main, [*args, "--project-dir", str(folder)])


def _csv(days: int, column: str = "y") -> str:
    return f"date,{column}\n" + "".join(f"2024-01-{day:02d},{day}\n" for day in range(1, days + 1))


class TestAPaperWhoseExportIsOld:
    def _paper(self, work, value: int = 3) -> Path:
        folder = _project(work / "p", {
            "project": {"id": "acme/p", "tex_files": ["main.tex"]},
            "claims": {"c": {"name": "C", "body": "It rose.", "data_path": "./c.toml"}},
        }, "values.tex\n/_o/\n")
        (folder / "c.toml").write_text(f"n = {value}\n", encoding="utf-8")
        (folder / "main.tex").write_text("\\input{values.tex}\nN=\\cbval{claim/c}{n}\n", encoding="utf-8")
        assert _chartbook(folder, "export", "tex", str(folder / "values.tex")).exit_code == 0
        _commit(folder)
        return folder

    def test_each_check_of_the_paper_fails_and_a_build_that_left_it_warns(self, work):
        folder = self._paper(work)
        assert _chartbook(folder, "claims", "check-tex").exit_code == 0
        (folder / "c.toml").write_text("n = 4\n", encoding="utf-8")
        told = _chartbook(folder, "claims", "check-tex")
        assert told.exit_code == 1 and "values.tex gives 3, and it is 4 now" in told.output
        for typed in (("run", "--check"), ("audit",)):  # a warning of the first, once: CI passed a paper that prints the old number
            told = _chartbook(folder, *typed)
            assert told.exit_code == 1 and told.output.count("values.tex gives 3, and it is 4 now") == 1, told.output
        with pytest.warns(UserWarning, match="values.tex gives 3, and it is 4 now"):
            from chartbook import check
            from chartbook.manifest import load_manifest

            assert check.check_claims(load_manifest(folder), folder, built=True) == []
        assert _chartbook(folder, "export", "tex", str(folder / "values.tex")).exit_code == 0
        assert _chartbook(folder, "claims", "check-tex").exit_code == 0

    def test_a_paper_with_no_export_yet_is_not_old(self, work):
        folder = self._paper(work)
        (folder / "values.tex").unlink()  # as in a fresh clone: git ignores it
        for typed in (("claims", "check-tex"), ("run", "--check"), ("audit",)):
            told = _chartbook(folder, *typed)
            assert told.exit_code == 0, told.output


class TestAKeptModelsScores:
    def _model(self, work) -> Path:
        folder = _project(work / "m", {
            "project": {"id": "acme/m", "lock_outputs": False},
            "models": {"fit": {"path": "./_o/fit.json", "metrics_path": "./_o/scores.json", "keep": True}},
        })
        (folder / "_o" / "fit.json").write_text("{}", encoding="utf-8")
        (folder / "_o" / "scores.json").write_text('{"rmse": 0.25, "n": 3}', encoding="utf-8")
        _commit(folder)
        snapshot.make(folder)
        return folder

    def test_they_come_back_with_the_model(self, work):
        folder = self._model(work)
        shutil.rmtree(folder / "_o")
        assert "Its scores are back too, at _o/scores.json" in snapshot.restore(folder).remarks["model/fit"]
        assert json.loads((folder / "_o" / "scores.json").read_text(encoding="utf-8")) == {"rmse": 0.25, "n": 3}

    @pytest.mark.parametrize("names", [None, ["model/fit"]])
    def test_they_come_back_alone_where_the_model_is_there(self, work, names):
        folder = self._model(work)
        (folder / "_o" / "scores.json").unlink()
        done = snapshot.restore(folder, names)
        assert [(name, path) for name, path, *_ in done.put_back] == [("model/fit", "_o/scores.json")] and done.left == []

    def test_they_come_back_beside_a_model_that_is_a_folder(self, work):
        folder = _project(work / "m", {
            "project": {"id": "acme/m", "lock_outputs": False},
            "models": {"fit": {"path": "./_o/fit", "metrics_path": "./_o/scores.json", "keep": True}},
        })
        (folder / "_o" / "fit").mkdir()
        for name in ("a", "b"):
            (folder / "_o" / "fit" / name).write_text(name, encoding="utf-8")
        (folder / "_o" / "scores.json").write_text('{"rmse": 0.25}', encoding="utf-8")
        _commit(folder)
        snapshot.make(folder)
        (folder / "_o" / "scores.json").unlink()
        assert [path for _, path, *_ in snapshot.restore(folder).put_back] == ["_o/scores.json"]

    def test_not_beside_another_model(self, work):
        folder = self._model(work)
        (folder / "_o" / "scores.json").unlink()
        (folder / "_o" / "fit.json").write_text("another", encoding="utf-8")
        assert snapshot.restore(folder).put_back == [] and not (folder / "_o" / "scores.json").exists()


class TestALinkedBuildThatFailed:
    """A build that read a link and did not end may have written any file; not one that is as the build before left it."""

    def _built(self, work) -> Path:
        folder = _project(work / "b", {
            "project": {"id": "acme/b", "lock_outputs": False},
            "models": {"fit": {"path": "./_o/fit.json", "keep": True}}, "dataframes": {"d": {"path": "./_o/d.csv"}},
        })
        for name in ("fit.json", "d.csv"):
            (folder / "_o" / name).write_text("a\n1\n", encoding="utf-8")
            os.utime(folder / "_o" / name, (1_700_000_000, 1_700_000_000))
        _commit(folder)
        built.finished(built.began(folder, "acme/b"))
        built.began(folder, "acme/b", links=("acme/up",))  # and it stops
        (folder / "_o" / "d.csv").write_text("a\n2\n", encoding="utf-8")
        return folder

    def test_what_it_did_not_write_is_not_its(self, work):
        folder = self._built(work)
        assert set(built._linked_before(folder, built.read(folder))) == {"_o/d.csv", *(() if built.TELLS_A_REWRITE else ["_o/fit.json"])}

    def test_what_a_restore_put_back_is_not_its(self, work):
        folder = self._built(work)
        (folder / "_o" / "d.csv").unlink()
        had = built.before_a_restore(folder)
        (folder / "_o" / "d.csv").write_text("a\n1\n", encoding="utf-8")
        built.after_a_restore(folder, had, ["./_o/d.csv"])
        assert set(built._linked_before(folder, built.read(folder))) == (set() if built.TELLS_A_REWRITE else {"_o/fit.json"})

    def test_what_the_build_writes_during_a_restore_is_its(self, work):
        folder = self._built(work)
        for name in ("d.csv", "fit.json"):
            (folder / "_o" / name).unlink()
        had = built.before_a_restore(folder)
        for name in ("d.csv", "fit.json"):
            (folder / "_o" / name).write_text("a\n1\n", encoding="utf-8")
        built.after_a_restore(folder, had, ["./_o/fit.json"])
        assert "_o/d.csv" in built._linked_before(folder, built.read(folder))

    @pytest.mark.skipif(not built.TELLS_A_REWRITE, reason="nothing tells such a copy there, and every file is its")
    @pytest.mark.parametrize("there", [True, False])
    @pytest.mark.parametrize("ends", [True, False])
    def test_a_copy_that_keeps_the_old_time_and_size_is_its(self, work, ends, there):
        folder = self._built(work)
        shutil.rmtree(work / "cache")
        (folder / "_o" / "d.csv").write_text("a\n1\n", encoding="utf-8")
        os.utime(folder / "_o" / "d.csv", (1_700_000_000, 1_700_000_000))
        built.finished(built.began(folder, "acme/b"))
        if not there:
            (folder / "_o" / "d.csv").unlink()
        linked = built.began(folder, "acme/b", links=("acme/up",))
        (folder / "_o" / "d.csv").write_text("a\n2\n", encoding="utf-8")
        os.utime(folder / "_o" / "d.csv", (1_700_000_000, 1_700_000_000))
        if ends:
            built.finished(linked)
        assert set(built._linked_before(folder, built.read(folder))) == {"_o/d.csv"}

    def test_a_build_that_made_it_anew_and_then_failed_takes_the_mark_off(self, work):
        """Deleted as told, and trained again by a build that stopped at a later step: it was to be made a third time."""
        folder = self._built(work)
        file = folder / "_o" / "d.csv"
        built.finished(built.began(folder, "acme/b", links=("acme/up",)))
        assert set(built._linked_before(folder, built.read(folder))) >= {"_o/d.csv"}
        file.unlink()
        failed = built.began(folder, "acme/b")
        file.write_text("a\n3\n", encoding="utf-8")
        assert "_o/d.csv" in built._linked_before(folder, built.read(folder))  # it was killed: nothing says when it was made
        built.stopped(failed)
        assert "_o/d.csv" not in built._linked_before(folder, built.read(folder))
        file.unlink()
        file.write_text("a\n999\n", encoding="utf-8")  # by hand, later, with the link in place again
        assert "_o/d.csv" in built._linked_before(folder, built.read(folder))

    def test_a_deleted_file_made_again_with_an_old_time_takes_the_mark_off(self, work):
        """`shutil.copy2`: it was refused after every build, with "Delete them, and build again"."""
        folder = self._built(work)
        file = folder / "_o" / "d.csv"
        built.finished(built.began(folder, "acme/b", links=("acme/up",)))
        file.unlink()
        again = built.began(folder, "acme/b")
        file.write_text("a\n3\n", encoding="utf-8")
        os.utime(file, (1_700_000_000, 1_700_000_000))
        assert "_o/d.csv" not in built.finished(again).get("linked_outputs", {})

    def test_ctrl_c_notes_what_the_build_made_until_then(self, work, monkeypatch):
        from chartbook import run

        folder, seen = _project(work / "b", {
            "project": {"id": "acme/b", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv"}}, "scripts": {"build": "sleep 9"},
        }), []
        _commit(folder)

        def stops(*args, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(run, "execute", stops)
        monkeypatch.setattr(built, "stopped", seen.append)
        _chartbook(folder, "run")
        assert len(seen) == 1

    @pytest.mark.skipif(not built.TELLS_A_REWRITE, reason="told by whole seconds there")
    def test_a_build_begun_in_the_same_second_does_not_take_the_mark_off(self, work):
        folder = self._built(work)
        note = built.finished(built.began(folder, "acme/b"))  # and it writes nothing
        assert set(note["linked_outputs"]) == {"_o/d.csv"}


class TestTheStoreIsAway:
    def _kept(self, work) -> Path:
        folder = _project(work / "m", {
            "project": {"id": "acme/m", "lock_outputs": False}, "models": {"m": {"path": "./_o/m.bin", "keep": True}},
            "scripts": {"build": "echo made > _o/m.bin"},
        })
        (folder / "_o" / "m.bin").write_text("costly", encoding="utf-8")
        _commit(folder)
        snapshot.make(folder)
        (folder / "_o" / "m.bin").unlink()
        return folder

    @pytest.mark.parametrize("catalog", [True, False])
    def test_a_kept_output_is_not_made_again_with_no_word(self, work, monkeypatch, catalog):
        folder = self._kept(work)
        monkeypatch.delenv(config.STORE_ENV_VAR)
        home = work / "home"
        home.mkdir()
        monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
        if not catalog:
            (home / "settings.toml").write_text(tomli_w.dumps({"store": {"url": str(work / "store")}}), encoding="utf-8")
        else:
            (home / "catalog.toml").write_text(tomli_w.dumps({
                "catalog": {"title": "C"}, "stores": {name: {"url": str(work / name)} for name in ("other", "store")},
            }), encoding="utf-8")
            (work / "other").mkdir()
        default_store()  # as every command does: this machine has seen the store there
        os.rename(work / "store", work / "elsewhere")
        told = _chartbook(folder, "run")
        assert told.exit_code == 1 and "cannot be told while the store" in told.output and "--remake" in told.output, told.output
        assert not (folder / "_o" / "m.bin").exists()
        put = _chartbook(folder, "restore")
        assert put.exit_code == 1 and "cannot be told while the store" in put.output, put.output
        os.rename(work / "elsewhere", work / "store")
        put = _chartbook(folder, "restore")
        assert put.exit_code == 0, put.output
        assert (folder / "_o" / "m.bin").read_text(encoding="utf-8") == "costly"

    def test_a_store_this_machine_never_had_stops_nothing(self, work, monkeypatch):
        """A catalog that names a coauthor's drive: no first build of a kept output would run."""
        folder = self._kept(work)
        monkeypatch.delenv(config.STORE_ENV_VAR)
        home = work / "home"
        home.mkdir()
        monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
        (work / "mine").mkdir()
        (home / "catalog.toml").write_text(tomli_w.dumps({
            "catalog": {"title": "C"}, "stores": {"mine": {"url": str(work / "mine")}, "archive": {"url": str(work / "never"), "read_only": True}},
        }), encoding="utf-8")
        told = _chartbook(folder, "run")
        assert told.exit_code == 0 and (folder / "_o" / "m.bin").exists(), told.output

    def test_one_never_seen_that_the_catalog_sends_the_pipeline_to_does(self, work, monkeypatch):
        """A new machine, its drive not mounted yet: the kept output was made again, and restore said that no snapshot holds it."""
        folder = self._kept(work)
        monkeypatch.delenv(config.STORE_ENV_VAR)
        home = work / "home"
        home.mkdir()
        monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
        (work / "mine").mkdir()
        (home / "catalog.toml").write_text(tomli_w.dumps({
            "catalog": {"title": "C"}, "stores": {"mine": {"url": str(work / "mine")}, "team": {"url": str(work / "never"), "pipelines": ["acme/m"]}},
        }), encoding="utf-8")
        for command in ("run", "restore"):
            told = _chartbook(folder, command)
            assert told.exit_code == 1 and "cannot be told while the store 'team'" in " ".join(told.output.split()), told.output
        assert not (folder / "_o" / "m.bin").exists()

    @pytest.mark.parametrize("named_in", ["environment", "settings"])
    @pytest.mark.parametrize("name", ["stroe", "drive/not/mounted"])
    def test_a_folder_that_somebody_named_and_that_is_not_there(self, work, monkeypatch, named_in, name):
        """A slip in CHARTBOOK_STORE, a drive that this computer never saw: made again with no word, and "no snapshot holds it" with exit code 0."""
        folder = self._kept(work)
        home = work / "home"
        home.mkdir()
        monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
        if named_in == "environment":
            monkeypatch.setenv(config.STORE_ENV_VAR, str(work / name))
        else:
            monkeypatch.delenv(config.STORE_ENV_VAR)
            (home / "settings.toml").write_text(tomli_w.dumps({"store": {"url": str(work / name)}}), encoding="utf-8")
        for command in ("run", "restore"):
            told = _chartbook(folder, command)
            said = " ".join(told.output.split())
            assert told.exit_code == 1 and "No store is at" in said and "make its folder first:" in said, told.output
            assert ("which CHARTBOOK_STORE names" in said) == (named_in == "environment"), told.output
            # Each thing to type is alone on its line: the folder of a new store, and the build that goes on without it
            typed = [line for line in told.output.splitlines() if line.startswith("  ")]
            assert typed[0] == f"  {missing.make_folder_line(work / name)}" and typed[1].startswith("  chartbook run --remake"), told.output
        assert not (folder / "_o" / "m.bin").exists() and not (work / name).exists()
        # What it says to do works: the folder of a new store, or the word that it is to be made again
        assert _chartbook(folder, "run", "--remake").exit_code == 0
        (folder / "_o" / "m.bin").unlink()
        (work / name).mkdir(parents=True)
        assert _chartbook(folder, "run").exit_code == 0

    def test_a_catalog_that_the_settings_name_and_that_is_not_there(self, work, monkeypatch):
        """It went away with the drive it is on, its stores with it: what stands in for them has no snapshot, and the output was made again."""
        folder = self._kept(work)
        monkeypatch.delenv(config.STORE_ENV_VAR)
        home = work / "home"
        home.mkdir()
        monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
        (home / "settings.toml").write_text(tomli_w.dumps({"catalog": {"path": str(work / "drive" / "catalog.toml")}}), encoding="utf-8")
        for command in ("run", "restore"):
            told = _chartbook(folder, command)
            assert told.exit_code == 1 and "the catalog your settings name, is not there" in " ".join(told.output.split()), told.output
        assert not (folder / "_o" / "m.bin").exists()

    @pytest.mark.parametrize("command", ["snapshot", "lock inputs", "lock inputs --update"])
    def test_a_command_that_refuses_makes_no_store_at_a_slip(self, work, monkeypatch, command):
        """The store it left there was then a new one with nothing in it, and the next run made the output again."""
        self._kept(work)
        reader = _project(work / "r", {
            "project": {"id": "acme/r", "lock_outputs": False}, "models": {"m": {"path": "./_o/m.bin", "keep": True}},
            "dependencies": {} if command == "snapshot" else {"acme/m": {"path": "../m"}},
        })
        _commit(reader)
        if command != "snapshot":  # a pin of a store that is there, so that there is a note to write
            assert _chartbook(reader, "lock", "inputs").exit_code == 0
            _commit(reader)
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "stroe"))
        assert _chartbook(reader, *command.split()).exit_code == 1
        assert not (work / "stroe").exists()

    def test_a_file_in_the_place_of_the_store(self, work, monkeypatch):
        folder = self._kept(work)
        (work / "stroe").write_text("", encoding="utf-8")
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "stroe"))
        told = _chartbook(folder, "restore")
        said = " ".join(told.output.split())  # Linux and macOS say themselves that it is no folder, at the first look into it
        assert told.exit_code == 1 and ("is a file, and not the folder of a store" in said or "Not a directory" in said), told.output

    @pytest.mark.skipif(os.name != "nt", reason="a junction")
    def test_chartbooks_own_place_through_a_link(self, work, monkeypatch):
        """A home that is a junction stops nothing; a store there that is a junction to a drive that is away does."""
        folder = self._kept(work)
        monkeypatch.delenv(config.STORE_ENV_VAR)
        (work / "real").mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(work / "home"), str(work / "real")], check=True, capture_output=True)
        monkeypatch.setattr(config, "get_global_config_dir", lambda: work / "home")
        (work / "real" / "catalog.toml").write_text(tomli_w.dumps({"stores": {"default": {"url": str(work / "home" / "store")}}}), encoding="utf-8")
        assert _chartbook(folder, "restore").exit_code == 0
        (work / "real" / "catalog.toml").unlink()
        (work / "drive").mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(work / "real" / "store"), str(work / "drive")], check=True, capture_output=True)
        (work / "drive").rmdir()
        told = _chartbook(folder, "restore")
        assert told.exit_code == 1 and "No store is at" in " ".join(told.output.split()), told.output

    def test_chartbooks_own_place_with_no_store_yet_stops_nothing(self, work, monkeypatch):
        """Nobody named it: a new computer, and the first build of a kept output."""
        folder = self._kept(work)
        monkeypatch.delenv(config.STORE_ENV_VAR)
        monkeypatch.setattr(config, "get_global_config_dir", lambda: work / "home" / ".chartbook")
        assert _chartbook(folder, "restore").exit_code == 0
        told = _chartbook(folder, "run")
        assert told.exit_code == 0 and (folder / "_o" / "m.bin").exists(), told.output

    def test_a_store_yet_to_be_made_stops_nothing_once_its_folder_is_there(self, work):
        (work / "store").mkdir(exist_ok=True)
        folder = _project(work / "n", {
            "project": {"id": "acme/n", "lock_outputs": False}, "models": {"m": {"path": "./_o/m.bin", "keep": True}},
            "scripts": {"build": "echo made > _o/m.bin"},
        })
        _commit(folder)
        told = _chartbook(folder, "run")
        assert told.exit_code == 0, told.output


class TestAColleaguesSnapshotTakesThePlace:
    def test_it_is_said_where_the_newest_was_not_pulled(self, work):
        first = _project(work / "one", {"project": {"id": "acme/up", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv"}}})
        (first / "_o" / "d.csv").write_text(_csv(2), encoding="utf-8")
        _commit(first)
        snapshot.make(first, made_at="2026-01-01T00:00:00Z")
        shutil.copytree(first, work / "two")
        (first / "_o" / "d.csv").write_text(_csv(3), encoding="utf-8")
        (first / "x.txt").write_text("x", encoding="utf-8")
        theirs = _commit(first)
        assert snapshot.make(first, made_at="2026-01-02T00:00:00Z").newer is None
        (work / "two" / "y.txt").write_text("y", encoding="utf-8")
        _commit(work / "two")
        (work / "two" / "_o" / "d.csv").write_text(_csv(1), encoding="utf-8")
        report = snapshot.make(work / "two")
        assert report.made and report.newer.commit == theirs and report.newer_why == "unknown"

    @pytest.mark.parametrize("now, said", [
        (_csv(3), "it ends sooner, at 2024-01-03, and ended at 2024-01-06 (6 rows before, 3 now); the rows up to there are unchanged"),
        (_csv(6, "z"), "its columns changed: 'y' is gone; 'z' is new (6 rows before, 6 now); whether earlier values of its other columns"),
        (_csv(3, "z"), "its columns changed: 'y' is gone; 'z' is new; whether earlier values of its other columns changed was not compared; it ends sooner"),
        (_csv(6).replace("02,2", "02,9"), "earlier rows changed: some rows between"),
    ])
    def test_what_an_update_says_of_the_rows(self, work, now, said):
        folder = _project(work / "one", {
            "project": {"id": "acme/up", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv", "date_col": "date"}},
        })
        (folder / "_o" / "d.csv").write_text(_csv(6), encoding="utf-8")
        _commit(folder)
        was = snapshot.make(folder).snapshot
        (folder / "_o" / "d.csv").write_text(now, encoding="utf-8")
        then = snapshot.make(folder).snapshot
        assert standins.since(was.assets["d"], then.assets["d"], then, default_store()).startswith(said)


class TestAFolderThatMoved:
    def test_the_snapshot_of_a_tagged_commit_stays(self, work):
        folder = _project(work / "one", {"project": {"id": "acme/up", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv"}}})
        for days in (1, 2, 3):
            (folder / "_o" / "d.csv").write_text(_csv(days), encoding="utf-8")
            (folder / "x.txt").write_text(str(days), encoding="utf-8")
            _commit(folder)
            if days == 1:
                _git(folder, "tag", "june-draft")
            snapshot.make(folder)
        own = default_store()
        taken = snapshot.all_snapshots(own)
        there = snapshot._pinnable(own, taken)
        assert there == {taken[0].path, taken[2].path}
        folder.rename(work / "moved")
        assert snapshot._pinnable(own, taken) == {taken[0].path}  # the newest is kept as the newest


def test_a_file_with_conflict_marks_says_so():
    with pytest.raises(tomlfile.TOMLDecodeError, match="Git's conflict marks are in it, at line 2"):
        tomlfile.loads('a = 1\n<<<<<<< HEAD\nb = 1\n=======\nb = 2\n>>>>>>> side\n')


def test_an_upgrade_of_a_file_with_conflict_marks_says_so(tmp_path):
    (tmp_path / "chartbook.toml").write_text('<<<<<<< HEAD\n[project]\n=======\n[project]\n>>>>>>> side\n', encoding="utf-8")
    told = _chartbook(tmp_path, "upgrade")
    assert told.exit_code == 1 and "Git's conflict marks are in it, at line 1" in told.output, told.output


def test_a_model_trained_on_these_very_files_is_not_said_to_be_old(work):
    folder = _project(work / "m", {
        "project": {"id": "acme/m", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv"}},
        "models": {"fit": {"path": "./_o/fit.json", "keep": True, "depends_on": ["dataframe/d"]}},
    })

    def made(days: int):
        (folder / "_o" / "d.csv").write_text(_csv(days), encoding="utf-8")
        return snapshot.make(folder)

    (folder / "_o" / "fit.json").write_text("{}", encoding="utf-8")
    _commit(folder)
    made(1)
    assert any("kept as it was" in said for _, said in made(2).rows_said or [])
    last = made(1)
    assert last.made, last
    assert not any("kept as it was" in said for _, said in last.rows_said or []), (last.snapshot.assets, last.rows_said)

