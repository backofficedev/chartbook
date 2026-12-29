"""A ``chartbook snapshot`` that was killed stops nothing on the machine it ran on.

Seen on Windows and again on macOS: a snapshot stopped by a kill, or by the power, leaves its folder with no record
and the note that it was being made. For a day ``chartbook restore`` and ``chartbook run`` said that the newest
snapshot "is being made now", and to wait: the way on was to make a costly output again. The note now says which
process of which machine wrote it, so that one whose process is gone is told at once, as what a restore left is.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from chartbook import snapshot
from chartbook import store as stores
from tests.test_keep_right_version import _git, _gone, _model, _restore, p, work  # noqa: F401 - fixtures
from tests.test_two_coauthors import _chartbook, _commit

#: `chartbook snapshot`, ended as a kill ends it when every file is in the store and the record is not written yet
KILLED = """
import os, sys
from chartbook import store
from chartbook.cli import main
whole = store._FolderPending._before_record
def stopped(self):
    whole(self)
    os._exit(9)
store._FolderPending._before_record = stopped
main(["snapshot", "--project-dir", sys.argv[1]])
"""


def _tmp(work: Path) -> Path:
    return work / "store" / "_chartbook" / "tmp"


@pytest.fixture
def killed(p, work) -> Path:
    """The model trained again, as ``two``, and the snapshot of it killed."""
    (p / "m.txt").write_text("two", encoding="utf-8")
    _gone(p)
    _commit(p)
    assert _chartbook(p, "run", "--remake").exit_code == 0
    if snapshot._machine_mark() is None:
        stores.this_machine()  # a machine that has pinned or made a snapshot has its name
    ended = subprocess.run([sys.executable, "-c", KILLED, str(p)], capture_output=True, text=True, encoding="utf-8")
    assert ended.returncode == 9, ended.stderr
    notes = list(_tmp(work).glob("*" + stores.PENDING_SUFFIX))
    assert len(notes) == 1, notes
    _gone(p)
    return p


@pytest.mark.filterwarnings("always")
def test_restore_passes_over_what_it_left_and_says_so(killed):
    told = _chartbook(killed, "restore")
    assert told.exit_code == 0, told.output
    assert _model(killed) == "one"
    said = " ".join(told.output.split())
    assert "was left by a `chartbook snapshot` that was stopped on this machine, and is passed over" in said, told.output
    assert "is being made now" not in said


def test_the_run_names_the_version_that_is_whole(killed):
    told = _chartbook(killed, "run")
    assert told.exit_code == 1 and "is being made now" not in told.output, told.output
    assert "The store has its version from" in told.output and "chartbook restore" in told.output


def test_the_snapshot_is_made_again(killed, work):
    _restore(killed)
    (killed / "_o" / "m.bin").write_text("two", encoding="utf-8")
    told = _chartbook(killed, "snapshot", "--as-is")
    assert told.exit_code == 0, told.output
    _gone(killed)
    _restore(killed)
    assert _model(killed) == "two"


def test_the_note_says_which_process_of_which_machine_wrote_it(killed, work):
    note = next(_tmp(work).glob("*" + stores.PENDING_SUFFIX))
    assert re.fullmatch(r"[0-9a-f]{6}-[0-9a-z]+-[0-9a-f]{12}\.pending", note.name), note.name
    assert note.name.startswith(snapshot._machine_mark() + "-")


def test_one_that_a_process_of_this_machine_is_still_making_is_waited_for(killed, work):
    """The number of a process that runs: this one's."""
    note = next(_tmp(work).glob("*" + stores.PENDING_SUFFIX))
    machine, _, own = note.name.split("-")
    note.rename(note.with_name(f"{machine}-{snapshot._in_base_36(os.getpid())}-{own}"))
    told = _chartbook(killed, "restore")
    assert told.exit_code == 1 and "is being made now" in " ".join(told.output.split()), told.output
    assert not (killed / "_o" / "m.bin").exists()


def test_one_of_another_machine_is_waited_for(killed, work):
    """Its processes cannot be asked about from here."""
    note = next(_tmp(work).glob("*" + stores.PENDING_SUFFIX))
    machine, process, own = note.name.split("-")
    other = "0" * 6 if machine != "0" * 6 else "1" * 6
    note.rename(note.with_name(f"{other}-{process}-{own}"))
    told = _chartbook(killed, "restore")
    assert told.exit_code == 1 and "is being made now" in " ".join(told.output.split()), told.output


def test_gc_leaves_what_it_left_for_a_day(killed, work):
    """Only the wait is over: the folder goes as any leftover does."""
    left = [folder for tree in ("snapshots", "increments") for folder in (work / "store" / tree).glob("acme+p/*") if folder.is_dir() and not (folder / "_chartbook" / "snapshot.json").exists()]
    assert len(left) == 1
    plan = snapshot.plan_removals(stores.default_store(), set(), set(), keep_days=0, aggressive=True)
    assert all(taken.path != left[0] for taken in plan.remove)
    from click.testing import CliRunner

    from chartbook.cli import main

    told = CliRunner().invoke(main, ["store", "gc", "--yes", "--keep-days", "0"])
    assert told.exit_code == 0, told.output
    assert left[0].is_dir()


def _folders(work: Path) -> list:
    """The folders of the pipeline's snapshots in the store, oldest first."""
    return sorted((folder for tree in ("snapshots", "increments") for folder in (work / "store" / tree).glob("acme+p/*") if folder.is_dir()), key=lambda folder: folder.name)


@pytest.fixture
def in_one_second(killed, work) -> Path:
    """What the killed snapshot left, in a folder named in the very second of the snapshot that is whole.

    Seen on Linux, where the two are made within a second of each other now
    and then: a folder's name says when to the second, and what was left
    was looked for only among the folders of a later second. So it was not
    seen at all, and the older version was put back with no word of it.
    """
    whole = [folder for folder in _folders(work) if (folder / "_chartbook" / "snapshot.json").exists()]
    left = [folder for folder in _folders(work) if folder not in whole]
    assert len(whole) == 1 and len(left) == 1, (whole, left)
    stamp, _, commit = left[0].name.partition("_")
    named = left[0].with_name(f"{whole[0].name.partition('_')[0]}_{commit}")
    if named != left[0]:
        note = next(_tmp(work).glob("*" + stores.PENDING_SUFFIX))
        text = note.read_text(encoding="utf-8")
        assert left[0].name in text, text
        left[0].rename(named)
        note.write_text(text.replace(left[0].name, named.name), encoding="utf-8", newline="\n")
    return killed


@pytest.mark.filterwarnings("always")
def test_what_it_left_in_the_second_of_the_snapshot_that_is_whole_is_passed_over_in_words(in_one_second):
    told = _chartbook(in_one_second, "restore")
    assert told.exit_code == 0, told.output
    assert _model(in_one_second) == "one"
    assert "was left by a `chartbook snapshot` that was stopped on this machine, and is passed over" in " ".join(told.output.split()), told.output


def test_one_still_being_made_in_that_second_is_waited_for(in_one_second, work):
    note = next(_tmp(work).glob("*" + stores.PENDING_SUFFIX))
    machine, _, own = note.name.split("-")
    note.rename(note.with_name(f"{machine}-{snapshot._in_base_36(os.getpid())}-{own}"))
    told = _chartbook(in_one_second, "restore")
    assert told.exit_code == 1 and "is being made now" in " ".join(told.output.split()), told.output
    assert not (in_one_second / "_o" / "m.bin").exists()
