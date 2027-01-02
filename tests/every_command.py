"""One scratch computer, and every command as a person types it there: what the checks of every command run on.

The computer has two stores, three projects and a catalog. ``acme/up`` is read by ``acme/study``, which declares an asset of every
kind. The newest snapshot of both is in the store ``team`` and an older one in ``default``, so that a command which cannot see
``team`` has something older to give by mistake. ``acme/lone`` is in ``default`` alone.

:data:`COMMANDS` has a line or more for every command, with what each may change. A command that has none fails
``test_every_command_changes_only_what_it_may.py``, and once it has one it is in all of these checks:

- ``test_every_command_with_a_store_away.py``
- ``test_every_command_stopped_at_a_write.py``
- ``test_every_command_beside_another.py``
- ``test_every_command_with_a_broken_file.py``
- ``test_every_command_changes_only_what_it_may.py``
- ``test_every_command_it_names_works.py``
- ``test_every_command_by_another_path.py``

Every command runs in this process, which takes a hundredth of a second for most, and :meth:`Computer.put_back` then writes back only
what the command changed.
"""

from __future__ import annotations

import builtins
import contextlib
import errno
import functools
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import traceback
import warnings
from pathlib import Path
from typing import NamedTuple, Optional

import click
import polars as pl
import pytest
import tomli
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.refs import KIND_TABLES
from chartbook.store import FolderStore
from tests.fixtures import copy_under_test, kept_out_of_home, remove_tree
from tests.test_every_command_is_fast import STAND_IN


class Line(NamedTuple):
    """A command as it is typed, where, and what it may change."""

    args: str
    #: The places it may write in: any of "project", "up", "lone", "drawn", "home", "default", "team", "out". Empty for one that only reads
    changes: str = ""
    where: str = "study"
    #: What is typed at its questions
    typed: str = ""
    #: What it may say as it ends: 0, or 1 for one that is refused as things are
    code: int = 0


#: Every command, by its path in the tree of commands. ``{here}`` is the folder that everything is in
COMMANDS: dict[str, tuple[Line, ...]] = {
    "add": (Line("add acme/lone", "project default team"),),
    "audit": (Line("audit"), Line("audit claim/slope"), Line("audit --json"), Line("audit --impact claim/slope")),
    "catalog build": (Line("catalog build", "home"),),
    "catalog disable": (Line("catalog disable acme/lone", "home"),),
    "catalog enable": (Line("catalog enable acme/off", "home"),),
    "catalog init": (Line("catalog init --title Mine"),),
    "catalog migrate": (Line("catalog migrate", code=1),),
    "catalog open": (Line("catalog open", code=1),),
    "charts draw": (Line("charts draw", "drawn", where="drawn"),),
    "charts get": (Line("charts get chart/few#b/1", where="drawn"),),
    "claims audit": (Line("claims audit"),),
    "claims check-tex": (Line("claims check-tex paper.tex"),),
    "claims get": (Line("claims get claim/slope#slope"),),
    "claims show": (Line("claims show claim/slope"),),
    "claims unlinked": (Line("claims unlinked"), Line("claims unlinked paper.tex --all")),
    "claims write": (Line("claims write claim/slope --set slope=0.43", "project"),),
    "config": (Line("config", "home", typed="{here}/home/user/.chartbook/catalog.toml\n"),),
    "create-data-glimpses": (Line("create-data-glimpses", "project"),),
    "data get-docs": (Line("data get-docs --pipeline acme/up --dataframe returns"),),
    "data get-docs-path": (Line("data get-docs-path --pipeline acme/up --dataframe returns"),),
    "data get-path": (Line("data get-path --pipeline acme/up --dataframe returns"),),
    "docs build": (Line("docs build -f", "project"),),
    "docs open": (Line("docs open"),),
    "export tex": (Line("export tex out.tex", "project"),),
    "get-docs": (Line("get-docs acme/up"), Line("get-docs acme/up:dataframe/returns")),
    "index diff": (Line("index diff before.json after.json"),),
    "init": (Line("init", "out home", where="out", typed="\n" * 20),),
    "install agents": (Line("install agents -f", "lone home", where="lone"),),
    "install claude-skill": (Line("install claude-skill -f", "home"), Line("install claude-skill -f --project", "out", where="out")),
    "lineage": (Line("lineage"), Line("lineage --check"), Line("lineage --rehash --check"), Line("lineage --json")),
    "link": (Line("link acme/up ../up", "project"),),
    "lock": (Line("lock"), Line("lock --check")),
    "lock inputs": (Line("lock inputs", "project default team"), Line("lock inputs --update", "project default team"), Line("lock inputs --check")),
    "lock outputs": (Line("lock outputs", "lone", where="lone"), Line("lock outputs --update", "lone", where="lone"), Line("lock outputs --check")),
    "ls": (Line("ls"), Line("ls --json")),
    **{f"ls {kind}": (Line(f"ls {kind}"),) for kind in KIND_TABLES.values()},
    "ls pipelines": (Line("ls pipelines"),),
    "ls stores": (Line("ls stores"),),
    "ls versions": (Line("ls versions"),),
    "path": (Line("path dataframe/copy"), Line("path acme/up:dataframe/returns")),
    "publish": (Line("publish", "project"),),
    "push": (Line("push", code=1),),
    "restore": (Line("restore", "lone", where="lone"),),
    "review add": (Line("review add claim/slope --scope method --verdict approved --set reviewer=Maya", "project"),),
    "review ls": (Line("review ls"), Line("review ls --json")),
    "run": (
        Line("run", "project default team"), Line("run --frozen", "project"), Line("run --remake", "up", where="up"), Line("run --check"),
        Line("run", "up", where="up"),
    ),
    "search": (Line("search returns"), Line("search returns --json")),
    "snapshot": (
        Line("snapshot --store team", "project team default"), Line("snapshot --store default", "project team default"),
        Line("snapshot --store team", "up team default", where="up"),
    ),
    "store add": (Line("store add more {here}/more", "home more"),),
    "store export": (Line("store export acme/up --latest --store team --to {here}/sent", "sent"), Line("store export acme/lone --latest --to {here}/sent", "sent")),
    "store forget": (Line("store forget someone@example.edu", "home default team", typed="y\n"),),
    "store gc": (
        Line("store gc --yes --keep-days 0", "default team"), Line("store gc --dry-run"), Line("store gc --undo --yes", "default team"),
    ),
    "store import": (Line("store import {here}/bundle --store team", "team"),),
    "store info": (Line("store info"),),
    "store ls": (Line("store ls"), Line("store ls acme/up")),
    "store migrate": (Line("store migrate --dry-run --store team"),),
    "store move": (Line("store move acme/lone --to team", "default team home"), Line("store move acme/lone --to team --dry-run")),
    "store own": (Line("store own course", "course"),),
    "store remove": (Line("store remove team", "home"),),
    "store verify": (Line("store verify"),),
    "tables get": (Line("tables get table/fit#ols/beta"),),
    "tables show": (Line("tables show table/fit"),),
    "tables write": (Line("tables write fit --from-json fit.json", "project"),),
    "trust": (Line("trust", "home", where="lone"), Line("trust --list"), Line("trust --forget", "home")),
    "upgrade": (Line("upgrade", where="old", code=1), Line("upgrade --write", "old", where="old")),
}
LINES = [line for lines in COMMANDS.values() for line in lines]
READS = [line for line in LINES if not line.changes]
WRITES = [line for line in LINES if line.changes]


def commands(command=main, path=()):
    """Every command of the tree, as it is typed."""
    if isinstance(command, click.Group):
        for name, one in sorted(command.commands.items()):
            yield from commands(one, (*path, name))
        if command.invoke_without_command:
            yield " ".join(path)
    else:
        yield " ".join(path)


# --- A stop at the n-th write -------------------------------------------------------


class _Writes:
    """What is done at each write of the command that runs; an audit hook cannot be taken away, so one is switched."""

    def __init__(self):
        self.on = False
        self.under = ""
        self.seen: list[str] = []
        self.opened: set[str] = set()
        self.act = None


_writes = _Writes()
_AS_A_WRITE = {"os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate"}
#: Not a write of anyone's: the locks that a command waits at, and Python's own
_NOT_ONE = ("/locks/", "__pycache__", "/.git/")
#: Of a write that :func:`at_each_write` lists: one in ChartBook's cache, which any command may fill
_IN_THE_CACHE = (" home/cache", " home/git/")
#: Nor is what a store's writer keeps beside it while it works, and removes
_AT_WORK = "/_chartbook/tmp/"


def _folder_of(event: str, args) -> str:
    """The folder that a path is relative to: that of an open one, as ``shutil.rmtree`` removes what is in it, else the current one."""
    at = {"os.remove": 1, "os.rmdir": 1, "os.mkdir": 2, "os.rename": 2}.get(event)
    if at is None or len(args) <= at or args[at] in (None, -1):
        return ""
    if sys.platform == "darwin":
        import fcntl

        return os.fsdecode(fcntl.fcntl(args[at], fcntl.F_GETPATH, b"\0" * 1024).rstrip(b"\0"))
    return os.readlink(f"/proc/self/fd/{args[at]}")


def _at_a_write(event, args) -> None:
    if not _writes.on or threading.current_thread() is not threading.main_thread():
        return
    if event in ("open", "os.listdir", "os.scandir") and isinstance(args[0], (str, os.PathLike)):
        _writes.opened.add(os.path.abspath(args[0]))
    if event == "open":
        if not isinstance(args[0], (str, bytes, os.PathLike)) or not isinstance(args[2], int) or not args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            return
    elif event not in _AS_A_WRITE:
        return
    try:
        path = os.path.join(_folder_of(event, args), os.fsdecode(args[0]))
        path = Path(os.path.abspath(path)).as_posix()
    except (OSError, TypeError, ValueError):
        return
    if not path.startswith(_writes.under) or any(part in path for part in _NOT_ONE):
        return
    if (event == "os.mkdir" and os.path.isdir(path)) or (event == "os.remove" and not os.path.lexists(path)):
        return  # `exist_ok` and `missing_ok`: it changes nothing
    if event == "open" and os.path.isdir(path):
        return
    if event == "os.rmdir" and (not os.path.isdir(path) or os.listdir(path)):
        return  # refused
    _writes.seen.append(f"{event} {path[len(_writes.under):]}")
    if _writes.act is not None:
        _writes.on = False  # nothing that is done here is a write of the command's
        try:
            _writes.act(len(_writes.seen), event, path)
        finally:
            _writes.on = True


@functools.lru_cache(maxsize=None)
def _listen() -> None:
    sys.addaudithook(_at_a_write)


@contextlib.contextmanager
def at_each_write(under: Path, act=None):
    """Call ``act(number, event, path)`` before each write under *under* until the block ends; gives the list of them."""
    _listen()
    _writes.under, _writes.seen, _writes.opened, _writes.act, _writes.on = under.as_posix() + "/", [], set(), act, True
    try:
        yield _writes.seen
    finally:
        _writes.on = False


def ctrl_c(at: int):
    """Ctrl-C at write number *at*."""
    def act(number, event, path):
        if number == at:
            raise KeyboardInterrupt
    return act


class _Full:
    """A file that is open and takes half of what is written to it, as on a disk that fills."""

    def __init__(self, file):
        self._file = file

    def write(self, content):
        self._file.write(content[: len(content) // 2])
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), getattr(self._file, "name", None))

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def fileno(self):  # what copies by the file's number goes by `write` instead
        raise io.UnsupportedOperation("fileno")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._file.close()

    def __getattr__(self, name):
        return getattr(self._file, name)


@contextlib.contextmanager
def full_disk(at: int, under: Path):
    """A disk with no room from write number *at* on, as an ``act`` of :meth:`Computer.run`: files are made and removed there, and hold half."""
    full = []

    def act(number, event, path):
        if number >= at:
            full.append(number)
            if event in ("os.mkdir", "os.link"):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)

    def opened(file, mode="r", *args, **kwargs):
        real = the_open(file, mode, *args, **kwargs)
        if full and set("wax+") & set(mode) and not isinstance(file, int) and os.path.abspath(file).startswith(str(under)):
            return _Full(real)
        return real

    the_open = io.open
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(io, "open", opened)
        patch.setattr(builtins, "open", opened)
        accessor = getattr(pathlib, "_NormalAccessor", None)  # Python 3.10's Path has its own name for it
        if accessor is not None:
            patch.setattr(accessor, "open", staticmethod(opened))
        yield act


# --- The computer --------------------------------------------------------------------

MANIFEST_UP = """[project]
id = "acme/up"
name = "Upstream"
lock_outputs = false
[scripts]
build = "python build.py"
[dataframes.returns]
name = "Returns"
path = "_data/returns.parquet"
date_col = "day"
docs = "Daily returns."
[dataframes.parts]
name = "Parts"
path = "_data/parts/*.parquet"
[dataframes.costly]
name = "Costly"
path = "_data/costly.csv"
keep = true
"""
MANIFEST_STUDY = """[project]
id = "acme/study"
name = "Study"
tex_files = ["paper.tex"]
[scripts]
build = "python build.py"
[dependencies]
"acme/up" = {}
[dataframes.copy]
name = "Copy"
path = "_output/copy.parquet"
date_col = "day"
docs = "A copy of the returns."
[charts.plot]
name = "Plot"
path = "_output/plot.html"
docs = "How many rows there are."
depends_on = ["dataframe/copy"]
[models.ar]
path = "_output/ar.json"
metrics_path = "_output/scores.json"
docs = "A model."
[files.parameters]
path = "parameters.json"
[notes.report]
path = "report.md"
[notebooks.look]
path = "look.ipynb"
publish = true
[claims.slope]
name = "Slope"
body = "The slope is [0.42](#slope)."
data_path = "claims/slope.toml"
[tables.fit]
name = "Fit"
path = "tables/fit.toml"
"""
MANIFEST_LONE = """[project]
id = "acme/lone"
name = "Alone"
[files.big]
path = "_data/big.bin"
keep = true
[dataframes.few]
name = "Few"
path = "few.csv"
"""
#: Two charts that ChartBook draws: one is drawn as the computer is made, and the other is not yet
MANIFEST_DRAWN = """[project]
id = "acme/drawn"
name = "Drawn"
[dataframes.few]
name = "Few"
path = "few.csv"
sources = ["FRED"]
[charts.few]
name = "Few"
data = "dataframe/few"
x = "a"
y = ["b"]
[charts.new]
name = "New"
data = "dataframe/few"
x = "a"
y = ["b"]
"""
BUILD_UP = """import shutil
from pathlib import Path
state = Path("state.txt").read_text().strip()
pool = Path({pool!r})
shutil.rmtree("_data/parts", ignore_errors=True)
shutil.copytree(pool / state, "_data/parts")
shutil.copyfile(pool / state / "part-0.parquet", "_data/returns.parquet")
if not Path("_data/costly.csv").exists():
    shutil.copyfile(pool / (state + ".csv"), "_data/costly.csv")
"""
BUILD_STUDY = """import shutil
from pathlib import Path
state = Path("state.txt").read_text().strip()
pool = Path({pool!r})
Path("_output").mkdir(exist_ok=True)
shutil.copyfile(pool / state / "part-0.parquet", "_output/copy.parquet")
Path("_output/plot.html").write_text("<html><body>" + state + "</body></html>", encoding="utf-8")
Path("_output/ar.json").write_text('{{"beta": 0.42}}', encoding="utf-8")
Path("_output/scores.json").write_text('{{"r2": 0.1}}', encoding="utf-8")
"""
MANIFEST_OLD = """[project]
id = "acme/old"
name = "Of 0.6"  # as its owner wrote it
claims = ["claims/one.toml"]
[dataframes.few]
path = "few.csv"
[charts.line]
path = "line.png"
dataframe = "few"
"""
NOTEBOOK = {
    "cells": [
        {"cell_type": "markdown", "metadata": {}, "source": ["# A look\n"], "id": "a"},
        {"cell_type": "code", "metadata": {}, "source": ["1 + 1"], "id": "b", "execution_count": 1,
         "outputs": [{"output_type": "execute_result", "execution_count": 1, "metadata": {}, "data": {"text/plain": ["2"]}}]},
    ],
    "metadata": {}, "nbformat": 4, "nbformat_minor": 5,
}


def _index(state: int) -> str:
    """A site's index.json with a record of each kind that ``index diff`` compares by what is in it, in one of two states."""
    of = {"content_hash": "sha256:" + f"{state}" * 64, "pinned_hash": "sha256:" + f"{state}" * 64}
    return json.dumps({"schema": "chartbook/index/v1", "root": "acme/study", "records": [
        {"kind": "Pipeline", "id": "acme/study", "dependencies": [{"id": "acme/up", "pinned_hash": of["pinned_hash"]}],
         "snapshots": [{"commit": f"{state}" * 40, "made_at": f"2026-10-0{state}T00:00:00Z"}]},
        {"kind": "Dataframe", "id": "acme/study:dataframe/copy", "content_hash": of["content_hash"], "row_count": state,
         "date_range": {"first": "2026-01-01", "last": f"2026-01-0{state}"}, "columns": [{"name": "day"}, {"name": f"ret{state}"}]},
        {"kind": "Model", "id": "acme/study:model/ar", "content_hash": of["content_hash"], "metrics": {"r2": 0.1 * state},
         "versions": [{"version": f"v{state}", "content_hash": of["content_hash"]}]},
        {"kind": "Claim", "id": "acme/study:claim/slope", "content_hash": of["content_hash"], "values": {"slope": 0.4 + state}, "body": f"It is {state}."},
    ]}) + "\n"


#: What is new in each run: a time, a hash, a number drawn at random
OF_THE_MOMENT = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:?\d\d:?\d\d(\.\d+)?Z?|\d{8}T\d{6}Z?|(?<![0-9a-zA-Z])[0-9a-f]{12,64}(?![0-9a-zA-Z])")


def without_times(said: str) -> str:
    """What a command said, without what is of the moment: to be compared with what it said another time, which may be after midnight."""
    said = re.sub(r"\b\d{4}-\d\d-\d\d (?=UTC\b)", "", said)
    said = re.sub(r"\d+ (second|minute|hour)s? ago|\d+(\.\d+)? ?s\b|\d\d:\d\d(:\d\d)?|just now", "", OF_THE_MOMENT.sub("", said))
    return re.sub(r"\b[0-9a-f]{7,64}\b", "", said)


class Ended(NamedTuple):
    """How a command ended."""

    line: Line
    code: int
    said: str
    #: The traceback a person would see, else ""
    crash: str
    #: Each of its writes, in order: ``os.rename study/chartbook.lock.….tmp``
    wrote: list
    #: Each file and folder that it opened
    opened: set

    @property
    def wrote_outside_the_cache(self) -> list[str]:
        return [one for one in self.wrote if not any(place in one for place in (*_IN_THE_CACHE, _AT_WORK))]


@contextlib.contextmanager
def _warnings_said():
    """Print each warning as a new Python does: pytest keeps them to itself, and Python says one only once."""
    def said(message, category, filename, lineno, file=None, line=None):
        click.echo(f"{category.__name__}: {message}", err=True)

    with warnings.catch_warnings():
        warnings.simplefilter("default")
        warnings.showwarning = said
        yield


class Computer:
    """The scratch computer. All that a command may change is under :attr:`here`."""

    def __init__(self, root: Path):
        self.root = root
        self.here = root / "here"
        self.home = self.here / "home"
        self.user = self.home / "user"
        self.up, self.study, self.lone, self.out = (self.here / name for name in ("up", "study", "lone", "out"))
        self.team, self.default = self.here / "team", self.user / ".chartbook" / "store"
        self.cache = self.home / "cache"
        self.stores = {"default": self.default, "team": self.team, "course": self.here / "course"}
        self._kept: dict = {}  # each path -> what it looked like when it was put there
        self._empty: list = []

    # --- The person ---

    @contextlib.contextmanager
    def as_the_person(self):
        from chartbook import config
        from chartbook.writers import react

        with kept_out_of_home(self.home), pytest.MonkeyPatch.context() as patch:
            for variable in ("CHARTBOOK_STORE", "CHARTBOOK_TRUST", *config.SITE_ENV_VARS.values()):
                patch.delenv(variable, raising=False)
            git = self.home / "gitconfig"
            git.write_text("[user]\n\tname = Maya Example\n\temail = maya@example.invalid\n[core]\n\tautocrlf = false\n", encoding="utf-8", newline="\n")
            patch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
            patch.setattr(react, "shell_path", lambda: self.root / "shell")
            # And in a program of its own, which each snapshot's site is built by
            _write(self.root / "stand-in" / "sitecustomize.py", STAND_IN.format(shell=str(self.root / "stand-in")))
            shutil.copytree(self.root / "shell", self.root / "stand-in" / react.SHELL_DIR, dirs_exist_ok=True)
            patch.setenv("PYTHONPATH", copy_under_test(self.root / "stand-in"))
            patch.setattr("webbrowser.open", lambda url: True)
            yield self

    def forget_what_was_read(self) -> None:
        """Empty what ChartBook remembers for one process: the next command is a new one."""
        for module in [module for name, module in sys.modules.items() if name.partition(".")[0] == "chartbook" and module]:
            for name, value in list(vars(module).items()):
                if isinstance(value, functools._lru_cache_wrapper):
                    value.cache_clear()
                elif isinstance(value, (dict, set, list)) and name.startswith("_") and not name.startswith("__"):
                    # One that was empty when its module was read is a memory; a table of ChartBook's own was not
                    if (module.__name__, name) in _memories():
                        value.clear()

    def folder(self, line: Line) -> Path:
        return self.here / line.where

    def run(self, line: Line, act=None) -> Ended:
        """Type *line*, with *act* before each of its writes (:func:`at_each_write`)."""
        self.forget_what_was_read()
        args = [word.replace("{here}", str(self.here)) for word in line.args.split()]
        with pytest.MonkeyPatch.context() as patch:
            patch.chdir(self.folder(line))
            if line.typed:  # by a person at a terminal: elsewhere nothing is asked
                patch.setattr("chartbook.cli._needs_an_answer", lambda why, *answers: None)
                patch.setattr("chartbook.cli._can_ask", lambda: True)
            with _warnings_said(), at_each_write(self.here, act) as wrote:
                ended = CliRunner().invoke(main, args, input=line.typed.replace("{here}", str(self.here)))
        crash = ""
        if ended.exception is not None and not isinstance(ended.exception, SystemExit):
            last = traceback.extract_tb(ended.exc_info[2])[-1]
            crash = f"{ended.exception!r:.300} at {Path(last.filename).name}:{last.lineno}"
        return Ended(line, ended.exit_code, ended.output, crash, wrote, _writes.opened)

    def git(self, folder: Path, *args: str) -> None:
        subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)

    def commit(self, folder: Path) -> None:
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "--allow-empty", "-m", "Work")

    # --- How it is, and how it was ---

    def look(self, opened: bool = False) -> dict:
        """Every file, folder and link, by what tells that one was written: not its bytes. A folder that may not be read is opened first if *opened*, else has nothing in it."""
        found = {}
        waiting = [str(self.here)]
        while waiting:
            folder = waiting.pop()
            if sys.platform != "win32" and not os.access(folder, os.R_OK | os.X_OK):
                if not opened:
                    continue
                os.chmod(folder, 0o700)
                found[folder] = ("folder", 0o700)
            with os.scandir(folder) as entries:
                for entry in entries:
                    said = entry.stat(follow_symlinks=False)
                    if entry.is_symlink():
                        found[entry.path] = ("link", os.readlink(entry.path))
                    elif entry.is_dir(follow_symlinks=False):
                        found[entry.path] = ("folder", stat.S_IMODE(said.st_mode))
                        if entry.name != "__pycache__":
                            waiting.append(entry.path)
                    elif not entry.path.endswith(os.path.join(".git", "index")):
                        found[entry.path] = ("file", said.st_size, said.st_mtime_ns, said.st_ctime_ns, stat.S_IMODE(said.st_mode))
        return found

    def keep(self) -> None:
        """Take the computer as it is now for what :meth:`put_back` makes of it."""
        kept = self.root / "kept"
        if kept.exists():
            remove_tree(kept)
        shutil.copytree(self.here, kept, symlinks=True)
        self._kept = self.look()

    def _in_kept(self, path: str) -> str:
        return str(self.root / "kept") + path[len(str(self.here)):]

    def put_back(self) -> None:
        """Make everything what it was at :meth:`keep`, by writing only what is not."""
        now = self.look(opened=True)
        gone = sorted(path for path in self._kept if now.get(path) != self._kept[path])
        for path, what in now.items():
            if what[0] == "folder" and what != self._kept.get(path):  # one that was made read-only lets nothing in or out
                os.chmod(path, 0o700)
        for path in sorted(now, reverse=True):
            was, one = self._kept.get(path), now[path]
            if was == one or (was is not None and was[0] == one[0] == "folder"):
                continue
            if one[0] == "folder":
                os.rmdir(path)
            else:
                if one[0] == "file":
                    os.chmod(path, 0o600)
                os.unlink(path)
        for path in gone:
            what = self._kept[path]
            if what[0] == "folder":
                os.makedirs(path, exist_ok=True)
            elif what[0] == "link":
                os.symlink(what[1], path)
            else:
                shutil.copy2(self._in_kept(path), path)
                said = os.lstat(path)
                self._kept[path] = ("file", said.st_size, said.st_mtime_ns, said.st_ctime_ns, stat.S_IMODE(said.st_mode))
        for path in gone:
            if self._kept[path][0] == "folder":
                os.chmod(path, self._kept[path][1])
        # git writes its index whenever it is asked anything, so `look` leaves it out. One that had more written in its
        # repository, a commit or what `git add` takes, holds files that the commit now put back does not
        written = {path for path in (*now, *gone) if now.get(path) != self._kept.get(path)}
        inside = os.sep + ".git" + os.sep
        for repository in {path.partition(inside)[0] for path in written if inside in path}:
            index = os.path.join(repository, ".git", "index")
            if os.path.isfile(self._in_kept(index)) and os.path.isdir(os.path.dirname(index)):
                shutil.copy2(self._in_kept(index), index)

    def changed(self, since: Optional[dict] = None) -> list[str]:
        """What is not as it was at :meth:`keep` (or at *since*, a :meth:`look`), from :attr:`here`: no cache, and nothing of git's own.

        In a store, a file written again with the same bytes is one too: a synced folder sends it to everyone.
        """
        found = []
        now = self.look()
        before = self._kept if since is None else since
        for path in sorted(now.keys() | before.keys()):
            one, was = now.get(path), before.get(path)
            if one == was:
                continue
            name = Path(path).relative_to(self.here)
            if self.is_cache(name) or ".git" in name.parts or "__pycache__" in name.parts:
                continue
            if one and was and one[0] == was[0] == "file":
                in_a_store = any(Path(path).is_relative_to(store) for store in self.stores.values())
                if since is None and not (in_a_store and one[2] != was[2]) and Path(path).read_bytes() == Path(self._in_kept(path)).read_bytes():
                    continue
            elif one and was and one[0] == was[0] == "folder":
                continue
            found.append(name.as_posix())
        return found

    def opened_to_others(self) -> list[str]:
        """The files that were their owner's alone at :meth:`keep`, and that others may read or write now."""
        now = self.look()
        return [path for path, was in self._kept.items() if was[0] == "file" and not was[-1] & 0o077 and path in now and now[path][-1] & 0o077]

    def changed_files(self) -> dict:
        """Each file of :meth:`changed` by a name that is the same in two runs, which has no time, hash or number drawn at random: names on disk.

        Without what says nothing of what a command did: what a store's writer keeps beside it while it works, a store's words for a
        person who looks in it, which run of ``store gc`` moved what is in the trash, and the two notes that a stopped ``store gc`` or
        ``store move`` may leave of a snapshot whose files it did take: where it was made, and that it was cleared.
        """
        found: dict = {}
        for name in self.changed():
            file = str(self.here / name)
            if os.path.isdir(file) or self._kept.get(file, " ")[0] == "folder" or _AT_WORK in name or name.endswith(("/README.txt", "/gc.json", "/CLEARED.txt"))\
                    or "/_chartbook/origins/" in name:
                continue
            plain = re.sub(r"/_chartbook/trash/[^/]+", "/_chartbook/trash/*", name)
            found.setdefault(OF_THE_MOMENT.sub("*", plain), []).append(name)
        return found

    @staticmethod
    def is_cache(name: Path) -> bool:
        return name.parts[:2] in (("home", "cache"), ("home", "git"))

    def place(self, name: str) -> str:
        """Which of the places of :class:`Line` a changed file is in."""
        first = name.split("/")[0]
        if name.startswith("home/user/.chartbook/store/") or name == "home/user/.chartbook/store":
            return "default"
        return {"study": "project"}.get(first, first)

    def difference(self) -> dict:
        """What is not as it was at :meth:`keep`, with its bytes: what :meth:`make_differ` writes. For a moment of a command that goes on."""
        now, found = self.look(), {}
        for path in now.keys() | self._kept.keys():
            one = now.get(path)
            if one != self._kept.get(path):
                with contextlib.suppress(OSError):  # Windows does not let a file be read that is open as this command has it
                    found[path] = one and (one[0], Path(path).read_bytes() if one[0] == "file" else one[1], one[-1], one[2] if one[0] == "file" else 0)
        return found

    def make_differ(self, found: dict) -> None:
        for path in sorted((path for path, one in found.items() if one is None), reverse=True):
            if os.path.isdir(path) and not os.path.islink(path):
                os.rmdir(path)
            elif os.path.lexists(path):
                os.chmod(path, 0o600)
                os.unlink(path)
        for path, one in sorted((path, one) for path, one in found.items() if one is not None):
            what, held, mode, written = one
            if what == "folder":
                os.makedirs(path, exist_ok=True)
            elif what == "link":
                os.symlink(held, path)
            else:
                if os.path.lexists(path):
                    os.chmod(path, 0o600)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                Path(path).write_bytes(held)
                os.utime(path, ns=(written, written))
                os.chmod(path, mode)
        # git's index is in no :meth:`look`, and what was committed meanwhile is in none that was kept
        inside = os.sep + ".git" + os.sep
        for repository in {path.partition(inside)[0] for path, one in found.items() if inside in path and one is not None}:
            self.git(Path(repository), "reset", "-q")

    # --- What must hold ---

    def snapshots(self) -> dict:
        """Every snapshot that has a record, by store, pipeline and when it was made, with its files' hashes. Each is whole, or this fails."""
        found = {}
        for store, root in self.stores.items():
            if not (root / "store.json").is_file():
                continue
            for record in FolderStore(root).records():
                assert record.readable, f"{store}: {record.path} cannot be read"
                said = json.loads(Path(record.path).read_text(encoding="utf-8"))
                files = {}
                for content in [one["content_hash"] for one in said["records"] if one.get("content_hash")]:
                    kept = [file for asset in record.assets_of(content) for file in asset.files]
                    assert kept, f"{store}: {record.path} names {content}, and has no file of it"
                    for file in kept:
                        assert Path(file.location).is_file(), f"{store}: {record.path} names {file.path}, which is not there"
                        files[file.path] = hashlib.sha256(Path(file.location).read_bytes()).hexdigest()
                        assert file.content_hash.split(":")[-1] == files[file.path], f"{store}: {record.path}: {file.path} is not the file it was"
                found[store, record.pipeline, record.made_at] = files
        return found

    def not_whole(self) -> list[str]:
        """The TOML and JSON files of the projects, the home and the stores that are cut short."""
        wrong = []
        for path in self.changed():
            file = self.here / path
            if not file.is_file():
                continue
            content = file.read_bytes()
            try:
                if file.suffix == ".toml":
                    tomli.loads(content.decode("utf-8"))
                    if not content and (self.root / "kept" / path).is_file():
                        raise ValueError("it is empty")
                elif file.suffix in (".json", ".ipynb") or file.name == "chartbook.lock":
                    json.loads(content.decode("utf-8"))
            except ValueError as error:
                wrong.append(f"{path} is cut short ({error})")
        return wrong

    def pins(self) -> dict:
        """The snapshot of each dependency that acme/study's lockfile names, by when it was made."""
        lock = self.study / "chartbook.lock"
        said = json.loads(lock.read_text(encoding="utf-8")) if lock.is_file() else {}
        return {one["id"]: one.get("snapshot") for one in (said.get("inputs") or {}).get("dependencies", [])}


@functools.lru_cache(maxsize=None)
def a_process_that_is_gone() -> int:
    """The number of a process that has ended: whose what a killed command left is."""
    if sys.platform == "win32":
        return 0x7FFFFFF0  # one that Windows never comes to: it gives the number of a process that ended to the next one
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    return gone.pid


@functools.lru_cache(maxsize=None)
def _memories() -> frozenset:
    """The module-level tables of ChartBook that are empty when it is imported: asked of a new Python, for this one has read things."""
    ask = (
        "import importlib, json, pkgutil, chartbook\n"
        "for one in pkgutil.walk_packages(chartbook.__path__, 'chartbook.'):\n"
        "    try:\n        importlib.import_module(one.name)\n    except Exception:\n        pass\n"
        "import sys\n"
        "print(json.dumps([[name, key] for name, module in list(sys.modules.items()) if name.partition('.')[0] == 'chartbook'"
        " for key, value in vars(module).items() if isinstance(value, (dict, set, list)) and not value]))"
    )
    said = subprocess.run([sys.executable, "-c", ask], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return frozenset(tuple(one) for one in json.loads(said))


def _write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")


def new_computer(root: Path) -> Computer:
    """Build it all, by the commands a person would type."""
    from chartbook.writers import react

    computer = Computer(root)
    pool = root / "pool"
    for state in range(5):
        (pool / str(state)).mkdir(parents=True)
        frame = pl.DataFrame({"day": [f"2026-01-{day + 1:02}" for day in range(state + 1)], "ret": [day / 7 for day in range(state + 1)]})
        frame = frame.with_columns(pl.col("day").str.to_date())
        for part in range(state + 1):
            frame.write_parquet(pool / str(state) / f"part-{part}.parquet")
        frame.write_csv(pool / f"{state}.csv")
    for name in (*react.SHELL_FILES, "assets/app.js"):
        _write(root / "shell" / name, f"/* {name} */\n")
    files = {
        "up/chartbook.toml": MANIFEST_UP, "up/build.py": BUILD_UP.format(pool=str(pool)), "up/state.txt": "0\n", "up/README.md": "# Upstream\n",
        "study/chartbook.toml": MANIFEST_STUDY, "study/build.py": BUILD_STUDY.format(pool=str(pool)), "study/state.txt": "0\n",
        "study/README.md": "# Study\n\nWhat it is about.\n", "study/claims/slope.toml": "slope = 0.42\n", "study/tables/fit.toml": "[ols]\nbeta = 0.42\n",
        "study/fit.json": '{"ols": {"beta": 0.43}}\n', "study/paper.tex": "\\cbcheck{0.42}{claim/slope#slope}\n", "study/report.md": "# Report\n\nWords.\n",
        "study/parameters.json": '{"n": 3}\n', "study/look.ipynb": json.dumps(NOTEBOOK, indent=1) + "\n",
        "study/before.json": _index(1), "study/after.json": _index(2),
        "lone/chartbook.toml": MANIFEST_LONE, "lone/few.csv": "a,b\n1,2\n", "lone/README.md": "# Alone\n", "lone/_data/big.bin": "it took days\n",
        "drawn/chartbook.toml": MANIFEST_DRAWN, "drawn/few.csv": "a,b\n1,2\n2,3\n", "drawn/README.md": "# Drawn\n",
        "old/chartbook.toml": MANIFEST_OLD, "old/claims/one.toml": '[claims.one]\nderived_from = ["dataframe/few"]\nbody = "One."\n',
        "home/system-settings.toml": '[site]\nwriter = "react"\n', "more/.keep": "",
    }
    for name, text in files.items():
        _write(computer.here / name, text)
    computer.out.mkdir()
    computer.team.mkdir()

    def typed(folder: str, *lines: str) -> None:
        for args in lines:
            ended = computer.run(Line(args, where=folder))
            assert ended.code == 0 and not ended.crash, f"{folder}: chartbook {args}: {ended.crash}{ended.said}"

    with computer.as_the_person():
        for folder in (computer.up, computer.study, computer.lone):
            _write(folder / ".gitignore", "_data/\n_output/\n_docs/\ndocs/\nchartbook.links.toml\n")
            computer.git(folder, "init", "-q", "-b", "main")
        typed("up", "store add team {here}/team", "trust")
        typed("study", "trust")
        typed("lone", "trust")
        typed("drawn", "charts draw few")
        computer.commit(computer.lone)
        typed("lone", "snapshot --as-is --store default", "trust --forget", "store export acme/lone --latest --to {here}/bundle")
        (computer.lone / "_data" / "big.bin").unlink()  # for `restore` to put back

        def upstream(state: int, store: str) -> None:
            """A snapshot of acme/up with other rows, whose files no run built."""
            for file in ("_data/parts", "_data/costly.csv"):
                shutil.rmtree(computer.up / file) if (computer.up / file).is_dir() else (computer.up / file).unlink(missing_ok=True)
            shutil.copytree(pool / str(state), computer.up / "_data" / "parts")
            shutil.copyfile(pool / str(state) / "part-0.parquet", computer.up / "_data" / "returns.parquet")
            # The same each time: a snapshot that holds another version of it is kept by every `store gc`
            shutil.copyfile(pool / "3.csv", computer.up / "_data" / "costly.csv")
            _write(computer.up / "state.txt", f"{state}\n")
            computer.commit(computer.up)
            typed("up", f"snapshot --as-is --store {store}{'' if state == 4 else ' --complete'}")  # which builds on none, so that one may go

        upstream(0, "team")
        upstream(1, "team")
        typed("up", "store gc --yes --keep-days 0")  # the first is in the trash, for `store gc --undo`; the second goes with the next gc
        upstream(2, "default")
        typed("study", "review add claim/slope --scope text --set reviewer=Maya --set verdict=approved")
        for state, store in ((3, "default"), (4, "team")):
            upstream(state, "team")
            if state == 4:
                break  # and the pin of acme/study is of the one before
            _write(computer.study / "state.txt", f"{state}\n")
            typed("study", "lock inputs", "run", "lock outputs --update")
            computer.commit(computer.study)
            typed("study", "run", "snapshot --store default")
            _write(computer.study / "report.md", "# Report\n\nMore words.\n")
            computer.commit(computer.study)
            typed("study", "run", "snapshot --store team", "docs build -f")
        typed("up", "run --remake", "catalog disable acme/off")
        # A store with nothing in it yet that another person made
        marker = json.loads((computer.team / "store.json").read_text(encoding="utf-8"))
        _write(computer.here / "course" / "store.json", json.dumps({**marker, "owner": "someone@example.edu"}) + "\n")
        typed("up", "store add course {here}/course")
        # Another person's note of a lockfile, for `store forget`
        note = next(iter((computer.team / "_chartbook" / "roots").glob("*.json")))
        said = {**json.loads(note.read_text(encoding="utf-8")), "person": "someone@example.edu"}
        _write(note.with_name("0" * 32 + ".json"), json.dumps(said) + "\n")
        # Work that no snapshot has yet, for `snapshot` to take
        _write(computer.study / "report.md", "# Report\n\nAnd more.\n")
        computer.commit(computer.study)
        typed("study", "run")
        # Kept to oneself: who writes one of these again is to leave it so
        for file in [*(computer.user / ".chartbook").glob("*.toml"), *computer.study.rglob("*.toml"), *computer.study.glob("chartbook.l*")]:
            os.chmod(file, 0o600)
        computer.keep()
    return computer


def sampled(count: int, most: int) -> list[int]:
    """At most *most* of the numbers 1 to *count*, evenly, with the first and the last; all of them with ``CHARTBOOK_EVERY_WRITE=1``."""
    if count <= most or os.environ.get("CHARTBOOK_EVERY_WRITE"):
        return list(range(1, count + 1))
    return sorted({1 + round(step * (count - 1) / (most - 1)) for step in range(most)})


# --- Another command, in a process of its own ------------------------------------------

#: Says when it is about to wait for a lock, and when it has it: what waits for the command that holds one is not slow
_BESIDE = """
import os, sys, webbrowser
said = open(os.environ["SAID_TO"], "a", encoding="utf-8", buffering=1)
if os.name == "nt":
    import msvcrt as module
    name = "locking"
else:
    import fcntl as module
    name = "flock"
real = getattr(module, name)
def locked(*args):
    print("waits", file=said)
    try:
        return real(*args)
    finally:
        print("goes on", file=said)
setattr(module, name, locked)
webbrowser.open = lambda url: True
from pathlib import Path
from chartbook import store
from chartbook.writers import react
react.shell_path = lambda: Path(os.environ["SHELL_FILES"])
store.today = lambda: os.environ["TESTS_DAY"]  # the day of the whole run, as in the tests' own process (tests/conftest.py)
from chartbook.cli import main
main.main(args=sys.argv[1:], prog_name="chartbook")
"""


class Beside:
    """A command that runs beside another, in a process of its own (:meth:`Computer.start`)."""

    def __init__(self, computer: Computer, line: Line):
        self.said_to = computer.root / "beside.txt"
        self.said_to.write_text("", encoding="utf-8")
        self.output = open(computer.root / "beside-output.txt", "w+", encoding="utf-8", errors="replace")
        self.process = subprocess.Popen(
            [sys.executable, "-c", _BESIDE, *(word.replace("{here}", str(computer.here)) for word in line.args.split())],
            cwd=computer.folder(line), env={**os.environ, "SAID_TO": str(self.said_to), "SHELL_FILES": str(computer.root / "shell"), "PYTHONIOENCODING": "utf-8"},
            stdin=subprocess.DEVNULL, stdout=self.output, stderr=subprocess.STDOUT,
        )

    def ended_or_waits(self, seconds: float = 60) -> None:
        """Wait until it has ended, or waits for a lock that another holds."""
        until, waited = time.monotonic() + seconds, 0
        while self.process.poll() is None and time.monotonic() < until:
            said = self.said_to.read_text(encoding="utf-8").split("\n")
            waited = waited + 1 if said[-2:-1] == ["waits"] else 0
            if waited > 10:
                return
            time.sleep(0.02)

    def ended(self, line: Line) -> Ended:
        try:
            code = self.process.wait(120)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = -1
        self.output.seek(0)
        said = self.output.read()
        self.output.close()
        crash = "did not end" if code == -1 else said[-600:] if "Traceback (most recent call last)" in said else ""
        return Ended(line, code, said, crash, [], set())
