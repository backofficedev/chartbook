"""Tests for ``keep = true``: a costly output's every version stays in the store,
``chartbook restore`` puts it back on disk, and a build that would make it again
stops first. The design is ``docs_src/design/keep.md``.

``costly`` is a pipeline with a dataframe that cost something to make,
``embeddings``, marked ``keep = true``, and a cheap one, ``summary``.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import index, lock, run, snapshot
from chartbook.check import check_paths
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.run import RunError
from chartbook.store import default_store
from tests.fixtures import remove_tree

OLDEST = "2025-11-01T00:00:00.000000Z"
OLDER = "2025-12-01T00:00:00.000000Z"
OLD = "2026-01-01T00:00:00.000000Z"
LESS_OLD = "2026-02-01T00:00:00.000000Z"  # all four long before any keep window
KEPT = "which is kept (`keep = true` in its chartbook.toml)"


def _git(directory: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True, encoding="utf-8", errors="replace"
    )
    return result.stdout.strip()


def _commit(repository: Path, message: str = "Work") -> str:
    if not (repository / ".git").exists():
        (repository / ".gitignore").write_text("chartbook.lock\n_data/\n_models/\n*.log\n", encoding="utf-8", newline="\n")
        _git(repository, "init", "--quiet", "-b", "main")
    _git(repository, "add", "-A")
    _git(repository, "commit", "--quiet", "--allow-empty", "-m", message)
    return _git(repository, "rev-parse", "HEAD")


def _manifest(directory: Path, table: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    return directory


def _write(directory: Path, name: str, content: bytes) -> Path:
    (directory / "_data").mkdir(exist_ok=True)
    file = directory / "_data" / f"{name}.parquet"
    file.write_bytes(content)
    return file


COSTLY = {
    "project": {"id": "acme/docs"},
    "dataframes": {
        "embeddings": {"path": "./_data/embeddings.parquet", "docs": "d", "keep": True},
        "summary": {"path": "./_data/summary.parquet", "docs": "d"},
    },
    # A build that writes what it declares, as a run requires of one (and says so in build.log)
    "scripts": {"build": "echo built >> build.log && echo made >> _data/embeddings.parquet && echo made >> _data/summary.parquet"},
}


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def costly(work):
    """A pipeline whose ``embeddings`` cost something to make, and is marked; built and committed."""
    directory = _manifest(work / "docs", COSTLY)
    (directory / "README.md").write_text("# docs\n", encoding="utf-8", newline="\n")
    _write(directory, "embeddings", b"emb-1")
    _write(directory, "summary", b"sum-1")
    _commit(work)
    return directory


def _elsewhere(tmp_path: Path) -> None:
    """Make every snapshot's folder of origin one that is not on this machine."""
    for folder in {taken.path.parent for taken in snapshot.all_snapshots(default_store())}:
        (folder / "origins").write_text(str(tmp_path / "another-machine") + "\n", encoding="utf-8", newline="\n")


def _plan(**kwargs):
    kwargs.setdefault("keep_days", 7)
    return snapshot.plan_removals(default_store(), set(), set(), **kwargs)


class TestWhatItIsMadeFromMoved:
    """A kept output built from old data passed every check, and only a fresh clone, where it was made again, said so."""

    def _depends(self, work):
        table = {**COSTLY, "dataframes": {
            "embeddings": {**COSTLY["dataframes"]["embeddings"], "depends_on": ["dataframe/summary"]},
            "summary": COSTLY["dataframes"]["summary"],
        }}
        directory = _manifest(work / "docs", table)
        (directory / "README.md").write_text("# docs\n", encoding="utf-8", newline="\n")
        _write(directory, "embeddings", b"emb-1")
        _write(directory, "summary", b"sum-1")
        _commit(work)
        return directory

    def test_a_snapshot_and_the_output_locks_say_so(self, work):
        directory = self._depends(work)
        snapshot.make(directory)
        lock.lock_outputs(directory, as_is=True)
        _write(directory, "summary", b"sum-2")
        report = lock.lock_outputs(directory, update=True, as_is=True)
        assert [tip for tip in report.tips if tip.startswith("embeddings: kept as it was, while summary, which it is made from, changed.")], report.tips
        (directory / "README.md").write_text("# docs, again\n", encoding="utf-8", newline="\n")
        _commit(work, "Again")
        said = dict(snapshot.make(directory).rows_said)
        assert said["acme/docs:embeddings"].startswith("kept as it was, while summary, which it is made from, changed. If it is to change too, delete its file")

    def test_nothing_is_said_where_it_moved_too_or_names_nothing(self):
        raw = {"dataframes": {"e": {"keep": True, "depends_on": ["dataframe/s", "acme/other:x"]}, "s": {}, "alone": {"keep": True}}, "models": {"m": {"keep": True, "depends_on": ["dataframe/s"]}}}
        assert snapshot.kept_from_what_moved(raw, {"s"}) == [("e", ["s"]), ("model/m", ["s"])]
        assert snapshot.kept_from_what_moved(raw, {"s", "e", "model/m"}) == [] == snapshot.kept_from_what_moved(raw, {"other"})


class TestTheMark:
    @pytest.mark.parametrize("value, word", [("yes", "a string"), (False, "a boolean"), (1, "an integer")])
    def test_a_value_that_is_not_true_is_refused(self, work, value, word):
        table = {**COSTLY, "dataframes": {"embeddings": {"path": "./_data/e.parquet", "docs": "d", "keep": value}}}
        directory = _manifest(work / "p", table)
        with pytest.raises(ValueError, match=re.escape(
            f"[dataframes.embeddings]: keep = {value!r} is {word}, and keep is true, or left out. "
            f"Write keep = true to keep every version of the dataframe in the store, or take the key out."
        )):
            load_manifest(directory)

    def test_keeps_of_lists_the_marked_assets_by_reference(self):
        raw = {
            "dataframes": {"e": {"path": "x", "keep": True}, "s": {"path": "y"}},
            "models": {"m": {"path": "z", "keep": True}},
            "charts": {"c": {"path": "w", "keep": False}},
        }
        assert snapshot.keeps_of(raw) == {"e", "model/m"}
        assert snapshot.keeps_of({}) == set()

    def test_the_snapshot_record_carries_it(self, costly):
        taken = snapshot.make(costly).snapshot
        assert taken.assets["embeddings"]["keep"] is True
        assert "keep" not in taken.assets["summary"]
        assert snapshot.read(taken.path).assets["embeddings"]["keep"] is True  # and the written record validates

    def test_an_asset_declared_and_not_built_keeps_the_mark(self, costly):
        (costly / "_data" / "embeddings.parquet").unlink()
        taken = snapshot.make(costly).snapshot
        assert taken.assets["embeddings"]["keep"] is True and "content_hash" not in taken.assets["embeddings"]

    def test_the_index_record_carries_it(self, costly):
        records = {r["id"]: r for r in index.build_index(load_manifest(costly))["records"]}
        assert records["acme/docs:embeddings"]["keep"] is True
        assert "keep" not in records["acme/docs:summary"]

    def test_a_lockfile_does_not(self, costly, work):
        """The mark is the owner's intent about the owner's store; a lockfile records what was got."""
        snapshot.make(costly)
        user = _manifest(work / "user", {"project": {"id": "acme/user"}, "dependencies": {"acme/docs": {"path": "../docs"}}})
        _commit(work)
        lock.pin(user)
        pinned = lock.read_lock(user / "chartbook.lock")
        assert pinned.assets["acme/docs:embeddings"]["content_hash"]
        assert "keep" not in pinned.assets["acme/docs:embeddings"]


class TestWhatTheStoreKeeps:
    @pytest.fixture
    def versions(self, costly):
        """Four old snapshots, oldest first: embeddings at three versions, the last of them held twice."""
        first = snapshot.make(costly, made_at=OLDEST).snapshot
        _write(costly, "embeddings", b"emb-2")
        second = snapshot.make(costly, made_at=OLDER).snapshot
        _write(costly, "embeddings", b"emb-3")
        third = snapshot.make(costly, made_at=OLD).snapshot
        _write(costly, "summary", b"sum-2")
        # Complete, with its own copy of the third version: the third is then built on by nothing, and is one gc removes
        fourth = snapshot.make(costly, made_at=LESS_OLD, complete=True).snapshot
        return first, second, third, fourth

    def test_every_version_is_kept_each_in_the_newest_snapshot_holding_it(self, versions):
        first, second, third, fourth = versions
        plan = _plan()
        assert (first, f"it holds a version of embeddings, {KEPT}") in plan.keep
        assert (second, f"it holds a version of embeddings, {KEPT}") in plan.keep
        assert (fourth, "it is the newest of its pipeline") in plan.keep
        # The third's version is the fourth's too, and the fourth is newer
        assert [t for t, _ in plan.remove] == [third]
        bill = {(kept.name, kept.content_hash): kept.snapshot for kept in plan.kept_versions}
        assert bill == {
            ("embeddings", first.assets["embeddings"]["content_hash"]): first,
            ("embeddings", second.assets["embeddings"]["content_hash"]): second,
            ("embeddings", fourth.assets["embeddings"]["content_hash"]): fourth,
        }
        assert all(kept.pipeline == "acme/docs" and kept.size_bytes == 5 for kept in plan.kept_versions)

    def test_aggressive_keeps_them_too(self, versions):
        """A mark is a cost, not a name."""
        first, second, third, fourth = versions
        plan = _plan(aggressive=True, keep_days=0)
        assert {t.made_at for t, _ in plan.keep} == {first.made_at, second.made_at, fourth.made_at}
        assert [t for t, _ in plan.remove] == [third]

    def test_the_mark_travels_with_snapshots(self, versions, tmp_path):
        """Another machine, sharing the store, has no folder to read the manifest from."""
        first, second, third, fourth = versions
        _elsewhere(tmp_path)
        plan = _plan()
        assert {t.made_at for t, _ in plan.keep} == {first.made_at, second.made_at, fourth.made_at}

    def test_taking_the_mark_out_releases_the_old_versions(self, versions, costly, work, tmp_path):
        first, second, third, fourth = versions
        without = {**COSTLY, "dataframes": {**COSTLY["dataframes"], "embeddings": {"path": "./_data/embeddings.parquet", "docs": "d"}}}
        _manifest(costly, without)
        _commit(work)
        fifth = snapshot.make(costly).snapshot
        assert "keep" not in fifth.assets["embeddings"]
        plan = _plan()
        assert {t.made_at for t, _ in plan.remove} == {first.made_at, second.made_at, third.made_at, fourth.made_at}
        assert plan.kept_versions == []
        # And from another machine, which reads the newest snapshot's records
        _elsewhere(tmp_path)
        assert {t.made_at for t, _ in _plan().remove} == {first.made_at, second.made_at, third.made_at, fourth.made_at}

    def test_gc_says_what_the_marks_keep(self, versions, monkeypatch):
        result = CliRunner().invoke(main, ["store", "gc", "--dry-run"])
        assert result.exit_code == 0, result.output
        assert "  2  marked `keep = true`" in result.output.splitlines()  # the third is in the newest, which stays as that
        assert "\nCan go: 1 snapshot, " in result.output
        result = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--verbose"])
        assert "  `keep = true` keeps 3 versions of acme/docs:embeddings in default, 15 bytes" in result.output.splitlines()
        assert len([line for line in result.output.splitlines() if line.endswith(f"   it holds a version of embeddings, {KEPT}")]) == 2


class TestRestore:
    def test_a_kept_asset_that_is_missing_comes_back(self, costly):
        taken = snapshot.make(costly).snapshot
        (costly / "_data" / "embeddings.parquet").unlink()
        report = snapshot.restore(costly)
        assert report.put_back == [("embeddings", "./_data/embeddings.parquet", taken, 5)]
        assert report.left == []
        assert (costly / "_data" / "embeddings.parquet").read_bytes() == b"emb-1"
        assert (costly / "_data" / "summary.parquet").read_bytes() == b"sum-1"

    @pytest.mark.parametrize("leads_to", ["elsewhere", ".git/hooks"])
    def test_nothing_goes_through_a_link_out_of_a_folder_that_nobody_trusted(self, costly, tmp_path, monkeypatch, leads_to):
        """Git keeps links, and the store may be the same stranger's: `restore` made a new file wherever the link led."""
        from chartbook import config

        snapshot.make(costly)
        goes = tmp_path / "elsewhere" if leads_to == "elsewhere" else costly / leads_to
        goes.mkdir(parents=True, exist_ok=True)
        (costly / "_data").rename(tmp_path / "aside")
        try:
            (costly / "_data").symlink_to(goes, target_is_directory=True)
        except OSError:
            pytest.skip("no links for this user on Windows")
        before = sorted(goes.iterdir())
        monkeypatch.setattr(config, "trust_of", lambda folder: None)
        with pytest.raises(snapshot.SnapshotError, match="leads out of"):
            snapshot.restore(costly)
        assert sorted(goes.iterdir()) == before
        monkeypatch.setattr(config, "trust_of", lambda folder: "render")  # one's own folder, whose outputs are on a larger disk
        assert [name for name, *_ in snapshot.restore(costly).put_back] == ["embeddings"]

    def test_from_the_newest_snapshot_holding_it(self, costly):
        snapshot.make(costly, made_at=OLDER)
        _write(costly, "embeddings", b"emb-2")
        newer = snapshot.make(costly).snapshot
        (costly / "_data" / "embeddings.parquet").unlink()
        report = snapshot.restore(costly)
        assert [(name, taken) for name, _, taken, _ in report.put_back] == [("embeddings", newer)]
        assert (costly / "_data" / "embeddings.parquet").read_bytes() == b"emb-2"

    def test_nothing_on_disk_is_written_over(self, costly):
        snapshot.make(costly)
        (costly / "_data" / "embeddings.parquet").write_bytes(b"mine")
        assert snapshot.restore(costly) == snapshot.Restored()  # a kept asset that is there needs nothing
        report = snapshot.restore(costly, ["embeddings"])
        assert report.left == [("embeddings", "on disk at ./_data/embeddings.parquet; nothing is written over")]
        assert (costly / "_data" / "embeddings.parquet").read_bytes() == b"mine"

    def test_a_named_asset_need_not_be_marked(self, costly):
        snapshot.make(costly)
        (costly / "_data" / "summary.parquet").unlink()
        assert snapshot.restore(costly) == snapshot.Restored()  # not marked: not asked for
        report = snapshot.restore(costly, ["summary"])
        assert [name for name, *_ in report.put_back] == ["summary"]
        assert (costly / "_data" / "summary.parquet").read_bytes() == b"sum-1"

    def test_a_directory_asset(self, costly, work):
        table = {**COSTLY, "models": {"m": {"path": "./_models/m", "docs": "d", "keep": True}}}
        _manifest(costly, table)
        (costly / "_models" / "m").mkdir(parents=True)
        (costly / "_models" / "m" / "weights.bin").write_bytes(b"w")
        (costly / "_models" / "m" / "config.json").write_bytes(b"{}")
        _commit(work)
        taken = snapshot.make(costly).snapshot
        import shutil

        remove_tree(costly / "_models" / "m")
        report = snapshot.restore(costly)
        assert [(name, path, t) for name, path, t, _ in report.put_back] == [("model/m", "./_models/m", taken)]
        assert (costly / "_models" / "m" / "weights.bin").read_bytes() == b"w"
        assert (costly / "_models" / "m" / "config.json").read_bytes() == b"{}"
        # Named bare, as a dataframe is: the name it goes by is said, as `chartbook path` says it
        assert snapshot.restore(costly, ["m"]).left == [("m", "not a dataframe: it is declared as model; name it model/m")]

    @staticmethod
    def _damage(taken, name: str, content: bytes) -> Path:
        """Write other bytes, at the same size, over a file of a snapshot's folder: what passes every check but a read."""
        import os

        file = taken.path.parent.parent / "_data" / name
        os.chmod(file, 0o644)
        file.write_bytes(content)
        return file

    def test_a_copy_damaged_at_its_size_is_not_put_back_and_the_same_bytes_elsewhere_are(self, costly, work):
        older = snapshot.make(costly, made_at=OLDER, complete=True).snapshot
        _write(costly, "summary", b"sum-2")
        _commit(work, "summary again")
        newer = snapshot.make(costly, complete=True).snapshot
        assert newer.assets["embeddings"]["content_hash"] == older.assets["embeddings"]["content_hash"]
        self._damage(newer, "embeddings.parquet", b"emb-X")
        (costly / "_data" / "embeddings.parquet").unlink()
        report = snapshot.restore(costly)
        assert [(name, taken) for name, _, taken, _ in report.put_back] == [("embeddings", older)]
        assert (costly / "_data" / "embeddings.parquet").read_bytes() == b"emb-1"

    def test_a_damaged_only_copy_is_said_and_nothing_is_written(self, costly, work):
        taken = snapshot.make(costly).snapshot
        damaged = self._damage(taken, "embeddings.parquet", b"emb-X")
        (costly / "_data" / "embeddings.parquet").unlink()
        report = snapshot.restore(costly)
        assert report.put_back == []
        assert report.left == [(
            "embeddings",
            f"its copy in the store is not what its record says ({damaged}); `chartbook store verify` names every "
            f"file of the store that is not what its record says",
        )]
        assert not (costly / "_data" / "embeddings.parquet").exists()
        assert [path.name for path in (costly / "_data").iterdir()] == ["summary.parquet"]

    def test_a_damaged_file_found_once_is_not_read_again(self, costly, work, monkeypatch):
        """Increments can point at one file of a complete snapshot: found damaged once, it is not read again for each."""
        from chartbook import hashing
        from chartbook.store import default_store

        taken = snapshot.make(costly).snapshot
        self._damage(taken, "embeddings.parquet", b"emb-X")
        (costly / "_data" / "embeddings.parquet").unlink()
        reads = []
        real = hashing.hash_file
        monkeypatch.setattr(hashing, "hash_file", lambda path, *a, **k: reads.append(str(path)) or real(path, *a, **k))
        found_bad: set = set()
        record = taken.assets["embeddings"]
        for _ in range(2):
            why = snapshot._place_asset(record, default_store(), costly, taken, read_first=True, found_bad=found_bad)
            assert why.startswith(snapshot.NOT_ITS_BYTES)
        assert len(reads) == 1 and len(found_bad) == 1

    def test_an_older_version_never_stands_in_for_a_damaged_newer_one(self, costly, work):
        snapshot.make(costly, made_at=OLDER)
        _write(costly, "embeddings", b"emb-2")
        _commit(work, "embeddings again")
        newer = snapshot.make(costly, complete=True).snapshot
        self._damage(newer, "embeddings.parquet", b"emb-X")
        (costly / "_data" / "embeddings.parquet").unlink()
        report = snapshot.restore(costly, ["embeddings"])
        assert report.put_back == [] and report.left[0][1].startswith("its copy in the store is not what its record says")
        assert not (costly / "_data" / "embeddings.parquet").exists()

    def test_what_cannot_be_put_back_is_said(self, costly, work):
        Path(os.environ["CHARTBOOK_STORE"]).mkdir(parents=True, exist_ok=True)  # a new store: its folder is there, and nothing in it
        (costly / "_data" / "embeddings.parquet").unlink()
        assert snapshot.restore(costly).left == [("embeddings", "no snapshot of this pipeline holds it")]
        snapshot.make(costly)  # declared and not built: still no snapshot holds it
        assert snapshot.restore(costly).left == [("embeddings", "no snapshot of this pipeline holds it")]
        assert snapshot.restore(costly, ["chart/none"]).left == [("chart/none", "not declared with a path in chartbook.toml")]
        with pytest.raises(ValueError, match="names another pipeline's asset"):
            snapshot.restore(costly, ["other:embeddings"])
        # Its own ID is no other pipeline's: the name to give is said instead
        own = snapshot.pipeline_in(costly)
        with pytest.raises(ValueError, match=f"names this pipeline, {re.escape(own)}.*'embeddings'"):
            snapshot.restore(costly, [f"{own}:embeddings"])
        # and in another letter case, or by the last part of a scoped ID
        for written in {own.upper(), own.rpartition("/")[2]}:
            with pytest.raises(ValueError, match="names this pipeline"):
                snapshot.restore(costly, [f"{written}:embeddings"])
        assert snapshot._is_this_pipeline("costly", "org/costly") and not snapshot._is_this_pipeline("x/costly", "org/costly")

    def test_a_table_in_a_source_has_no_file_to_put_back(self, costly, work):
        table = {
            **COSTLY,
            "sources": {"db": {"backend": "duckdb", "url": "./_data/x.duckdb"}},
            "dataframes": {**COSTLY["dataframes"], "t": {"source": "db", "table": "t", "docs": "d", "keep": True}},
        }
        _manifest(costly, table)
        _commit(work)
        assert snapshot.restore(costly, ["t"]).left == [("t", "a table or a query in a source: it has no file to put back")]
        assert snapshot.restore(costly) == snapshot.Restored()  # with no names, nothing of it is on disk to be missing

    def test_the_command(self, costly, monkeypatch):
        taken = snapshot.make(costly).snapshot
        monkeypatch.chdir(costly)
        result = CliRunner().invoke(main, ["restore"])
        assert result.exit_code == 0, result.output
        assert result.output == "Nothing to restore: nothing marked `keep = true` is missing.\n"
        (costly / "_data" / "embeddings.parquet").unlink()
        result = CliRunner().invoke(main, ["restore"])
        assert result.exit_code == 0, result.output
        assert result.output == (
            f"Put back embeddings: ./_data/embeddings.parquet, 5 bytes, from the snapshot of {taken.commit[:7]} "
            f"made {taken.made_at[:10]} {taken.made_at[11:16]} UTC\n"
        )
        result = CliRunner().invoke(main, ["restore", "dataframe/summary", "chart/none"])
        assert result.exit_code == 1
        assert "summary was not put back: on disk at ./_data/summary.parquet; nothing is written over" in result.output
        assert "chart/none was not put back: not declared with a path in chartbook.toml" in result.output


class TestTheStopBeforeABuild:
    def _run(self, directory, **kwargs):
        return run.run(directory, echo=lambda line: None, **kwargs)

    def test_run_stops_when_a_kept_asset_is_missing_and_the_store_has_it(self, costly, monkeypatch):
        taken = snapshot.make(costly).snapshot
        (costly / "_data" / "embeddings.parquet").unlink()
        monkeypatch.chdir(costly)  # typed in the pipeline's folder: from another, each command names it (audit 24)
        with pytest.raises(RunError) as error:
            self._run(costly)
        said = str(error.value)
        assert said.startswith(
            f"acme/docs: embeddings is kept, and is not on disk (./_data/embeddings.parquet). The store has its version "
            f"from {taken.commit[:7]}, made {taken.made_at[:10]} {taken.made_at[11:16]} UTC.\n"
        )
        assert "To put it back:\n  chartbook restore\n" in said
        assert "To make it again, which the build does:\n  chartbook run --remake" in said
        assert "Nothing was built." in said
        assert not (costly / "build.log").exists()

    def test_remake_runs_the_build(self, costly):
        snapshot.make(costly)
        (costly / "_data" / "embeddings.parquet").unlink()
        report = self._run(costly, remake=True)
        assert report.failed is None and (costly / "build.log").read_text(encoding="utf-8").split() == ["built"]

    def test_a_first_build_is_not_stopped(self, costly):
        """No version in the store: there is nothing to put back, and the asset has to be made."""
        Path(os.environ["CHARTBOOK_STORE"]).mkdir(parents=True, exist_ok=True)  # a new store: its folder is there, and nothing in it
        (costly / "_data" / "embeddings.parquet").unlink()
        assert self._run(costly).failed is None
        assert (costly / "build.log").exists()

    def test_a_kept_asset_on_disk_and_a_cheap_one_missing_stop_nothing(self, costly):
        snapshot.make(costly)
        assert self._run(costly).failed is None
        (costly / "_data" / "summary.parquet").unlink()
        assert self._run(costly).failed is None


    def test_the_commands_say_it(self, costly, monkeypatch):
        snapshot.make(costly)
        (costly / "_data" / "embeddings.parquet").unlink()
        monkeypatch.chdir(costly)
        result = CliRunner().invoke(main, ["run"])
        assert result.exit_code == 1
        assert "Error: acme/docs: embeddings is kept, and is not on disk" in result.output
        assert "To make it again, which the build does:\n  chartbook run --remake\n" in result.output
        assert not (costly / "build.log").exists()
        result = CliRunner().invoke(main, ["build", "./site", "-f"])
        assert result.exit_code == 2
        assert "`chartbook build` is gone" in result.output
        assert not (costly / "site").exists()
        result = CliRunner().invoke(main, ["run", "--remake"])
        assert result.exit_code == 0, result.output
        assert (costly / "build.log").read_text(encoding="utf-8").split() == ["built"]

    def test_the_remake_line_keeps_what_was_typed(self, costly, monkeypatch):
        """`chartbook run --snapshot` stopped for a kept asset named `chartbook run --remake`, which builds
        and makes no snapshot: the line it gives is the command typed, with --remake."""
        snapshot.make(costly)
        (costly / "_data" / "embeddings.parquet").unlink()
        monkeypatch.chdir(costly)
        result = CliRunner().invoke(main, ["run", "--snapshot", "--complete"])
        assert result.exit_code == 1
        assert "\n  chartbook run --snapshot --complete --remake\n" in result.output
        result = CliRunner().invoke(main, ["run", "--force"])
        assert "\n  chartbook run --force --remake\n" in result.output
        assert not (costly / "build.log").exists()

    def test_a_snapshot_refused_for_a_kept_asset_that_is_gone_says_to_restore_it_first(self, costly, monkeypatch):
        """The snapshot's refusal named `chartbook run`, which stops before the build for a kept asset the
        store has: what comes first is said, and the commands it names do what it says."""
        monkeypatch.chdir(costly)
        assert CliRunner().invoke(main, ["run", "--snapshot"]).exit_code == 0
        (costly / "_data" / "embeddings.parquet").unlink()
        result = CliRunner().invoke(main, ["snapshot", "--no-gc-reminder"])
        assert result.exit_code == 1
        assert "these differ from what its build left: _data/embeddings.parquet (gone)" in result.output
        assert (
            "  Kept, and not on disk: embeddings. `chartbook run` stops for it before the build: first "
            "`chartbook restore`, which puts it back from the store, or `chartbook run --remake`, which makes it again."
        ) in result.output
        assert CliRunner().invoke(main, ["restore"]).exit_code == 0
        assert CliRunner().invoke(main, ["run"]).exit_code == 0
        assert CliRunner().invoke(main, ["snapshot", "--no-gc-reminder"]).exit_code == 0

    def test_nothing_built_and_a_kept_asset_the_store_has_says_to_restore_it_first(self, costly, monkeypatch):
        """A fresh clone: nothing on disk, and `Build it first: chartbook run` would be stopped."""
        snapshot.make(costly)
        remove_tree(costly / "_data")
        monkeypatch.chdir(costly)
        result = CliRunner().invoke(main, ["snapshot", "--no-gc-reminder"])
        assert result.exit_code == 1
        assert "Build it first:\n  chartbook run\n" in result.output
        assert "  Kept, and not on disk: embeddings. `chartbook run` stops for it before the build" in result.output

    def test_a_refusal_with_nothing_kept_missing_says_nothing_of_restore(self, costly, monkeypatch):
        monkeypatch.chdir(costly)
        assert CliRunner().invoke(main, ["run", "--snapshot"]).exit_code == 0
        (costly / "_data" / "summary.parquet").unlink()
        result = CliRunner().invoke(main, ["snapshot", "--no-gc-reminder"])
        assert result.exit_code == 1 and "summary.parquet (gone)" in result.output
        assert "restore" not in result.output

    def test_kept_missing_alone(self, costly):
        assert run.kept_missing(costly) == []
        taken = snapshot.make(costly).snapshot
        (costly / "_data" / "embeddings.parquet").unlink()
        assert run.kept_missing(costly) == [("embeddings", "./_data/embeddings.parquet", taken)]


class TestCheck:
    def test_check_says_restore_for_a_kept_asset_that_is_missing(self, costly):
        (costly / "_data" / "embeddings.parquet").unlink()
        (problem,) = check_paths(load_manifest(costly), costly)
        assert (problem.table, problem.field) == ("dataframes.embeddings", "path")
        assert problem.message.startswith("file not found: ")
        # "Where the store has a version": said to a fresh checkout too, whose store may have none
        assert problem.message.endswith("; it is marked keep = true, and `chartbook restore` puts it back where the store has a version of it")

    def test_the_command_lists_it_with_the_way_back_and_fails_nothing(self, costly, monkeypatch):
        """Found by review: the suffix was tested of a problem the command can no longer give."""
        (costly / "_data" / "embeddings.parquet").unlink()
        monkeypatch.chdir(costly)
        result = CliRunner().invoke(main, ["run", "--check"])
        assert result.exit_code == 0, result.output
        (line,) = [line for line in result.stderr.splitlines() if "[dataframes.embeddings] path: not built yet: " in line]
        assert line.endswith("; it is marked keep = true, and `chartbook restore` puts it back where the store has a version of it")

    def test_a_cheap_asset_gets_no_such_hint(self, costly):
        (costly / "_data" / "summary.parquet").unlink()
        (problem,) = check_paths(load_manifest(costly), costly)
        assert "restore" not in problem.message


class TestAfterReview:
    """What the adversarial review of the feature found, each fixed."""

    def test_a_snapshot_dated_ahead_holds_no_version(self, costly):
        """A record written to win, dated 2099, was the holder of a version, and the genuine holder let go."""
        import dataclasses

        first = snapshot.make(costly, made_at=OLDEST).snapshot
        _write(costly, "embeddings", b"emb-2")
        snapshot.make(costly, made_at=OLDER)
        snapshot._write(dataclasses.replace(first, made_at="2099-01-01T00:00:00.000000Z"), default_store())
        plan = _plan()
        kept = {t.made_at: why for t, why in plan.keep}
        assert kept[OLDEST].startswith("it holds a version of embeddings")
        assert kept[OLDER] == "it is the newest of its pipeline"
        assert not plan.remove and "a clock is wrong" in kept["2099-01-01T00:00:00.000000Z"]
        assert {k.snapshot.made_at for k in plan.kept_versions} == {OLDEST, OLDER}

    def test_a_label_pin_does_not_carry_the_mark(self, work):
        owner = _manifest(work / "owner", {"project": {"id": "acme/owner"}, "models": {"m": {"path": "./_models/m.json", "docs": "d", "keep": True}}})
        (owner / "_models").mkdir()
        (owner / "_models" / "m.json").write_bytes(b"w1")
        _commit(work)
        version = snapshot.make(owner).snapshot.assets["model/m"]["content_hash"].split(":", 1)[1][:12]
        _manifest(owner, {"project": {"id": "acme/owner"}, "models": {"m": {"path": "./_models/m.json", "docs": "d", "keep": True, "aliases": {"champion": version}}}})
        _commit(work)
        snapshot.make(owner)
        user = _manifest(work / "user", {"project": {"id": "acme/user"}, "dependencies": {"acme/owner": {"path": "../owner"}}})
        _commit(work)
        lock.pin(user)
        pinned = lock.read_lock(user / "chartbook.lock")
        assert "acme/owner:model/m@champion" in pinned.assets
        assert all("keep" not in record for record in pinned.assets.values())

    def test_a_newer_version_whose_bytes_are_gone_is_refused_and_stops_the_build(self, costly):
        snapshot.make(costly, made_at=OLDER)
        _write(costly, "embeddings", b"emb-2")
        newer = snapshot.make(costly).snapshot
        default_store().delete(newer.assets["embeddings"]["content_hash"])
        (costly / "_data" / "embeddings.parquet").unlink()
        report = snapshot.restore(costly)
        assert report.put_back == []
        assert report.left == [("embeddings", f"the newest snapshot holding it, at {newer.commit[:7]}, names bytes the store does not have")]
        # They may be on their way, in a sync: the costly output is not made again without a word
        with pytest.raises(run.RunError, match=r"If a sync is still bringing its files, wait for it to finish\.\nNothing was built\. To build all the same, which makes it again:\n  chartbook run --remake"):
            run.run(costly, echo=lambda line: None)
        assert run.run(costly, remake=True, echo=lambda line: None).failed is None

    def test_a_folder_is_not_laid_out_at_a_path_that_changed(self, costly, work):
        import shutil

        _manifest(costly, {**COSTLY, "models": {"m": {"path": "./_models/m", "docs": "d", "keep": True}}})
        (costly / "_models" / "m").mkdir(parents=True)
        (costly / "_models" / "m" / "w.bin").write_bytes(b"w")
        _commit(work)
        snapshot.make(costly)
        _manifest(costly, {**COSTLY, "models": {"m": {"path": "./_models/m.pt", "docs": "d", "keep": True}}})
        _commit(work)
        remove_tree(costly / "_models" / "m")
        report = snapshot.restore(costly)
        assert report.left == [(
            "model/m",
            "its path is ./_models/m.pt now and was ./_models/m when the snapshot was made, and the snapshot holds a folder: put it back by hand",
        )]
        assert not (costly / "_models" / "m.pt").exists()

    def test_a_file_follows_its_new_name(self, costly, work):
        snapshot.make(costly)
        renamed = {**COSTLY, "dataframes": {**COSTLY["dataframes"], "embeddings": {"path": "./_data/vectors.parquet", "docs": "d", "keep": True}}}
        _manifest(costly, renamed)
        _commit(work)
        report = snapshot.restore(costly)
        assert [(name, path) for name, path, *_ in report.put_back] == [("embeddings", "./_data/vectors.parquet")]
        assert (costly / "_data" / "vectors.parquet").read_bytes() == b"emb-1"

    def test_a_record_that_names_no_hash_is_said_not_raised(self, costly):
        import json

        taken = snapshot.make(costly).snapshot
        document = json.loads(taken.path.read_text(encoding="utf-8"))
        for record in document["records"]:
            if record["id"] == "acme/docs:embeddings":
                record["content_hash"] = "../../../etc/passwd"
        taken.path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
        (costly / "_data" / "embeddings.parquet").unlink()
        ((name, why),) = snapshot.restore(costly).left
        assert name == "embeddings" and why.startswith(f"the newest snapshot holding it, at {taken.commit[:7]}, names an object that is not one")
        with pytest.raises(snapshot.SnapshotError, match="names an object that is not one"):
            run.kept_missing(costly)

    def test_restore_with_no_names_exits_zero_on_a_first_build_and_passes_a_table_by(self, costly, work, monkeypatch):
        table = {
            **COSTLY,
            "sources": {"db": {"backend": "duckdb", "url": "./_data/x.duckdb"}},
            "dataframes": {**COSTLY["dataframes"], "t": {"source": "db", "table": "t", "docs": "d", "keep": True}},
        }
        _manifest(costly, table)
        _commit(work)
        (costly / "_data" / "embeddings.parquet").unlink()  # kept, missing, never snapshotted: a first build
        Path(os.environ["CHARTBOOK_STORE"]).mkdir(parents=True, exist_ok=True)  # a new store: its folder is there, and nothing in it
        monkeypatch.chdir(costly)
        result = CliRunner().invoke(main, ["restore"])
        assert result.exit_code == 0, result.output
        assert "embeddings was not put back: no snapshot of this pipeline holds it" in result.output
        assert "t:" not in result.output
        result = CliRunner().invoke(main, ["restore", "dataframe/t"])
        assert result.exit_code == 1
        assert "t was not put back: a table or a query in a source: it has no file to put back" in result.output

    def test_build_with_remake_runs_the_build_script(self, costly, monkeypatch):
        snapshot.make(costly)
        (costly / "_data" / "embeddings.parquet").unlink()
        monkeypatch.chdir(costly)
        result = CliRunner().invoke(main, ["run", "--remake"])
        assert "is kept, and is not on disk" not in result.output
        assert (costly / "build.log").read_text(encoding="utf-8").split() == ["built"]  # the script ran, and made it again

    def test_a_pin_keeps_the_newest_and_the_mark_keeps_the_older_version(self, costly, work):
        first = snapshot.make(costly, made_at=OLDER).snapshot
        _write(costly, "embeddings", b"emb-2")
        second = snapshot.make(costly, made_at=OLD).snapshot
        user = _manifest(work / "user", {"project": {"id": "acme/user"}, "dependencies": {"acme/docs": {"path": "../docs"}}})
        _commit(work)
        lock.pin(user)
        plan = lock.plan_gc(default_store(), recent_seconds=0, keep_days=0)
        reasons = {t.made_at: why for t, why in plan.snapshots_kept}
        assert reasons[OLD] == "a project uses it"
        assert reasons[OLDER].startswith("it holds a version of embeddings")
        assert {(k.name, k.content_hash) for k in plan.kept_versions} == {
            ("embeddings", first.assets["embeddings"]["content_hash"]),
            ("embeddings", second.assets["embeddings"]["content_hash"]),
        }
