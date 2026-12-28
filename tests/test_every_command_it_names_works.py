"""Every ``chartbook`` command that a message tells a person to type works where they stand (about 20 past bugs).

Every command is typed in each of a few states that make it say what to do: nothing built, no lockfile, a store away, a store of ChartBook
0.5. One that takes ``--project-dir`` is typed from another folder with it, which is where a message that forgets the folder shows. Then
each command that the message names:

- exists, with the words and options it is named with;
- says the folder, if it works on a project and the message was given for one in another folder;
- says the store, if it works on one and there are several: one that takes no folder is typed as it is named, and is not answered with
  "Select a store", with itself, or with itself and more words;
- is not the command that was just refused.

And no line of what a command says has a word of the program's own in it: ``None``, ``,,``, ``.;``, a ``{name}`` not filled in.

Name a command in a message with ``missing.command_in`` or ``run.in_its_folder(folder)`` after it. A place said in words will do too:
"in a clone of it", "in FOLDER".
"""

from __future__ import annotations

import re
import shlex

import click
import pytest

from chartbook.cli import main
from tests.every_command import LINES, Computer, Line
from tests.fixtures import remove_tree
from tests.links_of_a_site import A_PROGRAMS


def _nothing_built(computer: Computer) -> None:
    remove_tree(computer.study / "_output")
    remove_tree(computer.up / "_data")


def _no_lockfile(computer: Computer) -> None:
    (computer.study / "chartbook.lock").unlink()


def _edited(computer: Computer) -> None:
    for file in (computer.study / "build.py", computer.up / "build.py", computer.lone / "README.md"):
        file.write_text(file.read_text(encoding="utf-8") + "\n# Edited\n", encoding="utf-8", newline="\n")


def _store_away(computer: Computer) -> None:
    remove_tree(computer.team)


def _no_catalog(computer: Computer) -> None:
    (computer.user / ".chartbook" / "catalog.toml").unlink()


def _older_store(computer: Computer) -> None:
    from tests.store_of_0_5 import laid_out_as_0_5

    for held in (computer.team / "_chartbook").iterdir():
        if held.is_dir() and held.name not in ("roots", "origins", "tmp", "unowned"):  # 0.5 kept no more than these
            remove_tree(held)
        elif held.is_file():
            held.chmod(0o600)
            held.unlink()
    laid_out_as_0_5(computer.team)


def _by_its_folder(computer: Computer) -> None:
    """``acme/up`` is named by its folder now, and the pins are of the store's."""
    manifest = computer.study / "chartbook.toml"
    text = manifest.read_text(encoding="utf-8")
    assert '"acme/up" = {}' in text
    manifest.write_text(text.replace('"acme/up" = {}', '"acme/up" = { path = "../up" }'), encoding="utf-8", newline="\n")


def _another_dependency(computer: Computer) -> None:
    manifest = computer.study / "chartbook.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text.replace('"acme/up" = {}', '"acme/up" = {}\n"acme/lone" = {}'), encoding="utf-8", newline="\n")


def _not_trusted(computer: Computer) -> None:
    (computer.user / ".chartbook" / "trust.toml").unlink()


STATES = {
    "nothing built": _nothing_built,
    "no lockfile": _no_lockfile,
    "edited": _edited,
    "a store away": _store_away,
    "no catalog": _no_catalog,
    "a store of ChartBook 0.5": _older_store,
    "not trusted": _not_trusted,
    "named by its folder": _by_its_folder,
    "another dependency": _another_dependency,
}
#: They ask, or make a site: other checks have them
LEFT_OUT = ("init", "catalog build", "docs build")
#: And in what is said at a terminal: a Python object, two full stops, a name in braces
ODD = re.compile(A_PROGRAMS.pattern + r"|\bnan\b|(?<![.\w/\\])\.\.(?![./\w\\])|\{[a-z_]+\}| [,;](?=\s)|<[\w.]+ object at|(?:Windows|Posix)Path\(")
#: They ask, open a browser or an installer
NOT_TYPED = ("chartbook upgrade", "chartbook config", "chartbook init", "chartbook store gc", "chartbook catalog")
#: A command in backquotes, or alone on its line up to two spaces
NAMED = re.compile(r"`+(chartbook [^`]+)`+|^[ \t>$]*(chartbook [a-z][^\n]*?)(?=  |[.,;:]?$)", re.M)
#: A word that stands for one of the person's: NAME, <folder>, …
STANDS_FOR = re.compile(r"(?:^|[\s:/])(?:[A-Z][A-Z_]+\b|<[^>]*>|…|\.\.\.|\{[^}]*\}|\[)")
#: Around a command, what says the place in words
PLACE = re.compile(
    r"\bclone\b|\bin (?:its|that|their|the pipeline's|the) (?:folder|repository)|\bin (?:[A-Z]:|/)\S+|\bThen here again:|\b(?:A|In a) pipeline that depends on (?:this one|it)\b"
)
#: What tells what a command does, where nobody is asked to type it
TOLD_ABOUT = ("`chartbook run` refuses to run",)
#: What is said of a command that is typed on another machine, with a folder that is there
ELSEWHERE = "To take it in, where it arrives:"


def named(said: str) -> list[tuple[str, str]]:
    """Each command that a message names, once, with the text around it."""
    found = {}
    for match in NAMED.finditer(said):
        if any(said.startswith(about, match.start()) for about in TOLD_ABOUT) or said[: match.start()].rstrip().endswith(ELSEWHERE):
            continue
        typed = re.split(r"\s(?:&&|\||;|#|>)\s", re.sub(r"\s+", " ", match[1] or match[2]).strip())[0]
        found.setdefault(typed, said[max(0, match.start() - 120): match.end() + 160])
    return list(found.items())


def _command(words: list[str]):
    """The command that *words* name, and the words after its name."""
    command, rest = main, list(words)
    while isinstance(command, click.Group) and rest and rest[0] in command.commands:
        command = command.commands[rest.pop(0)]
    return command, rest


def _in_another_folder(line: Line) -> Line:
    """*line* with ``--project-dir``, typed from the folder ``out``, if it takes one."""
    command, _ = _command(line.args.split())
    if any("--project-dir" in option.opts for option in command.params):
        return line._replace(args=f"{line.args} --project-dir ../{line.where}", where="out")
    return line


def _wrong_as_named(typed: str, around: str, elsewhere: bool) -> str:
    """What is wrong with a command as it is named, without running it."""
    try:
        words = shlex.split(typed)[1:]
    except ValueError:
        return "is not quoted so that a shell takes it"
    if STANDS_FOR.search(typed[len("chartbook"):]):
        return ""
    command, rest = _command(words)
    if isinstance(command, click.Group) and rest and not rest[0].startswith("-"):
        return f"names no command {rest[0]!r}"
    if rest:  # a bare name is a name; with a word after it, it is to be typed
        try:
            command.make_context(command.name, list(rest), resilient_parsing=False)
        except click.exceptions.Exit:
            return ""  # --help
        except click.UsageError as error:
            return f"is not taken: {error.format_message()}"
    if elsewhere and any("--project-dir" in option.opts for option in command.params) and "--project-dir" not in rest and not PLACE.search(around):
        return "does not say the folder: it was asked about a project in another folder"
    return ""


def _refused_for_a_word(computer: Computer, line: Line, typed: str) -> str:
    """What is wrong with a command that works on no project, once it is typed there."""
    words = shlex.split(typed)[1:]
    command, rest = _command(words)
    if isinstance(command, click.Group) or STANDS_FOR.search(typed) or any("--project-dir" in option.opts for option in command.params):
        return ""
    if not rest and any(option.required for option in command.params) or typed.startswith(NOT_TYPED):
        return ""
    ended = computer.run(Line(shlex.join(words), where=line.where))
    if ended.crash:
        return f"ends in a traceback: {ended.crash}"
    if ended.code and ("Select a store" in ended.said or any(f"{other} ".startswith(typed + " ") for other, _ in named(ended.said))):
        return f"is refused for a word that it could have been named with: {ended.said.strip()[-400:]}"
    return ""


@pytest.mark.parametrize("state", STATES)
def test_what_a_message_says_to_type_is_right(computer, state):
    wrong, tried = {}, set()
    for line in LINES:
        if line.args.startswith(LEFT_OUT):
            continue
        line = _in_another_folder(line)
        STATES[state](computer)
        ended = computer.run(line)
        odd = [said_line for said_line in ended.said.splitlines() if ODD.search(said_line)]
        if odd:
            wrong.setdefault((odd[0].strip()[:300], "is no sentence a person wrote"), (line, ended.said))
        commands = [] if ended.said.startswith("Usage:") else named(ended.said)
        for typed, around in commands:
            problem = _wrong_as_named(typed, around, line.where == "out")
            if not problem and ended.code and shlex.split(typed)[1:] == line.args.split():
                problem = "is the command that was just refused"
            if not problem and typed not in tried:
                tried.add(typed)
                problem = _refused_for_a_word(computer, line, typed)
            if problem:
                wrong.setdefault((typed, problem), (line, ended.said))
        if state == "a store of ChartBook 0.5":
            remove_tree(computer.team)
        computer.put_back()
    assert not wrong, "\n\n".join(
        f"`{typed}` {problem}. It is named by `chartbook {line.args}`, which says:\n{said.strip()[-1200:]}" for (typed, problem), (line, said) in wrong.items()
    )
