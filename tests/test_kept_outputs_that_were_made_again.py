"""Holes in the care of a ``keep = true`` output, each seen at the command line, where a costly output was taken wrongly or made again with nothing said.

- A renamed output took another branch's version as its own (see also ``test_review_of_the_windows_fixes.py``).
- ``store gc`` let go the versions that a branch still marks, once a branch that comes after it took the mark out.
- A snapshot in the store with no record for a day was passed over, and the build made the output again.
- A store that only ``CHARTBOOK_STORE`` names, on a drive that is away, was taken for a new one.
- The stop for a first build into a named store that is not there did not say what to type.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import tomli_w

from chartbook import config, missing, multi_store, snapshot
from chartbook import store as stores
from tests.test_a_snapshot_that_was_killed import KILLED
from tests.test_keep_right_version import BUILD, _git, _gone, _manifest, _model, _restore, _trained, p, work  # noqa: F401 - fixtures
from tests.test_two_coauthors import _chartbook, _commit, _project


class TestARenamedOutputAfterASwitchOfBranches:
    def test_mains_older_version_is_told_on_a_branch_that_renamed_it_and_trained_another(self, p):  # noqa: F811
        """From ``main`` to a branch ahead of it: what is on disk is ``main``'s, which this branch has by the old name."""
        one = _git(p, "rev-parse", "--short=7", "HEAD")
        _git(p, "checkout", "-qb", "side")
        _manifest(p, "big")
        _trained(p, "two")
        _git(p, "checkout", "-q", "main")
        _gone(p)
        _restore(p)
        _git(p, "checkout", "-q", "side")
        assert _model(p) == "one"
        told = _chartbook(p, "run").output
        assert f"model/big is kept, and what is on disk is the version of {one}, an older commit of this branch" in told, told
        refused = _chartbook(p, "snapshot")
        assert refused.exit_code == 1 and "so no snapshot was made" in refused.output, refused.output

    def test_its_own_version_put_back_is_not_told(self, p):  # noqa: F811
        _git(p, "checkout", "-qb", "side")
        _manifest(p, "big")
        _commit(p)
        for typed in ("run", "snapshot"):
            assert _chartbook(p, typed).exit_code == 0
        _git(p, "checkout", "-q", "main")
        _trained(p, "two")
        _git(p, "checkout", "-q", "side")
        _gone(p)
        said = _restore(p)
        assert _model(p) == "one", said
        for typed in ("run", "snapshot"):
            told = _chartbook(p, typed)
            assert told.exit_code == 0 and "what is on disk" not in told.output, told.output

    def test_a_rename_alone_tells_nothing(self, p):  # noqa: F811
        _trained(p, "two")
        _manifest(p, "big")
        _commit(p)
        for typed in ("run", "snapshot", "run"):
            told = _chartbook(p, typed)
            assert told.exit_code == 0 and "what is on disk" not in told.output, told.output
        taken = snapshot.history(p, stores.default_store())[-1]
        assert taken.assets["model/big"]["metrics"]["words"] == "two"


def _kept_for_the_mark(folder) -> dict:
    """What ``store gc --aggressive --keep-days 0`` keeps for a mark: by the words of each model's version, why."""
    plan = snapshot.plan_removals(stores.default_store(), set(), set(), keep_days=0, aggressive=True)
    return {taken.assets["model/m"]["metrics"]["words"]: why for taken, why in plan.keep if "`keep = true`" in why}


class TestGcAndTheMarkOfABranchThatIsThere:
    """``main`` marks the model; ``side`` comes after it, takes the mark out and makes the newest snapshots."""

    def _side(self, p) -> None:
        _trained(p, "two")
        _git(p, "checkout", "-qb", "side")
        _manifest(p, keep=None)
        _trained(p, "experiment")
        _trained(p, "another")

    def test_mains_versions_stay_and_the_reason_names_main(self, p):  # noqa: F811
        self._side(p)
        kept = _kept_for_the_mark(p)
        assert set(kept) == {"one", "two"}, kept
        assert all(why.endswith("on the branch main)") for why in kept.values()), kept

    def test_the_versions_made_without_the_mark_are_not_kept_for_it(self, p):  # noqa: F811
        """``side`` says that what it makes costs nothing: only ``main``'s snapshots made what ``main`` marks."""
        self._side(p)
        assert "experiment" not in _kept_for_the_mark(p)

    def test_from_main_too(self, p):  # noqa: F811
        """The folder is back on ``main``, whose manifest has the mark: every version stays, as the manifest in the folder says."""
        self._side(p)
        _git(p, "checkout", "-q", "main")
        assert {"one", "two"} <= set(_kept_for_the_mark(p))

    def test_they_go_once_main_has_no_mark_either(self, p):  # noqa: F811
        self._side(p)
        _git(p, "checkout", "-q", "main")
        _git(p, "merge", "-q", "--ff-only", "side")
        _git(p, "checkout", "-q", "side")
        assert _kept_for_the_mark(p) == {}

    def test_a_branch_left_behind_keeps_its_own_and_no_more(self, p):  # noqa: F811
        """``main`` took the mark out and went on; ``old``, merged long ago, still has it."""
        _git(p, "branch", "old")
        _manifest(p, keep=None)
        _trained(p, "two")
        _trained(p, "three")
        kept = _kept_for_the_mark(p)
        assert set(kept) == {"one"} and kept["one"].endswith("on the branch old)"), kept
        _git(p, "branch", "-D", "old")
        assert _kept_for_the_mark(p) == {}

    def test_the_command_says_so(self, p):  # noqa: F811
        from click.testing import CliRunner

        from chartbook.cli import main

        self._side(p)
        told = CliRunner().invoke(main, ["store", "gc", "--dry-run", "--keep-days", "0", "--aggressive", "--verbose"])
        assert told.exit_code == 0, told.output
        assert "`keep = true` keeps 2 versions of acme/p:model/m" in told.output, told.output
        assert told.output.count("on the branch main)") == 2, told.output


def _said(told) -> str:
    return " ".join(told.output.split())


def _to_type(told) -> list:
    """The lines of what a command printed that are there to be typed: each alone, after two spaces."""
    return [line[2:] for line in told.output.splitlines() if line.startswith("  ")]


def _snapshot_folders(work: Path) -> list:
    return [folder for tree in ("snapshots", "increments") for folder in (work / "store" / tree).glob("acme+p/*") if folder.is_dir()]


@pytest.fixture
def no_record(p, work) -> Path:  # noqa: F811
    """The model's only snapshot, in the store with its files and without its record; the model is not on disk. The snapshot's folder."""
    (folder,) = _snapshot_folders(work)
    os.replace(folder / "_chartbook" / "snapshot.json", work / "record.json")
    _gone(p)
    return folder


@pytest.fixture
def a_day_later(monkeypatch):
    """As if every folder of a snapshot had last changed two days ago."""
    monkeypatch.setattr(stores, "_newest_in", lambda folder: time.time() - 2 * stores.PENDING_FOLDER_SECONDS)


class TestTheOnlySnapshotHasNoRecord:
    """A sync that has not brought the record, or a maker's laptop that slept before it wrote it: after a day the run built the model again, with a warning that a snapshot "is passed over"."""

    @pytest.mark.filterwarnings("always")
    def test_the_run_stops_after_a_day_too(self, p, no_record, a_day_later):  # noqa: F811
        told = _chartbook(p, "run")
        assert told.exit_code == 1 and not (p / "_o" / "m.bin").exists(), told.output
        said = _said(told)
        assert "model/m is kept, and is not on disk. A snapshot of acme/p in the store has files and no record yet, and may hold it" in said, told.output
        assert no_record.name in said and "is passed over" not in said, told.output
        assert "Nothing was built. To make it again, which the build does:" in said
        assert _to_type(told) == [f"chartbook run --remake --project-dir {missing._quoted(p)}"], told.output

    @pytest.mark.filterwarnings("always")
    def test_restore_fails_for_the_same_reason(self, p, no_record, a_day_later):  # noqa: F811
        told = _chartbook(p, "restore")
        assert told.exit_code == 1 and not (p / "_o" / "m.bin").exists(), told.output
        said = _said(told)
        assert "model/m was not put back: a snapshot of acme/p in the store has files and no record yet, and may hold it" in said, told.output
        assert snapshot.NO_SNAPSHOT_HOLDS_IT not in said and "is passed over" not in said, told.output
        assert _to_type(told) == [f"chartbook run --remake --project-dir {missing._quoted(p)}"], told.output

    def test_the_same_is_said_before_the_day_is_over(self, p, no_record):  # noqa: F811
        told = _chartbook(p, "run")
        assert told.exit_code == 1 and "has files and no record yet, and may hold it" in _said(told), told.output
        assert _to_type(told) == [f"chartbook run --remake --project-dir {missing._quoted(p)}"], told.output

    def test_the_line_it_names_builds(self, p, no_record, a_day_later):  # noqa: F811
        told = _chartbook(p, "run", "--remake")
        assert told.exit_code == 0 and _model(p) == "one", told.output

    def test_the_record_that_comes_late_is_read(self, p, work, no_record, a_day_later):  # noqa: F811
        os.replace(work / "record.json", no_record / "_chartbook" / "snapshot.json")
        _restore(p)
        assert _model(p) == "one"

    @pytest.mark.filterwarnings("always")
    def test_an_older_version_is_still_put_back_with_a_warning(self, p, work, a_day_later):  # noqa: F811
        """Where another snapshot has the output, the one with no record is passed over, as before: nothing is made again."""
        before = set(_snapshot_folders(work))
        _trained(p, "two")
        (newest,) = set(_snapshot_folders(work)) - before  # not by its name, which says when only to the second
        os.replace(newest / "_chartbook" / "snapshot.json", work / "record.json")
        _gone(p)
        told = _chartbook(p, "run")
        assert told.exit_code == 1 and "The store has its version from" in told.output, told.output
        told = _chartbook(p, "restore")
        assert told.exit_code == 0 and "is passed over" in _said(told) and _model(p) == "one", told.output

    def test_a_snapshot_killed_on_this_machine_that_was_the_only_one_stops_too(self, work):  # noqa: F811
        """What it left is passed over at once where another snapshot has the output. Here none has: the build would make it again."""
        folder = _a_project(work / "p")
        assert _chartbook(folder, "run").exit_code == 0
        if snapshot._machine_mark() is None:
            stores.this_machine()
        ended = subprocess.run([sys.executable, "-c", KILLED, str(folder)], capture_output=True, text=True, encoding="utf-8")
        assert ended.returncode == 9, ended.stderr
        _gone(folder)
        told = _chartbook(folder, "run")
        assert told.exit_code == 1 and not (folder / "_o" / "m.bin").exists(), told.output
        assert "was left by a `chartbook snapshot` that was stopped on this machine, and may hold it" in _said(told), told.output
        assert _to_type(told) == [f"chartbook run --remake --project-dir {missing._quoted(folder)}"], told.output
        assert _chartbook(folder, "restore").exit_code == 1


def _drive_away(work: Path) -> None:
    """As a drive that is unmounted leaves the folder it was mounted at: there, and empty."""
    os.rename(work / "store", work / "drive")
    (work / "store").mkdir()


def _drive_back(work: Path) -> None:
    (work / "store").rmdir()
    os.rename(work / "drive", work / "store")


def _a_project(folder: Path, said: str = "one") -> Path:
    """A project with the kept model, committed and not built."""
    _project(folder, {"project": {"id": f"acme/{folder.name}"}}, "/_o/\n")
    (folder / "build.py").write_text(BUILD, encoding="utf-8", newline="\n")
    (folder / "m.txt").write_text(said, encoding="utf-8")
    _manifest(folder)
    (folder / "chartbook.toml").write_text((folder / "chartbook.toml").read_text(encoding="utf-8").replace("acme/p", f"acme/{folder.name}"), encoding="utf-8")
    _git(folder, "branch", "-M", "main")
    _commit(folder)
    return folder


@pytest.fixture
def on_a_drive(work) -> Path:  # noqa: F811
    """A project whose snapshot went to the store that ``CHARTBOOK_STORE`` names, on a computer whose catalog lists another store, so that it has no note of that one."""
    home = config.get_global_config_dir()
    home.mkdir(parents=True, exist_ok=True)
    (work / "mine").mkdir()
    (home / "catalog.toml").write_text(tomli_w.dumps({"catalog": {"title": "C"}, "stores": {"mine": {"url": str(work / "mine")}}}), encoding="utf-8")
    folder = _a_project(work / "p")
    for typed in ("run", "snapshot"):
        told = _chartbook(folder, typed)
        assert told.exit_code == 0, told.output
    assert not multi_store._seen_here(work / "store")
    return folder


class TestAStoreThatOnlyTheVariableNamesIsAway:
    """``CHARTBOOK_STORE`` names a store on a drive, the drive is unmounted, and the folder it was mounted at is left empty: the run said "Built"."""

    def test_the_run_stops_and_says_the_line_that_passes_it(self, on_a_drive, work):  # noqa: F811
        _drive_away(work)
        _gone(on_a_drive)
        told = _chartbook(on_a_drive, "run")
        assert told.exit_code == 1 and not (on_a_drive / "_o" / "m.bin").exists(), told.output
        assert told.output.splitlines() == [
            "Error: acme/p: model/m is kept, and is not on disk.",
            f"Whether a snapshot holds it cannot be told. The store at `{os.environ[config.STORE_ENV_VAR]}` has nothing in it, and a snapshot of this folder went there before: its drive may not be mounted.",
            "Nothing was built. To build without the store's answer:",
            f"  chartbook run --remake --project-dir {missing._quoted(on_a_drive)}",
        ], told.output
        assert _chartbook(on_a_drive, "run", "--remake").exit_code == 0 and _model(on_a_drive) == "one"

    def test_restore_fails_in_the_same_words(self, on_a_drive, work):  # noqa: F811
        _drive_away(work)
        _gone(on_a_drive)
        told = _chartbook(on_a_drive, "restore")
        assert told.exit_code == 1, told.output
        assert told.output.splitlines() == [
            f"model/m was not put back: whether a snapshot holds it cannot be told. The store at `{os.environ[config.STORE_ENV_VAR]}` has nothing in it, and a snapshot of this folder went there before: its drive may not be mounted",
            "To build without the store's answer:",
            f"  chartbook run --remake --project-dir {missing._quoted(on_a_drive)}",
        ], told.output

    def test_the_drive_back_gives_the_model_back(self, on_a_drive, work):  # noqa: F811
        _drive_away(work)
        _gone(on_a_drive)
        assert _chartbook(on_a_drive, "run").exit_code == 1
        _drive_back(work)
        _restore(on_a_drive)
        assert _model(on_a_drive) == "one"

    def test_a_new_empty_store_stops_no_project_that_made_no_snapshot_there(self, on_a_drive, work, monkeypatch):  # noqa: F811
        """The first steps of the docs, and every CI job: a folder that is there and empty, and a first build."""
        _drive_away(work)  # the very folder that another project's snapshots went to
        other = _a_project(work / "q", "first")
        told = _chartbook(other, "run")
        assert told.exit_code == 0 and _model(other) == "first", told.output
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "brand-new"))
        (work / "brand-new").mkdir()
        _gone(other)
        assert _chartbook(other, "run").exit_code == 0 and _chartbook(other, "snapshot").exit_code == 0

    def test_a_store_with_its_snapshots_asks_nothing_of_the_note(self, on_a_drive, monkeypatch):  # noqa: F811
        """Only a folder with nothing of a store in it has the note read: a run beside a store that is there opens no file more."""
        monkeypatch.setattr(multi_store, "_went_to", lambda: pytest.fail("the note was read"))
        _gone(on_a_drive)
        assert _chartbook(on_a_drive, "run").exit_code == 1  # the store has it: the usual stop
        _restore(on_a_drive)
        assert _chartbook(on_a_drive, "run").exit_code == 0

    def test_the_note_forgets_a_project_folder_that_is_gone(self, work, monkeypatch):  # noqa: F811
        (work / "one").mkdir()
        (work / "two").mkdir()
        multi_store.note_where_a_snapshot_went(work / "one", work / "store")
        multi_store.note_where_a_snapshot_went(work / "two", work / "store")
        assert len(multi_store._went_to()) == 2
        (work / "one").rmdir()
        multi_store.note_where_a_snapshot_went(work / "two", work / "other-store")
        noted = multi_store._went_to()
        assert list(noted) == [multi_store._as_noted(work / "two")] and len(noted[multi_store._as_noted(work / "two")]) == 2, noted


class TestTheFirstBuildIntoANamedStoreThatIsNotThere:
    """The stop said neither how to make the folder nor, on a line of its own, how to build all the same."""

    @pytest.fixture
    def first(self, work, monkeypatch) -> Path:  # noqa: F811
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "new store"))
        return _a_project(work / "p")

    def test_the_run_says_each_thing_to_type_on_its_line(self, first, work):  # noqa: F811
        told = _chartbook(first, "run")
        assert told.exit_code == 1, told.output
        assert told.output.splitlines() == [
            "Error: acme/p: model/m is kept, and is not on disk.",
            f"Whether a snapshot holds it cannot be told. No store is at `{work / 'new store'}`, which CHARTBOOK_STORE names: its drive may not be mounted, or the name may have a slip in it.",
            "Nothing was built. If a new store is to be there, make its folder first:",
            f"  {missing.make_folder_line(work / 'new store')}",
            "To build without the store's answer:",
            f"  chartbook run --remake --project-dir {missing._quoted(first)}",
        ], told.output
        assert "again" not in told.output  # a first build makes nothing again

    def test_restore_says_the_same(self, first, work):  # noqa: F811
        told = _chartbook(first, "restore")
        assert told.exit_code == 1, told.output
        assert told.output.splitlines() == [
            f"model/m was not put back: whether a snapshot holds it cannot be told. No store is at `{work / 'new store'}`, which CHARTBOOK_STORE names: its drive may not be mounted, or the name may have a slip in it",
            "If a new store is to be there, make its folder first:",
            f"  {missing.make_folder_line(work / 'new store')}",
            "To build without the store's answer:",
            f"  chartbook run --remake --project-dir {missing._quoted(first)}",
        ], told.output

    def test_the_path_is_whole_from_wherever_the_command_is_typed(self, first, work, monkeypatch):  # noqa: F811
        """Typed in the folder that the store would be in, the run said "there is no store at new store"."""
        monkeypatch.chdir(work)
        monkeypatch.setenv(config.STORE_ENV_VAR, "new store")
        told = _chartbook(first, "run")
        assert f"No store is at `{work / 'new store'}`" in told.output, told.output
        assert f"  {missing.make_folder_line(work / 'new store')}" in told.output.splitlines(), told.output

    def test_each_line_it_names_works(self, first, work):  # noqa: F811
        made = subprocess.run(missing.make_folder_line(work / "new store"), shell=True, capture_output=True, text=True)
        assert made.returncode == 0 and (work / "new store").is_dir(), made.stderr
        assert _chartbook(first, "run").exit_code == 0 and _model(first) == "one"
        _gone(first)
        (work / "new store").rmdir()
        assert _chartbook(first, "run", "--remake").exit_code == 0 and _model(first) == "one"

    def test_the_line_that_makes_a_folder_is_one_word_after_the_command(self):
        import shlex

        assert missing.make_folder_line("/data/new store") == ("mkdir -p '/data/new store'" if os.name != "nt" else 'mkdir "/data/new store"')
        if os.name != "nt":
            assert shlex.split(missing.make_folder_line("/data/it's $HOME")) == ["mkdir", "-p", "/data/it's $HOME"]


def test_gc_stopped_by_a_pipelines_folder_under_a_syncs_name_says_what_to_type(p, work):  # noqa: F811
    """It stops for every pipeline, and said only that a record cannot be read: ``store verify`` says where the folder's contents belong."""
    from click.testing import CliRunner

    from chartbook.cli import main

    _trained(p, "two")
    newest = max(_snapshot_folders(work), key=lambda folder: folder.name)
    second = newest.parent.parent / "acme+p (1)"
    second.mkdir()
    os.rename(newest, second / newest.name)
    told = CliRunner().invoke(main, ["store", "gc", "--dry-run"])
    assert told.exit_code == 1 and "and is in the folder of another, acme+p (1)" in _said(told), told.output
    assert "Nothing was moved." in told.output and _to_type(told) == ["chartbook store verify"], told.output
    verified = CliRunner().invoke(main, ["store", "verify"])
    assert f"move what is in {second / newest.name} into {newest}" in _said(verified), verified.output
