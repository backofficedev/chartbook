"""Store bugs found by the second overnight store pass (2026-12-05).

- ``store gc --undo`` of a run whose folder is read-only moved some files
  back and then stopped half way: it now refuses before moving any.
- A store whose trash path is a file stopped gc with a raw error, after
  the work was planned: it is said plainly, and nothing is removed.
- ``chartbook restore`` exited 0 when a snapshot held a kept asset whose
  bytes the store had lost.
- ``store move`` to the store a pipeline was in already said it had moved
  0 snapshots, and wrote the pipeline into the catalog's routing.
"""

import os
import stat
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import snapshot
from chartbook.cli import main
from chartbook.store import FolderStore, TRASH_DIR, default_store
from tests.test_keep import costly, work  # noqa: F401  (fixtures)
from tests.test_several_stores import configure, pipeline
from tests.test_store_gc_trash import _gc, _runs, _two, _tree, rates, store  # noqa: F401  (fixtures)

posix_only = pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="permission bits")


@posix_only
def test_undo_of_a_read_only_run_moves_nothing(rates, store):
    first, _ = _two(rates, store)
    assert _gc("--yes").exit_code == 0
    (run,) = _runs(store)
    before = _tree(run)
    folders = sorted({path.parent for path in run.rglob("*") if path.is_file()}, reverse=True)
    for folder in folders:
        folder.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        refused = _gc("--undo")
    finally:
        for folder in folders:
            folder.chmod(stat.S_IRWXU)
    assert refused.exit_code == 1, refused.output
    assert "is read-only, and its files cannot be moved out of it. Nothing was put back." in " ".join(refused.output.split())
    assert "chmod -R u+w" in refused.output and "What was put back before" not in refused.output
    assert _tree(run) == before and not first.path.exists()
    undone = _gc("--undo")
    assert undone.exit_code == 0, undone.output
    assert first.path.is_file()


@posix_only
def test_undo_into_a_read_only_store_folder_moves_nothing(rates, store):
    first, _ = _two(rates, store)
    assert _gc("--yes").exit_code == 0
    (run,) = _runs(store)
    before = _tree(run)
    origins = store.root / "_chartbook" / "origins"
    assert origins.is_dir()
    origins.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        refused = _gc("--undo")
        dry = _gc("--undo", "--dry-run")
    finally:
        origins.chmod(stat.S_IRWXU)
    assert refused.exit_code == 1, refused.output
    assert "in the store is read-only" in refused.output and "Nothing was put back." in refused.output
    assert "What was put back before" not in refused.output and "Errno" not in refused.output
    assert dry.exit_code == 1 and "What was put back before" not in dry.output
    assert _tree(run) == before and not first.path.exists()
    assert _gc("--undo").exit_code == 0 and first.path.is_file()


def test_a_trash_that_is_a_file_is_said_and_nothing_is_removed(rates, store):
    first, _ = _two(rates, store)
    trash = store.root / TRASH_DIR
    trash.parent.mkdir(parents=True, exist_ok=True)
    trash.write_text("not a folder\n", encoding="utf-8")
    refused = _gc("--yes")
    assert refused.exit_code == 1, refused.output
    assert "cannot be used" in refused.output and "is not a folder. Nothing was removed." in " ".join(refused.output.split())
    assert "Traceback" not in refused.output
    assert first.path.is_file()


def test_restore_of_lost_bytes_exits_1_without_names(costly, monkeypatch):  # noqa: F811
    taken = snapshot.make(costly).snapshot
    (costly / "_data" / "embeddings.parquet").unlink()
    store = default_store()
    for content_hash in taken.hashes():
        for found in store.files(content_hash).files:
            found.location.chmod(stat.S_IRUSR | stat.S_IWUSR)  # the store's files are read-only, which Windows holds to
            found.location.unlink()
    monkeypatch.chdir(costly)
    result = CliRunner().invoke(main, ["restore"])
    assert result.exit_code == 1, result.output
    assert "embeddings" in result.output
    assert not (costly / "_data" / "embeddings.parquet").exists()


def test_restore_before_any_snapshot_still_exits_0(costly, monkeypatch):  # noqa: F811
    Path(os.environ["CHARTBOOK_STORE"]).mkdir(parents=True, exist_ok=True)  # a new store: its folder is there, and nothing in it
    (costly / "_data" / "embeddings.parquet").unlink()
    monkeypatch.chdir(costly)
    result = CliRunner().invoke(main, ["restore"])
    assert result.exit_code == 0, result.output


def test_move_to_the_store_it_is_in_moves_nothing_and_leaves_the_catalog(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    one = FolderStore(tmp_path / "one")
    snapshot.make(folder, one)
    (tmp_path / "two").mkdir()
    path = configure(tmp_path, monkeypatch, {"one": {"url": str(one.root)}, "two": {"url": str(tmp_path / "two")}})
    before = path.read_bytes()
    for options in ([], ["--dry-run"], ["--keep"]):
        result = CliRunner().invoke(main, ["store", "move", "acme/upstream", "--to", "one", *options])
        assert result.exit_code == 0, result.output
        assert result.output == "Every snapshot of acme/upstream is in one already: nothing to move.\n"
        assert path.read_bytes() == before
    assert len(one.all_snapshot_files()) == 1


def test_move_with_nothing_to_move_still_routes_where_the_catalog_sent_it_elsewhere(tmp_path, monkeypatch):
    folder = pipeline(tmp_path)
    one = FolderStore(tmp_path / "one")
    snapshot.make(folder, one)
    (tmp_path / "two").mkdir()
    configure(tmp_path, monkeypatch, {
        "one": {"url": str(one.root)}, "two": {"url": str(tmp_path / "two"), "pipelines": ["acme/upstream"]},
    })
    result = CliRunner().invoke(main, ["store", "move", "acme/upstream", "--to", "one"])
    assert result.exit_code == 0, result.output
    assert "nothing to move. The catalog now sends its next snapshots there." in result.output
    from chartbook.multi_store import Stores
    assert "acme/upstream" in Stores.configured().named("one").pipelines
    assert "acme/upstream" not in Stores.configured().named("two").pipelines
