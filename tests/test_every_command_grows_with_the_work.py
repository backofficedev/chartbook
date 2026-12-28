"""Twice the assets is about twice the work, in every command: nothing looks through every asset again for each of them.

The past bugs: a page of a dataframe that looked through every record for its columns, a catalog that compared each
asset with every other, git asked again for each plan. Each was quick in a project of three assets, and minutes in
one of a thousand. Nothing here is timed: what each function does is counted, in projects of 3, 6 and 12 assets of
each kind. What grows with the assets grows by as much again from 6 to 12 as twice what it grew from 3 to 6; what
looks through all of them for each grows four times as much.
"""

import os
import sys
from collections import Counter
from pathlib import Path

import chartbook
import pytest
import tomli_w
from chartbook.cli import main
from chartbook.writers import react
from click.testing import CliRunner
from tests import sites
from tests.fixtures import kept_out_of_home

SIZES = (3, 6, 12)
#: In the order typed: each has what the ones before it made
LINES = ("run --check", "lock outputs --as-is", "lock --check", "audit", "docs build", "run --snapshot", "ls", "ls dataframes", "lineage", "search word", "store ls", "catalog build", "publish")
#: What a function does fewer times than this for the most assets is not looked at: a few loops over a few things
FEW = 1000
#: 2 is work that grows with the assets, 4 is every asset for each of them, and a function may do some of both
MOST = 3.0

LETTERS = [f"asset_{letter}" for letter in "abcdefghijkl"]
OURS = str(Path(chartbook.__file__).parent) + os.sep


def _project(folder: Path, size: int) -> None:
    """*size* assets of each kind, each with files of its own: two of the same bytes are one thing to a store."""
    # (Named by letters: files whose names differ in a number are looked at as the parts of one)
    raw = sites.pipeline(folder, {name: (lambda field, name=name: f"word {name}") for name in LETTERS[:size]})
    for number, name in enumerate(LETTERS[:size]):
        for section, key, made, content in (
            ("charts", "path", f"{name}.html", f"<html><body><p>chart {number}</p></body></html>"),
            ("tables", "path", f"{name}.csv", f"key,value\na,{number}\n"),
            ("claims", "data_path", f"{name}.toml", f"peak = 5.02\nnumber = {number}\n"),
            ("models", "path", f"{name}.bin", f"model {number}"),
            ("files", "path", f"{name}_files", None),
        ):
            sites.put(folder, made if content else f"{made}/a.txt", content or f"file {number}")
            raw[section][name][key] = made
        sites.put(folder, f"{name}.ipynb", sites.notebook(f"# Notebook {number}\n\nWords."))
        sites.put(folder, f"{name}.md", f"# Note {number}\n\nWords.\n")
    sites.put(folder, "chartbook.toml", tomli_w.dumps(raw))
    sites.commit(folder)


def _done_by_each(line: str) -> Counter:
    """How many calls each function of the package makes and gets while *line* runs, by its file, name and line."""
    done: Counter = Counter()

    def called(frame, event, _):
        if event in ("call", "c_call") and frame.f_code.co_filename.startswith(OURS):
            code = frame.f_code
            done[f"{code.co_filename[len(OURS):]}:{code.co_firstlineno} {code.co_name}"] += 1

    before = sys.getprofile()
    sys.setprofile(called)
    try:
        said = CliRunner().invoke(main, line.split())
    finally:
        sys.setprofile(before)
    assert said.exit_code == 0, f"`chartbook {line}` stopped: {said.output}"
    return done


@pytest.fixture(scope="module")
def counted(tmp_path_factory) -> dict:
    """What each function did in each line, in a project of each size."""
    root = tmp_path_factory.mktemp("sizes").resolve()
    shell = root / "shell"
    for name in (*react.SHELL_FILES, "assets/app.js"):
        sites.put(shell, name, "x")
    found: dict = {}
    # The first is made twice: what is read once for the whole process is read in the one not kept
    for turn, size in enumerate((SIZES[0], *SIZES)):
        folder = root / f"project_{turn}"
        with kept_out_of_home(root / f"home_{turn}"), pytest.MonkeyPatch.context() as patch:
            Path(os.environ["CHARTBOOK_SYSTEM_SETTINGS"]).write_text("", encoding="utf-8")
            _project(folder, size)
            sites.chartbook(folder, "trust", "react")
            patch.chdir(folder)
            patch.setenv("CHARTBOOK_SITE_WRITER", "react")
            patch.delenv("CHARTBOOK_SITE_THEME", raising=False)
            patch.setattr(react, "shell_path", lambda: shell)
            for line in LINES:
                found[line, size] = _done_by_each(line)
                if line.startswith("lock outputs"):
                    sites.commit(folder)
    return found


@pytest.mark.parametrize("line", LINES)
def test_nothing_looks_through_every_asset_for_each(counted, line):
    small, middle, large = (counted[line, size] for size in SIZES)
    slow = [
        f"{function}: {small[function]}, {middle[function]}, then {times} calls"
        for function, times in large.items()
        if times >= FEW and times - middle[function] > MOST * max(middle[function] - small[function], 1)
    ]
    assert not slow, (
        f"`chartbook {line}` does more for each asset the more assets there are ({', '.join(map(str, SIZES))} of each kind):\n  "
        + "\n  ".join(slow)
        + "\nSuch a loop is quick here and takes minutes in a large project. Go through the records once, before the loop, and look each up in what that made."
    )
