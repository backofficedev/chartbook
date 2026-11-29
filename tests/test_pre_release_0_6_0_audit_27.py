"""Regression tests for the twenty-seventh pre-release 0.6.0 audit: what a check hashes, and whose snapshots a folder has."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import data, lineage, lock, snapshot
from chartbook import store as store_module
from chartbook.cli import main
from chartbook.errors import AssetNotPinnedError
from chartbook.store import FolderStore
from tests.fixtures import _git
from tests.test_whole_and_whose import (  # noqa: F401 - fixtures among them
    NOW,
    OLD,
    _chart,
    _commit,
    _complete,
    _folder_of,
    _pipeline,
    _reader,
    _table,
    rates,
    store,
    work,
)


def _damage(path: Path) -> None:
    """Other bytes at the same size, so that nothing but a hash tells."""
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    path.write_bytes(bytes(path.stat().st_size))
    store_module._found_whole.clear()


def _rehashed(reader: Path, store) -> list:
    return [(node.pipeline, said) for node, said in lineage.walk(reader, FolderStore(store.root), rehash=True).gaps()]


class TestAudit27RehashHashesTheCopyAReadIsHanded:
    """`chartbook lineage --rehash` hashes each walked snapshot's own copy of each asset, by its name, as a read opens it."""

    def test_the_pinned_snapshots_damaged_copy_is_a_gap_though_another_of_its_pipeline_is_intact(self, rates, work, store, monkeypatch):
        pinned = _complete(rates, store, OLD).snapshot
        _complete(rates, store, NOW)  # the same commit and bytes, its own copy
        reader = _reader(work / "reader", "acme/rates", "../rates")
        assert lock.pin(reader, FolderStore(store.root)).problems == []
        assert lock.read_lock(reader).dependencies[0]["snapshot"] == OLD  # the earliest of a commit, so its path does not move
        assert _rehashed(reader, store) == []

        damaged = _folder_of(pinned) / "_data" / "treasury.parquet"
        _damage(damaged)
        assert Path(data.path("acme/rates:treasury", project_dir=reader)) == damaged  # what a read opens
        gaps = _rehashed(reader, store)
        assert len(gaps) == 1 and gaps[0][0] == "acme/rates", gaps
        assert "as treasury, which is not what its name says: _data/treasury.parquet is no longer what its record says" in gaps[0][1]
        monkeypatch.chdir(reader)
        result = CliRunner().invoke(main, ["lineage", "--check", "--rehash"])
        assert result.exit_code == 1 and "1 gap(s)" in result.output, result.output
        # `store verify` checks every snapshot's own files, and says the same
        result = CliRunner().invoke(main, ["store", "verify"])
        assert result.exit_code == 1 and _folder_of(pinned).name in result.output, result.output

    def test_one_of_two_assets_with_the_same_bytes_damaged_is_a_gap(self, work, store, monkeypatch):
        twin = _pipeline(work / "twin", "acme/twin")
        manifest = (twin / "chartbook.toml").read_text(encoding="utf-8")
        (twin / "chartbook.toml").write_text(
            manifest + '\n[dataframes.copy]\npath = "./_data/copy.parquet"\ndocs = "d"\n', encoding="utf-8", newline="\n"
        )
        shutil.copyfile(twin / "_data" / "treasury.parquet", twin / "_data" / "copy.parquet")
        _commit(twin)
        taken = _complete(twin, store, NOW).snapshot
        assert taken.content()["copy"] == taken.content()["treasury"]
        reader = _reader(work / "reader", "acme/twin", "../twin")
        assert lock.pin(reader, FolderStore(store.root)).problems == []
        assert _rehashed(reader, store) == []

        _damage(_folder_of(taken) / "_data" / "copy.parquet")
        gaps = _rehashed(reader, store)
        assert len(gaps) == 1 and "as copy, which is not what its name says: _data/copy.parquet" in gaps[0][1], gaps
        assert Path(data.path("acme/twin:treasury", project_dir=reader)).read_bytes()[:4] == b"PAR1"  # the other is intact


def _copy(rates: Path, folder: Path, pipeline: str = "") -> Path:
    """A clone of rates's repository, built with other rows; with *pipeline*, given that ID of its own and committed."""
    _git(rates.parent, "clone", "--quiet", str(rates), str(folder))
    if pipeline:
        manifest = (folder / "chartbook.toml").read_text(encoding="utf-8")
        (folder / "chartbook.toml").write_text(manifest.replace('"acme/rates"', f'"{pipeline}"'), encoding="utf-8", newline="\n")
        _commit(folder, "An ID of its own")
    (folder / "_data").mkdir()
    (folder / "_output").mkdir()
    _table(folder, 7)
    _chart(folder, "the copy")
    return folder


class TestAudit27ACopyWithAnIdOfItsOwnHasNoSnapshotOfTheOriginals:
    """A clone that took `[project] id` of its own shares its original's commits; the original's snapshots are not its."""

    def test_a_dependency_on_it_is_not_pinned_to_the_originals_snapshot_and_a_read_says_to_snapshot_it(self, rates, work, store):
        snapshot.make(rates, store=FolderStore(store.root), made_at=OLD)
        fork = _copy(rates, work / "fork", "acme/fork")
        assert snapshot.newest_for(fork, FolderStore(store.root))[0] is None
        assert snapshot.history(fork, FolderStore(store.root)) == []
        assert snapshot.versions_of(fork, "treasury", FolderStore(store.root)) == []

        reader = _reader(work / "reader", "acme/fork", "../fork")
        problems = lock.pin(reader, FolderStore(store.root)).problems
        assert [problem.status for problem in problems] == ["no_snapshot"], problems
        assert "`chartbook snapshot`" in problems[0].detail and "../fork" in problems[0].detail
        with pytest.raises(AssetNotPinnedError, match="has no snapshot"):
            data.load("acme/fork:treasury", project_dir=reader)

        # Once one is made in it, that is what is pinned and read
        made = snapshot.make(fork, store=FolderStore(store.root), made_at=NOW).snapshot
        assert made.pipeline == "acme/fork"
        assert lock.pin(reader, FolderStore(store.root)).problems == []
        entry = lock.read_lock(reader).dependencies[0]
        assert entry["pinned_from"] == "acme/fork" and entry["snapshot"] == NOW
        assert data.load("acme/fork:treasury", project_dir=reader).collect().height == 7

    def test_a_worktree_whose_id_comes_of_its_folders_name_reads_its_repositorys_snapshots(self, work, store):
        """A repository with no remote and no `[project] id` takes its ID from its folder's name, which differs in a
        worktree of another name: it is the same pipeline at the same commits, and its snapshots are the worktree's."""
        import tomli
        import tomli_w

        plain = _pipeline(work / "plain", "acme/plain")
        raw = tomli.loads((plain / "chartbook.toml").read_text(encoding="utf-8"))
        raw["project"].pop("id")
        (plain / "chartbook.toml").write_text(tomli_w.dumps(raw), encoding="utf-8", newline="\n")
        _commit(plain, "No ID of its own: the folder's name")
        taken = snapshot.make(plain, store=FolderStore(store.root), made_at=OLD).snapshot
        assert taken.pipeline == "plain"
        _git(plain, "worktree", "add", "--quiet", "--detach", str(work / "plain-agent"))
        assert snapshot.pipeline_in(work / "plain-agent") == "plain_agent"
        found, _ = snapshot.newest_for(work / "plain-agent", FolderStore(store.root))
        assert found is not None and found.made_at == taken.made_at

    def test_a_copy_that_keeps_the_id_is_still_the_same_pipeline(self, rates, work, store):
        taken = snapshot.make(rates, store=FolderStore(store.root), made_at=OLD).snapshot
        same = _copy(rates, work / "same")
        found, _ = snapshot.newest_for(same, FolderStore(store.root))
        assert found is not None and found.pipeline == "acme/rates" and found.made_at == taken.made_at
