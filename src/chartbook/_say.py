"""How a command talks to the person who typed it: one look for all of them.

The rules are in ``docs_src/contributing.md``, "What a command prints". What
they ask for is made here, so that a new command has it by using these:

- :func:`error`, :func:`warning` and :func:`note`, on standard error: one
  sentence, and what to do about it on the lines after it;
- :func:`good` and :func:`bad`, the word an outcome begins with;
- :func:`to_type`, commands to copy, each alone on its line;
- :func:`rows`, a list whose columns line up;
- :func:`count`, :func:`when`, :func:`size`, :func:`short` and
  :func:`near`: a number of things, a time, a size, a hash and a path, each
  written the same way everywhere.

Colour is the terminal's alone: ``click.echo`` takes it out of a file or a
pipe, and ``NO_COLOR`` or ``TERM=dumb`` of everything (``cli._Main``).
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path
from typing import Iterable, Optional, Union

import click

#: Longer lines than this are hard to read, however wide the terminal is
WIDEST = 100


# --- The text itself ---------------------------------------------------------


def printable(text) -> str:
    """Text that somebody else wrote, as it may be printed on one line: a control character (a line break, an escape) is a ``?``."""
    return "".join("?" if ord(c) < 32 or 127 <= ord(c) < 160 else c for c in str(text))


def plain(text) -> str:
    """:func:`printable` for text of several lines: its line ends and tabs stay."""
    lines = str(text).replace("\r\n", "\n").split("\n")
    return "\n".join("\t".join(printable(part) for part in line.split("\t")) for line in lines)


#: The end of a sentence: not that of `e.g.`, nor a dot inside a name (`chartbook.toml`), and what follows begins a new one
_SENTENCE = re.compile(r"(?<![ (][a-z])(?<!e\.g)(?<!i\.e)(?<!etc)(?<!\bvs)([.!?])\s+(?=[A-Z`\[(\"'])")


#: What a message ends in where that is a command to type: after a colon, or after `Run`
_TO_TYPE = re.compile(r"(?P<lead>:|(?:(?<=^)|(?<=[.!?\n] )|(?<=\n))Run) `(?P<command>(?:chartbook|git|uv|pip|pipx) [^`\n]+)`\.?$")


def in_parts(said: str) -> str:
    """A message as it is read: what is wrong in one sentence, below it what to do, and a command it ends in alone on its line.

    What is in backticks, quotes or brackets is never parted, and a message
    that has lines of its own keeps them.
    """
    first, new_line, rest = said.partition("\n")
    for end in _SENTENCE.finditer(first):
        before = first[: end.end(1)]
        if before.count("`") % 2 or before.count('"') % 2 or before.count("(") != before.count(")"):
            continue
        said = before + "\n" + first[end.end():] + new_line + rest
        break
    typed = _TO_TYPE.search(said)
    if typed:
        lead = "Run:" if typed["lead"] == "Run" else ":"
        said = said[: typed.start()] + lead + "\n  " + typed["command"]
    return said


def ended(said: str) -> str:
    """A message with the full stop of its last sentence; one that ends in a command to type has none, since it would be pasted with it."""
    last = said.rsplit("\n", 1)[-1]
    return said if last[:2] == "  " or last[-1:] in tuple(".?!:") else f"{said}."


def columns(err: bool = False, widest: int = WIDEST) -> Optional[int]:
    """How wide a line may be at this terminal; None where the text goes to a file, a pipe or a test, and is not folded."""
    stream = sys.stderr if err else sys.stdout
    try:
        if stream is None or not stream.isatty():
            return None
    except (AttributeError, OSError, ValueError):
        return None
    import shutil

    return max(40, min(widest, shutil.get_terminal_size().columns))


def folded(text: str, wide: Optional[int], first: int = 0) -> str:
    """Prose folded between words to *wide* columns; a command in backticks is never broken, and a line that begins with a space is left as it is.

    :param first: How many columns of the first line are taken already.
    """
    if wide is None:
        return text
    import textwrap

    done = []
    for number, line in enumerate(text.split("\n")):
        taken = first if number == 0 else 0
        # A path cannot be made to fit, and what is around it reads no better broken: the terminal wraps it
        too_long = sum(max(len(word) - 30, 0) for word in line.split(" "))
        if len(line) + taken - too_long <= wide or line[:1] == " ":
            done.append(line)
            continue
        whole = re.sub(r"`[^`]*`", lambda one: one.group().replace(" ", "\0"), line)
        parts = textwrap.wrap(whole, wide, initial_indent=" " * taken, break_long_words=False, break_on_hyphens=False)
        parts[0] = parts[0][taken:]
        done.extend(part.replace("\0", " ") for part in parts)
    return "\n".join(done)


# --- What is said on standard error --------------------------------------------


#: The folders a path is written from, and how: this one, by the name it was come to and by its real one (on Windows a
#: person stands in the link they came through), then the person's home
_HERE_AND_HOME = (
    (lambda: os.getcwd(), ""), (lambda: os.path.realpath(os.getcwd()), ""), (lambda: Path.home(), "~" + os.sep), (lambda: os.path.realpath(Path.home()), "~" + os.sep),
)


def _bases() -> list:
    """The folders of :data:`_HERE_AND_HOME`, in the order they are tried: this one first, but not where the home folder is it or is in it, or what is in ``~/.chartbook`` would read as if it were in this folder's."""
    here, home = [], []
    for base, begins in _HERE_AND_HOME:
        try:
            (home if begins else here).append((os.fspath(base()), begins))
        except (OSError, RuntimeError):  # a folder that is gone, or no home
            continue
    around = any((Path(own) == Path(one) or Path(one) in Path(own).parents) for own, _ in home for one, _ in here)
    return home + here if around else here + home


def paths_near(said: str) -> str:
    """A message with its paths as :func:`near` writes them; one inside backticks, or on a line to copy, is left as it is typed."""
    folders = []
    for folder, begins in _bases():
        if len(Path(folder).parts) > 1:
            folders.append((re.compile(r"(?<![\w.~/\\:-])" + re.escape(folder + os.sep) + r"(?=[\w.~])"), begins.replace("\\", r"\\")))
    lines = []
    for line in said.split("\n"):
        if line[:2] != "  ":
            parts = line.split("`")
            for folder, begins in folders:
                parts[::2] = [folder.sub(begins, part) for part in parts[::2]]
            line = "`".join(parts)
        lines.append(line)
    return "\n".join(lines)


def _begun(word: str, colour: str, said: str) -> None:
    said = paths_near(said)
    said = folded(said, columns(err=True), first=len(word) + 2)
    click.echo(click.style(f"{word}: ", fg=colour, bold=True) + said, err=True)


def error(said: str) -> None:
    """What stopped the command. ``--json`` reads it here: its first line is the ``message``, and what is said after it the ``hint``."""
    first, new_line, rest = in_parts(said.rstrip()).partition("\n")
    if first[-1:].isalnum() or first[-1:] in "'\")`" and first:
        if not re.search(r"[/\\]", first.split()[-1]):  # a path is copied, and a full stop with it
            first += "."
    _begun("Error", "red", first + new_line + rest)


#: The warnings that the command which started this one had said, each by :func:`_known_by`: a build script's `chartbook docs build` does not say them again
WARNED_ENV_VAR = "CHARTBOOK_WARNED"


def _known_by(said: str) -> str:
    return hashlib.sha256(said.encode("utf-8", "replace")).hexdigest()[:16]


def warned() -> set:
    """The warnings said in this command and, for a build's own commands, in the one that runs the build. Kept in the command's context: a build called from Python has none."""
    context = click.get_current_context(silent=True)
    return set() if context is None else context.find_root().meta.setdefault("chartbook.warned", set(os.environ.get(WARNED_ENV_VAR, "").split()))


def warning(said: str, same: Optional[str] = None) -> None:
    """What the person should know and can do something about. Once in a command, however many places find it, and never of what they meant to do.

    :param same: What stays of it where the command itself changes the rest, as by the line that it writes in chartbook.toml.
    """
    already, these = warned(), {_known_by(one) for one in (said, same) if one is not None}
    if not already.isdisjoint(these):
        return
    already |= these
    _begun("Warning", "yellow", in_parts(said))


def note(said: str) -> None:
    """What may surprise, and asks for nothing."""
    _begun("Note", "cyan", in_parts(said))


def line(said: str = "", err: bool = False) -> None:
    """A line of prose, folded at a terminal."""
    click.echo(folded(said, columns(err)), err=err)


# --- The parts of an answer ----------------------------------------------------


def good(word: str) -> str:
    """The word that says it went well."""
    return click.style(word, fg="green", bold=True)


def bad(word: str) -> str:
    """The word that says it did not."""
    return click.style(word, fg="red", bold=True)


def dim(text: str) -> str:
    """What only some look for."""
    return click.style(text, dim=True)


def bold(text: str) -> str:
    """A heading."""
    return click.style(text, bold=True)


def to_type(why: str, *commands: str, err: bool = False) -> None:
    """Commands to copy, each alone on its line, after the words that say what they are for: ``To move them:``."""
    line(why, err=err)
    for command in commands:
        click.echo(f"  {command}", err=err)


def then(why: str, *commands: str) -> str:
    """:func:`to_type` as text, for a message that an exception carries."""
    return "\n".join([why, *(f"  {command}" for command in commands)])


def cut(text: str, room: int) -> str:
    """Text cut to *room* columns, with ``…`` where the rest was."""
    return text if len(text) <= room else text[: max(room - 1, 1)].rstrip() + "…"


def rows(table: Iterable, indent: int = 2, *, faint: Iterable = (), titles: Optional[int] = None) -> list:
    """Rows of words as lines whose columns line up: each as wide as its widest word, three spaces between them.

    :param faint: The columns, by number, that only some look for.
    :param titles: The column, by number, that holds a title or a description: at a terminal it is cut so that the line fits.
    """
    table = [[str(word) for word in row] for row in table]
    wide = columns(widest=200) if titles is not None else None
    if wide is not None and table:
        others = sum(max((len(row[at]) for row in table if at < len(row)), default=0) + 3 for at in range(max(map(len, table))) if at != titles)
        for row in table:
            if titles < len(row):
                row[titles] = cut(row[titles], max(wide - indent - others, 20))
    if not table:
        return []
    faint = set(faint)
    widths = [max((len(row[at]) for row in table if at < len(row)), default=0) for at in range(max(map(len, table)))]
    lines = []
    for row in table:
        while row and not row[-1]:
            row.pop()
        words = [word if at == len(row) - 1 else word.ljust(widths[at] + 3) for at, word in enumerate(row)]
        lines.append(" " * indent + "".join(dim(word) if at in faint and word.strip() else word for at, word in enumerate(words)))
    return lines


# --- Numbers, times, sizes, hashes and paths -------------------------------------


def count(number: int, what: str, many: str = "") -> str:
    """``1 snapshot``, ``1,204 snapshots``, ``3 dependencies``: never ``snapshot(s)``."""
    if number != 1:
        what = many or (what[:-1] + "ies" if what.endswith("y") and what[-2:-1] not in "aeiou" else what + "s")
    return f"{number:,} {what}"


def a_few(names: Iterable, most: int = 4) -> str:
    """Names in a row, the first few of many: ``a, b, c, d and 12 more``."""
    names = list(names)
    most += len(names) == most + 1  # one more is named, and not counted
    return ", ".join(names[:most]) + (f" and {len(names) - most:,} more" if len(names) > most else "")


def nearest(wanted: str, names: Iterable, what: str) -> str:
    """What follows a name that nothing has: the one it was likely meant for, else those there are. ``what`` is what they are: ``Its claims``."""
    import difflib

    names = sorted(names)
    near = difflib.get_close_matches(wanted, names, n=1)
    return f"Did you mean {near[0]!r}?" if near else f"{what}: {a_few(names, 10) or 'none'}."


def advice_once(problems: Iterable[str]) -> list[str]:
    """Problems of one cause, each on its line, and what to do about them once, below the last of them.

    Four numbers of a paper whose dependency is not in the store each
    came with the same four lines of what to type.
    """
    parted = [str(problem).partition("\n") for problem in problems]
    last = {advice: at for at, (_, _, advice) in enumerate(parted) if advice}
    return [f"{said}\n{advice}" if advice and last[advice] == at else said for at, (said, _, advice) in enumerate(parted)]


class AsOne(str):
    """What a person is told once of many things, with ``each``: a text for every one of them, which ``--json`` lists in its place."""

    each: list

    def __new__(cls, said: str, each: Iterable[str]) -> "AsOne":
        made = super().__new__(cls, said)
        made.each = list(each)
        return made


def first(lines: Iterable[str], most: int = 10) -> list[str]:
    """A line for each of many things: the first ten, and ``  and 290 more``."""
    lines = list(lines)
    most += len(lines) == most + 1  # the eleventh takes the place of "and 1 more"
    return lines[:most] + ([f"  and {len(lines) - most:,} more"] if len(lines) > most else [])


def when(made_at: Optional[str]) -> str:
    """A time that a store or a file holds, as a person reads it: ``2026-10-13 18:22 UTC``."""
    return f"{made_at[:10]} {made_at[11:16]} UTC" if made_at else "at an unknown time"


def size(number: float) -> str:
    """``18.2 KB``, ``4.1 GB``."""
    number = float(number)
    for unit in ("bytes", "KB", "MB"):
        if number < 1024:
            return f"{int(number)} byte{'' if int(number) == 1 else 's'}" if unit == "bytes" else f"{number:.1f} {unit}"
        number /= 1024
    return f"{number:.1f} GB"


def short(of) -> str:
    """A commit or a content hash by its first 7 letters, as git shows one. The files and ``--json`` have it whole.

    What a review of a whole pipeline is of has the time of its snapshot
    behind the commit, ``commit:643d7fe…@2026-12-28T12:02:54Z``, which is left out.
    """
    text = str(of or "").partition("@")[0]
    return text.rpartition(":")[2][:7]


def short_hashes(said: str) -> str:
    """What the library says, with each content hash in it as :func:`short` has one."""
    return re.sub(r"sha256:([0-9a-f]{7})[0-9a-f]*…?", r"\1", said)


def near(path: Union[str, "os.PathLike[str]"]) -> str:
    """A path as it is shortest for whoever is here: from this folder if it is in it, from ``~`` if it is in their home, else whole.

    Typed in the home folder itself, it is from ``~`` too.

    Not for a command to type: :func:`chartbook.missing._quoted` writes one there.
    """
    text = os.fspath(path) if isinstance(path, os.PathLike) else str(path)
    if "://" in text or not os.path.isabs(text):
        return printable(text)
    for base, begins in _bases():
        try:
            inside = os.path.relpath(text, base)
        except ValueError:  # on another drive
            continue
        if inside != os.curdir and inside.split(os.sep)[0] != os.pardir:
            return printable(begins + inside)
    return printable(text)
