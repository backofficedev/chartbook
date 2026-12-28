"""Every command that writes is stopped at its writes: by Ctrl-C, by a disk with no room left, and by a kill (24 past bugs).

Whatever stopped it, each file of a person's is whole, as it was or as it was to be; each snapshot that has a record has all its files; and
the same command, typed again, ends as if nothing had happened. After Ctrl-C and on a full disk nothing is left lying about, and there is no traceback.

A kill runs no line of Python after it, so none is made here: at a write the disk is as a kill would leave it, and a copy is taken of what
differs, with the file that is opened there and still empty. The command goes on, and each copy is then put in place and lived with.

Some of the writes of each command are tried, evenly. ``CHARTBOOK_EVERY_WRITE=1`` tries every one, which takes minutes.
"""

from __future__ import annotations

import contextlib
import os
import re

import pytest

from tests.every_command import OF_THE_MOMENT, WRITES, Computer, Line, a_process_that_is_gone, ctrl_c, full_disk, sampled

#: Those that take seconds, at fewer of their writes
SLOW = ("catalog build", "snapshot", "run", "init", "docs build")
#: A site and what is staged for one: written anew by each build, from nothing
WRITTEN_ANEW = ("study/docs/", "study/_docs", "study/_output/", "home/user/.chartbook/site/", "home/user/.chartbook/_docs", "out/")
#: What a store's writer keeps beside it, which `store gc` clears once it is old: another writer may be at work there
AT_WORK = "/_chartbook/tmp/"
#: Those that do not finish when they are typed again, and say what does
FINISHED_BY = {"add acme/lone": ("`chartbook lock inputs`", Line("lock inputs")), "init": ("is there already", None)}
#: A word for a person who looks in a store, and the links, whose empty file is one with no links yet
SAYS_NOTHING = ("/_chartbook/INCREMENT.txt", "chartbook.links.toml")
LEFT_LYING = re.compile(r"\.tmp$|\.upgrade$|\.partial$|\.pending$|\.[0-9a-f]{12,32}$")


def _cut_short(computer: Computer, finished: dict) -> list[str]:
    """The files, of any kind, that hold the beginning of what the finished command leaves in them: a file of data or a picture says nothing itself."""
    wrong = []
    for plain, names in computer.changed_files().items():
        for name in names:
            file = computer.here / name
            if plain not in finished or name.startswith(WRITTEN_ANEW) or LEFT_LYING.search(name) or not file.is_file() or name.endswith(SAYS_NOTHING):
                continue
            now = file.read_bytes()
            if len(now) < len(finished[plain]) and finished[plain].startswith(now):
                wrong.append(f"{name} is cut short: {len(now)} bytes of {len(finished[plain])}")
    return wrong


def _wrong_now(computer: Computer, killed: bool, finished: dict) -> list[str]:
    """What must not be, whatever a command was stopped at."""
    wrong = _cut_short(computer, finished)
    wrong += [one for one in computer.not_whole() if not one.startswith(WRITTEN_ANEW) and not LEFT_LYING.search(one.split(" is cut")[0])]
    try:
        computer.snapshots()
    except AssertionError as error:
        wrong.append(str(error).splitlines()[0])
    if not killed:
        wrong += [f"{name} is left lying" for name in computer.changed() if LEFT_LYING.search(name) and AT_WORK not in name and not name.startswith(WRITTEN_ANEW)]
    return wrong


def _again(computer: Computer, line: Line, whole: set, code: int, killed: bool) -> list[str]:
    """What is wrong once *line* is typed again: it ends as it does the first time, or says that there is nothing left to do."""
    ended = computer.run(line)
    if ended.crash:
        return [f"typed again: {ended.crash}"]
    words, finish = FINISHED_BY.get(line.args) or ("export into another folder" if killed else "", None)
    if ended.code != code and words and words in ended.said:
        if finish is None:
            return []
        ended = computer.run(finish)
    now = {plain for plain, names in computer.changed_files().items() if not (killed and all(LEFT_LYING.search(name) for name in names))}
    if line.args.startswith("store move"):
        # What is still in the folder of a snapshot that was moved, which its CLEARED.txt says, goes with the next `store gc`
        passed = tuple(
            OF_THE_MOMENT.sub("*", note.parent.parent.relative_to(computer.here).as_posix())
            for note in computer.default.glob("snapshots/*/*/_chartbook/CLEARED.txt")
        )
        whole, now = ({name for name in names if not name.startswith(passed)} for names in (whole, now))
    if ended.code != code and now != whole:
        return [f"typed again: exit {ended.code}: {ended.said[-300:]!r}"]
    wrong = _wrong_now(computer, killed, {})
    if now != whole:
        wrong.append(f"typed again, it leaves out {sorted(whole - now)[:4]}, and leaves {sorted(now - whole)[:4]}")
    return wrong


def _of_each_kind(wrote: list[str], few: int) -> list[int]:
    """The numbers of *few* writes, of as many kinds as there are: by what is done, in which folder, to a file named how. A hundred copies are of one."""
    kinds: dict = {}
    for number, one in enumerate(wrote, 1):
        what, _, path = OF_THE_MOMENT.sub("*", one).partition(" ")
        folder, _, name = path.rpartition("/")
        kinds.setdefault((what, folder, name[name.find("*"):] if "*" in name else ""), number)
    if len(kinds) <= few or os.environ.get("CHARTBOOK_EVERY_WRITE"):
        return sampled(len(wrote), few)
    firsts = sorted(kinds.values())
    return [firsts[number - 1] for number in sampled(len(firsts), few)]


@pytest.mark.parametrize("line", WRITES, ids=lambda line: f"{line.args.split(' --to')[0]}, in {line.where}")
def test_what_is_left_is_whole_and_the_same_command_finishes(computer, monkeypatch, line):
    first = computer.run(line)
    assert not first.crash and first.code == line.code, first.crash or first.said
    whole = set(computer.changed_files())
    finished = {
        plain: (computer.here / names[0]).read_bytes()
        for plain, names in computer.changed_files().items() if len(names) == 1 and (computer.here / names[0]).is_file()
    }
    computer.put_back()
    few = 2 if line.args.startswith("catalog build") else 3 if line.args.startswith(SLOW) else 6
    writes = _of_each_kind(first.wrote, few)
    wrong, moments = [], {}

    def look(number, event, path):
        if number in writes:
            found = computer.difference()
            if event == "open":
                found[path] = ("file", b"", 0o644, 0)
            moments[number, f"{event} {path[len(str(computer.here)) + 1:]}"] = found

    with monkeypatch.context() as patch:
        patch.setattr(os, "getpid", a_process_that_is_gone)  # as it is when the command is typed again
        computer.run(line, act=look)
    computer.put_back()
    for (number, where), found in moments.items():
        computer.make_differ(found)
        said = _wrong_now(computer, True, finished) + _again(computer, line, whole, line.code, killed=True)
        wrong += [f"killed at write {number} ({where}): {one}" for one in said]
        computer.put_back()

    for why in ("Ctrl-C", "full disk"):
        for number in writes[:: 1 if few > 3 else 2]:
            with contextlib.nullcontext(ctrl_c(number)) if why == "Ctrl-C" else full_disk(number, computer.here) as act:
                ended = computer.run(line, act=act)
            where = ended.wrote[number - 1] if len(ended.wrote) >= number else "?"
            if where.startswith("os.remove") and LEFT_LYING.search(where):  # stopped as it cleared up after itself: this one does stay
                (computer.here / where.split(" ", 1)[1]).unlink(missing_ok=True)
            said = [ended.crash] if ended.crash else []
            if why == "full disk" and ended.code and "space" not in ended.said and "is full" not in ended.said:
                said.append(f"exit {ended.code}, and does not say that the disk is full: {ended.said[-300:]!r}")
            if not ended.code and whole - set(computer.changed_files()):
                said.append(f"exit 0, and left out {sorted(whole - set(computer.changed_files()))[:4]}: {ended.said[-300:]!r}")
            said += _wrong_now(computer, False, finished) + _again(computer, line, whole, line.code, killed=False)
            wrong += [f"{why} at write {number} ({where}): {one}" for one in said]
            computer.put_back()
    assert not wrong, "\n".join([f"chartbook {line.args}: {len(wrong)} of them:", *wrong])
