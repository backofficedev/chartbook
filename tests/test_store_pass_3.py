"""Store bugs found by the third overnight store pass (2026-12-05).

- ``store gc --undo`` put back this machine's run before another machine's newer one, by its order of runs:
  an increment came back without the complete snapshot it builds on, which the other run held.
- gc said "Nothing was removed." after it had moved a snapshot, when the cache of version sites could not be
  read (its sites are only a copy, forgotten after each removal).
- In a read-only snapshot folder, gc moved the record and left its files with no ``CLEARED.txt``: every later gc
  took the folder for a snapshot being made.
- ``--keep-days inf`` was said as "the last inf days", and ``-0`` as "-0 days".
"""

import os
import stat
import sys

import pytest

from chartbook import snapshot
from chartbook.store import RECORD_FILE, OWN_DIR
from tests.fixtures import _git
from tests.test_keep import work  # noqa: F401  (fixture)
from tests.test_store_gc_trash import NOW, OLD, OLDER, _again, _build, _commit, _gc, _runs, rates, store  # noqa: F401

posix_only = pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="permission bits")


def test_undo_puts_back_the_run_that_holds_an_increments_base_first(rates, store, monkeypatch):
    base = snapshot.make(rates, store=store, made_at=OLDER, complete=True).snapshot
    _git(rates, "tag", "v1")
    _build(rates, 3)
    (rates / "README.md").write_text("# Rates, 3 days\n", encoding="utf-8", newline="\n")
    _commit(rates, "3 days")
    increment = snapshot.make(rates, store=store, made_at=OLD).snapshot
    assert "increments" in increment.path.parts
    _again(rates, 5, NOW, store)
    monkeypatch.setenv("CHARTBOOK_MACHINE_ID", "machine-two")
    assert _gc("--yes").exit_code == 0  # the increment goes; its base stays, for the tag
    assert base.path.is_file() and not increment.path.exists()
    _git(rates, "tag", "-d", "v1")
    monkeypatch.setenv("CHARTBOOK_MACHINE_ID", "machine-one")
    assert _gc("--yes").exit_code == 0  # a newer run, on another machine: the base goes
    assert not base.path.exists() and len(_runs(store)) == 2
    monkeypatch.setenv("CHARTBOOK_MACHINE_ID", "machine-two")
    undone = _gc("--undo")
    assert undone.exit_code == 0, undone.output
    # what comes back first is the base, not this machine's own run with the increment in it
    assert base.path.is_file() and not increment.path.exists()
    assert _gc("--undo").exit_code == 0
    assert increment.path.is_file()


@posix_only
def test_a_cache_that_cannot_be_read_does_not_stop_gc_part_way(rates, store, work):
    first = snapshot.make(rates, store=store, made_at=OLD, complete=True).snapshot
    _again(rates, 5, NOW, store)
    sites = work / "cache" / "versions"
    sites.mkdir(parents=True, exist_ok=True)
    sites.chmod(0)
    try:
        result = _gc("--yes")
    finally:
        sites.chmod(stat.S_IRWXU)
    assert result.exit_code == 0, result.output
    assert "Nothing was removed" not in result.output and not first.path.exists()


@posix_only
def test_a_read_only_snapshot_folder_is_cleared_whole(rates, store):
    first = snapshot.make(rates, store=store, made_at=OLD, complete=True).snapshot
    _again(rates, 5, NOW, store)
    folder = first.path.parent.parent
    locked = [path for path in [folder, *folder.rglob("*")] if path.is_dir()]
    for path in locked:
        path.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        result = _gc("--yes")
        assert result.exit_code == 0, result.output
        assert "Kept after all" not in result.output
        assert not [path for path in folder.rglob("*") if path.is_file()]  # no file of it left with no record
    finally:
        for path in [folder, *folder.rglob("*")] if folder.exists() else []:
            if path.is_dir():
                path.chmod(stat.S_IRWXU)


@pytest.mark.parametrize("days", ["inf", "1e400"])
def test_days_that_are_no_number_are_refused(rates, store, days):
    result = _gc("--dry-run", "--keep-days", days)
    assert result.exit_code == 2 and "is not a number of days" in result.output


def test_minus_zero_days_is_said_as_zero(rates, store):
    snapshot.make(rates, store=store, made_at=OLD, complete=True)
    _again(rates, 5, NOW, store)
    result = _gc("--dry-run", "--keep-days", "-0")
    assert result.exit_code == 0, result.output
    assert "-0 days" not in result.output
