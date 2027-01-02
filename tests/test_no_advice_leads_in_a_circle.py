"""What each message about locked outputs says to type, typed, until nothing more is to be done: no line comes round again.

Each way on is followed, those after an "Or" too, over every way in which the data and the lock came apart.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import built
from chartbook.cli import main
from tests.fixtures import remove_tree

TOML = f"""\
[project]
id = "acme/few"
name = "Few"
[scripts]
build = '"{Path(sys.executable).as_posix()}" build.py'
[dataframes.rows]
path = "./_data/rows.parquet"
docs = "Rows."
depends_on = []
[dataframes.more]
path = "./_data/more.parquet"
docs = "More."
depends_on = []
"""
BUILD = """\
import polars as pl
from pathlib import Path
for name in ("rows", "more"):
    if not Path(f"_data/{name}.parquet").exists():
        pl.DataFrame({"a": [1, 2]}).write_parquet(f"_data/{name}.parquet")
"""


def _commit(folder: Path) -> None:
    for words in (["init", "-q"], ["add", "-A"], ["-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-qm", "x", "--allow-empty"]):
        subprocess.run(["git", *words], cwd=folder, check=True)


def _typed(folder: Path, line: str) -> tuple[int, str]:
    done = CliRunner().invoke(main, shlex.split(line)[1:])
    assert done.exception is None or isinstance(done.exception, SystemExit), (line, done.exception)
    return done.exit_code, done.output


def _named(said: str) -> list[str]:
    """Each command that is said to put it right: alone on its line, or in backquotes; not one that only shows something."""
    found = re.findall(r"`(chartbook [^`]+)`|^ +(chartbook [^\n]+)$", said, re.M)
    lines = [re.split(r"  +", a or b)[0].strip() for a, b in found]
    return [one for one in dict.fromkeys(lines) if one.startswith(("chartbook lock outputs", "chartbook snapshot", "chartbook run")) and not one.endswith("--check")]


def _new_data(folder: Path) -> None:
    for name in ("rows", "more"):
        pl.DataFrame({"a": [1, 2, 3]}).write_parquet(folder / f"_data/{name}.parquet")


def _no_run(folder: Path) -> None:
    built.note_path(folder).unlink()


def _other_code(folder: Path) -> None:
    (folder / "build.py").write_text(BUILD + "# edited\n", encoding="utf-8", newline="\n")


#: How the folder came to be as it is, after a run that locked its outputs
CAME_APART = {
    "other data, after the run": [_new_data], "other data, and no run is recorded": [_new_data, _no_run], "other data and other code": [_new_data, _other_code], "no run is recorded": [_no_run],
}
STARTS = [
    "chartbook lock outputs", "chartbook lock outputs --update", "chartbook lock outputs --as-is", "chartbook lock outputs rows", "chartbook lock outputs --update rows more",
    "chartbook snapshot", "chartbook snapshot --as-is", "chartbook lock", "chartbook run --check",
]


@pytest.mark.parametrize("start", STARTS)
@pytest.mark.parametrize("state", CAME_APART)
def test_what_is_said_of_locked_outputs_leads_to_an_end(tmp_path, monkeypatch, state, start):
    """`snapshot --as-is`, `lock outputs --update` and `lock outputs --as-is` each named the next; `lock outputs --as-is --update` does it, and none of them said so."""
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    folder = tmp_path / "few"
    (folder / "_data").mkdir(parents=True)
    for name, text in (("chartbook.toml", TOML), ("build.py", BUILD), ("README.md", "# Few\n"), (".gitignore", "_data/\n")):
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    monkeypatch.chdir(folder)
    _commit(folder)
    assert _typed(folder, "chartbook run")[0] == 0
    for change in CAME_APART[state]:
        change(folder)
    _commit(folder)
    note, kept = built.note_path(folder), tmp_path / "kept"

    def follow(line: str, before: list[str]) -> None:
        assert line not in before, f"round again: {' -> '.join([*before, line])}"
        _commit(folder)
        at = kept / str(len(before))
        shutil.copytree(folder, at / "few")
        was = note.read_bytes() if note.is_file() else None
        code, said = _typed(folder, line)
        if "stay locked" in said or code:
            lines = _named(said)
            assert lines or line == "chartbook run --check", f"{line} says nothing to type:\n{said}"
            for one in lines:
                follow(one, [*before, line])
                # As it was before the next way on is tried
                for name in os.listdir(folder):
                    (remove_tree if (folder / name).is_dir() else os.unlink)(folder / name)
                shutil.copytree(at / "few", folder, dirs_exist_ok=True)
                note.write_bytes(was) if was is not None else note.unlink(missing_ok=True)
        remove_tree(at)

    follow(start, [])
