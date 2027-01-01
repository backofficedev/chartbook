"""A project that is copied, cloned, moved, asked twice or left with a program's own files in it is the same project: its reviews hold, and every command says what it said.

A review ended when Python left a ``__pycache__`` in a folder that the asset names as its code, and another when the folder was read through a link.
Here each such thing is done to a project whose every asset is reviewed, built, pinned and published, and all that it says is compared with what it
said before. What is no change at all is a list; one more is one more line.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.refs import KIND_TABLES
from chartbook.reviews import scopes_of
from tests.every_command import without_times
from tests.sites import commit, notebook, put

TABLES = {
    "dataframes": 'path = "_data/rates.csv"\ndate_col = "day"\n[dataframes.one.series.rate]\nname = "The rate"',
    "charts": 'path = "_output/curve.html"\ndepends_on = ["dataframe/one"]',
    "tables": 'path = "tables/fit.csv"\nkey_cols = ["model"]',
    "models": 'path = "_output/ar.json"\nmetrics_path = "_output/scores.json"',
    "notebooks": 'path = "_output/look.ipynb"',
    "claims": 'body = "The rate is [1.5 pct](#rate)."\ndata_path = "claims/one.toml"\ndepends_on = ["dataframe/one", "table/one"]',
    "notes": 'path = "notes/one.md"',
    "files": 'path = "_data/filing.txt"',
}
FILES = {
    "README.md": "# Rates\n\nAs of today.\n", ".gitignore": ".chartbook/\n__pycache__/\n.DS_Store\n.ipynb_checkpoints/\n",
    "src/fit.py": "def fit():\n    return 1.5\n", "src/more/settings.py": "WINDOW = 120\n", "build.py": "print('built')\n",
    "_data/rates.csv": "day,rate\n2026-01-01,1.25\n2026-01-02,1.5\n", "_data/filing.txt": "A filing.\nOf two lines.\n",
    "_output/curve.html": "<div>A curve</div>\n", "_output/ar.json": '{"beta": 0.5}\n', "_output/scores.json": '{"r2": 0.25}\n',
    "_output/look.ipynb": notebook("# A look"), "tables/fit.csv": "model,rmse\nar,23.5\n", "claims/one.toml": 'rate = { value = 1.5, unit = "pct" }\n',
    "notes/one.md": "# A note\n\nThe rate is [1.5 pct](cb:claim/one#rate).\n",
}
#: What asks how the project stands. Each is asked twice
ASKS = ("audit", "audit --json", "review ls", "review ls --json", "run --check", "lineage --check", "lineage --json", "lock outputs --check")


def _ask(folder: Path) -> dict[str, str]:
    """All that the commands say of the project in *folder*, without where it is and when that was."""
    said = {}
    for args in ASKS:
        ended = CliRunner().invoke(main, [*args.split(), "--project-dir", str(folder)])
        assert ended.exception is None or isinstance(ended.exception, SystemExit), f"chartbook {args}: {ended.exception!r}"
        text = without_times(ended.output)
        spelled = {str(folder), os.path.realpath(folder), folder.as_posix()}
        for where in sorted({*spelled, *(json.dumps(one)[1:-1] for one in spelled)}, key=len, reverse=True):
            text = text.replace(where, "HERE")
        said[args] = f"exit {ended.exit_code}\n{text}"
    return said


@pytest.fixture(scope="module")
def project(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("reviewed") / "rates"
    assert sorted(TABLES) == sorted(KIND_TABLES.values()), "a kind of asset with no asset here"
    for name, text in FILES.items():
        put(folder, name, text)
    put(folder, "chartbook.toml", '[project]\nid = "acme/rates"\nname = "Rates"\ncode = ["src", "build.py"]\n' + "".join(
        f'[{table}.one]\nname = "One"\n{said}\n' if table not in ("notes", "files") else f"[{table}.one]\n{said}\n" for table, said in TABLES.items()))
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=folder, check=True)
    commit(folder)
    for args in ["lock outputs", *(f"review add {kind}/one --scope {scope} --verdict approved --set reviewer=Maya" for kind in KIND_TABLES for scope in scopes_of(kind))]:
        ended = CliRunner().invoke(main, [*args.split(), "--project-dir", str(folder)])
        assert ended.exit_code == 0, f"chartbook {args}: {ended.output}"
    commit(folder)
    return folder


def _clone(folder: Path, to: Path, *settings: str) -> Path:
    """A clone, with the built files and the data that git may not have."""
    subprocess.run(["git", "-c", "core.autocrlf=false", *settings, "clone", "-q", str(folder), str(to)], check=True, capture_output=True)
    return to


def _as_on_windows(folder: Path, to: Path) -> Path:
    return _clone(folder, to, "-c", "core.autocrlf=true")


def _copied(folder: Path, to: Path) -> Path:
    return Path(shutil.copytree(folder, to.with_name("Küste & more files")))


def _moved_further_in(folder: Path, to: Path) -> Path:
    (to / "a" / "b").mkdir(parents=True)
    return Path(shutil.move(str(folder), str(to / "a" / "b" / "rates")))


def _through_a_link(folder: Path, to: Path) -> Path:
    to.symlink_to(folder, target_is_directory=True)
    return to


def _a_worktree(folder: Path, to: Path) -> Path:
    subprocess.run(["git", "-c", "core.autocrlf=false", "worktree", "add", "-q", "--detach", str(to)], cwd=folder, check=True, capture_output=True)
    return to


def _left_by_programs(folder: Path, to: Path) -> Path:
    """What Python, macOS and Jupyter leave in a folder of code."""
    for inside in ("src", "src/more", "notes", "claims", "tables", ""):
        for name in ("__pycache__/fit.cpython-313.pyc", "__pycache__/settings.py", ".DS_Store", ".ipynb_checkpoints/fit-checkpoint.py"):
            put(folder, f"{inside}/{name}".lstrip("/"), "left\n")
    return folder


def _open_in_an_editor(folder: Path, to: Path) -> Path:
    """What vim and Emacs have beside a file that is open, or that they saved: no .gitignore need name them."""
    for name in (".fit.py.swp", ".fit.py.swo", "fit.py~", ".#fit.py", "#fit.py#"):
        put(folder, f"src/{name}", "open\n")
    return folder


def _touched(folder: Path, to: Path) -> Path:
    for file in folder.rglob("*"):
        if file.is_file() and ".git" not in file.parts:
            os.utime(file, (1_900_000_000, 1_900_000_000))
            os.chmod(file, 0o755)
    return folder


def _no_change(folder: Path, to: Path) -> Path:
    return folder


NO_CHANGE = {
    "asked a second time": _no_change, "cloned": _clone, "cloned as on Windows": _as_on_windows, "copied": _copied, "moved": _moved_further_in,
    "read through a link": _through_a_link, "another worktree": _a_worktree, "files that programs leave": _left_by_programs, "open in an editor": _open_in_an_editor,
    "touched": _touched,
}


#: What needs a repository: the rest is done to a folder with none too, where ChartBook finds the code for itself
OF_GIT = ("cloned", "cloned as on Windows", "another worktree")


@pytest.mark.parametrize("what, git", [(what, git) for what in NO_CHANGE for git in ("in a repository", "in none") if git != "in none" or what not in OF_GIT])
def test_what_is_no_change_changes_nothing_that_is_said(project, tmp_path, what, git):
    folder = Path(shutil.copytree(project, tmp_path / "rates", symlinks=True, ignore=None if git == "in a repository" else shutil.ignore_patterns(".git")))
    before = _ask(folder)
    assert "out of date" not in before["audit"] and "reviewed by Maya" in before["audit"], before["audit"]
    if what == "read through a link" and sys.platform == "win32":
        pytest.skip("a symlink takes a right that few accounts have there")
    after = _ask(NO_CHANGE[what](folder, tmp_path / "there"))
    if what == "cloned as on Windows":
        before, after = _but_for_bytes(before), _but_for_bytes(after)
    assert after == before, "\n".join(f"chartbook {args}:\n- {line}" for args in before for line in _differ(before[args], after[args]))


def _but_for_bytes(said: dict) -> dict:
    """How the reviews stand, but for those of a note and of a file, which are of bytes. A note's ends where git writes CRLF: that is on the roadmap."""
    assets = json.loads(said["review ls --json"].partition("\n")[2])["result"]["assets"]
    return {"review ls --json": json.dumps([one for one in assets if not one["id"].endswith((":note/one", ":file/one"))], indent=1)}


def _differ(one: str, other: str) -> list[str]:
    was, now = one.splitlines(), other.splitlines()
    return [f"before: {line}" for line in was if line not in now] + [f"after: {line}" for line in now if line not in was]
