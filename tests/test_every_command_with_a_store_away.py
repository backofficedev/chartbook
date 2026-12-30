"""What holds for every command while one of two stores is away, only half there, or cannot be written (24 past bugs).

The newest snapshots of two pipelines are in the store ``team``, and older ones in ``default``. ``team`` is then put in each state that a
drive, a synced folder or a slip of the hand leaves it in, and every command is typed. Whatever it does:

- it ends in no traceback, and says `team` where its answer is not the one it gives with the store there: an older snapshot in place of the
  newest, or "none", is never given in silence;
- nothing is made in the store's place, and nothing that was in it or in the other store goes;
- no pin moves back.

``CHARTBOOK_EVERY_STATE=1`` tries every state with every command.
"""

from __future__ import annotations

import os
import sys

import pytest

from tests.every_command import LINES, Computer, Line, without_times
from tests.fixtures import remove_tree


def _emptied(computer: Computer) -> None:
    remove_tree(computer.team)
    computer.team.mkdir()


def _records(computer: Computer) -> list:
    found = [path for kind in ("snapshots", "increments") for path in computer.team.glob(f"{kind}/*/*/_chartbook/snapshot.json")]
    assert len(found) >= 3
    return found


def _newest(computer: Computer) -> list:
    """The record of each pipeline's newest snapshot in the store."""
    newest = {}
    for record in sorted(_records(computer), key=lambda path: path.relative_to(computer.team).parts[2]):  # each folder begins with its time
        newest[record.relative_to(computer.team).parts[1]] = record
    return list(newest.values())


def _nothing(computer: Computer) -> None:
    remove_tree(computer.team)


def _a_ds_store(computer: Computer) -> None:
    _emptied(computer)
    (computer.team / ".DS_Store").touch()


def _a_file(computer: Computer) -> None:
    remove_tree(computer.team)
    computer.team.write_text("not a store\n", encoding="utf-8")


def _another_folder(computer: Computer) -> None:
    _emptied(computer)
    (computer.team / "holiday.txt").write_text("not a store\n", encoding="utf-8")


def _records_alone(computer: Computer) -> None:
    for record in _newest(computer):
        for path in sorted(record.parent.parent.rglob("*")):
            if path != record and path.is_file():
                _removed(path)


def _files_alone(computer: Computer) -> None:
    for record in _newest(computer):
        _removed(record)


def _cut_short(computer: Computer) -> None:
    for record in _newest(computer):
        os.chmod(record, 0o644)
        record.write_bytes(record.read_bytes()[:200])


def _read_only(computer: Computer) -> None:
    for folder, _, _ in os.walk(computer.team):
        os.chmod(folder, 0o555)


def _not_to_be_read(computer: Computer) -> None:
    for folder in (computer.team / "snapshots", computer.team / "increments"):
        os.chmod(folder, 0o000)


def _closed(computer: Computer) -> None:
    os.chmod(computer.team, 0o000)


def _removed(path) -> None:
    os.chmod(path, 0o644)
    path.unlink()


#: How `team` is left, and whether a command can know that something is not there
STATES = {
    "no folder": _nothing,
    "an empty folder": _emptied,
    "only .DS_Store": _a_ds_store,
    "a file": _a_file,
    "another folder": _another_folder,
    "records whose files are not there yet": _records_alone,
    "records cut short": _cut_short,
    "files whose record is not there yet": _files_alone,
    "read-only": _read_only,
    "not to be read": _not_to_be_read,
    "a closed folder": _closed,
}
AWAY = list(STATES)[:5]
SLOW = ("catalog build", "docs build", "snapshot", "run", "init")
EVERY = bool(os.environ.get("CHARTBOOK_EVERY_STATE"))
MODES = ("read-only", "not to be read", "a closed folder")
#: Nothing tells a snapshot whose record is still to come from no snapshot, so none is said to be missing: only that nothing is lost is held to
NOT_KNOWN = "files whose record is not there yet"
#: What names each store and then what is in it, or was given the store by name
BY_STORE = ("store ls", "store info", "snapshot --store team", "store export")
#: What goes by the pins it has, and does not say that a record which cannot be read may be of a newer snapshot
LESS_IS_SAID = {
    "records cut short": ("add acme/lone", "lock inputs", "run"),
}


@pytest.fixture(scope="module")
def with_it_there():
    """What each command says and changes while both stores are there: filled by the first test that asks."""
    return {}


@pytest.mark.parametrize("state", STATES)
def test_it_is_named_and_loses_nothing(computer, with_it_there, state):
    if state in MODES and (sys.platform == "win32" or os.geteuid() == 0):
        pytest.skip("a folder's mode stops nobody here")
    if not with_it_there:
        for line in LINES:
            with_it_there[line] = computer.run(line)
            computer.put_back()
    pins, wrong = computer.pins(), []
    for number, line in enumerate(LINES):
        # The first state with every command. Of the others a command is to take the four like it alike, and the slow ones take seconds: a share each
        if (state in AWAY[1:] or line.args.startswith(SLOW) and state != AWAY[0]) and number % 4 != (list(STATES).index(state) - 1) % 4 and not EVERY:
            continue
        if not any(path.startswith(str(computer.team)) for path in with_it_there[line].opened):
            continue  # it has nothing to do with this store
        STATES[state](computer)
        left = computer.look()
        ended = computer.run(line)
        said = f"chartbook {line.args}, in {line.where}"
        if ended.crash:
            wrong.append(f"{said}: {ended.crash}")
        elif state == NOT_KNOWN or line.args in LESS_IS_SAID.get(state, ()):
            pass
        elif line.args.startswith(BY_STORE) and "team" in ended.said:
            pass
        elif without_times(ended.said) != without_times(with_it_there[line].said) and not any(
            "team" in one for one in set(without_times(ended.said).splitlines()) - set(without_times(with_it_there[line].said).splitlines())
        ):
            wrong.append(f"{said}: exit {ended.code}, says something else than with the store there, and not which store: {ended.said[-500:]!r}")
        now = computer.look()
        store = [path for path in now.keys() | left.keys() if path.startswith(str(computer.team)) and path not in (now if state not in AWAY else {})]
        if state in AWAY and {path: now.get(path) for path in store} != {path: left.get(path) for path in store}:
            wrong.append(f"{said}: changed the store's place: {computer.changed(since=left)[:5]}")
        lost = [
            path for path in left.keys() - now.keys()
            if "/snapshots/" in path.replace(os.sep, "/") and path.startswith((str(computer.team), str(computer.default)))
        ]
        if lost and (ended.code or state in AWAY):
            wrong.append(f"{said}: exit {ended.code}, and these are gone: {sorted(lost)[:3]}")
        moved = [f"{one} from {pins[one]} to {to}" for one, to in computer.pins().items() if pins.get(one) and (not to or to < pins[one])]
        if moved:
            wrong.append(f"{said}: moved the pin of {moved} back")
        computer.put_back()
    assert not wrong, "\n".join([f"{len(wrong)} of them:", *wrong])


@pytest.mark.parametrize("state", AWAY)
@pytest.mark.parametrize("args", ["restore", "run"])
def test_what_is_kept_is_not_made_again_nor_given_older(computer, state, args):
    """An output that took days, and is not on disk: what the store that is away has of it may be the newest, and is not to be made again in silence."""
    (computer.up / "_data" / "costly.csv").unlink()
    STATES[state](computer)
    ended = computer.run(Line(args, where="up"))
    assert not ended.crash and "team" in ended.said, f"exit {ended.code}: {ended.crash}{ended.said}"
    assert args == "restore" or (ended.code and not (computer.up / "_data" / "costly.csv").exists()), ended.said


@pytest.mark.parametrize("state", [*AWAY, "not to be read", "a closed folder"])
@pytest.mark.parametrize("args", ["restore", "run"])
def test_what_only_the_store_away_has_is_not_made_again_nor_said_to_be_in_none(computer, state, args):
    """With the store's own folder closed, a run made the costly output again, and a restore said that no snapshot holds it."""
    if state in MODES and (sys.platform == "win32" or os.geteuid() == 0):
        pytest.skip("a folder's mode stops nobody here")
    (computer.up / "_data" / "costly.csv").unlink()
    for record in computer.default.glob("*/*/*/_chartbook/snapshot.json"):
        if "up" in record.relative_to(computer.default).parts[1]:
            remove_tree(record.parent.parent)
    STATES[state](computer)
    ended = computer.run(Line(args, where="up"))
    assert not ended.crash and ended.code == 1, ended.crash + ended.said
    assert "cannot be told while the store 'team'" in ended.said and "no snapshot of this pipeline holds it" not in ended.said, ended.said
    assert not (computer.up / "_data" / "costly.csv").exists()


@pytest.mark.parametrize("args, said", [
    ("store export acme/up --latest --to {here}/sent", "may have others in default, which could not be read"),
    ("catalog disable acme/lone", ""),
])
def test_what_the_first_store_has_is_not_passed_over_while_its_folder_is_missing(computer, args, said):
    """The older snapshot in the other store was exported as the latest, and of a pipeline in the first store alone it was said that no store has it."""
    remove_tree(computer.default)
    ended = computer.run(Line(args))
    assert not ended.crash and said in ended.said and "no store of the catalog has a pipeline" not in ended.said, ended.crash + ended.said
    assert not (computer.here / "sent").exists()
