"""What the store says of its snapshots: a README in each pipeline's folder, `store ls`, and a gc reminder.

``docs_src/design/plan-data-reads.md``, step 4, where a snapshot was
standalone or shared. A store of this version holds a snapshot complete or
as an increment (``docs_src/design/snapshots-and-increments.md``), and says
which; the earlier words are those of a store ChartBook 0.5 laid out, which
is read as it is. `store gc` keeps a complete snapshot while an increment
that stays builds on it, so a test here that wants an old snapshot to be
one gc would clear makes the one after it complete.
"""

import re
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, snapshot
from chartbook.cli import main
from chartbook.store import README_FILE, FolderStore
from tests.fixtures import commit_pipeline


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    return FolderStore(work / "store")


def _write_year(folder: Path, year: int, values: list) -> None:
    part = folder / "_data" / "articles" / f"year={year}"
    part.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"n": values}).write_parquet(part / "part-0.parquet")


@pytest.fixture
def news(work, store):
    folder = work / "news"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(
        tomli_w.dumps({"project": {"id": "news"}, "dataframes": {"articles": {"path": "./_data/articles", "docs": "d"}}}),
        encoding="utf-8", newline="\n",
    )
    _write_year(folder, 2023, [1, 2])
    commit_pipeline(folder)
    return folder


class TestTheReadme:
    def test_the_first_snapshot_leaves_one_and_later_ones_leave_it_alone(self, news, store):
        first = snapshot.make(news, store=store).snapshot
        note = Path(first.path).parent.parent.parent / README_FILE
        assert note.is_file() and note.parent == store.root / "snapshots" / "news"
        text = note.read_text(encoding="utf-8")
        assert "Each folder here is one complete snapshot" in text and "can be read or copied as it is" in text
        assert "Remove one with `chartbook store gc`, not by hand" in text
        assert "shared" not in text and "standalone" not in text  # the words of a store of 0.5
        note.write_text(text + "A note of my own.\n", encoding="utf-8", newline="\n")
        _write_year(news, 2024, [3])
        snapshot.make(news, store=store)
        assert note.read_text(encoding="utf-8").endswith("A note of my own.\n")  # nothing in the store is rewritten

    def test_gc_leaves_it(self, news, store):
        from chartbook import lock

        snapshot.make(news, store=store, made_at="2026-01-01T00:00:00.000000Z")
        _write_year(news, 2024, [3])
        snapshot.make(news, store=store, complete=True)  # complete, so that the old one is built on by nothing and gc removes it
        plan = lock.plan_gc(store, keep_days=0)
        assert plan.snapshots_delete
        lock.run_gc(plan, store)
        assert (store.root / "snapshots" / "news" / README_FILE).is_file()


class TestStoreLs:
    def test_complete_and_complete(self, news, store):
        first = snapshot.make(news, store=store).snapshot
        _write_year(news, 2024, [3])
        second = snapshot.make(news, store=store, complete=True).snapshot  # complete: this is of the line of a complete one
        result = CliRunner().invoke(main, ["store", "ls"])
        assert result.exit_code == 0, result.output
        lines = [line for line in result.output.splitlines() if line.startswith("  20")]
        assert len(lines) == 2
        for taken, line in zip((first, second), lines):
            assert Path(taken.path).parent.parent.name in line and "  complete " in line and "other folders" not in line
        assert "news (2 snapshot(s))" in result.output and "an increment's holds what the one it builds on does not." in result.output
        assert "shared" not in result.output and "standalone" not in result.output
        # One pipeline, and none
        one = CliRunner().invoke(main, ["store", "ls", "news"]).output
        assert sum(1 for line in one.splitlines() if line.startswith("  20") and "  complete " in line) == 2
        assert "No snapshot of other." in CliRunner().invoke(main, ["store", "ls", "other"]).output

    def test_complete_then_increment_in_a_store_of_0_5(self, news, store):
        """The words of 0.5.0, standalone and shared, are gone: `store ls` says complete or increment of every snapshot, in any store."""
        from tests.store_of_0_5 import laid_out_as_0_5

        snapshot.make(news, store=store)
        _write_year(news, 2024, [3])
        snapshot.make(news, store=store)
        first, second = sorted(snapshot.all_snapshots(laid_out_as_0_5(store.root)), key=lambda taken: taken.made_at)
        result = CliRunner().invoke(main, ["store", "ls"])
        assert result.exit_code == 0, result.output
        lines = [line for line in result.output.splitlines() if line.startswith("  20")]
        assert len(lines) == 2
        assert Path(first.path).parent.parent.name in lines[0] and "  complete " in lines[0] and "other folders" not in lines[0]
        # The first year's part and the unchanged documents are kept in the first snapshot's folder
        assert Path(second.path).parent.parent.name in lines[1] and "  increment " in lines[1]
        assert re.search(r"[1-9]\d* file\(s\) in other folders", lines[1]), lines[1]
        assert "news (2 snapshot(s))" in result.output and "an increment's holds what the one it builds on does not." in result.output
        assert "standalone" not in result.output and "shared" not in result.output
        # One pipeline, and none
        one = CliRunner().invoke(main, ["store", "ls", "news"]).output
        assert sum(1 for line in one.splitlines() if line.startswith("  20") and "  increment " in line) == 1
        assert "No snapshot of other." in CliRunner().invoke(main, ["store", "ls", "other"]).output

    def test_an_empty_store(self, store):
        result = CliRunner().invoke(main, ["store", "ls"])
        assert result.exit_code == 0 and "No snapshots." in result.output

    def test_a_store_folder_that_is_not_there_is_said(self, work, monkeypatch):
        """A Drive not mounted lists nothing, as a store not made yet does: both are said (found reviewing 0.5.0)."""
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "not-mounted"))
        result = CliRunner().invoke(main, ["store", "ls"])
        assert result.exit_code == 0 and "No snapshots." in result.output
        assert "not-mounted is not there: not made yet, or a synced folder that is not mounted" in result.output


class TestTheGcReminder:
    def test_after_a_snapshot_when_gc_would_clear_one(self, news, store, monkeypatch):
        snapshot.make(news, store=store, made_at="2026-01-01T00:00:00.000000Z")  # old, and soon not the newest
        _write_year(news, 2024, [3])
        snapshot.make(news, store=store, complete=True)  # complete, so that the old one is built on by nothing and is one gc would clear
        _write_year(news, 2025, [4])
        result = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(news)])
        assert result.exit_code == 0, result.output
        assert "Snapshot made" in result.output
        # Of this pipeline only: a catalog build's line stays of the whole store
        assert "`chartbook store gc` would move 1 snapshot of news, " in result.output
        assert "Nothing is moved unless you ask" in result.output
        assert (store.root / "snapshots" / "news").is_dir() and len(list(store.all_snapshot_files())) == 3  # said, not done

    def test_silenced_and_quiet_when_there_is_nothing_to_clear(self, news, store):
        result = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(news)])
        assert result.exit_code == 0 and "store gc" not in result.output  # one snapshot, the newest: nothing to clear
        _write_year(news, 2024, [3])
        snapshot.make(news, store=store, made_at="2026-01-01T00:00:00.000000Z")
        _write_year(news, 2025, [4])
        result = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(news), "--no-gc-reminder"])
        assert result.exit_code == 0 and "store gc" not in result.output

    def test_a_snapshot_a_pin_made_that_gc_would_remove_is_said(self, news, store, monkeypatch):
        """A snapshot a pin made holds its own copy of every file, and gc lists it, asks and removes it: this line says it too.

        Until each snapshot was complete such a record held nothing of its
        own, gc said there was nothing to remove, and so did this line.
        """
        from chartbook import lock
        from chartbook.cli import _what_gc_would_clear

        snapshot.make(news, store=store)
        plan = lock.GcPlan()
        plan.pinned_delete.append((object(), "no project uses what it alone holds"))
        monkeypatch.setattr(lock, "plan_gc", lambda *args, **kwargs: plan)
        assert _what_gc_would_clear().startswith(
            "`chartbook store gc` would move 1 snapshot, 0 bytes, to the trash for 30 days: no project uses it"
        )

    def test_store_info_says_it_too(self, news, store):
        snapshot.make(news, store=store, made_at="2026-01-01T00:00:00.000000Z")
        _write_year(news, 2024, [3])
        snapshot.make(news, store=store, complete=True)  # complete: the old one is then one gc would clear
        result = CliRunner().invoke(main, ["store", "info"])
        assert result.exit_code == 0, result.output
        assert "`chartbook store gc` would move 1 snapshot, " in result.output


class TestWithACatalogOfStores:
    """Found reviewing 0.5.0 (2026-11-01): with a catalog, the usual setup, the reminder never came, and an unreachable store listed as empty."""

    @pytest.fixture
    def catalog(self, work, monkeypatch):
        monkeypatch.delenv(config.STORE_ENV_VAR, raising=False)
        home = config.get_global_config_dir()
        home.mkdir(parents=True, exist_ok=True)
        stores = {"mine": {"url": str(work / "store")}, "drive": {"url": str(work / "not-mounted")}}
        (home / "catalog.toml").write_text(
            tomli_w.dumps({"project": {"name": "Catalog"}, "stores": stores}), encoding="utf-8", newline="\n"
        )
        return home / "catalog.toml"

    def test_the_reminder_is_one_line_for_the_stores_and_silent_while_gc_would_stop(self, news, store, catalog, capsys):
        snapshot.make(news, store=store, made_at="2026-01-01T00:00:00.000000Z")
        _write_year(news, 2024, [3])
        snapshot.make(news, store=store, complete=True)  # complete: the old one is then one gc would clear
        _write_year(news, 2025, [4])
        snapshot.make(news, store=store)
        result = CliRunner().invoke(main, ["run", "--help"])
        assert "--no-gc-reminder" in result.output
        from chartbook.cli import _remind_of_gc

        capsys.readouterr()
        # `drive` is not mounted, and its notes may name what is in `mine`: gc stops there, so there is nothing to promise
        _remind_of_gc(False)
        assert capsys.readouterr().err == ""
        stopped = CliRunner().invoke(main, ["store", "gc", "--dry-run"])
        assert stopped.exit_code == 1 and "drive cannot be reached: " in stopped.output and "Nothing was moved." in stopped.output
        # Mounted, with nothing in it yet
        (store.root.parent / "not-mounted").mkdir()
        _remind_of_gc(False)
        said = capsys.readouterr().err
        assert said.startswith("`chartbook store gc` would move 1 snapshot, ") and len(said.splitlines()) == 1, said
        _remind_of_gc(True)
        assert capsys.readouterr().err == ""

    def test_store_ls_says_a_store_it_cannot_reach_is_unreachable(self, news, store, catalog):
        snapshot.make(news, store=store)
        result = CliRunner().invoke(main, ["store", "ls"])
        assert result.exit_code == 0, result.output
        assert "Store drive:" in result.output and "unreachable" in result.output and "news (1 snapshot(s))" in result.output
        result = CliRunner().invoke(main, ["store", "ls", "--store", "drive"])
        assert result.exit_code == 1 and "unreachable" in result.output
        assert "No snapshots in the stores that could be read." in result.output
