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
    assert "if making it was stopped, remove that folder" in _said(told)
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
        newer = made[1].parent / f"{time.strftime('%Y-%m-%dT%H%M%SZ', time.gmtime())}_0123456789ab"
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
        newer = made[1].parent / f"{time.strftime('%Y-%m-%dT%H%M%SZ', time.gmtime())}_0123456789ab"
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
    assert NOT_YET in told and "Leave the folder where it is" in told and "remove that folder" not in told, told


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
    room = 245 - len(str(work)) - 2
    deep = work / ("d" * (room // 2)) / ("e" * (room - room // 2))
    shutil.copytree("\\\\?\\" + str(work / "store"), "\\\\?\\" + str(deep))
    monkeypatch.setenv(config.STORE_ENV_VAR, str(deep))
    assert len(FolderStore(deep).records()) == 2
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
