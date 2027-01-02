"""``chartbook store gc`` moves what it removes into the store's trash, and ``store gc --undo`` puts the last run back.

Every gc bug found before 0.6.0 was a lockfile's note dropped or not
counted, after which gc removed a still-pinned snapshot for good. With a
trash, such a mistake costs a restore, not data: a gc run renames what it
removes into ``_chartbook/trash/<when>-<six hex>/``, at its path under the
store's top, with ``gc.json`` saying when, where, by which command and
what; nothing that reads the store looks there; each later gc empties for
good the runs older than :data:`chartbook.snapshot.TRASH_DAYS` days; and
``--undo`` renames the newest run back, refusing where a path is taken.
"""

import json
import os
import re
import time
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, lock, snapshot
from chartbook import store as store_module
from chartbook.cli import main
from chartbook.store import FolderStore, TRASH_DIR, TRASH_RECORD
from tests.fixtures import _git, needs_symlinks

OLDER, OLD, NOW = "2025-12-01T09:15:00.000000Z", "2026-01-01T09:15:00.000000Z", "2026-11-19T14:02:00.000000Z"


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    return FolderStore(work / "store")


def _commit(folder: Path, message: str = "Work") -> None:
    if not (folder / ".git").is_dir():
        _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", message)


def _rates(folder: Path, pipeline: str = "acme/rates") -> Path:
    """A pipeline with a table and a chart that git ignores, and a README it tracks; built and committed."""
    (folder / "_data").mkdir(parents=True)
    (folder / "_output").mkdir()
    (folder / "chartbook.toml").write_text(
        tomli_w.dumps({
            "project": {"id": pipeline},
            "dataframes": {"treasury": {"path": "./_data/treasury.parquet", "docs": "d"}},
            "charts": {"curve": {"path": "./_output/curve.html", "depends_on": ["dataframe/treasury"], "docs": "d"}},
        }),
        encoding="utf-8", newline="\n",
    )
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
    (folder / ".gitignore").write_text("/_data/\n/_output/\n/chartbook.lock\n", encoding="utf-8", newline="\n")
    _build(folder, 3)
    _commit(folder)
    return folder


def _build(folder: Path, days: int) -> None:
    pl.DataFrame({"day": list(range(days)), "rate": [4.0 + day / 10 for day in range(days)]}).write_parquet(
        folder / "_data" / "treasury.parquet"
    )
    (folder / "_output" / "curve.html").write_text(f"<p>{days} days</p>\n", encoding="utf-8", newline="\n")


def _again(folder: Path, days: int, made_at: str, store: FolderStore) -> snapshot.Snapshot:
    """Build the pipeline again with other rows, commit, and make a complete snapshot."""
    _build(folder, days)
    (folder / "README.md").write_text(f"# Rates, {days} days\n", encoding="utf-8", newline="\n")
    _commit(folder, f"{days} days")
    return snapshot.make(folder, store=store, made_at=made_at, complete=True).snapshot


@pytest.fixture
def rates(work, store):
    return _rates(work / "rates")


def _tree(root: Path) -> dict:
    """Every file of a store but its trash, by its path under the store's top, with its bytes: the store as a reader has it."""
    found = {}
    for folder, names, files in os.walk(root):
        here = Path(folder)
        if here == root / "_chartbook":
            names[:] = [name for name in names if name != "trash"]
        for name in files:
            found[(here / name).relative_to(root).as_posix()] = (here / name).read_bytes()
    return found


def _runs(store: FolderStore) -> list[Path]:
    trash = store.root / TRASH_DIR
    return sorted(trash.iterdir()) if trash.is_dir() else []


def _in_run(run: Path) -> dict:
    """What a trash run's folder holds, by the path each had under the store's top, with its bytes."""
    return {
        (Path(folder) / name).relative_to(run).as_posix(): (Path(folder) / name).read_bytes()
        for folder, _, files in os.walk(run) for name in files if Path(folder) != run or name != TRASH_RECORD
    }


def _gc(*options: str, input: str = None):
    return CliRunner().invoke(main, ["store", "gc", *options], input=input)


def _two(rates: Path, store: FolderStore):
    """An old snapshot that nothing keeps, and a newer one, of two commits."""
    first = snapshot.make(rates, store=store, made_at=OLD, complete=True).snapshot
    second = _again(rates, 5, NOW, store)
    return first, second


class TestTheMove:
    def test_gc_moves_what_it_removes_into_one_run_and_undo_puts_it_back(self, rates, store):
        first, second = _two(rates, store)
        before = _tree(store.root)
        folder = first.path.parent.parent
        result = _gc("--yes")
        assert result.exit_code == 0, result.output
        moved, undo = result.output.splitlines()[-2:]
        assert moved.startswith("Moved 1 snapshot, ") and moved.endswith(". To put it back:")
        assert undo == "  chartbook store gc --undo"
        assert not folder.exists()
        # What reads that snapshot is told where it is, and not to build it again
        assert store.in_trash("acme/rates", first.commit) and store.in_trash("acme/rates", first.commit[:7])
        assert not store.in_trash("acme/rates", second.commit) and not store.in_trash("acme/other", first.commit)
        (run,) = _runs(store)
        held = _in_run(run)
        # Each thing at its path under the store's top, bytes and all, and no CLEARED.txt: the run wrote that one. The
        # note of the folder it was made from goes with the last snapshot of its commit
        relative = folder.relative_to(store.root).as_posix()
        assert held and all(path.startswith((relative + "/", f"_chartbook/origins/{first.commit}/")) for path in held)
        assert f"_chartbook/origins/{first.commit}/_top.txt" in held
        assert all(held[path] == before[path] for path in held)
        assert f"{relative}/_chartbook/snapshot.json" in held
        assert not [path for path in held if path.endswith("CLEARED.txt")] and not list(store.root.rglob("CLEARED.txt"))
        record = json.loads((run / TRASH_RECORD).read_text(encoding="utf-8"))
        assert record["schema"] == "chartbook/trash/v1" and record["finished"] is True
        assert record["command"] == "chartbook store gc --yes"
        assert record["machine"] == store_module.this_machine(create=False) and record["host"] == store_module.this_host()
        assert sorted(entry["path"] for entry in record["moved"]) == sorted(held)
        assert record["size_bytes"] == sum(len(data) for data in held.values()) and record["files"] == len(held)
        # And back, exactly as it was
        undone = _gc("--undo")
        assert undone.exit_code == 0, undone.output
        assert undone.output.startswith("Put back the gc of ") and undone.output.endswith(" UTC: 1 snapshot, in default.\n")
        assert _tree(store.root) == before
        assert _runs(store) == [] and not store.in_trash("acme/rates", first.commit)
        assert {taken.path for taken in snapshot.readable_snapshots(FolderStore(store.root))[0]} == {first.path, second.path}
        assert FolderStore(store.root).verify() == []

    def test_a_second_undo_puts_back_the_run_before(self, rates, store):
        oldest = snapshot.make(rates, store=store, made_at=OLDER, complete=True).snapshot
        old = _again(rates, 4, OLD, store)
        _again(rates, 5, NOW, store)
        before = _tree(store.root)
        # Older than a cutoff between the two, counted from today: the first alone; then the
        # second, with the default week. (A fixed 340 took both once OLD was 340 days old.)
        from datetime import datetime, timezone

        old_age = (datetime.now(timezone.utc) - datetime.fromisoformat(OLD.replace("Z", "+00:00"))).days
        keep_days = str(old_age + 15)  # OLDER is a month older than OLD
        assert _gc("--yes", "--keep-days", keep_days).exit_code == 0
        (first_run,) = _runs(store)
        assert json.loads((first_run / TRASH_RECORD).read_text(encoding="utf-8"))["command"] == f"chartbook store gc --yes --keep-days {keep_days}"
        middle = _tree(store.root)
        assert _gc("--yes").exit_code == 0
        assert not oldest.path.exists() and not old.path.exists() and len(_runs(store)) == 2
        first_undo = _gc("--undo")
        assert first_undo.exit_code == 0 and old.path.is_file() and not oldest.path.exists(), first_undo.output
        assert "There is an earlier gc in the trash too. To put that one back:\n  chartbook store gc --undo\n" in first_undo.output
        assert _tree(store.root) == middle
        second_undo = _gc("--undo")
        assert second_undo.exit_code == 0 and oldest.path.is_file(), second_undo.output
        assert "earlier gc" not in second_undo.output
        assert _tree(store.root) == before
        nothing = _gc("--undo")
        assert nothing.exit_code == 0 and nothing.output == "Nothing to put back: the trash is empty.\n"

    def test_undo_refuses_where_a_path_is_taken_and_moves_nothing(self, rates, store):
        first, _ = _two(rates, store)
        before = _tree(store.root)
        assert _gc("--yes").exit_code == 0
        (run,) = _runs(store)
        held = _in_run(run)
        # Something made since, where a file of the run was
        taken = first.path.parent.parent / "README.md"
        taken.parent.mkdir(parents=True)
        taken.write_text("made since\n", encoding="utf-8", newline="\n")
        refused = _gc("--undo")
        assert refused.exit_code == 1, refused.output
        said = " ".join(refused.output.split())
        assert f"{taken} is taken again, by something made since. Nothing was put back." in said
        assert "and run `chartbook store gc --undo` again" in said
        assert _in_run(run) == held and not first.path.exists()
        dry = _gc("--undo", "--dry-run")
        assert dry.exit_code == 1 and "is taken again" in dry.output
        taken.unlink()
        assert _gc("--undo").exit_code == 0
        assert _tree(store.root) == before

    @needs_symlinks
    def test_undo_writes_nothing_through_a_link_out_of_the_store(self, work, rates, store):
        """Whoever can write to a shared store can leave a run in its trash, and a link where the run says its files were."""
        _two(rates, store)
        outside = work / "outside"
        outside.mkdir()
        (store.root / "snapshots" / "acme+other").symlink_to(outside, target_is_directory=True)
        run = store.root / TRASH_DIR / "2020-01-01T000000.000000Z-abcdef"
        (run / "snapshots" / "acme+other").mkdir(parents=True)
        (run / "snapshots" / "acme+other" / "evil.txt").write_text("x", encoding="utf-8")
        for path in (*run.rglob("*"), run):
            os.utime(path, (1_600_000_000, 1_600_000_000))  # long ago: not one still being made
        result = _gc("--undo", "--yes")
        assert result.exit_code == 1 and "leads out of the store" in result.output, result.output
        assert list(outside.iterdir()) == []

    def test_the_same_bytes_put_back_where_they_are_already_are_not_taken(self, work, store):
        """A pipeline's README.txt, which a later snapshot writes again with the same words, is no refusal."""
        rates = _rates(work / "rates")
        first = snapshot.make(rates, store=store, made_at=OLD, complete=True).snapshot
        _again(rates, 5, NOW, store)
        note = store.pipeline_path("acme/rates") / "README.txt"
        assert note.is_file()
        plan = lock.plan_gc(store, keep_days=0, aggressive=True)
        # A plan by hand that takes both, so the pipeline's note goes with its last snapshot
        plan.snapshots_delete += [(taken, "by hand") for taken, _ in plan.snapshots_kept]
        plan.snapshots_kept = []
        with store.trashing():
            for taken, _ in plan.snapshots_delete:
                store.remove_snapshot(taken.path)
            store.tidy()
        assert not note.exists()
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(store_module.PIPELINE_README, encoding="utf-8", newline="\n")
        done = _gc("--undo")
        assert done.exit_code == 0, done.output
        assert first.path.is_file() and note.read_text(encoding="utf-8") == store_module.PIPELINE_README

    def test_a_dry_run_moves_nothing(self, rates, store):
        _two(rates, store)
        before = _tree(store.root)
        result = _gc("--dry-run")
        assert result.exit_code == 0 and "Can go: 1 snapshot, " in result.output, result.output
        assert result.output.endswith("\nDry run: nothing was moved.\n")
        assert _tree(store.root) == before and _runs(store) == []

    @pytest.mark.usefixtures("a_person_types")
    def test_a_no_to_the_question_moves_nothing_and_empties_nothing(self, rates, store, monkeypatch):
        _two(rates, store)
        then = time.time() - 40 * 86400
        with monkeypatch.context() as clock:
            clock.setattr(store_module, "_trash_clock", lambda: then)
            with store.trashing() as run:
                store.put(_a_file(store.root.parent, "aside.txt", "aside\n"))
                store.delete_unowned(next(iter(store.unowned_hashes())))
        old_run = run.folder
        before = _tree(store.root)
        result = _gc(input="n\n")
        assert result.output.splitlines()[-1] == "Nothing was moved."
        assert _tree(store.root) == before and old_run.is_dir()

    def test_an_object_no_pipeline_owns_goes_to_the_trash_and_comes_back(self, rates, store, monkeypatch):
        """And no note goes with it: gc removes none, however long ago its project was used."""
        from tests.test_lock import _age

        first, second = _two(rates, store)
        put = store.put(_a_file(store.root.parent, "loose.txt", "nothing names me\n"))
        store.add_root(store.root.parent / "gone" / "chartbook.lock", second.hashes(), project="acme/gone", last_used="2020-01-31")
        _age(store, monkeypatch)
        before = _tree(store.root)
        result = _gc("--yes")
        assert result.exit_code == 0, result.output
        assert not store.unowned_path(put.content_hash).exists()
        (run,) = _runs(store)
        held = _in_run(run)
        assert any(path.startswith("_chartbook/unowned/") for path in held)
        assert not any(path.startswith("_chartbook/roots/") for path in held)
        undone = _gc("--undo")
        assert undone.exit_code == 0, undone.output
        assert _tree(store.root) == before
        assert store.has(put.content_hash) and [root.project for root in FolderStore(store.root).roots()] == ["acme/gone"]

    def test_a_note_of_where_snapshots_were_made_from_written_again_gets_the_run_s_lines(self, work, rates, store):
        """A snapshot of the same commit made since, from another clone, notes its folder: the undo is not refused for that."""
        first, _ = _two(rates, store)
        assert _gc("--yes").exit_code == 0
        note = store.origins_file(first.commit, "_top")
        assert not note.exists()
        # Another clone at the first commit makes a snapshot of it again, and notes its own folder
        clone = work / "clone"
        _git(work, "clone", "--quiet", str(rates), str(clone))
        _git(clone, "checkout", "--quiet", first.commit)
        (clone / "_data").mkdir()
        (clone / "_output").mkdir()
        _build(clone, 3)
        snapshot.make(clone, store=store, made_at="2026-11-20T10:00:00.000000Z", complete=True)
        assert note.read_text(encoding="utf-8").splitlines() == [str(clone)]
        dry = _gc("--undo", "--dry-run")
        assert dry.exit_code == 0 and ": 1 snapshot, in default." in dry.output, dry.output
        assert note.read_text(encoding="utf-8").splitlines() == [str(clone)]
        done = _gc("--undo")
        assert done.exit_code == 0, done.output
        assert first.path.is_file() and _runs(store) == []
        assert note.read_text(encoding="utf-8").splitlines() == [str(clone), str(rates)]

    def test_a_note_an_older_gc_took_that_a_pin_has_written_again_stays_as_the_pin_wrote_it(self, rates, store):
        """ChartBook 0.7's gc took notes too, and its runs stay in the trash for 30 days: the note there now is what the
        lockfile pins now, and the older one is not put back over it."""
        first, second = _two(rates, store)
        gone = store.root.parent / "gone" / "chartbook.lock"
        store.add_root(gone, set(first.hashes()), machine=store_module.this_machine())
        with store.trashing("chartbook store gc --yes --forget-missing"):
            assert store.remove_root(gone, machine=store_module.this_machine())
            store.remove_snapshot(first.path)
            store.tidy()
        assert store.roots() == [] and not first.path.exists()
        # The lockfile comes back, and is pinned to the newer snapshot: its note is written again
        store.add_root(gone, set(second.hashes()), machine=store_module.this_machine())
        written = {path.name: path.read_bytes() for path in (store.root / store_module.V3_LAYOUT.roots).iterdir()}
        done = _gc("--undo")
        assert done.exit_code == 0, done.output
        assert ": 1 snapshot, in default." in done.output
        assert first.path.is_file() and _runs(store) == []
        assert {path.name: path.read_bytes() for path in (store.root / store_module.V3_LAYOUT.roots).iterdir()} == written

    def test_what_another_gc_took_meanwhile_is_no_failure(self, work, rates, store, monkeypatch):
        """Two gc runs at once, in two terminals or on two machines that share the store: the record the other took is gone, as asked."""
        first, _ = _two(rates, store)
        record = first.path
        took = store.root.parent / "taken by the other gc"
        took.mkdir()
        move = store_module.TrashRun.take

        def other_first(self, path):
            if Path(store_module._plain_path(path)) == record and record.exists():
                os.chmod(record.parent, 0o755)
                os.rename(record, took / record.name)  # the other gc's move, just before this one's
            return move(self, path)

        monkeypatch.setattr(store_module.TrashRun, "take", other_first)
        result = _gc("--yes")
        assert result.exit_code == 0, result.output
        assert "could not be moved" not in result.output and "another user's" not in result.output
        assert (took / "snapshot.json").is_file() and not record.exists()

    def test_a_store_that_went_away_midway_is_a_failure_not_a_removal(self, work, rates, store, monkeypatch):
        """An unmounted share takes the whole store with it: that is said, not counted as another gc's removal."""
        first, _ = _two(rates, store)
        record = first.path
        away = store.root.parent / "unmounted"
        move = store_module.TrashRun.take

        def unmount_first(self, path):
            if Path(store_module._plain_path(path)) == record and not away.exists():
                for folder in [store.root, *store.root.rglob("*")]:
                    if folder.is_dir():
                        os.chmod(folder, 0o755)
                os.rename(store.root, away)
            return move(self, path)

        monkeypatch.setattr(store_module.TrashRun, "take", unmount_first)
        result = _gc("--yes")
        assert result.exit_code != 0, result.output

    def test_undo_takes_no_option_of_gc_s_plan(self, store):
        result = _gc("--undo", "--aggressive")
        assert result.exit_code == 2 and "--undo puts back the last gc, and takes --dry-run alone, not --aggressive." in result.output


def _a_file(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8", newline="\n")
    return folder / name


class TestThirtyDays:
    def _old_run(self, rates, store, monkeypatch, days: float) -> Path:
        """A gc run that moved a snapshot, made *days* ago by the trash's clock."""
        _two(rates, store)
        then = time.time() - days * 86400
        with monkeypatch.context() as clock:
            clock.setattr(store_module, "_trash_clock", lambda: then)
            assert _gc("--yes").exit_code == 0
        (run,) = _runs(store)
        return run

    def test_the_next_gc_empties_a_run_older_than_thirty_days_and_says_what_that_freed(self, rates, store, monkeypatch):
        assert snapshot.TRASH_DAYS == 30
        run = self._old_run(rates, store, monkeypatch, 31)
        size = sum(len(data) for data in _in_run(run).values())
        from chartbook.cli import _format_bytes

        dry = _gc("--dry-run")
        assert dry.exit_code == 0, dry.output
        assert f"In the trash for over 30 days: {_format_bytes(size)}. A real gc removes it for good." in dry.output
        assert run.is_dir()
        done = _gc("--yes")
        assert done.exit_code == 0, done.output
        assert f"Removed for good what was in the trash for over 30 days: {_format_bytes(size)}." in done.output
        assert not run.exists() and not (store.root / TRASH_DIR).exists()
        assert _gc("--undo").output.startswith("Nothing to put back")

    def test_a_run_of_twenty_nine_days_stays(self, rates, store, monkeypatch):
        run = self._old_run(rates, store, monkeypatch, 29)
        done = _gc("--yes")
        assert done.exit_code == 0 and "for good" not in done.output, done.output
        assert run.is_dir()

    def test_a_folder_not_named_as_a_run_is_left_alone(self, store, rates):
        _two(rates, store)
        stray = store.root / TRASH_DIR / "mine"
        stray.mkdir(parents=True)
        (stray / "keep.txt").write_text("a person's\n", encoding="utf-8", newline="\n")
        os.utime(stray, (0, 0))
        assert _gc("--yes").exit_code == 0
        assert (stray / "keep.txt").is_file()
        assert [run.name for run in FolderStore(store.root).trash_runs()] != ["mine"]

    def test_store_info_says_what_the_trash_holds(self, rates, store):
        _two(rates, store)
        assert _gc("--yes").exit_code == 0
        said = CliRunner().invoke(main, ["store", "info"]).output
        assert re.search(r"In the trash: .* for 30 days\. `chartbook store gc --undo` puts the last gc back\.", said), said


class TestNothingReadsTheTrash:
    def test_a_trashed_snapshot_is_not_found_pinned_listed_or_verified(self, rates, store):
        first, second = _two(rates, store)
        only_first = first.hashes() - second.hashes()
        assert only_first
        assert _gc("--yes").exit_code == 0
        fresh = FolderStore(store.root)
        # Readers of records, and the plan of gc itself
        assert [record.path for record in fresh.records()] == [second.path]
        found, unreadable = snapshot.readable_snapshots(fresh)
        assert [taken.path for taken in found] == [second.path] and unreadable == []
        assert first.commit not in fresh.snapshot_commits() and fresh.snapshot_files(first.commit, "acme+rates") == []
        assert not any(fresh.has(content_hash) for content_hash in only_first)
        assert not any(fresh.has(content_hash, "acme/rates") for content_hash in only_first)
        assert set(fresh.hashes()) == second.hashes() | set(fresh.unowned_hashes())
        plan = lock.plan_gc(fresh, keep_days=0, recent_seconds=0, aggressive=True)
        assert not plan.snapshots_delete and not plan.delete and not plan.unused
        # What a person runs
        listed = CliRunner().invoke(main, ["store", "ls"])
        assert listed.exit_code == 0 and first.commit[:7] not in listed.output and second.commit[:7] in listed.output
        verified = CliRunner().invoke(main, ["store", "verify"])
        assert verified.exit_code == 0 and TRASH_DIR not in verified.output and "OK (4 objects)" in verified.output, verified.output
        again = _gc("--dry-run", "--keep-days", "0")
        assert again.exit_code == 0 and "Nothing can go." in again.output, again.output
        # A pin of the snapshot that went is refused, as of one that is not in the store
        reader = rates.parent / "reader"
        reader.mkdir()
        (reader / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "acme/reader"}, "dependencies": {"acme/rates": {"path": "../rates"}}}),
            encoding="utf-8", newline="\n",
        )
        _git(rates, "checkout", "--quiet", first.commit)  # the folder at the commit of the snapshot that went
        pinned = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(reader)])
        assert pinned.exit_code != 0 and "1 pipeline it reads is not in the store at" in pinned.output, pinned.output
        assert first.made_at[:10] not in ((reader / "chartbook.lock").read_text(encoding="utf-8") if (reader / "chartbook.lock").exists() else "")
        _git(rates, "checkout", "--quiet", second.commit)
        pinned = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(reader)])
        assert pinned.exit_code == 0 and second.made_at in (reader / "chartbook.lock").read_text(encoding="utf-8"), pinned.output


class TestCutShort:
    @pytest.fixture(autouse=True)
    def _a_while_ago(self, monkeypatch):
        """Each run here was cut short a while ago, not one a gc is still moving things into (see TestAGcStillRunning)."""
        monkeypatch.setattr(store_module, "TRASH_BUSY_SECONDS", 0)

    def _cut_after(self, monkeypatch, moves: int) -> None:
        """Make the rename into the trash stop the process after *moves* renames, as a kill would."""
        rename = store_module._rename_into_trash
        done = []

        def renamed(source, target):
            if len(done) == moves:
                raise KeyboardInterrupt
            rename(source, target)
            done.append(source)

        monkeypatch.setattr(store_module, "_rename_into_trash", renamed)

    def test_each_file_is_where_it_was_or_in_the_run_and_undo_copes_with_a_partial_record(self, rates, store, monkeypatch):
        first, _ = _two(rates, store)
        before = _tree(store.root)
        plan = lock.plan_gc(store)
        assert plan.snapshots_delete
        with monkeypatch.context() as cut:
            self._cut_after(cut, 3)
            with pytest.raises(KeyboardInterrupt):
                lock.carry_out_gc(plan, FolderStore(store.root))
        (run,) = _runs(store)
        held = _in_run(run)
        now = _tree(store.root)
        assert len(held) == 3
        for path, data in before.items():
            assert now.get(path) == data or held.get(path) == data, path
        # Killed before its record said what moved, or while a sync brought half of it
        (run / TRASH_RECORD).write_text('{"schema": "chartbook/tr', encoding="utf-8", newline="\n")
        undone = _gc("--undo")
        assert undone.exit_code == 0, undone.output
        assert _tree(store.root) == before and _runs(store) == []
        assert FolderStore(store.root).verify() == []

    def test_the_next_gc_moves_the_rest_into_a_run_of_its_own_and_two_undos_put_back_all(self, rates, store, monkeypatch):
        first, _ = _two(rates, store)
        before = _tree(store.root)
        with monkeypatch.context() as cut:
            self._cut_after(cut, 2)
            with pytest.raises(KeyboardInterrupt):
                lock.carry_out_gc(lock.plan_gc(store), FolderStore(store.root))
        (run,) = _runs(store)
        (run / TRASH_RECORD).unlink()
        result = _gc("--yes")
        assert result.exit_code == 0, result.output
        assert not first.path.parent.parent.exists() and len(_runs(store)) == 2
        assert _gc("--undo").exit_code == 0 and _gc("--undo").exit_code == 0
        assert _tree(store.root) == before and _runs(store) == []

    def test_a_run_cut_short_before_it_moved_anything_is_passed_over(self, rates, store, monkeypatch):
        _two(rates, store)
        assert _gc("--yes").exit_code == 0
        (moved,) = _runs(store)
        empty = store.root / TRASH_DIR / "2099-01-01T000000.000000Z-abcdef"
        empty.mkdir()
        (empty / TRASH_RECORD).write_text("{}", encoding="utf-8", newline="\n")
        undone = _gc("--undo")
        assert undone.exit_code == 0 and undone.output.startswith("Put back the gc of "), undone.output
        assert not moved.exists() and not empty.exists()


class TestAGcStillRunning:
    """A gc on another machine, or in another terminal, may be moving things into the run an undo would put back."""

    def _snapshot_files(self, taken: snapshot.Snapshot) -> list[Path]:
        folder = taken.path.parent.parent
        return [taken.path] + sorted(path for path in folder.rglob("*") if path.is_file() and path != taken.path)

    def test_an_undo_refuses_a_run_that_has_not_finished_and_changed_lately(self, rates, store):
        first, _ = _two(rates, store)
        before = _tree(store.root)
        other = FolderStore(store.root)
        with other.trashing("chartbook store gc --yes"):
            other._discard(self._snapshot_files(first)[0])
            undone = _gc("--undo")
            assert undone.exit_code == 1, undone.output
            assert "has not finished" in undone.output and "Nothing was put back" in undone.output
            assert "stays put back" not in undone.output
        assert _gc("--undo").exit_code == 0
        assert _tree(store.root) == before

    def test_what_a_gc_moves_in_after_the_undo_looked_stays_in_the_trash(self, work, store, monkeypatch):
        rates = _rates(work / "rates")
        first = snapshot.make(rates, store=store, made_at=OLDER, complete=True).snapshot
        second = _again(rates, 4, OLD, store)
        _again(rates, 5, NOW, store)
        later = self._snapshot_files(second)
        monkeypatch.setattr(store_module, "TRASH_BUSY_SECONDS", 0)  # the check passed: the other gc looked idle
        replace = store_module.replace_when_free
        other = FolderStore(store.root)
        state = {"moved": False}

        def and_the_other_gc_moves_more(source, target):
            done = replace(source, target)
            if not state["moved"]:
                state["moved"] = True
                for path in later:
                    other._discard(path)
            return done

        with other.trashing("chartbook store gc --yes"):
            for path in self._snapshot_files(first):
                other._discard(path)
            monkeypatch.setattr(store_module, "replace_when_free", and_the_other_gc_moves_more)
            put = FolderStore(store.root).undo_trash()
            monkeypatch.setattr(store_module, "replace_when_free", replace)
        assert put.snapshots == 1 and first.path.is_file()
        (run,) = _runs(store)
        held = _in_run(run)
        assert all(path.relative_to(store.root).as_posix() in held for path in later)
        assert FolderStore(store.root).undo_trash().snapshots == 1
        assert second.path.is_file() and _runs(store) == []

    def test_this_machines_run_is_put_back_first_whatever_the_other_clock_said(self, rates, store, monkeypatch):
        _two(rates, store)
        monkeypatch.setenv(config.MACHINE_ENV_VAR, "machine-a")
        monkeypatch.setattr(store_module, "_trash_clock", lambda: time.time() + 7200)  # A's clock is ahead
        with FolderStore(store.root).trashing("chartbook store gc --on-a") as run_a:
            run_a.take(_a_file(store.root / "_chartbook" / "a", "left.txt", "a"))
        monkeypatch.setattr(store_module, "_trash_clock", time.time)
        monkeypatch.setenv(config.MACHINE_ENV_VAR, "machine-b")
        assert _gc("--yes").exit_code == 0
        dry = _gc("--undo", "--dry-run")
        assert dry.exit_code == 0 and ": 1 snapshot, in default." in dry.output, dry.output  # A's holds no snapshot
        assert _gc("--undo").exit_code == 0
        assert [run.record["command"] for run in FolderStore(store.root).trash_runs()] == ["chartbook store gc --on-a"]

    def test_a_dry_run_counts_the_earlier_runs_as_the_undo_leaves_them(self, rates, store, monkeypatch):
        monkeypatch.setattr(store_module, "TRASH_BUSY_SECONDS", 0)
        _two(rates, store)
        monkeypatch.setenv(config.MACHINE_ENV_VAR, "machine-b")
        assert _gc("--yes").exit_code == 0
        # Another machine's run, cut short before it moved anything, named two hours later
        later = time.strftime("%Y-%m-%dT%H%M%S", time.gmtime(time.time() + 7200)) + ".000000Z-abcdef"
        (store.root / TRASH_DIR / later).mkdir()
        (store.root / TRASH_DIR / later / TRASH_RECORD).write_text(
            json.dumps({"machine": "machine-a", "finished": False}), encoding="utf-8", newline="\n"
        )
        dry = FolderStore(store.root).undo_trash(dry_run=True)
        assert dry.before == FolderStore(store.root).undo_trash().before == 0
        assert _runs(store) == []

    def test_a_file_dated_by_a_clock_ahead_does_not_make_a_run_look_busy(self, rates, store):
        first, _ = _two(rates, store)
        assert _gc("--yes").exit_code == 0
        (run,) = _runs(store)
        (run / TRASH_RECORD).unlink()  # cut short before it said it finished
        ahead = time.time() + 6 * 3600
        for folder, _, files in os.walk(run):
            for name in files:
                os.utime(Path(folder) / name, (ahead, ahead))
        aged = time.time() - 3600
        for folder, _, _ in os.walk(run):
            os.utime(folder, (aged, aged))
        assert _gc("--undo").exit_code == 0 and first.path.is_file()


class TestARenameThatFails:
    """Found by a review of the trash: a rename into the trash that failed left the folders made for it in the run,
    and an undo cut short left the folders it had emptied; every later undo took them for places taken again."""

    def _fails_at(self, monkeypatch, at: int, error=None) -> None:
        rename = store_module._rename_into_trash
        done = []

        def renamed(source, target):
            done.append(source)
            if len(done) == at:
                raise error or PermissionError(13, "held open by another program", str(source))
            rename(source, target)

        monkeypatch.setattr(store_module, "_rename_into_trash", renamed)

    def test_a_file_gc_could_not_move_leaves_no_folder_in_the_run_and_undo_puts_back_the_rest(self, rates, store, monkeypatch):
        _two(rates, store)
        before = _tree(store.root)
        with monkeypatch.context() as failing:
            self._fails_at(failing, 4)
            _gc("--yes")
        (run,) = _runs(store)
        for folder, names, files in os.walk(run):
            assert names or files, f"an empty folder is left in the run: {folder}"
        undone = _gc("--undo")
        assert undone.exit_code == 0, undone.output
        assert _tree(store.root) == before and _runs(store) == []
        assert FolderStore(store.root).verify() == []

    @pytest.mark.parametrize("at", [2, 4, 6])
    def test_an_undo_cut_short_is_finished_by_the_next(self, rates, store, monkeypatch, at):
        _two(rates, store)
        before = _tree(store.root)
        assert _gc("--yes").exit_code == 0
        calls = []
        real = store_module.replace_when_free

        def cut(source, target, *args, **kwargs):
            calls.append(source)
            if len(calls) == at:
                raise KeyboardInterrupt
            return real(source, target, *args, **kwargs)

        with monkeypatch.context() as cutting:
            cutting.setattr(store_module, "replace_when_free", cut)
            CliRunner().invoke(main, ["store", "gc", "--undo"])
        assert len(calls) >= at, "the undo was not cut short"
        undone = _gc("--undo")
        assert undone.exit_code == 0, undone.output
        assert _tree(store.root) == before and _runs(store) == []


class TestSeveralStores:
    def test_gc_moves_into_each_store_s_own_trash_and_undo_puts_back_each(self, work, monkeypatch):
        from tests.test_several_stores import configure

        a, b = FolderStore(work / "a"), FolderStore(work / "b")
        rates = _rates(work / "rates")
        for one in (a, b):
            snapshot.make(rates, store=one, made_at=OLD, complete=True)
        _build(rates, 5)
        (rates / "README.md").write_text("# Rates, again\n", encoding="utf-8", newline="\n")
        _commit(rates, "Again")
        for one in (a, b):
            snapshot.make(rates, store=one, made_at=NOW, complete=True)
        configure(work, monkeypatch, {"one": {"url": str(a.root)}, "two": {"url": str(b.root)}})
        before = {one.root: _tree(one.root) for one in (a, b)}
        result = _gc("--yes")
        assert result.exit_code == 0, result.output
        assert len(_runs(a)) == 1 and len(_runs(b)) == 1
        # Each run holds its own store's files, under its own trash
        assert all(path.startswith(("snapshots/acme+rates/", "_chartbook/origins/")) for one in (a, b) for path in _in_run(_runs(one)[0]))
        both = _gc("--undo")
        assert both.exit_code == 0, both.output
        assert both.output.startswith("Put back the gc of ") and both.output.endswith(" UTC: 2 snapshots, in one and two.\n")
        for one in (a, b):
            assert _tree(one.root) == before[one.root] and _runs(one) == []
