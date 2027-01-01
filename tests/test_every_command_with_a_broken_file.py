"""Every file that ChartBook reads is broken in every way at hand, and every command that opens it says so in words (73 past bugs).

The files are found, not listed: each kind of TOML, JSON or notebook file on the scratch computer that some command opens, in a project, the
home or a store. So a file of a new kind is broken here from the day a command writes one. Each is

- made into something else: empty, cut short, no text, another encoding, a folder, a link to itself, one that may not be read, one nested a
  hundred thousand deep;
- given a value of a wrong type at each of its keys in turn.

A command that opens it ends in no traceback, names the file where it stops for it, and changes nothing where it stops. With a byte-order mark
or Windows' line ends the file says what it said, and so does every command.

``CHARTBOOK_EVERY_FAULT=1`` tries every fault with every command that opens the file, which takes many minutes. Else each is tried with a few of
them, the next ones in turn, so that every command gets its share.
"""

from __future__ import annotations

import ast
import copy
import json
import os
import re
import sys
from pathlib import Path

import pytest
import tomli_w

import chartbook
from chartbook import tomlfile
from tests.every_command import LINES, Computer, Line, without_times
from tests.fixtures import symlinks_work

BOM = b"\xef\xbb\xbf"
SLOW = ("catalog build", "docs build", "init", "snapshot", "run")


EVERY = bool(os.environ.get("CHARTBOOK_EVERY_FAULT"))


def _some(lines: list, turn: int, many: int) -> list:
    """*many* of the commands that open a file, others at each *turn*; all of them where every fault is asked for."""
    quick = [line for line in lines if not line.args.startswith(SLOW)] or lines
    return lines if EVERY else [quick[(turn * many + n) % len(quick)] for n in range(min(many, len(quick)))]


def _kind(name: str) -> str:
    """Which kind of file one is: files of one kind differ in the hashes, times and pipelines in their names."""
    name = re.sub(r"(snapshots|increments)/[^/]+/[^/]+/", r"snapshots/*/*/", name)
    name = re.sub(r"[0-9a-f]{12,64}|\d{4}-\d\d-\d\dT[\d.:]+Z?(-[0-9a-f]+)?", "*", name)
    return name.replace("home/user/.chartbook/store/", "team/")


def _is_text(path: Path) -> bool:
    return bool(path.stat().st_size) and (path.suffix in (".toml", ".json", ".ipynb", ".lock") or "origins" in path.parts)


@pytest.fixture(scope="module")
def opened_by():
    """The files of each kind, each with the commands that open it; filled by the first test that asks."""
    return {}


#: What each command says with every file whole: filled as they are looked for
WHOLE: dict = {}


def _opened(computer: Computer, opened_by: dict) -> dict:
    if not opened_by:
        said = {}
        for line in LINES:
            ended = computer.run(line)
            WHOLE[line] = without_times(ended.said)
            for path in ended.opened:
                if path.startswith(str(computer.here) + os.sep):
                    said.setdefault(Path(path).relative_to(computer.here).as_posix(), []).append(line)
            computer.put_back()
        kinds = {}
        for name in sorted(said, reverse=True):  # of a store's snapshots the newest, which more commands read
            file = computer.here / name
            if file.is_file() and _is_text(file) and "/.git/" not in name and "home/user/.gitconfig" not in name:
                kind = _kind(name)
                if kind not in kinds or len(said[name]) > len(kinds[kind][1]):
                    kinds[kind] = (name, said[name])
        opened_by.update(kinds)
        assert len(opened_by) > 15, sorted(opened_by)
    return opened_by


def _read(file: Path):
    text = file.read_text(encoding="utf-8")
    return tomlfile.loads(text) if file.suffix == ".toml" else json.loads(text)


def _write(file: Path, content) -> None:
    if file.exists():
        os.chmod(file, 0o644)
    if isinstance(content, bytes):
        file.write_bytes(content)
    elif file.suffix == ".toml":
        file.write_text(tomli_w.dumps(content), encoding="utf-8", newline="\n")
    else:
        file.write_text(json.dumps(content), encoding="utf-8", newline="\n")


def _nested(file: Path) -> bytes:
    return b"x = " + b"[" * 100_000 + b"]" * 100_000 if file.suffix == ".toml" else b'{"x": ' + b"[" * 100_000 + b"]" * 100_000 + b"}"


def _a_folder(file: Path) -> None:
    os.chmod(file, 0o644)
    file.unlink()
    file.mkdir()


def _a_link_to_itself(file: Path) -> None:
    os.chmod(file, 0o644)
    file.unlink()
    file.symlink_to(file.name)


#: What each file is made into. What can be read of it is nothing, or not what is asked for
MADE = {
    "empty": lambda file: _write(file, b""),
    "cut short": lambda file: _write(file, file.read_bytes()[: file.stat().st_size // 2]),
    "no text": lambda file: _write(file, b"\xff\xfe\x00\x81 not text"),
    "Latin-1": lambda file: _write(file, b'name = "caf\xe9"\n' if file.suffix == ".toml" else b'{"name": "caf\xe9"}\n'),
    "with merge markers": lambda file: _write(file, b"<<<<<<< HEAD\n" + file.read_bytes() + b"=======\n>>>>>>> other\n"),
    "a list": lambda file: _write(file, b"[1, 2, 3]"),
    "null": lambda file: _write(file, b"null"),
    "nested deep": lambda file: _write(file, _nested(file)),
    "a folder": _a_folder,
    "a link to itself": _a_link_to_itself,
    "not to be read": lambda file: os.chmod(file, 0o000),
}
SAME = {
    "a byte-order mark": lambda file: _write(file, BOM + file.read_bytes()),
    "Windows' line ends": lambda file: _write(file, file.read_bytes().replace(b"\n", b"\r\n")),
}
#: In a store no one edits a file by hand: what is there is what ChartBook wrote
NOT_EDITED = ("team/", "course/", "bundle/", "home/cache/")


#: What does all it can, says what it could not, and ends 1 for it
DOES_THE_REST = {
    "add": "the dependency is declared; its snapshot is looked for after, and the message says what pins it",
    "install agents": "the skill is for every project, and AGENTS.md for this one",
    "publish": "what is staged is staged anew, whole, by the next one",
    "run": "the pipeline's own build wrote its files",
    "store export": "each snapshot by itself",
    "store import": "each snapshot by itself",
    "store move": "each snapshot by itself",
}


#: What does all it can and ends 1, where the message has these words: it says what it wrote, and what it could not
SAYS_WHAT_IT_WROTE = {
    "lock inputs": "chartbook.lock was written, and the store's note of it",
}
#: What a command says of a folder with a change that is not committed, as a file of it that is broken is one
NOT_COMMITTED = {"Commit, then put it in your catalog, where other projects can read it too:": "To put it in your catalog, where other projects can read it too:"}
#: A pipeline's own script, which stops for a file it writes that is no file: what it prints goes to the terminal, and not through the command
ITS_SCRIPT_STOPPED = "script exited with"


def _names(name: str, fault: str = "") -> list[str]:
    """What a message may name a broken file by: its name; what is declared there; and of a store's own file, the store or its folder."""
    file = Path(name)
    names = [file.name, f"/{file.stem}", f".{file.stem}]"]
    if file.name == "chartbook.toml":
        names.append(file.parent.name)  # an empty one is a manifest too, of a pipeline named as its folder
    if file.name == "catalog.toml":
        # An empty one is a catalog too, that lists no stores; and the check says of a pin no store has to add another
        names += ["chartbook store add", "[stores.", "chartbook lock inputs --check"]
        if fault == "is empty":
            names += ["the store at", "in your stores"]  # the one store there is then, which the message says it looked in
    if file.name == "trust.toml" and fault in ("is empty", "is cut short"):
        # An empty one is a trust record too, that trusts no folder, and so is one cut short in the comment it
        # begins with: what it lacks is said by the command that trusts this one
        names.append("chartbook trust")
    if _kind(name).startswith("team/"):
        names += ["team", "default"]
    if "+" in name:
        names += [part.replace("+", "/") for part in file.parts if "+" in part]  # which pipeline's snapshot it is
    if file.parts[0] in ("team", "course", "bundle"):
        names.append(f"/{file.parts[0]}")
    return names


def _wrong(computer: Computer, name: str, line: Line, fault: str, silent: bool = False) -> list[str]:
    """What is wrong with how *line* takes the file *name*, which is broken: put back after. *silent*: it is not to pass over it with no word."""
    ended = computer.run(line)
    if (computer.here / name).is_file():
        os.chmod(computer.here / name, 0o644)  # to be compared with what it was
    said = f"chartbook {line.args}, in {line.where}, {name} {fault}"
    changed = [file for file in computer.changed() if file != name]
    computer.put_back()
    if ended.crash:
        return [f"{said}: {ended.crash}"]
    names = _names(name, fault)
    if ended.code and ended.code != line.code:
        its_script = line.args.startswith("run") and "/_output/" in name and ITS_SCRIPT_STOPPED in ended.said
        if not any(word in ended.said for word in names) and not its_script:
            return [f"{said}: exit {ended.code}, and does not name the file: {ended.said[-300:]!r}"]
        says_so = any(line.args.startswith(command) and words in ended.said for command, words in SAYS_WHAT_IT_WROTE.items())
        if changed and not line.args.startswith(tuple(DOES_THE_REST)) and not says_so:
            return [f"{said}: exit {ended.code}, and changed {changed[:4]}: {ended.said[-200:]!r}"]
    elif silent and _as_committed(without_times(ended.said)) != _as_committed(WHOLE[line]) and not any(word in ended.said for word in names):
        return [f"{said}: exit {ended.code}, says something else than with it whole, and not why: {ended.said[-300:]!r}"]
    return []


def _as_committed(said: str) -> str:
    for now, whole in NOT_COMMITTED.items():
        said = said.replace(now, whole)
    return said


@pytest.mark.parametrize("fault", MADE)
def test_one_that_is_no_such_file_is_said(computer, opened_by, fault):
    if fault == "a link to itself" and not symlinks_work():
        pytest.skip("this user may not make a symlink here (Windows without Developer Mode)")
    if fault == "not to be read" and (sys.platform == "win32" or os.geteuid() == 0):
        pytest.skip("everything may be read here")
    wrong = []
    for number, (name, lines) in enumerate(sorted(_opened(computer, opened_by).values())):
        for line in _some(lines, list(MADE).index(fault) + number, 1):
            MADE[fault](computer.here / name)
            wrong += _wrong(computer, name, line, f"is {fault}", silent=fault != "empty" and not name.startswith("home/cache/"))
    assert not wrong, "\n".join([f"{len(wrong)} of them:", *wrong])


@pytest.mark.parametrize("fault", SAME)
def test_one_that_an_editor_saved_its_own_way_says_what_it_said(computer, opened_by, fault):
    wrong = []
    for number, (kind, (name, lines)) in enumerate(sorted(_opened(computer, opened_by).items())):
        if kind.startswith(NOT_EDITED):
            continue
        for line in _some(lines, number, 2):
            SAME[fault](computer.here / name)
            ended = computer.run(line)
            # A snapshot is of a commit: a file that an editor saved again is a change that is not committed, which it names
            not_committed = line.args.startswith("snapshot") and ended.code == 1 and any(word in ended.said for word in _names(name))
            if ended.crash or (ended.code != line.code and not not_committed):
                wrong.append(f"chartbook {line.args}, in {line.where}, {name} with {fault}: exit {ended.code}: {ended.crash or ended.said[-300:]!r}")
            computer.put_back()
    assert not wrong, "\n".join(wrong)


#: A value of each type that a file can hold, and one that no path can be
VALUES = (3, 1.5, True, "", "x", "a\0b", [], [1], [{}], {}, {"x": 1})


def _places(document, path=()):
    """The path of each value in a document, a table's own too; of a list the first."""
    if path:
        yield path
    items = document.items() if isinstance(document, dict) else enumerate(document[:1]) if isinstance(document, list) else ()
    for key, value in items:
        yield from _places(value, (*path, key))


def _with(document, path, value):
    changed = copy.deepcopy(document)
    at = changed
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = value
    return changed


def _faults(file: Path):
    """Each value of a file with another of a type that it is not, and with none in a JSON file."""
    document = _read(file)
    for path in _places(document):
        held = document
        for key in path:
            held = held[key]
        for value in VALUES if file.suffix == ".toml" else (*VALUES, None):
            if type(value) is not type(held) or value in ("", "a\0b", [1], [{}]):
                yield ".".join(map(str, path)), value, _with(document, path, value)


def _spread(count: int, few: int) -> list[int]:
    """*few* of *count* faults, evenly along the file and of every type: a step of what is next to no multiple of the types."""
    return sorted({(n * count) // few + n % 3 for n in range(few)} & set(range(count))) if count > few else list(range(count))


def test_a_value_of_a_wrong_type_is_said(computer, opened_by):
    wrong, tried = [], 0
    for kind, (name, lines) in sorted(_opened(computer, opened_by).items()):
        file = computer.here / name
        if file.suffix not in (".toml", ".json", ".ipynb", ".lock"):
            continue
        faults = list(_faults(file))
        few = 2 if kind.startswith(NOT_EDITED) else 30 if len(lines) == 1 and not lines[0].args.startswith(SLOW) else 5
        for number in range(len(faults)) if EVERY else _spread(len(faults), few):
            where, value, document = faults[number]
            for line in _some(lines, number, 1):
                _write(file, document)
                wrong += _wrong(computer, name, line, f"{where} = {value!r}")
                tried += 1
    assert not wrong, "\n".join([f"{len(wrong)} of {tried}:", *wrong])


#: The files of ours that a person edits or git merges, with what is written first where the scratch computer has none
EDITED = {
    "study/chartbook.toml": {},
    "study/chartbook.lock": {},
    "study/reviews/slope.toml": {},
    "study/claims/slope.toml": {},
    "study/tables/fit.toml": {},
    "study/more/charts.toml": {
        "study/more/charts.toml": '[charts.other]\nname = "Other"\npath = "_output/plot.html"\n',
        "study/chartbook.toml": ('tex_files = ["paper.tex"]\n', 'tex_files = ["paper.tex"]\nincludes = ["more/*.toml"]\n'),
    },
    "study/chartbook.links.toml": {"study/chartbook.links.toml": '"acme/up" = "../up"\n'},
    "home/system-settings.toml": {},
    "home/user/.chartbook/settings.toml": {"home/user/.chartbook/settings.toml": '[site]\nwriter = "react"\n'},
    "home/user/.chartbook/catalog.toml": {},
    "home/user/.chartbook/trust.toml": {},
}


def _of_another_type(file: Path) -> bytes:
    """The file with its first table, or value, a number."""
    document = _read(file)
    first = next(iter(document))
    return (json.dumps if file.suffix == ".lock" else tomli_w.dumps)({first: 3, **{key: value for key, value in document.items() if key != first}}).encode()


EDITED_WRONGLY = {
    "is cut in a line": lambda file: file.read_bytes() + (b"x = [" if file.suffix == ".toml" else b"{"),
    "has a merge's marks": lambda file: b"<<<<<<< HEAD\n" + file.read_bytes() + b"=======\n>>>>>>> other\n",
    "has a number for a table": _of_another_type,
}


def test_one_that_a_person_edits_is_said_by_every_command(computer):
    """No traceback, and the file is named where the command stops for it. Each quick command with a third of the files, by one of the ways in turn."""
    wrong = []
    for number, (name, first) in enumerate(EDITED.items()):
        for at, line in enumerate(line for line in LINES if EVERY or not line.args.startswith(SLOW) or line.args == "run --check"):
            for turn, (fault, broken) in enumerate(EDITED_WRONGLY.items()):
                if not EVERY and line.args != "run --check" and (number + at) % (3 * len(EDITED_WRONGLY)) != turn:
                    continue
                for other, text in first.items():
                    file = computer.here / other
                    file.parent.mkdir(exist_ok=True)
                    _write(file, (text if isinstance(text, str) else file.read_text(encoding="utf-8").replace(*text)).encode())
                _write(computer.here / name, broken(computer.here / name))
                ended = computer.run(line)
                computer.put_back()
                said = f"chartbook {line.args}, in {line.where}, {name} {fault}"
                if ended.crash:
                    wrong.append(f"{said}: {ended.crash}")
                elif ended.code not in (0, line.code) and not any(word in ended.said for word in _names(name)):
                    wrong.append(f"{said}: exit {ended.code}, and does not name the file: {ended.said[-300:]!r}")
    assert not wrong, "\n".join([f"{len(wrong)} of them:", *wrong])


def test_all_json_is_read_through_the_one_reader():
    """``json.loads`` raises what no reader looks for where a file is nested deep, and takes a byte-order mark for a fault: :mod:`chartbook.jsonfile`."""
    source = Path(chartbook.__file__).parent
    wrong = []
    for path in sorted(source.rglob("*.py")):
        # The program that `_newer.py` is when it is started asks PyPI, with no chartbook beside it; the tool reads what it wrote
        asks_pypi = [one for one in ast.parse(path.read_text(encoding="utf-8")).body if path.name == "_newer.py" and getattr(one, "name", "") == "_ask"]
        if path.name == "jsonfile.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr not in ("load", "loads"):
                continue
            made_here = node.args and isinstance(node.args[0], ast.Call) and getattr(node.args[0].func, "attr", "") == "dumps"
            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("json", "_json") and not made_here\
                    and not any(one.lineno <= node.lineno <= one.end_lineno for one in asks_pypi):
                wrong.append(f"{path.relative_to(source)}:{node.lineno}: json.{node.func.attr}: use jsonfile.{node.func.attr}")
    assert not wrong, "\n".join(wrong)
