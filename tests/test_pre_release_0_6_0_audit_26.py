"""Regression tests for the twenty-sixth pre-release 0.6.0 audit: what `store gc` keeps, and a snapshot inside a run.

A lockfile not on disk because its clone is checked out on a branch that
has none; forgetting the note of a lockfile that is here and read; a
snapshot dated ahead under ``--keep-days 0``; ``chartbook snapshot`` typed
into the build that ``chartbook run`` runs; and the pipeline a note's pin
names.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import lock, snapshot
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.test_dependencies_by_id import _commit, _forecast, _rates
from tests.test_gc_notes_branches import _pin_lockfile
from tests.test_model_versions import _git

LONG_AGO = "2020-01-01T00:00:00.000000Z"
ALSO_AGO = "2020-02-01T00:00:00.000000Z"


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "store"
    monkeypatch.setenv("CHARTBOOK_STORE", str(root))
    return FolderStore(root)


def _rates_twice(work: Path, store: FolderStore) -> tuple[snapshot.Snapshot, snapshot.Snapshot]:
    """``acme/rates`` snapshotted at two commits, long ago: the second is the newest."""
    rates = work / "rates"
    _rates(rates, 4.1)
    _git(rates, "init", "--quiet", "-b", "main")
    (rates / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
    _commit(rates)
    first = snapshot.make(rates, store=store, made_at=LONG_AGO).snapshot
    _rates(rates, 4.2)
    (rates / "notes.txt").write_text("second\n", encoding="utf-8", newline="\n")
    _commit(rates, "Second")
    second = snapshot.make(rates, store=store, made_at=ALSO_AGO, complete=True).snapshot
    return first, second


def _removed(plan) -> set:
    return {(taken.commit, taken.made_at) for taken, _ in plan.snapshots_delete}


class TestALockfileOnAnotherBranchIsNotMissing:
    """A clone checked out on a branch with no chartbook.lock still has the lockfile, on main."""

    def _forecast_on_an_early_branch(self, work: Path, store: FolderStore, first) -> Path:
        forecast = _forecast(work / "forecast", {"acme/rates": {}})
        _git(forecast, "init", "--quiet", "-b", "main")
        (forecast / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
        _commit(forecast, "Before the lockfile")
        _git(forecast, "branch", "early")
        _pin_lockfile(forecast, "acme/rates", first)
        _commit(forecast, "Pin first")
        assert lock.note_this_machine(forecast / lock.LOCK_FILE, lock.read_lock(forecast), store)[0]
        _git(forecast, "checkout", "--quiet", "early")
        assert not (forecast / lock.LOCK_FILE).exists()
        return forecast

    def test_forget_missing_keeps_what_main_pins(self, store, tmp_path):
        first, _ = _rates_twice(tmp_path.resolve(), store)
        forecast = self._forecast_on_an_early_branch(tmp_path.resolve(), store, first)

        plan = lock.plan_gc(store, forget_missing=True, recent_seconds=0, keep_days=0)
        assert (first.commit, first.made_at) not in _removed(plan)
        assert plan.forget == []
        assert plan.on_a_tip == [forecast / lock.LOCK_FILE]

        done = CliRunner().invoke(main, ["store", "gc", "--forget-missing", "--yes", "--keep-days", "0"])
        assert done.exit_code == 0, done.output
        assert "forgotten" not in done.output
        assert "a branch or tag of its repository has it" in done.output
        assert store.roots(), "the note is not forgotten"
        assert any(record.made_at == first.made_at for record in store.records())

    def test_plain_gc_does_not_call_it_missing(self, store, tmp_path):
        first, _ = _rates_twice(tmp_path.resolve(), store)
        self._forecast_on_an_early_branch(tmp_path.resolve(), store, first)

        result = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--keep-days", "0"])
        assert result.exit_code == 0, result.output
        assert "not found" not in result.output
        assert "cannot be found" not in result.output
        assert "--forget-missing lets them go" not in result.output
        assert "not on disk, as the branch checked out has none" in result.output

    def test_a_repository_none_of_whose_tips_has_it_is_missing(self, store, tmp_path):
        """The lockfile was never committed, and is gone: forgotten, as before."""
        first, _ = _rates_twice(tmp_path.resolve(), store)
        forecast = _forecast(tmp_path.resolve() / "forecast", {"acme/rates": {}})
        _git(forecast, "init", "--quiet", "-b", "main")
        (forecast / ".gitignore").write_text("_data/\nchartbook.lock\n", encoding="utf-8", newline="\n")
        _commit(forecast)
        _pin_lockfile(forecast, "acme/rates", first)
        assert lock.note_this_machine(forecast / lock.LOCK_FILE, lock.read_lock(forecast), store)[0]
        (forecast / lock.LOCK_FILE).unlink()

        plan = lock.plan_gc(store, forget_missing=True, recent_seconds=0, keep_days=0)
        assert plan.forget == [forecast / lock.LOCK_FILE]
        assert plan.on_a_tip == []
        assert (first.commit, first.made_at) in _removed(plan)

    def test_a_folder_gone_from_no_repository_is_missing(self, store, tmp_path):
        first, _ = _rates_twice(tmp_path.resolve(), store)
        forecast = _forecast(tmp_path.resolve() / "forecast", {"acme/rates": {}})
        _pin_lockfile(forecast, "acme/rates", first)
        assert lock.note_this_machine(forecast / lock.LOCK_FILE, lock.read_lock(forecast), store)[0]
        shutil.rmtree(forecast)

        plan = lock.plan_gc(store, forget_missing=True, recent_seconds=0, keep_days=0)
        assert plan.forget == [forecast / lock.LOCK_FILE]
        assert (first.commit, first.made_at) in _removed(plan)


class TestForgettingTheNoteOfALockfileThatIsHere:
    """--forget-note lets go only of what the note kept beyond what its lockfile pins now."""

    def test_the_lockfile_s_pin_stays_and_only_the_note_s_own_goes(self, store, tmp_path):
        work = tmp_path.resolve()
        first, second = _rates_twice(work, store)
        rates = work / "rates"
        _rates(rates, 4.3)
        (rates / "notes.txt").write_text("third\n", encoding="utf-8", newline="\n")
        _commit(rates, "Third")
        third = snapshot.make(rates, store=store, made_at="2020-03-01T00:00:00.000000Z", complete=True).snapshot

        forecast = _forecast(work / "forecast", {"acme/rates": {}})
        _pin_lockfile(forecast, "acme/rates", second)
        assert lock.note_this_machine(forecast / lock.LOCK_FILE, lock.read_lock(forecast), store)[0]
        # The lockfile pins another snapshot now; its note still says the one before
        _pin_lockfile(forecast, "acme/rates", first)
        (note,) = store.roots()

        dry = CliRunner().invoke(main, ["store", "gc", "--forget-note", note.note, "--dry-run", "--keep-days", "0"])
        assert dry.exit_code == 0, dry.output
        assert "is on this machine: what it pins now" in dry.output
        assert "Only what the note kept beyond that goes." in dry.output

        done = CliRunner().invoke(main, ["store", "gc", "--forget-note", note.note, "--yes", "--keep-days", "0"])
        assert done.exit_code == 0, done.output
        left = {record.made_at for record in store.records()}
        assert first.made_at in left, "what the lockfile pins is kept"
        assert second.made_at not in left, "what only the note kept goes"
        assert third.made_at in left
        assert store.roots() == []
        assert lock.verify(forecast, store).problems == []

    def test_the_help_says_so(self):
        result = CliRunner().invoke(main, ["store", "gc", "--help"])
        said = " ".join(result.output.split())
        assert "what that pins now (on every branch and tag) stays kept" in said
