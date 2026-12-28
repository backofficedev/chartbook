"""A sync brings the files of a snapshot in any order, and may give a folder a second name: what is read, pinned and cleared meanwhile."""

import os
import re
import shutil
import sys
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import snapshot
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.test_two_coauthors import _chartbook, _commit, _csv, _project, work  # noqa: F401 - a fixture

RECORD = "_chartbook/snapshot.json"
#: Files that never change, so that the second snapshot is kept as an increment on the first
LARGE = "x" * 200_000


def _said(told) -> str:
    return " ".join(told.output.split())


def _later() -> str:
    """A time as a snapshot's folder has it, after that of any made here: two made in one second have one time."""
    return time.strftime("%Y-%m-%dT%H%M%SZ", time.gmtime(time.time() + 60))


def _writable(folder: Path) -> None:
    for path in folder.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)


@pytest.fixture
def two(work):  # noqa: F811
    """A pipeline with two snapshots, the second an increment on the first; each holds a version of a kept model that no lockfile names."""
    folder = _project(work / "rates", {
        "project": {"id": "acme/rates", "lock_outputs": False},
        "dataframes": {"d": {"path": "./_o/d.csv"}, "large": {"path": "./_o/large.csv"}},
        "models": {"m": {"path": "./_o/m.bin", "keep": True}},
        "scripts": {"build": "echo made again > _o/m.bin"},
    })
    made = []
    (folder / "_o" / "large.csv").write_text(f"a\n{LARGE}\n", encoding="utf-8")
    for days in (1, 2):
        (folder / "_o" / "d.csv").write_text(_csv(days), encoding="utf-8")
        (folder / "_o" / "m.bin").write_text(f"model {days}", encoding="utf-8")
        (folder / "README.md").write_text(f"# {days}\n", encoding="utf-8")
        _commit(folder)
        made.append(snapshot.make(folder).snapshot.path.parent.parent)
        time.sleep(1.1 if days == 1 else 0)  # a snapshot's folder is named by the second
    assert [path.parent.parent.name for path in made] == ["snapshots", "increments"]
    return folder, made


@pytest.fixture
def reader(work, two):  # noqa: F811
    return _project(work / "reader", {"project": {"id": "acme/reader"}, "dependencies": {"acme/rates": {}}, "scripts": {"build": "echo built"}})


def _without_its_record(folder: Path, aside: Path) -> None:
    os.replace(folder / RECORD, aside)


NOT_YET = "has files and no record yet"
RENAMED = "is under a name that a sync gave it"


@pytest.fixture(params=["no record", "a second folder of the pipeline", "a second folder of the snapshot"])
def newest_on_its_way(request, work, two):  # noqa: F811
    """The newest snapshot, all of it there but for its record or its name; the folder it is in, why it is not read, and what puts it right."""
    _, (_, newest) = two
    if request.param == "no record":
        _without_its_record(newest, work / "record.json")
        return newest, NOT_YET, lambda: os.replace(work / "record.json", newest / RECORD)
    if request.param == "a second folder of the pipeline":
        there = newest.parent.parent / "acme+rates (1)" / newest.name
        there.parent.mkdir()
    else:
        there = newest.parent / f"{newest.name} 2"
    os.rename(newest, there)
    return there, RENAMED, lambda: os.rename(there, newest)


class TestAnOlderOneIsNotTakenForIt:
    def test_by_a_pin(self, two, reader, newest_on_its_way):
        folder, why, put_right = newest_on_its_way
        for arguments in ((), ("--update",)):
            told = _chartbook(reader, "lock", "inputs", *arguments)
            assert told.exit_code == 1 and why in _said(told) and str(folder) in told.output, told.output
            assert "an older one is not read in its place" in _said(told)
        put_right()
        told = _chartbook(reader, "lock", "inputs")
        assert told.exit_code == 0 and "3 pinned" in told.output, told.output

    def test_by_a_read(self, two, reader, newest_on_its_way, monkeypatch):
        from chartbook import data

        monkeypatch.chdir(reader)
        with pytest.raises(Exception, match=re.escape(newest_on_its_way[1])):
            data.load("acme/rates:d")

    def test_by_a_restore_or_a_run(self, two, newest_on_its_way):
        """`restore` put the older model back, and the next snapshot sent it out as the newest."""
        folder, _ = two
        (folder / "_o" / "m.bin").unlink()
        for command in ("restore", "run"):
            told = _chartbook(folder, command)
            assert told.exit_code == 1 and newest_on_its_way[1] in _said(told), told.output
            assert not (folder / "_o" / "m.bin").exists()
        newest_on_its_way[2]()
        assert _chartbook(folder, "restore").exit_code == 0
        assert (folder / "_o" / "m.bin").read_text(encoding="utf-8") == "model 2"

    def test_by_an_export(self, work, two, newest_on_its_way):  # noqa: F811
        told = CliRunner().invoke(main, ["store", "export", "acme/rates", "--latest", "--to", str(work / "out")])
        assert told.exit_code == 1 and "othing was exported" in told.output, told.output


def test_the_only_snapshot_is_not_said_to_be_missing(work, two):  # noqa: F811
    """A kept output was made again, and `restore` said that no snapshot holds it."""
    folder, made = two
    shutil.rmtree(made[1], onerror=lambda function, path, _: (os.chmod(path, 0o644), function(path)))
    _without_its_record(made[0], work / "record.json")
    (folder / "_o" / "m.bin").unlink()
    for command in ("restore", "run"):
        told = _chartbook(folder, command)
        assert told.exit_code == 1 and NOT_YET in _said(told) and "may hold it" in _said(told), told.output
    # The way out, where a sync is not at work
    assert "if making it was stopped, the store's owner clears it with `chartbook store gc`, a day after" in _said(told)
    _writable(made[0])
    shutil.rmtree(made[0])
    assert _chartbook(folder, "run").exit_code == 0 and (folder / "_o" / "m.bin").exists()


class TestWhatStopsNothing:
    def test_an_older_one_with_no_record(self, work, two, reader):  # noqa: F811
        """The newest is taken, as it is the newest whatever that one is."""
        folder, made = two
        old = made[1].parent / "2020-01-01T000000Z_0123456789ab"
        old.mkdir()
        (old / "d.csv").write_text("a\n1\n", encoding="utf-8")
        assert _chartbook(reader, "lock", "inputs").exit_code == 0
        (folder / "_o" / "m.bin").unlink()
        assert _chartbook(folder, "restore").exit_code == 0

    @pytest.mark.parametrize("left", ["nothing", "a desktop's file", "cleared"])
    def test_a_newer_folder_with_no_snapshot_in_it(self, two, reader, left):
        _, made = two
        newer = made[1].parent / f"{_later()}_0123456789ab"
        (newer / "_chartbook").mkdir(parents=True)
        if left != "nothing":
            (newer / ("desktop.ini" if left != "cleared" else "d.csv")).write_text("x", encoding="utf-8")
        if left == "cleared":
            (newer / "_chartbook" / "CLEARED.txt").write_text("x", encoding="utf-8")
        assert _chartbook(reader, "lock", "inputs").exit_code == 0
        assert CliRunner().invoke(main, ["store", "verify"]).exit_code == 0

    def test_a_syncs_second_copy_of_one_that_is_there(self, two, reader):
        _, made = two
        shutil.copytree(made[1], made[1].parent / f"{made[1].name} (1)")
        assert _chartbook(reader, "lock", "inputs").exit_code == 0
        assert CliRunner().invoke(main, ["store", "verify"]).exit_code == 0

    def test_a_pin_that_is_there(self, work, two, reader):  # noqa: F811
        """A project pinned before goes on, with no more said than before."""
        assert _chartbook(reader, "lock", "inputs").exit_code == 0
        before = [_chartbook(reader, *command).output for command in (("lock", "inputs"), ("lock", "--check"))]
        _, made = two
        newer = made[1].parent / f"{_later()}_0123456789ab"
        newer.mkdir()
        (newer / "d.csv").write_text("a\n1\n", encoding="utf-8")
        assert [_chartbook(reader, *command).output for command in (("lock", "inputs"), ("lock", "--check"))] == before


def test_store_verify_and_store_ls_name_it(two, newest_on_its_way):
    there, why, put_right = newest_on_its_way
    told = CliRunner().invoke(main, ["store", "verify"])
    assert told.exit_code == 1 and str(there) in told.output and "OK (" not in told.output, told.output
    listed = CliRunner().invoke(main, ["store", "ls"])
    assert listed.exit_code == 0 and "not listed:" in listed.output and there.name in listed.output, listed.output
    if there.parent.name == "acme+rates":
        assert why in told.output and why in listed.output and "1 folder of a snapshot in" in told.output
    put_right()
    assert CliRunner().invoke(main, ["store", "verify"]).exit_code == 0
    assert "not listed" not in CliRunner().invoke(main, ["store", "ls"]).output


def test_nobody_is_told_to_remove_a_folder_that_others_keep_files_in(work, two):  # noqa: F811
    """The increment builds on the complete one, whose record has gone."""
    _, made = two
    _without_its_record(made[0], work / "record.json")
    told = _said(CliRunner().invoke(main, ["store", "verify"]))
    assert NOT_YET in told and "Leave the folder where it is" in told and "remove that" not in told and "chartbook snapshot" not in told, told


def _newer(made, commit: str = "0123456789ab") -> Path:
    """The folder of a snapshot made after *made*, with a file and no record."""
    newer = made[0].parent / f"{_later()}_{commit}"
    newer.mkdir()
    (newer / "d.csv").write_text("a\n1\n", encoding="utf-8")
    return newer


@pytest.fixture
def days_later(monkeypatch):
    """As if every folder of a snapshot had last changed two days ago."""
    from chartbook import store

    monkeypatch.setattr(store, "_newest_in", lambda folder: time.time() - 2 * store.PENDING_FOLDER_SECONDS)


class TestALeftover:
    @pytest.mark.filterwarnings("always")
    def test_does_not_stop_a_new_reader_for_good(self, two, reader, days_later, monkeypatch):
        """It may be in a store that the reader cannot write to: the older snapshot is taken, and a warning names the folder."""
        import json

        from chartbook import data

        newer = _newer(two[1])
        told = _chartbook(reader, "lock", "inputs", "--json")
        assert told.exit_code == 0 and "3 pinned" in told.output, told.output
        assert sum(newer.name in str(said) for said in json.loads(told.stdout)["warnings"]) == 1, told.output
        assert _chartbook(reader, "lock", "inputs", "--update").exit_code == 0
        (reader / "chartbook.lock").unlink()
        monkeypatch.chdir(reader)
        with pytest.warns(UserWarning, match=newer.name):
            data.load("acme/rates:d")

    @pytest.mark.filterwarnings("always")
    def test_does_not_stop_a_restore_and_a_run_names_it(self, two, days_later):
        folder, made = two
        newer = _newer(made, made[1].name[-12:])  # of this branch: another's is not asked about
        (folder / "_o" / "m.bin").unlink()
        told = _chartbook(folder, "run")
        assert told.exit_code == 1 and "chartbook restore" in told.output and "The store has its version" in _said(told), told.output
        told = _chartbook(folder, "restore")
        assert told.exit_code == 0 and str(newer) in told.output, told.output
        assert (folder / "_o" / "m.bin").read_text(encoding="utf-8") == "model 2"

    @pytest.mark.filterwarnings("always")
    def test_is_not_said_to_a_project_that_is_pinned(self, two, reader, days_later):
        assert _chartbook(reader, "lock", "inputs").exit_code == 0
        newer = _newer(two[1])
        for command in (("lock", "inputs"), ("run",), ("lock", "--check")):
            assert newer.name not in _chartbook(reader, *command).output

    @pytest.mark.filterwarnings("always")
    def test_beside_the_stores_own_folders_is_no_failure(self, two, days_later):
        """What a sync put back of a snapshot that gc had cleared: files and no record, in a second folder."""
        there = two[1][1].parent / "2020-01-01T000000Z_0123456789ab (1)"
        there.mkdir()
        (there / "d.csv").write_text("a\n1\n", encoding="utf-8")
        told = CliRunner().invoke(main, ["store", "verify"])
        assert told.exit_code == 0 and there.name in told.output and "OK (" in told.output, told.output

    def test_that_gc_leaves_for_another_is_said(self, two, days_later):
        newer = _newer(two[1])
        shutil.copytree(two[1][1], two[1][1].parent / "2020-01-01T000000Z_0123456789ab (1)")
        told = CliRunner().invoke(main, ["store", "gc", "--yes"])
        assert newer.is_dir() and "Left alone: acme/rates" in told.output and "0123456789ab (1)" in told.output, told.output


@pytest.mark.parametrize("by_hand", ["{} BAD", "{}-old", "{}-DESKTOP-1", "{} - withdrawn, wrong units"])
def test_one_a_person_put_aside_is_not_a_syncs(two, reader, by_hand):
    folder, (_, newest) = two
    os.rename(newest, newest.parent / by_hand.format(newest.name))
    assert _chartbook(reader, "lock", "inputs").exit_code == 0
    assert "OK (" in CliRunner().invoke(main, ["store", "verify"]).output
    (folder / "_o" / "m.bin").unlink()
    assert _chartbook(folder, "restore").exit_code == 0


def test_the_bytes_locked_are_put_back_whatever_is_newer(work):  # noqa: F811
    """A readable snapshot holds what chartbook.lock names, and a newer folder with no record stopped the restore."""
    folder = _project(work / "rates", {
        "project": {"id": "acme/rates"}, "dataframes": {"d": {"path": "./_o/d.csv", "keep": True}},
    })
    (folder / "_o" / "d.csv").write_text(_csv(1), encoding="utf-8")
    assert _chartbook(folder, "lock", "outputs").exit_code == 0
    _commit(folder)
    made = [snapshot.make(folder).snapshot.path.parent.parent]
    time.sleep(1.1)
    _newer(made)
    (folder / "_o" / "d.csv").unlink()
    told = _chartbook(folder, "restore")
    assert told.exit_code == 0 and (folder / "_o" / "d.csv").read_text(encoding="utf-8") == _csv(1), told.output


@pytest.mark.parametrize("second", ["{} (1)", "{} (Case Conflict)", "{} (Ann's conflicted copy 2026-12-01)", "{} 2", "{} (1) (1)", "pipeline"])
def test_one_split_over_two_folders_is_to_be_joined(two, reader, second):
    """The files are under its own name, and its record under a sync's second one: the advice was to remove the files."""
    _, (_, newest) = two
    there = newest.parent.parent / "acme+rates (1)" / newest.name if second == "pipeline" else newest.parent / second.format(newest.name)
    (there / "_chartbook").mkdir(parents=True)
    os.replace(newest / RECORD, there / RECORD)
    for told in (CliRunner().invoke(main, ["store", "verify"]), _chartbook(reader, "lock", "inputs")):
        assert told.exit_code == 1 and f"move what is in {there} into {newest}, and replace no file" in _said(told), told.output
        assert "remove" not in told.output and "clears" not in told.output
    os.replace(there / RECORD, newest / RECORD)
    assert CliRunner().invoke(main, ["store", "verify"]).exit_code == 0


def test_the_base_of_one_whose_record_is_lost_too_is_left(work, two):  # noqa: F811
    """Its INCREMENT.txt names it."""
    for number, folder in enumerate(two[1]):
        _without_its_record(folder, work / f"{number}.json")
    told = CliRunner().invoke(main, ["store", "verify"])
    line = next(line for line in told.output.splitlines() if str(two[1][0]) in line)
    assert "Leave the folder where it is" in line and "clears" not in line and "remove that" not in told.output, told.output


def test_one_being_made_now_is_no_fault(work, two, reader):  # noqa: F811
    folder, made = two
    newer = _newer(made, made[1].name[-12:])
    note = work / "store" / "_chartbook" / "tmp" / "0123.pending"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"folder snapshots/acme+rates/{newer.name}\n", encoding="utf-8")
    told = _chartbook(reader, "lock", "inputs")
    assert told.exit_code == 0 and newer.name not in told.output, told.output
    assert CliRunner().invoke(main, ["store", "verify"]).exit_code == 0
    assert "not listed" not in CliRunner().invoke(main, ["store", "ls"]).output
    (folder / "_o" / "m.bin").unlink()
    told = _chartbook(folder, "restore")
    assert told.exit_code == 1 and "is being made now" in _said(told), told.output


@pytest.mark.parametrize("command", ["run", "lock --check"])
def test_a_pin_whose_snapshot_lacks_only_its_record_is_waited_for(work, two, reader, command):  # noqa: F811
    """The list said to build it first, which may take hours."""
    assert _chartbook(reader, "lock", "inputs").exit_code == 0
    newest = two[1][1]
    _without_its_record(newest, work / "record.json")
    told = _chartbook(reader, *command.split())
    assert told.exit_code == 1 and NOT_YET in _said(told) and str(newest) in told.output and "Build it first" not in told.output, told.output


@pytest.mark.filterwarnings("always")
def test_a_catalog_and_an_export_say_what_they_leave_out(work, two):  # noqa: F811
    newest = two[1][1]
    _without_its_record(newest, work / "record.json")
    assert CliRunner().invoke(main, ["catalog", "init"]).exit_code == 0
    for command in (["catalog", "build"], ["store", "export", "acme/rates", "--to", str(work / "out")]):
        told = CliRunner().invoke(main, command)
        assert told.exit_code == 0 and "Warning: a snapshot" in told.output and newest.name in told.output, told.output
    assert len(FolderStore(work / "out").records()) == 1


def test_a_folder_that_cannot_be_listed_is_not_taken_for_empty(two, reader, monkeypatch):
    newer = _newer(two[1])
    (newer / "d.csv").unlink()
    listed, walked = os.listdir, os.scandir

    def refusing(ask):
        def asked(path="."):
            if str(path).rstrip("\\/").endswith(newer.name):
                raise PermissionError(13, "Access is denied", str(path))
            return ask(path)
        return asked

    monkeypatch.setattr(os, "listdir", refusing(listed))
    monkeypatch.setattr(os, "scandir", refusing(walked))
    for told in (CliRunner().invoke(main, ["store", "verify"]), _chartbook(reader, "lock", "inputs")):
        assert told.exit_code == 1 and "cannot be listed" in _said(told) and str(newer) in told.output, told.output


@pytest.mark.parametrize("name", [".tmp.drivedownload/12345", ".~lock.d.csv#", "~$d.xlsx", "_chartbook/CLEARED (1).txt"])
def test_a_folder_with_only_a_programs_files_stops_nothing(two, reader, name):
    newer = _newer(two[1])
    os.replace(newer / "d.csv", two[0] / "aside")
    (newer / name).parent.mkdir(exist_ok=True)
    (newer / name).write_text("x", encoding="utf-8")
    assert _chartbook(reader, "lock", "inputs").exit_code == 0
    assert CliRunner().invoke(main, ["store", "verify"]).exit_code == 0


def test_when_a_folder_last_changed(tmp_path):
    """A desktop.ini written today, and a time that another machine's clock put a year ahead, made a leftover look new."""
    from chartbook.store import _newest_in

    old = time.time() - 5 * 86400
    (tmp_path / "d.csv").write_text("a", encoding="utf-8")
    os.utime(tmp_path / "d.csv", (old, time.time() + 365 * 86400))
    os.utime(tmp_path, (old, old))
    before = _newest_in(tmp_path)
    assert before < time.time() + 60
    time.sleep(0.1)
    (tmp_path / "desktop.ini").write_text("x", encoding="utf-8")
    assert _newest_in(tmp_path) <= before
    # Where every time is ahead, the one in the folder's name: a snapshot made today by a clock that is days ahead is not a leftover
    today = tmp_path / "2026-10-26T182205Z_9b1e22d7a0c4 (1)"
    today.mkdir()
    (today / "d.csv").write_text("a", encoding="utf-8")
    os.utime(today / "d.csv", (old, time.time() + 9 * 86400))
    os.utime(today, (old, time.time() + 9 * 86400))
    assert _newest_in(today) >= 1793038925


class TestGc:
    @pytest.fixture
    def three(self, two):
        """And a third, complete: nothing that is read builds on the first but the second."""
        folder, made = two
        (folder / "_o" / "d.csv").write_text(_csv(3), encoding="utf-8")
        manifest = folder / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("keep = true\n", ""), encoding="utf-8")
        _commit(folder)
        made.append(snapshot.make(folder, complete=True).snapshot.path.parent.parent)
        return folder, made

    def test_the_snapshot_that_one_on_its_way_builds_on_stays(self, work, three):  # noqa: F811
        _, made = three
        _without_its_record(made[1], work / "record.json")
        told = CliRunner().invoke(main, ["store", "gc", "--keep-days", "0", "--yes"])
        assert told.exit_code == 0 and made[0].is_dir() and "Left alone: acme/rates" in told.output and made[1].name in told.output, told.output
        os.replace(work / "record.json", made[1] / RECORD)
        assert FolderStore(work / "store").verify() == []

    def test_a_leftover_of_days_ago_keeps_nothing(self, work, three, monkeypatch):  # noqa: F811
        from chartbook import store

        _, made = three
        _without_its_record(made[1], work / "record.json")
        monkeypatch.setattr(store, "_newest_in", lambda folder: time.time() - 2 * store.PENDING_FOLDER_SECONDS)
        told = CliRunner().invoke(main, ["store", "gc", "--keep-days", "0", "--yes"])
        assert told.exit_code == 0 and not made[0].exists() and not made[1].exists(), told.output

    @pytest.mark.parametrize("second", ["the snapshot", "the pipeline", "the record"])
    def test_what_one_under_a_second_name_builds_on_stays_however_old(self, work, three, days_later, second):  # noqa: F811
        """gc took the complete snapshot after a day, and the increment, moved back under its own name, lacked its files."""
        import json

        _, made = three
        there = made[1].parent / f"{made[1].name} (1)"
        if second == "the pipeline":
            there = made[1].parent.parent / "acme+rates (1)" / made[1].name
            there.parent.mkdir()
        back = made[1]
        if second == "the record":
            there, back = made[1] / "_chartbook" / "snapshot (1).json", made[1] / RECORD
        os.rename(back, there)
        told = CliRunner().invoke(main, ["store", "gc", "--keep-days", "0", "--yes", "--json"])
        assert made[0].is_dir() and there.exists(), told.output
        assert there.name in _said(CliRunner().invoke(main, ["store", "verify"]))
        if second == "the snapshot":
            assert RENAMED in told.stderr and "no record" not in told.stderr
            assert [left["missing"] for left in json.loads(told.stdout)["result"]["left_alone"]] == [str(made[1])]
        os.rename(there, back)
        assert FolderStore(work / "store").verify() == []


def test_a_pipeline_that_may_be_on_its_way_is_not_to_be_built(two, reader):
    """Its record was cut short, as by a sync, and the first pin said to build it: hours of work, for one that arrives."""
    _, made = two
    for folder in made:
        record = folder / RECORD
        record.chmod(0o644)
        record.write_bytes(b"")
    for command in (("lock", "inputs"), ("run",)):
        told = _chartbook(reader, *command)
        assert told.exit_code == 1 and "cannot be read" in told.output and "Build it first" not in told.output, told.output


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' limit on a path")
def test_a_store_whose_folder_is_long_is_not_taken_for_empty(work, two, monkeypatch):  # noqa: F811
    """`store verify` said OK, `store ls` that there are none, and the kept output was made again."""
    from chartbook import config

    folder, _ = two
    room = 258 - len(str(work)) - 2
    deep = work / ("d" * (room // 2)) / ("e" * (room - room // 2))
    shutil.copytree("\\\\?\\" + str(work / "store"), "\\\\?\\" + str(deep))
    monkeypatch.setenv(config.STORE_ENV_VAR, str(deep))
    assert len(FolderStore(deep).records()) == 2
    assert FolderStore(deep).owner() == FolderStore(work / "store").owner()
    assert "OK (0 objects)" not in CliRunner().invoke(main, ["store", "verify"]).output
    listed = CliRunner().invoke(main, ["store", "ls"])
    assert "complete" in listed.output and "increment" in listed.output, listed.output
    (folder / "_o" / "m.bin").unlink()
    told = _chartbook(folder, "run")
    assert told.exit_code == 1 and "chartbook restore" in told.output, told.output


def test_a_folder_that_may_not_be_listed_is_not_said_to_be_read_only(work, two, monkeypatch):  # noqa: F811
    """A person whom the store's permissions keep out was told that the store is read-only, and that a pin had to write to it."""
    from chartbook.cli import _explain_os_error

    snapshots = str(work / "store" / "snapshots")
    listed = os.listdir

    def refused(path="."):
        if str(path) == snapshots:
            raise PermissionError(13, "Access is denied", snapshots)
        return listed(path)

    monkeypatch.setattr(os, "listdir", refused)
    said = _explain_os_error(PermissionError(13, "Access is denied", snapshots))
    assert "cannot be listed" in said and "read-only" not in said
    assert "read-only" in _explain_os_error(PermissionError(13, "Access is denied", str(work / "store" / "increments")))
