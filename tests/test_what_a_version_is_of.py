"""A thing is put back, kept and pinned as what it is: the picture of this data, a mark given in another store, the file and not its Git LFS pointer."""

import json
import shutil

import pytest
import tomli_w

from chartbook import claims, lock, run, sharing, snapshot
from chartbook.gitcache import GitCache
from chartbook.store import FolderStore, default_store
from chartbook.utils import _matches
from tests.fixtures import remove_tree
from tests.test_claims_lock import _commit, _git, _statuses, _whole, _write_toml
from tests.test_wrong_numbers_are_found import _pipeline, _problems

TIMES = ["2026-01-01T00:00:00.000000Z", "2026-02-01T00:00:00.000000Z", "2026-03-01T00:00:00.000000Z"]
POINTER = b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"a" * 64 + b"\nsize 12345\n"


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


class TestAPictureOfThisData:
    """A structured table's display file is put back beside the data it was drawn from, never beside another version's."""

    @pytest.fixture
    def table(self, work):
        """Two snapshots of a kept table: 1.0 and its picture, then 2.0 and its picture."""
        folder = work / "p"
        _write_toml(folder / "chartbook.toml", {
            "project": {"id": "acme/p"},
            "tables": {"t": {"name": "T", "path": "./_output/t.tex", "data_path": "./_data/t.csv", "key_col": "k", "keep": True}},
        })
        (folder / ".gitignore").write_text("_data/\n_output/\n", encoding="utf-8", newline="\n")
        (folder / "_data").mkdir()
        (folder / "_output").mkdir()
        _git(folder, "init", "--quiet", "-b", "main")
        _commit(folder, "one")
        for at, value in enumerate(("1.0", "2.0")):
            self._build(folder, value)
            (folder / "n.txt").write_text(value, encoding="utf-8")
            _commit(folder, value)
            snapshot.make(folder, made_at=TIMES[at])
        return folder

    @staticmethod
    def _build(folder, value):
        (folder / "_data" / "t.csv").write_text(f"k,v\na,{value}\n", encoding="utf-8", newline="\n")
        (folder / "_output" / "t.tex").write_text(f"picture of {value}", encoding="utf-8", newline="\n")

    def test_the_picture_of_the_data_on_disk_is_put_back(self, table):
        self._build(table, "1.0")
        (table / "_output" / "t.tex").unlink()
        assert [name for name, _, _ in run.kept_missing(table)] == ["table/t"]
        report = snapshot.restore(table)
        assert [(name, taken.made_at) for name, _, taken, _ in report.put_back] == [("table/t", TIMES[0])]
        assert (table / "_output" / "t.tex").read_text(encoding="utf-8") == "picture of 1.0"

    def test_where_no_snapshot_has_it_nothing_is_and_a_build_goes_on(self, table):
        self._build(table, "3.0")
        (table / "_output" / "t.tex").unlink()
        assert run.kept_missing(table) == []
        report = snapshot.restore(table)
        assert report.put_back == [] and "drawn from the data that is on disk now" in report.left[0][1]
        assert not (table / "_output" / "t.tex").exists()

    def test_a_new_write_up_is_the_same_data(self, table):
        """Its docs changed and its data did not: the picture is put back, and the costly build is stopped for it."""
        manifest = (table / "chartbook.toml").read_text(encoding="utf-8")
        (table / "chartbook.toml").write_text(manifest + 'docs = "Other words."\n', encoding="utf-8", newline="\n")
        _commit(table, "words")
        (table / "_output" / "t.tex").unlink()
        assert [name for name, _, _ in run.kept_missing(table)] == ["table/t"]
        snapshot.restore(table)
        assert (table / "_output" / "t.tex").read_text(encoding="utf-8") == "picture of 2.0"

    def test_a_newer_record_that_cannot_be_read_may_be_of_this_data(self, table):
        (table / "_output" / "t.tex").unlink()
        record = snapshot.history(table, default_store())[-1].path
        record.chmod(0o644)
        record.write_bytes(record.read_bytes()[:200])
        with pytest.raises(snapshot.SnapshotError, match="cannot be read"):
            run.kept_missing(table)
        report = snapshot.restore(table)
        assert report.put_back == [] and report.lost == ["table/t"] and "cannot be read" in report.left[0][1]

    def test_a_picture_the_store_lacks_stops_no_build(self, table):
        """`chartbook restore` could not put it back, so a run that stopped for it would stop for ever."""
        (table / "_output" / "t.tex").unlink()
        taken = snapshot.history(table, default_store())[-1]
        kept = [f for f in default_store().root.rglob("t.tex") if TIMES[1][:10] in str(f)]
        assert kept, taken.path
        for file in kept:
            file.chmod(0o644)
            file.unlink()
        assert run.kept_missing(table) == []
        report = snapshot.restore(table)
        assert report.put_back == [] and report.lost == ["table/t"]

    @pytest.mark.parametrize("newest", ["its picture has not come", "its record has not come"])
    def test_an_older_drawing_never_stands_in_for_the_newest(self, table, newest):
        """The same data drawn again: where the newest drawing cannot be had, the one before it is not put back in silence."""
        (table / "_output" / "t.tex").write_text("drawn again", encoding="utf-8", newline="\n")
        (table / "n.txt").write_text("again", encoding="utf-8")
        _commit(table, "again")
        taken = snapshot.make(table, made_at=TIMES[2]).snapshot
        (table / "_output" / "t.tex").unlink()
        if newest == "its picture has not come":
            (gone,) = [f for f in default_store().root.rglob("t.tex") if f.read_text(encoding="utf-8") == "drawn again"]
            gone.chmod(0o644)
            gone.unlink()
            assert run.kept_missing(table) == []
        else:
            taken.path.chmod(0o644)
            taken.path.write_bytes(taken.path.read_bytes()[:200])
            with pytest.raises(snapshot.SnapshotError, match="cannot be read"):
                run.kept_missing(table)
        report = snapshot.restore(table)
        assert report.put_back == [] and report.lost == ["table/t"]
        assert not (table / "_output" / "t.tex").exists()

    def test_data_that_has_not_come_stops_the_build(self, table):
        """The picture can be drawn again from the data; the data is what a build would pay for again."""
        (table / "_data" / "t.csv").unlink()
        newest = snapshot.history(table, default_store())[-1]
        gone = [f for f in newest.path.parent.parent.rglob("*") if f.is_file() and f.suffix == ".csv"]
        assert gone
        for file in gone:
            file.chmod(0o644)
            file.unlink()
        with pytest.raises(snapshot.SnapshotError, match="If a sync is still bringing its files, wait"):
            run.kept_missing(table)

    def test_with_its_data_gone_too_the_newest_of_both_is(self, table):
        self._build(table, "3.0")
        (table / "_output" / "t.tex").unlink()
        (table / "_data" / "t.csv").unlink()
        snapshot.restore(table)
        assert "2.0" in (table / "_data" / "t.csv").read_text(encoding="utf-8")
        assert (table / "_output" / "t.tex").read_text(encoding="utf-8") == "picture of 2.0"


def _dates(folder, days: int) -> None:
    import datetime

    import polars as pl

    first = datetime.date(2026, 1, 1)
    pl.DataFrame({"d": [first + datetime.timedelta(days=n) for n in range(days)], "v": list(range(days))}).write_parquet(
        folder / "_data" / "x.parquet"
    )


def test_a_locked_output_is_not_put_back_past_a_newer_record_that_cannot_be_read(work):
    """The older version passes the lock, and so may the one that cannot be read, which is newer."""
    folder = work / "p"
    _write_toml(folder / "chartbook.toml", {
        "project": {"id": "acme/p"}, "dataframes": {"x": {"path": "./_data/x.parquet", "docs": "d", "date_col": "d", "keep": True}},
    })
    (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
    (folder / "_data").mkdir()
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "one")
    _dates(folder, 100)
    snapshot.make(folder, made_at=TIMES[0])
    _dates(folder, 122)
    newest = snapshot.make(folder, made_at=TIMES[1]).snapshot
    _dates(folder, 80)
    fewer = snapshot.make(folder, store=FolderStore(work / "aside"), made_at=TIMES[0]).snapshot.assets["x"]
    history = snapshot.history(folder, default_store())
    older = [taken for taken in history if taken.made_at == TIMES[0]]
    locked = snapshot.LockedOutput(older[0].assets["x"], {"path": "./_data/x.parquet", "date_col": "d"}, True)
    assert snapshot.version_to_restore(history, default_store(), "x", locked, pipeline="acme/p")[0].made_at == TIMES[1]
    newest.path.chmod(0o644)
    newest.path.write_bytes(newest.path.read_bytes()[:200])
    # The very bytes locked are what chartbook.lock names: they are put back
    assert snapshot.version_to_restore(older, default_store(), "x", locked, pipeline="acme/p")[0].made_at == TIMES[0]
    # And the very rows, in another file
    same_rows = snapshot.LockedOutput({**older[0].assets["x"], "content_hash": "sha256:" + "0" * 64}, locked.entry, True)
    assert snapshot.version_to_restore(older, default_store(), "x", same_rows, pipeline="acme/p")[0].made_at == TIMES[0]
    # Newer rows pass too, and so may what the newer one has
    others = snapshot.LockedOutput(fewer, locked.entry, True)
    found, why, _ = snapshot.version_to_restore(older, default_store(), "x", others, pipeline="acme/p")
    assert found is None and isinstance(why, snapshot.CannotTell)
    # Locked by its bytes, nothing newer could pass: the locked one is put back
    locked = snapshot.LockedOutput(older[0].assets["x"], {"path": "./_data/x.parquet"}, False)
    assert snapshot.version_to_restore(older, default_store(), "x", locked, pipeline="acme/p")[0].made_at == TIMES[0]


class TestMarksAndLabelsInAnotherStore:
    """The newest snapshot, which has the mark or the label, is in one store, and the version it keeps in another."""

    @pytest.fixture
    def two(self, work):
        folder = work / "p"
        (folder / "_data").mkdir(parents=True)
        (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
        manifest = {
            "project": {"id": "acme/p"},
            "dataframes": {"x": {"path": "./_data/x.bin", "docs": "d"}},
            "models": {"m": {"path": "./_data/m.bin", "docs": "d"}},
        }
        _write_toml(folder / "chartbook.toml", manifest)
        _git(folder, "init", "--quiet", "-b", "main")
        first, second = FolderStore(work / "first"), FolderStore(work / "second")
        taken = []
        for at in range(2):
            (folder / "_data" / "x.bin").write_bytes(f"x{at}".encode())
            (folder / "_data" / "m.bin").write_bytes(f"m{at}".encode())
            (folder / "n.txt").write_text(str(at), encoding="utf-8")
            _commit(folder, f"c{at}")
            taken.append(snapshot.make(folder, store=first, made_at=TIMES[at], complete=True).snapshot)
        return folder, manifest, first, second, taken

    @staticmethod
    def _gone(folder, first, second, **options):
        remove_tree(folder)  # made on another computer: the records are what there is
        plan = snapshot.plan_removals(first, set(), keep_days=0, others=[second], **options)
        return [taken.made_at for taken, _ in plan.remove]

    @pytest.mark.parametrize("aggressive", [False, True])
    def test_a_mark(self, two, aggressive):
        folder, manifest, first, second, _ = two
        manifest["dataframes"]["x"]["keep"] = True
        _write_toml(folder / "chartbook.toml", manifest)
        _commit(folder, "kept")
        snapshot.make(folder, store=second, made_at=TIMES[2])
        assert self._gone(folder, first, second, aggressive=aggressive) == []

    def test_a_label(self, two):
        folder, manifest, first, second, taken = two
        manifest["models"]["m"]["aliases"] = {"champion": taken[0].assets["model/m"]["content_hash"][len("sha256:"):][:12]}
        _write_toml(folder / "chartbook.toml", manifest)
        _commit(folder, "labelled")
        snapshot.make(folder, store=second, made_at=TIMES[2])
        assert snapshot.all_snapshots(second)[-1].labels
        assert self._gone(folder, first, second) == []

    def test_a_mark_taken_out_since_keeps_nothing(self, two):
        folder, manifest, first, second, _ = two
        manifest["dataframes"]["x"]["keep"] = True
        _write_toml(folder / "chartbook.toml", manifest)
        _commit(folder, "kept")
        snapshot.make(folder, store=second, made_at="2026-01-15T00:00:00.000000Z")
        assert self._gone(folder, first, second) == [TIMES[0]]

    def test_a_record_in_the_other_store_that_cannot_be_read_stops_nothing(self, two):
        folder, _, first, second, _ = two
        taken = snapshot.make(folder, store=second, made_at=TIMES[2]).snapshot
        taken.path.chmod(0o644)
        taken.path.write_bytes(taken.path.read_bytes()[:100])
        assert self._gone(folder, first, FolderStore(second.root)) == [TIMES[0]]

    def test_another_repository_of_the_same_name_keeps_nothing_here(self, two, work):
        folder, manifest, first, second, _ = two
        other = work / "other"
        shutil.copytree(folder, other, ignore=shutil.ignore_patterns(".git"))
        manifest["dataframes"]["x"]["keep"] = True
        _write_toml(other / "chartbook.toml", manifest)
        _git(other, "init", "--quiet", "-b", "main")
        _commit(other, "a first commit of its own")
        snapshot.make(other, store=second, made_at=TIMES[2])
        assert self._gone(folder, first, second) == [TIMES[0]]


class TestGitLFS:
    """A pointer git leaves in place of a large file is never pinned, or kept in a snapshot, as the data."""

    @pytest.fixture
    def upstream(self, work):
        repo = work / "up"
        (repo / "data").mkdir(parents=True)
        (repo / "data" / "big.parquet").write_bytes(POINTER)
        (repo / "data" / "small.txt").write_bytes(b"small")
        (repo / "data" / "t.csv").write_bytes(POINTER)
        _write_toml(repo / "chartbook.toml", {
            "project": {"id": "acme/up"},
            "dataframes": {"big": {"path": "./data/big.parquet", "docs": "d"}},
            "files": {"small": {"path": "./data/small.txt", "lock": True}},
            "tables": {"t": {"name": "T", "path": "./data/t.csv", "key_col": "k"}},
        })
        _git(repo, "init", "--quiet", "-b", "main")
        _commit(repo, "one")
        return repo

    def _down(self, work, entry):
        folder = work / "down"
        _write_toml(folder / "chartbook.toml", {"project": {"id": "acme/down"}, "dependencies": {"acme/up": entry}})
        return folder

    def test_a_pin_of_a_clone_says_so_and_pins_the_rest(self, work, upstream):
        report = lock.pin(self._down(work, {"git": "../up"}), default_store(), git_cache=GitCache(work / "cache"))
        found = _statuses(report)
        assert (found["big"], found["table/t"]) == ("lfs", "lfs")
        said = [event.detail for event in report.events if event.status == "lfs"]
        assert any("big.parquet is a Git LFS pointer" in line for line in said), said
        assert "lfs" in lock.PROBLEM_STATUSES
        assert "content_hash" not in lock.read_lock(work / "down").assets["acme/up:big"]

    @staticmethod
    def _with_a_claim(upstream):
        manifest = (upstream / "chartbook.toml").read_text(encoding="utf-8")
        (upstream / "chartbook.toml").write_text(
            manifest + '\n[claims.c]\nname = "C"\nbody = "b"\ndata = { y = { value = 1.0 } }\n', encoding="utf-8", newline="\n"
        )
        _commit(upstream, "a claim")

    def test_a_results_pin_uses_the_file_the_folder_has(self, work, upstream):
        """With Git LFS, git holds the pointer and the folder the file: the file is what is pinned."""
        import hashlib

        real = b"k,v\na,1.5\n"
        pointer = POINTER.replace(b"a" * 64, hashlib.sha256(real).hexdigest().encode())
        (upstream / "data" / "t.csv").write_bytes(pointer)
        self._with_a_claim(upstream)
        (upstream / "data" / "t.csv").write_bytes(real)
        _git(upstream, "update-index", "--assume-unchanged", "data/t.csv")  # as git lfs has git see it
        down = self._down(work, {"path": "../up", "mode": "results"})
        report = lock.pin(down, default_store())
        assert _statuses(report) == {"claim/c": "pinned", "table/t": "pinned"}, report.events
        from chartbook import tables

        assert tables.load("acme/up:table/t", project_dir=down).to_dataframe()["v"].to_list() == [1.5]

    @pytest.mark.parametrize("entry", [{"git": "../up"}, {"path": "../up"}])
    def test_a_results_pin_says_so_and_pins_the_claims(self, work, upstream, entry):
        self._with_a_claim(upstream)
        report = lock.pin(self._down(work, {**entry, "mode": "results"}), default_store(), git_cache=GitCache(work / "cache"))
        assert _statuses(report) == {"claim/c": "pinned", "table/t": "lfs"}, report.events
        assert ["data/t.csv is a Git LFS pointer" in e.detail for e in report.events if e.status == "lfs"] == [True]

    @pytest.mark.parametrize("update", [False, True])
    def test_a_pin_made_where_the_files_were_fetched_is_kept(self, work, upstream, update):
        """One person's git fetches the files, another's leaves the pointers: the second keeps the first's pins."""
        from polars import DataFrame

        down = self._down(work, {"git": "../up"})
        cache = GitCache(work / "cache")
        lock.pin(down, default_store(), git_cache=cache)
        (clone,) = {manifest.parent for manifest in (work / "cache").rglob("chartbook.toml")}
        for name in ("big.parquet", "t.csv"):
            (clone / "data" / name).chmod(0o644)
        DataFrame({"a": [1]}).write_parquet(clone / "data" / "big.parquet")
        (clone / "data" / "t.csv").write_bytes(b"k,v\na,1.5\n")
        lock.pin(down, default_store(), git_cache=cache)
        pinned = {name: lock.read_lock(down).assets[name]["content_hash"] for name in ("acme/up:big", "acme/up:table/t")}
        for name in ("big.parquet", "t.csv"):
            (clone / "data" / name).write_bytes(POINTER)
        report = (lock.update if update else lock.pin)(down, store=default_store(), git_cache=cache)
        assert not {"moved", "stale", "lfs"} & set(_statuses(report).values()), report.events
        assert {name: lock.read_lock(down).assets[name].get("content_hash") for name in pinned} == pinned

    def test_a_picture_in_lfs_leaves_a_table_with_inline_data_pinned(self, work, upstream):
        manifest = (upstream / "chartbook.toml").read_text(encoding="utf-8")
        (upstream / "chartbook.toml").write_text(
            manifest + '\n[tables.i]\nname = "I"\npath = "./data/i.png"\ndata = { a = { value = 1.0 } }\n', encoding="utf-8", newline="\n"
        )
        (upstream / "data" / "i.png").write_bytes(POINTER)
        _commit(upstream, "inline")
        report = lock.pin(self._down(work, {"git": "../up", "mode": "results"}), default_store(), git_cache=GitCache(work / "cache"))
        assert _statuses(report) == {"table/i": "pinned", "table/t": "lfs"}, report.events

    @pytest.mark.parametrize("mode", [{}, {"mode": "results"}])
    def test_a_picture_in_lfs_is_no_warning_that_nothing_clears(self, work, upstream, mode, monkeypatch):
        (upstream / "data" / "u.csv").write_bytes(b"k,v\na,1.5\n")
        (upstream / "data" / "u.png").write_bytes(POINTER)
        _write_toml(upstream / "chartbook.toml", {"project": {"id": "acme/up"}, "tables": {
            "u": {"name": "U", "path": "./data/u.png", "data_path": "./data/u.csv", "key_col": "k"},
        }})
        _commit(upstream, "a picture")
        monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(work / "cache"))
        down = self._down(work, {"git": "../up", **mode})
        assert _statuses(lock.pin(down, default_store())) == {"table/u": "pinned"}
        report = lock.verify(down, default_store())
        assert [(p.asset, p.message) for p in (*report.problems, *report.warnings)] == []

    def test_a_claims_values(self, work, upstream):
        _write_toml(upstream / "chartbook.toml", {"project": {"id": "acme/up"}, "claims": {
            "c": {"name": "C", "body": "b", "data_path": "./data/c.toml"},
        }})
        (upstream / "data" / "c.toml").write_bytes(POINTER)
        _commit(upstream, "values")
        for mode in ({}, {"mode": "results"}):
            report = lock.pin(self._down(work, {"git": "../up", **mode}), default_store(), git_cache=GitCache(work / "cache"))
            assert _statuses(report) == {"claim/c": "lfs"}, report.events
        with pytest.raises(snapshot.SnapshotError, match="c.toml is a Git LFS pointer"):
            snapshot.make(upstream)

    def test_an_output_is_not_locked_and_the_others_are_locked_and_checked(self, upstream):
        from polars import DataFrame

        manifest = (upstream / "chartbook.toml").read_text(encoding="utf-8")
        (upstream / "chartbook.toml").write_text(
            manifest + '\n[dataframes.x]\npath = "./data/x.parquet"\ndocs = "d"\n', encoding="utf-8", newline="\n"
        )
        DataFrame({"a": [1]}).write_parquet(upstream / "data" / "x.parquet")
        said = {event.name: (event.status, event.detail) for event in lock.lock_outputs(upstream, auto=True).events}
        assert said["x"][0] == "locked" and said["big"][0] == "skipped_lfs"
        assert "data/big.parquet is a Git LFS pointer, and not the file itself" in said["big"][1]
        assert {name for _, name in lock.read_lock(upstream).outputs} == {"x"}
        # Both locked where both were there, then one not fetched and the other changed: each is said
        DataFrame({"a": [5]}).write_parquet(upstream / "data" / "big.parquet")
        lock.lock_outputs(upstream, auto=True)
        (upstream / "data" / "big.parquet").write_bytes(POINTER)
        DataFrame({"a": [2]}).write_parquet(upstream / "data" / "x.parquet")
        assert {check.name: check.status for check in lock.verify_outputs(upstream).checks} == {"big": "UNVERIFIABLE", "x": "MISMATCH"}

    @pytest.mark.parametrize("left", ["big", "t"])
    def test_a_snapshot_is_not_made(self, upstream, left):
        from polars import DataFrame

        if left == "t":
            DataFrame({"a": [1]}).write_parquet(upstream / "data" / "big.parquet")
        else:
            (upstream / "data" / "t.csv").write_bytes(b"k,v\na,1\n")
        _commit(upstream, "one of them fetched")
        with pytest.raises(snapshot.SnapshotError, match="is a Git LFS pointer, and not the file itself: `git lfs pull` fetches it"):
            snapshot.make(upstream)
        assert snapshot.all_snapshots(default_store()) == []


def test_a_folder_git_cannot_ask_about_is_said_and_is_no_traceback(work):
    repo = work / "up"
    _write_toml(repo / "chartbook.toml", {
        "project": {"id": "acme/up"}, "claims": {"c": {"name": "C", "body": "b", "data": {"y": {"value": 1.0}}}},
    })
    _git(repo, "init", "--quiet", "-b", "main")
    _commit(repo, "one")
    folder = work / "down"
    _write_toml(folder / "chartbook.toml", {"project": {"id": "acme/down"}, "dependencies": {"acme/up": {"path": "../up", "mode": "results"}}})
    (repo / ".git" / "index").write_bytes(b"not an index")
    report = lock.pin(folder, default_store())
    assert [status for status, _ in _whole(report)] == ["unreachable"]
    assert "git cannot say what is not committed" in _whole(report)[0][1]


def test_a_models_new_scores_are_a_new_snapshot(work):
    folder = work / "p"
    (folder / "_out").mkdir(parents=True)
    (folder / ".gitignore").write_text("_out/\n", encoding="utf-8", newline="\n")
    _write_toml(folder / "chartbook.toml", {
        "project": {"id": "acme/p"}, "models": {"m": {"path": "./_out/m.bin", "docs": "d", "metrics_path": "./_out/m.json"}},
    })
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "one")
    (folder / "_out" / "m.bin").write_bytes(b"weights")
    (folder / "_out" / "m.json").write_text(json.dumps({"rmse": 0.3}), encoding="utf-8")
    assert snapshot.make(folder, made_at=TIMES[0]).made
    assert not snapshot.make(folder, made_at=TIMES[1]).made
    (folder / "_out" / "m.json").write_text(json.dumps({"rmse": 0.2}), encoding="utf-8")
    again = snapshot.make(folder, made_at=TIMES[2])
    assert again.made and again.snapshot.assets["model/m"]["metrics"] == {"rmse": 0.2}


def test_the_latest_is_not_exported_past_one_whose_record_has_not_come(work):
    folder = work / "p"
    (folder / "_data").mkdir(parents=True)
    (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
    _write_toml(folder / "chartbook.toml", {"project": {"id": "acme/p"}, "files": {"x": {"path": "./_data/x.txt"}}})
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "one")
    store = FolderStore(work / "mine")
    for at in range(2):
        (folder / "_data" / "x.txt").write_text(str(at), encoding="utf-8")
        newest = snapshot.make(folder, store=store, made_at=TIMES[at], complete=True).snapshot
    newest.path.unlink()
    store = FolderStore(work / "mine")
    with pytest.raises(sharing.SharingError, match="has files and no record yet, .*Nothing was exported"):
        sharing.export(store, "acme/p", work / "out", which="latest")
    assert not (work / "out").exists()


class TestThePaper:
    WRONG = "It is \\cbcheck{9.99\\%}{claim/s#y}."

    @pytest.mark.parametrize("before", [
        "\\verb |%|", "\\verb  +%+", "\\Verb|a % b|", "\\Verb[fontsize=\\small]{a % b}", "\\mintinline{python}{t % 12}",
        "\\mintinline[breaklines]{python}|t % 12|", "\\newif\\ifdraft\\ifdraft{\\small Draft}\\endinput\\fi", "\\ifdraft{\\small Draft}\\else x\\endinput\\fi",
    ])
    def test_what_follows_is_read(self, tmp_path, before):
        assert len(_problems(_pipeline(tmp_path, tex=f"{before} {self.WRONG}"))) == 1

    @pytest.mark.parametrize("before", ["\\ifstrequal{a}{b}{c}{d}\\endinput\n", "\\endinput\n"])
    def test_what_follows_the_end_is_not(self, tmp_path, before):
        assert _problems(_pipeline(tmp_path, tex=f"{before} {self.WRONG}")) == []

    def test_the_appendix_names_a_file_that_is_not_there(self, tmp_path):
        base = _pipeline(tmp_path, tex="\\cbcheck{4.98\\%}{claim/s#y} \\cbcheck{4.98}")
        results = claims.check_tex_files([base / "paper.tex"], base)
        assert [one.ok for one in results] == [True, False]
        latex, markdown = claims.render_tex_appendix_latex(results, base_dir=base), claims.render_tex_appendix(results, base_dir=base)
        assert "\\texttt{}" not in latex and "it takes two" in latex and "it takes two" in markdown and "``" not in markdown
        openpyxl = pytest.importorskip("openpyxl")
        from chartbook.factcheck_xlsx import write_factcheck_xlsx

        write_factcheck_xlsx(tmp_path / "a.xlsx", results, base_dir=base, tex_files=[base / "paper.tex"])
        cells = [str(cell) for sheet in openpyxl.load_workbook(tmp_path / "a.xlsx") for row in sheet.iter_rows(values_only=True) for cell in row]
        assert any("it takes two" in cell for cell in cells)


def test_a_name_with_a_dot_is_matched_as_glob_matches_it():
    assert lock._posix_glob_match("claims/a.toml", "claims/*.toml") and lock._posix_glob_match("c/d/e.toml", "c/**/*.toml")
    assert not lock._posix_glob_match("claims/.old.toml", "claims/*.toml") and not lock._posix_glob_match("c/.d/e.toml", "c/**/*.toml")
    assert _matches(["a"], ["a"])
