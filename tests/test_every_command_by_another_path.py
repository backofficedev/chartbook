"""The same folder by another spelling gives the same answer, whatever is typed (about 10 past bugs).

A person types ``--project-dir ../study/`` or ``.``, comes to a project through a link, types its name in other capitals where the disk
has no two, or stands in a folder inside it; a store is a link to a synced folder, or ``CHARTBOOK_STORE`` is relative to where the command
is typed. Every command is typed both ways, and what it changes, how it ends and what it says are compared.
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple, Optional

import pytest

from tests.every_command import LINES, Computer, Line, without_times
from tests.test_every_command_it_names_works import _command

#: They ask, or make a site, which takes seconds each time
LEFT_OUT = ("init", "catalog build", "docs build", "docs open")


class Way(NamedTuple):
    """Two ways to type a line that name the same folders: the plain one, and the other."""

    plain: Line
    other: Line
    #: ``CHARTBOOK_STORE``, in each
    stores: tuple = (None, None)


def _takes_a_folder(line: Line) -> bool:
    return any("--project-dir" in option.opts for option in _command(line.args.split())[0].params)


def _with_dots(line: Line, computer: Computer) -> Optional[Way]:
    if not _takes_a_folder(line):
        return None
    out = line._replace(where="out")
    return Way(out._replace(args=f"{line.args} --project-dir ../{line.where}"), out._replace(args=f"{line.args} --project-dir ../{line.where}/../{line.where}/"))


def _a_dot(line: Line, computer: Computer) -> Optional[Way]:
    # `search` alone is of the catalog, and with a folder of that project
    if not _takes_a_folder(line) or line.args.startswith("search"):
        return None
    return Way(line, line._replace(args=f"{line.args} --project-dir ."))


def _through_a_link(line: Line, computer: Computer) -> Optional[Way]:
    return Way(line, line._replace(where=f"linked/{line.where}"))


def _in_capitals(line: Line, computer: Computer) -> Optional[Way]:
    return Way(line, line._replace(where=line.where.upper()))


def _a_relative_store(line: Line, computer: Computer) -> Optional[Way]:
    # `store move` and `store own` work on the stores of the catalog, which the variable takes the place of
    if not _takes_a_folder(line) or "--store" in line.args:
        return None
    line = line._replace(args=f"{line.args} --project-dir {line.where}", where=".")
    return Way(line, line, (str(computer.team), "team"))


WAYS = {
    "with .. in it": _with_dots,
    "as a dot": _a_dot,
    "through a link": _through_a_link,
    "in other capitals": _in_capitals,
    "a relative CHARTBOOK_STORE": _a_relative_store,
}


def _plainly(computer: Computer, said: str) -> str:
    """*said* with each folder by one name, and without what is of the moment."""
    said = without_times(said).replace("\\\\", "/").replace("\\", "/")
    for here in (computer.here / "linked", computer.here):
        for spelled in {here.as_posix(), os.path.realpath(computer.here).replace("\\", "/") + here.as_posix()[len(computer.here.as_posix()):]}:
            said = said.replace(spelled, "HERE")
    said = re.sub(r"HERE/(STUDY|UP|LONE|OLD|OUT)\b", lambda name: name[0].lower().replace("here", "HERE"), said)
    said = re.sub(r"(?<=[ `])--project-dir \S+?(?=[`\s,;:]|$)", "", said)
    return re.sub(r"\s+", " ", said.replace(" `", "`")).strip()


#: Added to a build script: which folder the variable names to what the script starts
SAYS_ITS_STORE = '\nimport os\nPath("_output/store.txt").write_text(os.path.realpath(os.environ["CHARTBOOK_STORE"]), encoding="utf-8")\n'


def _outcome(computer: Computer, line: Line, store: Optional[str]) -> tuple:
    of_the_script = computer.study / "_output" / "store.txt"
    with pytest.MonkeyPatch.context() as patch:
        if store:
            patch.setenv("CHARTBOOK_STORE", store)
            with open(computer.study / "build.py", "a", encoding="utf-8", newline="\n") as script:
                script.write(SAYS_ITS_STORE)
        if line.where.startswith("linked"):
            (computer.here / "linked").symlink_to(computer.here, target_is_directory=True)
        ended = computer.run(line)
    changed = {name.lower(): len(files) for name, files in computer.changed_files().items() if name != "linked"}
    given = of_the_script.read_text(encoding="utf-8") if of_the_script.is_file() else ""
    computer.put_back()
    return ended.crash, ended.code, changed, given, _plainly(computer, ended.said)


@pytest.fixture(scope="module")
def as_plainly_typed():
    """What each line does as it is: filled by the first test that asks."""
    return {}


@pytest.mark.parametrize("way", WAYS)
def test_a_folder_by_another_spelling_is_the_same_folder(computer, as_plainly_typed, way):
    if way == "in other capitals" and not (computer.here / "STUDY").exists():
        pytest.skip("this disk tells capitals apart")
    if way == "through a link":
        try:
            (computer.root / "a link").symlink_to(computer.here, target_is_directory=True)
        except OSError:
            pytest.skip("this user may make no link")
    wrong = []
    for line in LINES:
        typed = None if line.args.startswith(LEFT_OUT) else WAYS[way](line, computer)
        if typed is None:
            continue
        asked = (typed.plain, typed.stores[0])
        if asked not in as_plainly_typed:
            as_plainly_typed[asked] = _outcome(computer, *asked)
        plain, other = as_plainly_typed[asked], _outcome(computer, typed.other, typed.stores[1])
        if plain != other:
            wrong.append(f"`chartbook {typed.other.args}` in {typed.other.where}:\n    plainly: {plain}\n  this way: {other}")
    assert not wrong, "the answer is another for the same folder:\n" + "\n".join(wrong)


def test_from_a_folder_inside_the_project_it_is_found_or_named(computer):
    """Typed in ``study/notes/drafts``, a command works on the project, or says which folder to type it in."""
    wrong = []
    for line in LINES:
        if not _takes_a_folder(line) or line.args.startswith(("init", "catalog build", "docs build")) or line.where == "out":
            continue
        inside = computer.here / line.where / "notes" / "drafts"
        inside.mkdir(parents=True)
        ended = computer.run(line._replace(where=f"{line.where}/notes/drafts"))
        changed = [name for name in computer.changed_files() if "notes/drafts" in name]
        computer.put_back()
        if ended.crash or ended.code not in (0, line.code) and "Invalid value for" not in ended.said and str(computer.here / line.where) not in ended.said:
            wrong.append(f"`chartbook {line.args}`: {ended.crash or ended.said.strip()[-400:]} (it wrote {changed})")
    assert not wrong, "these neither work nor say where the project is (errors.no_manifest_said):\n" + "\n".join(wrong)
