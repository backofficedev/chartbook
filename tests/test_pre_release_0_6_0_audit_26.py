"""Regression tests for the twenty-sixth pre-release 0.6.0 audit: what `store gc` keeps, and a snapshot inside a run.

A lockfile not on disk because its clone is checked out on a branch that
has none; forgetting the note of a lockfile that is here and read; a
snapshot dated ahead under ``--keep-days 0``; ``chartbook snapshot`` typed
into the build that ``chartbook run`` runs; and the pipeline a note's pin
names.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import lock, snapshot
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.test_dependencies_by_id import _commit, _forecast, _rates
from tests.test_gc_notes_branches import _pin_lockfile
from tests.test_model_versions import _git
from tests.test_pre_release_0_6_0_audit_19 import _run, two_stores  # noqa: F401 - a fixture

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


class TestASnapshotDatedALittleAheadUnderKeepDaysZero:
    """A clock a quarter of an hour ahead: --keep-days 0 does not remove what was made a moment ago."""

    def _two(self, work: Path, store: FolderStore, keep: bool):
        import polars as pl
        import tomli_w
        from datetime import datetime, timedelta, timezone

        up = work / "up"
        (up / "_data").mkdir(parents=True)
        table = {"path": "./_data/tab.parquet", "docs": "A table."}
        if keep:
            table["keep"] = True
        (up / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "acme/up"}, "dataframes": {"tab": table}}), encoding="utf-8", newline="\n",
        )
        (up / "README.md").write_text("# up\n", encoding="utf-8", newline="\n")
        (up / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
        _git(up, "init", "--quiet", "-b", "main")
        pl.DataFrame({"x": [1]}).write_parquet(up / "_data" / "tab.parquet")
        _commit(up)
        old = snapshot.make(up, store=store, made_at=LONG_AGO).snapshot
        pl.DataFrame({"x": [2]}).write_parquet(up / "_data" / "tab.parquet")
        (up / "n.txt").write_text("2\n", encoding="utf-8", newline="\n")
        _commit(up, "Two")
        ahead = (datetime.now(timezone.utc) + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        new = snapshot.make(up, store=store, made_at=ahead).snapshot
        return old, new

    def test_the_newest_is_kept(self, store, tmp_path):
        _, new = self._two(tmp_path.resolve(), store, keep=False)
        plan = snapshot.plan_removals(store, set(), set(), keep_days=0)
        assert new.path not in [taken.path for taken, _ in plan.remove]
        assert (new.path, "it is dated after now, by less than 7 days") in [(t.path, w) for t, w in plan.keep]

    def test_the_only_holder_of_a_kept_version_is_kept_and_billed(self, store, tmp_path):
        _, new = self._two(tmp_path.resolve(), store, keep=True)
        plan = snapshot.plan_removals(store, set(), set(), keep_days=0)
        assert new.path not in [taken.path for taken, _ in plan.remove]
        assert new.assets["tab"]["content_hash"] in {kept.content_hash for kept in plan.kept_versions}

        done = CliRunner().invoke(main, ["store", "gc", "--keep-days", "0", "--yes"])
        assert done.exit_code == 0, done.output
        assert any(record.made_at == new.made_at for record in store.records())


@pytest.mark.skipif(sys.platform == "win32", reason="the builds are written for a POSIX shell")
class TestASnapshotTypedIntoTheBuildThatRunRuns:
    """A Makefile or a dodo.py whose last step is `chartbook snapshot`, built by `chartbook run`: said plainly what to change."""

    def _pipeline(self, folder: Path, build: str, files: dict) -> Path:
        import tomli_w

        folder.mkdir(parents=True)
        (folder / "chartbook.toml").write_text(
            tomli_w.dumps({
                "project": {"id": "acme/fleet"},
                "scripts": {"build": build},
                "dataframes": {"tab": {"path": "./_data/tab.parquet", "docs": "A table."}},
            }),
            encoding="utf-8", newline="\n",
        )
        (folder / "README.md").write_text("# fleet\n", encoding="utf-8", newline="\n")
        (folder / ".gitignore").write_text("_data/\n.doit.db*\n", encoding="utf-8", newline="\n")
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        _git(folder, "init", "--quiet", "-b", "main")
        _commit(folder)
        return folder

    def _run(self, folder: Path):
        import os
        import subprocess
        import sys

        chartbook = Path(sys.executable).with_name("chartbook")
        return subprocess.run(
            [str(chartbook), "run"], cwd=folder, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "CHARTBOOK_TRUST": "all"},
        )

    def _said_what_to_change(self, result) -> None:
        said = " ".join((result.stdout + result.stderr).split())
        assert result.returncode != 0, said
        assert "`chartbook snapshot` is run by its own build, inside `chartbook run`" in said
        assert "Take `chartbook snapshot` out of the build script" in said
        assert "`chartbook run --snapshot` builds and then makes it" in said
        assert "make it `chartbook snapshot --as-is` in the script" in said
        assert "Build again: `chartbook run`" not in said

    def _write(self) -> str:
        import sys

        return f"{Path(sys.executable)} -c \"import polars as pl; pl.DataFrame({{'t': [1]}}).write_parquet('_data/tab.parquet')\""

    def test_a_dodo_py(self, store, tmp_path):
        import sys

        chartbook = Path(sys.executable).with_name("chartbook")
        dodo = (
            "def task_pull():\n"
            f"    return {{'actions': ['mkdir -p _data', {self._write()!r}], 'targets': ['_data/tab.parquet']}}\n\n"
            "def task_snapshot():\n"
            f"    return {{'actions': [{str(chartbook) + ' snapshot'!r}], 'file_dep': ['_data/tab.parquet'], 'uptodate': [False]}}\n"
        )
        doit = Path(sys.executable).with_name("doit")
        folder = self._pipeline(tmp_path.resolve() / "dd", f"{doit}", {"dodo.py": dodo})
        self._said_what_to_change(self._run(folder))
        assert not list(store.records())

    def test_a_makefile(self, store, tmp_path):
        import sys

        if shutil.which("make") is None:
            pytest.skip("make is not on the PATH")
        chartbook = Path(sys.executable).with_name("chartbook")
        makefile = f"all:\n\tmkdir -p _data\n\t{self._write()}\n\t{chartbook} snapshot\n"
        folder = self._pipeline(tmp_path.resolve() / "mk", "make", {"Makefile": makefile})
        self._said_what_to_change(self._run(folder))
        assert not list(store.records())


class TestANoteNamesThePipelineByItsId:
    def test_a_dependency_under_another_key_is_noted_by_its_pipeline_s_id(self):
        commit = "a" * 40
        locked = lock.Lock(root="acme/forecast")
        locked.dependencies = [{
            "id": "rates",
            "via": "store",
            "location": {"kind": "store", "pipeline": "acme/rates", "commit": commit},
            "snapshot": LONG_AGO,
            "pinned_from": "acme/rates",
        }]
        assert locked.snapshots() == {("acme/rates", commit, LONG_AGO)}

    def test_a_pin_from_before_pinned_from_is_noted_by_its_key(self):
        commit = "b" * 40
        locked = lock.Lock(root="acme/forecast")
        locked.dependencies = [{"id": "rates", "via": "store", "location": {"kind": "store", "commit": commit}, "snapshot": LONG_AGO}]
        assert locked.snapshots() == {("rates", commit, LONG_AGO)}


class TestAnUpdateWhileTheStoreHoldingEverySnapshotIsAway:
    """The store that is away holds every snapshot of a dependency: said so, never "moved" or "lost"."""

    def test_the_team_store_away(self, two_stores, monkeypatch):
        consumer, team = two_stores["consumer"], two_stores["team"]
        monkeypatch.chdir(consumer)
        before = (consumer / "chartbook.lock").read_bytes()
        team.root.rename(team.root.with_name("team.away"))
        try:
            result = _run("pin", "--update", "acme/prodb")
        finally:
            team.root.with_name("team.away").rename(team.root)
        said = " ".join(result.output.split())
        assert "the store team could not be reached, and none of the stores that could has a snapshot of acme/prodb" in said
        assert "The pins were left as they are" in said
        assert "repository = " not in said
        assert "nothing to put it back from" not in said
        assert (consumer / "chartbook.lock").read_bytes() == before

    def test_the_first_store_away(self, two_stores, monkeypatch):
        consumer, local = two_stores["consumer"], two_stores["local"]
        monkeypatch.chdir(consumer)
        before = (consumer / "chartbook.lock").read_bytes()
        local.root.rename(local.root.with_name("local.away"))
        try:
            result = _run("pin", "--update", "acme/proda")
        finally:
            local.root.with_name("local.away").rename(local.root)
        said = " ".join(result.output.split())
        assert "the store default could not be reached, and none of the stores that could has a snapshot of acme/proda" in said
        assert "nothing to put it back from" not in said
        assert (consumer / "chartbook.lock").read_bytes() == before


class TestTheFirstStoreAway:
    """The catalog's first store, its folder missing where this machine has seen it: warned of and passed over, never read as empty."""

    def _away(self, two_stores):
        local = two_stores["local"]
        from chartbook import multi_store

        multi_store._remember(local.root)  # this machine has seen it, as any command that read it notes
        local.root.rename(local.root.with_name("local.away"))
        return local

    def test_what_reads_the_stores_warns_and_passes_it_over(self, two_stores, monkeypatch):
        from chartbook.multi_store import Stores

        local = self._away(two_stores)
        try:
            stores = Stores.configured()
            with pytest.warns(UserWarning, match=r"Store 'default' is unreachable: its folder, .* is not there"):
                names = [entry.name for entry in stores._available()]
        finally:
            local.root.with_name("local.away").rename(local.root)
        assert names == ["team"]

    def test_gc_skips_it_and_plans_nothing_there(self, two_stores, monkeypatch):
        local = self._away(two_stores)
        try:
            result = _run("store", "gc", "--dry-run")
            alone = _run("store", "gc", "--dry-run", "--store", "default")
        finally:
            local.root.with_name("local.away").rename(local.root)
        assert result.exit_code == 0, result.output
        assert "Skipping store default: unreachable" in result.output
        assert "Store default:" not in result.output
        assert "Store team:" in result.output
        assert alone.exit_code != 0
        assert "Store 'default' is unreachable" in alone.output
        assert not local.root.with_name("local.away").exists() and local.root.is_dir()

    def test_a_new_first_store_is_no_store_away(self, tmp_path, monkeypatch):
        """Never seen, nothing sent to it, its parent there: a store yet to be made, as before."""
        from tests.test_pre_release_0_6_0_audit_19 import _catalog

        team = tmp_path / "team"
        team.mkdir()
        _catalog(tmp_path, monkeypatch, {"default": {"url": str(tmp_path / "local")}, "team": {"url": str(team)}})
        from chartbook.multi_store import Stores

        assert [entry.name for entry in Stores.configured()._available()] == ["default", "team"]
        gc = _run("store", "gc", "--dry-run")
        assert "Skipping store default" not in gc.output
        assert "Store default:" in gc.output


class TestASnapshotAfterARestore:
    """`chartbook restore` then `chartbook snapshot`: the file put back is the one the build left, and is not said to differ."""

    def _pipeline(self, folder: Path, store: FolderStore) -> Path:
        import tomli_w

        (folder / "_data").mkdir(parents=True)
        (folder / "chartbook.toml").write_text(
            tomli_w.dumps({
                "project": {"id": "acme/big"},
                "scripts": {"build": f'"{sys.executable}" build.py'},
                "dataframes": {"big": {"path": "./_data/big.parquet", "docs": "Costly.", "keep": True}},
            }),
            encoding="utf-8", newline="\n",
        )
        (folder / "build.py").write_text(
            "import os\nimport polars as pl\n"
            "if not os.path.exists('_data/big.parquet'):\n"
            "    pl.DataFrame({'a': list(range(100))}).write_parquet('_data/big.parquet')\n",
            encoding="utf-8", newline="\n",
        )
        (folder / "README.md").write_text("# big\n", encoding="utf-8", newline="\n")
        (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
        _git(folder, "init", "--quiet", "-b", "main")
        _commit(folder)
        return folder

    def test_restore_then_snapshot(self, store, tmp_path, monkeypatch):
        import os
        import time

        folder = self._pipeline(tmp_path.resolve() / "big", store)
        monkeypatch.chdir(folder)
        assert _run("run").exit_code == 0
        made = _run("snapshot")
        assert made.exit_code == 0, made.output
        (folder / "README.md").write_text("# big, again\n", encoding="utf-8", newline="\n")
        _commit(folder, "Again")
        assert _run("run").exit_code == 0
        (folder / "_data" / "big.parquet").unlink()
        time.sleep(1.1)  # the time a restore writes is another second than the build's
        restored = _run("restore")
        assert restored.exit_code == 0 and "put back" in restored.output, restored.output
        again = _run("snapshot")
        assert again.exit_code == 0, again.output
        assert "differ from what its build left" not in again.output

    def test_another_version_put_back_is_still_said(self, store, tmp_path, monkeypatch):
        """A file of another size is another version than the build left: a restore does not make it the build's."""
        import polars as pl
        import time

        folder = self._pipeline(tmp_path.resolve() / "big", store)
        monkeypatch.chdir(folder)
        assert _run("run").exit_code == 0
        assert _run("snapshot").exit_code == 0
        (folder / "_data" / "big.parquet").unlink()
        pl.DataFrame({"a": list(range(5000))}).write_parquet(folder / "_data" / "big.parquet")
        (folder / "README.md").write_text("# big, again\n", encoding="utf-8", newline="\n")
        _commit(folder, "Again")
        assert _run("run").exit_code == 0  # the build keeps the bigger file it found
        (folder / "_data" / "big.parquet").unlink()
        time.sleep(1.1)
        assert _run("restore").exit_code == 0
        refused = _run("snapshot")
        assert refused.exit_code != 0
        assert "these differ from what its build left: _data/big.parquet" in " ".join(refused.output.split())
