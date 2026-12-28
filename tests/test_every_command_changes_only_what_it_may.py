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
            changed = computer.changed()
            if ended.crash:
                wrong.append(f"chartbook {args}, in {line.where}: {ended.crash}")
            elif ended.code and changed and args not in WRITTEN_ALL_THE_SAME:
                wrong.append(f"chartbook {args}, in {line.where}: exit {ended.code}, and changed {changed[:5]}: {ended.said[-200:]!r}")
            if changed or ended.wrote:
                computer.put_back()
    assert asked > 300
    assert not wrong, "\n".join([f"{len(wrong)} of {asked}:", *wrong])
