"""Regression tests for the twenty-seventh pre-release 0.6.0 audit: what a check hashes, and whose snapshots a folder has."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import tomli_w
from click.testing import CliRunner

from chartbook import data, lineage, lock
from chartbook import store as store_module
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.test_whole_and_whose import (  # noqa: F401 - fixtures among them
    NOW,
    OLD,
    _commit,
    _complete,
    _folder_of,
    _pipeline,
    _reader,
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
