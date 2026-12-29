"""A command that reads, checks, says what it would do or is refused writes nothing; one run again with nothing changed writes nothing.

17 past bugs were a command that wrote before it refused: a store's folder made at a wrong path, an entry left in ``chartbook.toml``, a
catalog made by a read. Five were a second run that wrote again. What is counted is the write itself, and not only what it left, so that a file
written again with the same bytes is found too.

The commands, and what each may change, are :data:`tests.every_command.COMMANDS`.
"""

from __future__ import annotations

import click
import sys

import pytest

from chartbook.cli import main
from tests.every_command import COMMANDS, LINES, WRITES, Line, commands

#: Those that have something to write each time, with why
NEW_EACH_TIME = {
    "review add": "is another review",
    "docs build": "writes the site again",
    "catalog build": "writes the pages that say when it was built",
    "publish": "is staged again from nothing",
    "init": "asks what to call another project",
}


def _command(line: Line) -> str:
    """Which of :data:`COMMANDS` *line* is of."""
    return next(name for name, lines in COMMANDS.items() if line in lines)


def test_every_command_has_a_line():
    every = set(commands())
    assert not every - set(COMMANDS), "Give each of these a line in COMMANDS of tests/every_command.py, with what it may change"
    assert not set(COMMANDS) - every, "COMMANDS names a command that is no longer there"
    assert not set(NEW_EACH_TIME) - every


#: Those that look above the folder that --project-dir names, as their --help says
LOOKS_ABOVE = {"path"}


def test_a_folder_that_is_named_is_that_folder_and_no_other(computer):
    """Found by a review: `chartbook claims write claim/x --set v=1 --project-dir FOLDER`, of a folder inside a project, wrote that project's file."""
    inside = next(folder.name for folder in sorted(computer.study.iterdir()) if folder.is_dir() and not folder.name.startswith("."))
    wrong, tried = [], 0
    for line in LINES:
        name = _command(line)
        command = main
        for word in name.split():
            command = command.commands[word]
        if name in LOOKS_ABOVE or line.args == "lock" or not any(parameter.name == "project_dir" for parameter in command.params):
            continue
        tried += 1
        ended = computer.run(line._replace(args=f"{line.args} --project-dir {{here}}/study/{inside}"))
        if ended.crash or not ended.code or "No chartbook.toml in " not in ended.said:
            wrong.append(f"chartbook {line.args} --project-dir FOLDER: exit {ended.code}, {ended.crash or ended.said[-300:]}")
        if computer.changed():
            wrong.append(f"chartbook {line.args} --project-dir FOLDER: changed {computer.changed()[:5]}")
        computer.put_back()
    assert not wrong, "\n".join(wrong)
    assert tried > 30


def test_each_changes_only_what_it_may(computer):
    wrong = []
    for line in LINES:
        ended = computer.run(line)
        said = f"chartbook {line.args}, in {line.where}"
        if ended.crash or ended.code != line.code:
            wrong.append(f"{said}: exit {ended.code}, {ended.crash or ended.said[-400:]}")
        more = [name for name in computer.changed() if computer.place(name) not in line.changes.split()]
        if more:
            wrong.append(f"{said}: changed {more[:5]}, and may change {line.changes or 'nothing'}")
        if not line.changes and ended.wrote_outside_the_cache:
            wrong.append(f"{said}: only reads, and wrote: {ended.wrote_outside_the_cache[:5]}")
        shown = [name for name in computer.opened_to_others() if sys.platform != "win32"]
        if shown:
            wrong.append(f"{said}: wrote these again, and others may read them now: {shown}")
        computer.put_back()
    assert not wrong, "\n".join(wrong)


def test_one_that_is_run_again_writes_nothing(computer):
    """And has something to write the first time, or this asks nothing."""
    wrong, idle = [], []
    for line in WRITES:
        first = computer.run(line)
        if not first.wrote and line.args != "lock inputs":  # all is pinned; `--update` and `add` have something to write
            idle.append(line.args)
        if _command(line) not in NEW_EACH_TIME:
            after = computer.look()
            again = computer.run(line).wrote_outside_the_cache or [
                name for name in computer.changed(since=after) if _command(line) != "run" or "/_" not in name  # a build writes its files again
            ]
            if again:
                wrong.append(f"chartbook {line.args}, in {line.where}: wrote {len(again)} times the second time: {again[:5]}")
        computer.put_back()
    assert not wrong, "\n".join(wrong)
    assert not idle, f"these have nothing to write on this computer, so they are not checked: {idle}"


# --- Refused -----------------------------------------------------------------------


#: What a command writes and then ends with 1, by design
WRITTEN_ALL_THE_SAME = {"add no/such": "a dependency that no store has may be one yet to be built, and the command says how to take it out"}


def _mistyped(line: Line):
    """*line* with a word that is nothing in the place of each it gives, and with each option of the command given one."""
    words, command, path = line.args.split(), main, 0
    while isinstance(command, click.Group) and path < len(words) and words[path] in command.commands:
        command, path = command.commands[words[path]], path + 1
    for at in range(path, len(words)):
        if not words[at].startswith("-"):
            for nonsense in ("no/such", "no/such:thing/x", "{here}/study/README.md/x"):
                yield " ".join([*words[:at], nonsense, *words[at + 1:]])
    for option in command.params:
        if isinstance(option, click.Option) and not option.is_flag and option.opts[0] not in words:
            for nonsense in ("no/such", "{here}/study/README.md/x"):
                yield " ".join([*words, option.opts[0], nonsense])
    yield f"{line.args} --no-such-option"


def test_one_that_is_refused_changes_nothing(computer):
    wrong = []
    asked = 0
    for line in LINES:
        for args in _mistyped(line):
            ended = computer.run(line._replace(args=args))
            asked += 1
            changed = computer.changed() if ended.wrote else []
            if ended.crash:
                wrong.append(f"chartbook {args}, in {line.where}: {ended.crash}")
            elif ended.code and changed and args not in WRITTEN_ALL_THE_SAME:
                wrong.append(f"chartbook {args}, in {line.where}: exit {ended.code}, and changed {changed[:5]}: {ended.said[-200:]!r}")
            if changed or ended.wrote:
                computer.put_back()
        if changed := computer.changed():  # by a program that one of them started, whose writes are not seen
            wrong.append(f"chartbook {line.args} with a slip, in {line.where}: changed {changed[:5]}")
            computer.put_back()
    assert asked > 300
    assert not wrong, "\n".join([f"{len(wrong)} of {asked}:", *wrong])


def _nearly(line: Line):
    """*line* with a pipeline's ID as a slip writes it: its name alone, in capitals, with a letter too many or its last left out."""
    for one in [word for word in line.args.split() if word.startswith("acme/")]:
        whole, colon, asset = one.partition(":")
        for slip in (whole.partition("/")[2], whole.upper(), f"{whole}s", whole[:-1]):
            yield line.args.replace(one, slip + colon + asset, 1)


def test_an_id_that_is_nearly_one_is_not_written(computer):
    """It is taken for the one that is meant, or changes nothing, or is said to be in no store: else a file names a pipeline that is not there, in silence."""
    def written() -> dict:
        return {name: (computer.here / name).read_bytes() for name in computer.changed() if name.endswith(".toml") and (computer.here / name).is_file()}

    wrong = []
    for line in WRITES:
        if "acme/" not in line.args:
            continue
        computer.run(line)
        meant = written()
        computer.put_back()
        for args in _nearly(line):
            ended = computer.run(line._replace(args=args))
            said = not ended.code and (written() == meant or "no store" in ended.said.lower())
            if ended.crash or (computer.changed() and not said):
                wrong.append(f"chartbook {args}, in {line.where}: exit {ended.code}, and changed {computer.changed()[:5]}: {ended.crash or ended.said[-300:]!r}")
            computer.put_back()
    assert not wrong, "\n".join(wrong)


def test_the_computer_is_put_back_with_what_git_had_staged(computer):
    """After a test that committed, the next one began with that commit's files staged: "changes that are not committed", on Linux alone, where the tests are dealt out otherwise."""
    import subprocess

    for name in ("state.txt", "new.txt"):
        (computer.up / name).write_text("9\n", encoding="utf-8")
    computer.git(computer.up, "add", "-A")
    computer.git(computer.up, "commit", "-q", "-m", "one more")
    computer.put_back()
    left = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=computer.up, capture_output=True, text=True, check=True).stdout
    assert left == ""


def test_a_run_of_the_tests_that_goes_past_midnight_finds_the_same(computer, monkeypatch):
    """A store's note says the day it was last used, and is written again on the first use of another day: by a command that only reads, too.

    The checks above failed in a run that went past midnight, and so did those that compare what a command says on two computers made on two
    days. The day is held for the whole run (``_the_day_does_not_turn`` of tests/conftest.py); here the clock says tomorrow halfway.
    """
    import datetime

    real = datetime.date

    class Tomorrow(datetime.date):
        @classmethod
        def today(cls):
            return real.today() + datetime.timedelta(days=1)

    reads = Line("path acme/up:dataframe/returns")
    assert reads in LINES
    monkeypatch.setattr(datetime, "date", Tomorrow)
    ended = computer.run(reads)
    monkeypatch.undo()
    assert not ended.crash and ended.code == 0, ended.crash or ended.said
    assert not ended.wrote_outside_the_cache and not computer.changed(), "a command that only reads wrote, for the day is another"
