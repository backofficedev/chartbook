"""Every command has a budget: what it opens, how often it asks git, and what it imports.

``test_cli_speed.py`` holds the commands that read a catalog to theirs. This holds every command to one,
those that work in a project too, and :class:`TestEveryCommandHasABudget` fails for a new command
until it has one here, or a reason to have none.

A budget is a count, made by Python's own audit hooks in the command's own process: a count is the same
on a slow runner. Each command has a ceiling in seconds too, a loose one, for a cost that is none of these. Each command is run beside a small store and beside one of three
times as many pipelines. What works in one project may open no more files in the second, since nothing
there is the project's; what lists the store may open more in proportion, and no more than that.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple, Optional

import click
import pytest

from chartbook.cli import main
from chartbook.refs import KIND_TABLES
from chartbook.writers import react
from tests.fixtures import copy_under_test
from tests.test_cli_speed import HEAVY_MODULES, _build_catalog, _cli_env

SMALL, LARGE = 4, 12  # pipelines in the store besides the two projects' own

#: Runs one command and writes what it cost: files opened by where they are, folders listed, files looked at, programs started, imports
#: Run by each Python as it starts, those that build the snapshots' own sites too: a checkout may have no built React
#: shell, and the counts must not depend on it. tests/test_writer_react.py has a stand-in of the same files
STAND_IN = '''
import importlib.resources, sys
from pathlib import Path
packaged = importlib.resources.files
def files(package):
    return Path({shell!r}) if sys._getframe(1).f_code.co_name == "shell_path" else packaged(package)
importlib.resources.files = files
'''

PROBE = """
import json, os, re, sys
where = json.loads(os.environ["PROBE_WHERE"])
counts = {name: 0 for name in where}
counts.update(programs=0, git=0, stats=0)
started = []
opened = []
opening = [None]
def whole(path):
    try:
        return os.path.normcase(os.path.abspath(os.fsdecode(path)))
    except (TypeError, ValueError):
        return None
def place(path):
    path = whole(path)
    return path and next((name for name, folder in where.items() if path.startswith(folder)), None)
def hook(event, args):
    if event in ("open", "os.listdir", "os.scandir") and args and not isinstance(args[0], int):
        # An open() that is given an opener tells of two: itself, and the opener's os.open, whose mode is None. It is one
        again = event == "open" and args[1] is None and opening[0] == args[0]
        opening[0] = args[0] if event == "open" and args[1] is not None else None
        name = place(args[0] if args[0] is not None else ".")
        if name and not again:
            counts[name] += 1
            # Which one, for the message of a budget that is passed: the place's name, then the path inside it
            opened.append(("" if event == "open" else "list ") + name + ":" + whole(args[0] if args[0] is not None else ".")[len(where[name]):].replace(os.sep, "/"))
    elif event == "subprocess.Popen":
        words = args[1] if isinstance(args[1], (list, tuple)) else re.findall(r'"[^"]*"|\\S+', str(args[1]))  # Windows gives one line
        first = os.path.basename(str(words[0]).strip('"')).lower()
        if first == "cmd.exe" and str(words[-1]).strip('"') == "ver":
            return  # Python 3.10's own, for platform.system(): the later ones ask Windows itself
        counts["git" if first in ("git", "git.exe") else "programs"] += 1
        started.append(" ".join(map(str, words))[:120])
def looked(ask):
    # No audit event tells of a stat, which is what a folder on a network or on Windows is slowest at
    def counted(path, *args, **kwargs):
        # Path.resolve() looked once more before Python 3.13, to see a link that leads to itself: Python's cost, not a command's
        by = sys._getframe(1).f_back if sys.version_info < (3, 13) else None
        if not isinstance(path, int) and place(path) and not (by and by.f_code.co_name == "resolve" and "pathlib" in by.f_code.co_filename):
            counts["stats"] += 1
        return ask(path, *args, **kwargs)
    return counted
os.stat, os.lstat = looked(os.stat), looked(os.lstat)
from chartbook.cli import main
sys.addaudithook(hook)
code = 0
try:
    main.main(args=sys.argv[1:], prog_name="chartbook", standalone_mode=True)
except SystemExit as stop:
    code = stop.code or 0
with open(os.environ["PROBE_OUT"], "w", encoding="utf-8") as f:
    json.dump({"code": code, **counts, "started": started, "opened": opened, "modules": [m for m in json.loads(os.environ["PROBE_HEAVY"]) if m in sys.modules]}, f)
sys.exit(code)
"""


class World(NamedTuple):
    """A scratch computer: a store with other people's pipelines in it, and two projects, one of which reads the other."""

    root: Path
    project: Path
    upstream: Path
    catalog: Path
    env: dict


def _write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")


BUILD_UPSTREAM = """
from pathlib import Path
import polars as pl
Path("_data").mkdir(exist_ok=True)
pl.DataFrame({"day": ["2026-01-01", "2026-01-02"], "ret": [0.01, 0.02]}).with_columns(pl.col("day").str.to_date()).write_parquet("_data/returns.parquet")
"""
BUILD_PROJECT = """
from pathlib import Path
from chartbook import data
Path("_output").mkdir(exist_ok=True)
rows = data.load("acme/up:returns").collect().height
data.load("acme/up:returns").collect().write_parquet("_output/copy.parquet")
Path("_output/plot.html").write_text(f"<html><body>{rows}</body></html>", encoding="utf-8")
"""
MANIFEST_UPSTREAM = """
[project]
id = "acme/up"
name = "Upstream"
readme = "README.md"
[scripts]
build = "python build.py"
[dataframes.returns]
name = "Returns"
path = "_data/returns.parquet"
date_col = "day"
docs = "Daily returns."
"""
MANIFEST_PROJECT = """
[project]
id = "acme/study"
name = "Study"
requires_chartbook = ">=0.9.2.dev0"
readme = "README.md"
tex_files = ["paper.tex"]
[scripts]
build = "python build.py"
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
[claims.slope]
name = "Slope"
body = "The slope is [0.42](#slope)."
data_path = "claims/slope.toml"
[tables.fit]
name = "Fit"
path = "tables/fit.toml"
"""


def _world(root: Path, n_pipelines: int) -> World:
    catalog, store = _build_catalog(root / "others", n_pipelines=n_pipelines, n_snaps=2)
    env = _cli_env(root)
    # As a person has it: the suite asks for another site writer by a variable, and for more
    kept = ("CHARTBOOK_CACHE", "CHARTBOOK_SYSTEM_SETTINGS")
    env = {name: value for name, value in env.items() if name in kept or not name.startswith(("CHARTBOOK_", "GIT_"))}
    # The store's owner is who git says: without a name, `store gc` and what counts for it look at nothing
    _write(Path(env["HOME"]) / ".gitconfig", "[user]\n\tname = t\n\temail = t@example.invalid\n[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n")
    env.pop("CLAUDE_CONFIG_DIR", None)  # the skill goes in this computer's home: two computers of one test shared a folder, and raced
    env["CHARTBOOK_STORE"] = str(store)
    env["CHARTBOOK_GIT_CACHE"] = str(root / "clones")
    env["GIT_CONFIG_GLOBAL"], env["GIT_CONFIG_NOSYSTEM"] = str(Path(env["HOME"]) / ".gitconfig"), "1"  # nothing of this computer's own
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    _write(root / "stand-in" / "sitecustomize.py", STAND_IN.format(shell=str(root / "shell")))
    for name in (*react.SHELL_FILES, "assets/app.js"):
        _write(root / "shell" / react.SHELL_DIR / name, f"/* {name} */\n")
    up, study = root / "up", root / "study"
    _write(up / "chartbook.toml", MANIFEST_UPSTREAM)
    _write(up / "build.py", BUILD_UPSTREAM)
    _write(up / "README.md", "# Upstream\n\nDaily returns.\n")
    _write(study / "chartbook.toml", MANIFEST_PROJECT)
    _write(study / "build.py", BUILD_PROJECT)
    _write(study / "README.md", "# Study\n\nWhat it is about.\n")
    _write(study / "claims" / "slope.toml", "slope = 0.42\n")
    _write(study / "tables" / "fit.toml", "[ols]\nbeta = 0.42\n")
    _write(study / "fit.json", '{"ols": {"beta": 0.42}}\n')
    _write(study / "paper.tex", "\\cbcheck{0.42}{claim/slope#slope}\n")
    world = World(root, study, up, catalog, env)
    _done(world, root, "store", "own", "default")  # made by this process, as another person: `store gc` would skip it
    for folder in (up, study):
        _write(folder / ".gitignore", "_data/\n_output/\ndocs/\n_docs/\n")
        _git(world, folder, "init", "-q", "-b", "main")
        _done(world, folder, "trust")
        if folder is study:
            _done(world, folder, "add", "acme/up")
        _done(world, folder, "run")
        _commit(world, folder)
        _done(world, folder, "run")
        _done(world, folder, "snapshot")
    return world


def _git(world: World, folder: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=folder, env=world.env, check=True, capture_output=True)


def _commit(world: World, folder: Path) -> None:
    _git(world, folder, "add", "-A")
    _git(world, folder, "commit", "-q", "--allow-empty", "-m", "Work")


def _done(world: World, folder: Path, *args: str) -> None:
    measured = _measure(world, args, folder)
    assert measured["code"] == 0, f"chartbook {' '.join(args)}: {measured['said']}"


def _measure(world: World, args, folder: Optional[Path] = None) -> dict:
    """What one command cost, in a process of its own."""
    folder = folder or world.project
    out = world.root / "probe.json"
    out.unlink(missing_ok=True)
    where = {
        "store": world.env["CHARTBOOK_STORE"], "cache": world.env["CHARTBOOK_CACHE"], "home": world.env["HOME"], "project": str(folder),
        "elsewhere": str(world.root),  # the project beside it, the clones: last, since the first that holds a file counts it
    }
    env = {
        **world.env, "PROBE_OUT": str(out), "PYTHONPATH": copy_under_test(world.root / "stand-in"), "PROBE_HEAVY": json.dumps(HEAVY_MODULES),
        "PROBE_WHERE": json.dumps({name: os.path.normcase(os.path.abspath(path)) + os.sep for name, path in where.items()}),
    }
    start = time.perf_counter()
    ran = subprocess.run(
        [sys.executable, "-c", PROBE, *args], cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL,
    )
    assert out.is_file(), f"chartbook {' '.join(args)}: {ran.stdout}{ran.stderr}"
    took = time.perf_counter() - start
    cost = json.loads(out.read_text(encoding="utf-8"))
    return {**cost, "opens": sum(cost[name] for name in where), "seconds": took, "said": ran.stdout + ran.stderr}


class Budget(NamedTuple):
    """What a command may cost. Raise one only for a reason, given in the pull request that needs it."""

    args: str
    #: Files opened and folders listed, anywhere on the scratch computer, beside the small store
    opens: int
    #: How many more for each pipeline in the store that this project has nothing to do with; each has two snapshots
    each: int = 0
    #: Files looked at and not opened (``os.stat``), and how many more for each such pipeline: a round trip each on a network's folder
    stats: tuple = (0, 0)
    #: How often git is asked, and how many more for each: 5 to 10 ms each time, and several times that on Windows
    git: tuple = (0, 0)
    #: How many other programs are started, and how many more for each
    programs: tuple = (0, 0)
    #: The heavy packages it may import: polars takes a tenth of a second
    imports: tuple = ()
    #: A ceiling, ten times what a laptop takes or more, for a cost that is none of these; three times that on Windows
    seconds: float = 2.5
    #: How many more files it may open on Windows, where a count differs for a reason that is given beside it
    windows: int = 0


READS = ("polars",)
READS_AND_TEMPLATES = ("polars", "jinja2")
READS_AND_TEMPLATES_AND_DUCKDB = ("polars", "jinja2", "duckdb")

#: In the order they are run, those that change nothing first. Measured on 2026-12-27 on Python 3.10 to 3.14: `opens` and `stats` have some
#: room beside the small store, and what each other pipeline adds has none
BUDGETS = [
    Budget("--help", opens=3),
    Budget("--version", opens=3),
    Budget("ls", opens=53, each=7, stats=(380, 50)),
    Budget("ls --json", opens=53, each=7, stats=(380, 50)),
    Budget("ls pipelines", opens=33, each=4, stats=(95, 7)),
    # One kind: the catalog, as `ls` reads it, and the project's own manifest; a claim's and a table's values are hashed
    *(Budget(f"ls {kind}", opens=54, each=7, stats=(385, 50), git=(1, 0)) for kind in KIND_TABLES.values()),
    Budget("ls versions", opens=31, each=4, stats=(90, 12)),
    # Of each store: whether it is there, and whether this user may write to it
    Budget("ls stores", opens=3, stats=(18, 0)),
    Budget("search returns", opens=61, each=7, stats=(620, 50)),
    Budget("get-docs acme/up", opens=15, stats=(125, 0)),
    Budget("get-docs acme/up:dataframe/returns", opens=15, stats=(170, 0)),
    Budget("data get-docs --pipeline acme/up --dataframe returns", opens=15, stats=(170, 0)),
    Budget("data get-docs-path --pipeline acme/up --dataframe returns", opens=14, stats=(125, 0)),
    Budget("data get-path --pipeline acme/up --dataframe returns", opens=53, each=4, stats=(215, 7), git=(6, 0), programs=(1, 0)),
    Budget("path dataframe/copy", opens=4, stats=(20, 0)),
    Budget("path acme/up:dataframe/returns", opens=24, stats=(125, 0), git=(6, 0), programs=(1, 0)),
    Budget("lineage", opens=43, each=4, stats=(210, 10)),
    Budget("lineage --json", opens=43, each=4, stats=(210, 10)),
    # The project's paper is one of tex_files, as a tracked paper with a citation has to be: 9 more opens than with no paper
    # to check, 5 of them of paper.tex and 4 of the claim it cites. It walks the lineage once, for a pipeline that a claim is
    # made from at two versions: 8 looks at files; and it opens the note of the last build, for an output older than its data
    Budget("audit", opens=58, stats=(299, 0), git=(4, 0), imports=READS, seconds=4),
    Budget("audit claim/slope", opens=58, stats=(299, 0), git=(4, 0), imports=READS, seconds=4),
    Budget("claims audit", opens=58, stats=(299, 0), git=(4, 0), imports=READS, seconds=4),
    # What rests on it: the project, as `audit` reads it, and then the catalog, as `ls` reads it. Plain `audit` reads no catalog
    Budget("audit --impact claim/slope", opens=66, each=7, stats=(420, 50), git=(1, 0), imports=READS, seconds=4),
    Budget("claims show claim/slope", opens=6, stats=(20, 0)),
    Budget("claims get claim/slope#slope", opens=6, stats=(20, 0)),
    Budget("claims check-tex paper.tex", opens=12, stats=(85, 0), git=(1, 0)),
    # It reads what the check reads, the paper in tex_files with the rest, and asks git once what it tracks, as the check does. One
    # open of the paper is for git's conflict marks
    Budget("claims unlinked", opens=19, stats=(97, 0), git=(2, 0)),
    Budget("tables show table/fit", opens=6, stats=(20, 0)),
    Budget("tables get table/fit#ols/beta", opens=6, stats=(20, 0)),
    Budget("lock", opens=3, stats=(10, 0)),
    # One of the two asks whether the last commit is a merge, which may have kept the older pin; so does `run --check`
    Budget("lock --check", opens=58, each=4, stats=(195, 7), git=(2, 0)),
    Budget("upgrade", opens=6, stats=(20, 0)),
    Budget("store info", opens=81, each=10, stats=(160, 10), git=(6, 0)),
    Budget("store ls", opens=31, each=4, stats=(110, 14)),
    Budget("store verify", opens=113, each=14, stats=(205, 28)),
    Budget("store gc --dry-run", opens=160, each=23, stats=(360, 52), git=(5, 0)),
    # The paper in tex_files is checked: 7 more opens, 5 of them of paper.tex. The .tex files that git tracks outside tex_files
    # are taken from the listing of tracked files that the check asks git for already, so git is asked no more often
    # Whether a merge is in progress is looked for in git's folder, by the names of the files it leaves there
    # 3 opens and 9 looks of it are for the note of the last build (did it end, is an output older than its data), whatever the project's size
    # 2 looks are for the colours of the charts in the settings, `[site] chart_style`, which the check reads as it reads the rest of a site's look
    # Since 0.9.3 it looks whether the store has what is pinned of each dependency, and ends in OK only then: one list of that one's
    # snapshots and the size of each pinned file (4 opens, 26 looks here, none for another pipeline of the store)
    Budget("run --check", opens=98, each=6, stats=(415, 14), git=(11, 0), imports=READS_AND_TEMPLATES, seconds=4),
    # On Windows a file's times do not tell a rewrite in place from no change (built._as_it_is), so a run hashes each of the
    # five source files again, three times, and reads the manifest twice more: 15 opens that no other system makes
    Budget("run", opens=143, each=6, stats=(860, 14), git=(14, 0), programs=(2, 0), imports=READS_AND_TEMPLATES, seconds=4, windows=15),
    # One git more than before: the look at the numbers after a snapshot lists what git tracks, for a .tex file with citations
    # that tex_files does not reach (`run` asks the same once after its build, within its 14)
    Budget("snapshot", opens=265, each=22, stats=(1190, 42), git=(22, 0), programs=(3, 0), imports=READS_AND_TEMPLATES_AND_DUCKDB, seconds=4),
    Budget("lock inputs", opens=52, each=4, stats=(125, 7), git=(6, 0), programs=(1, 0)),
    Budget("lock outputs", opens=31, stats=(200, 0), git=(4, 0), programs=(1, 0), imports=READS, seconds=4),
    # It reads the paper in tex_files for what it cites: paper.tex 5 times, and 31 more looks than with no paper
    Budget("export tex out.tex", opens=16, stats=(111, 0), git=(1, 0)),
    Budget("publish", opens=36, stats=(305, 0), git=(3, 0),  # when the code changed: whether all of it is committed, and the last commit of it
           imports=READS_AND_TEMPLATES),
    Budget("create-data-glimpses", opens=7, stats=(65, 0), git=(1, 0), imports=READS),
    # One open is of chartbook.lock, for pins that moved after the build whose numbers the site shows
    # One is of the catalog's file, for its rules on reviews. Python removes a folder in another way on Windows: one more listing
    Budget("docs build -f", opens=112, stats=(450, 0), git=(3, 0), imports=READS_AND_TEMPLATES, seconds=4, windows=1),
    Budget("catalog build", opens=1762, each=224, stats=(6510, 856), git=(27, 2), programs=(7, 1), imports=READS_AND_TEMPLATES, seconds=25),
    Budget("catalog build", opens=1074, each=129, stats=(3685, 458), git=(15, 0), imports=READS_AND_TEMPLATES, seconds=4),  # nothing changed since: far less than the first
    Budget("trust", opens=7, stats=(45, 0), git=(1, 0)),
    Budget("restore", opens=7, stats=(35, 0)),
    Budget("review add claim/slope --scope text --verdict approved --set reviewer=Ann", opens=36, stats=(212, 0), git=(2, 0), imports=READS),  # it holds the sentence to the data first, and looks for a person of that name, and last asks the catalog for its rules
    Budget("review ls", opens=28, stats=(200, 0), git=(1, 0), imports=READS),
    Budget("claims write claim/slope --set slope=0.42", opens=10, stats=(60, 0)),
    Budget("tables write fit --from-json fit.json", opens=8, stats=(50, 0)),
    Budget("link acme/up ../up", opens=8, stats=(40, 0)),
]

#: The commands with no budget, each with why
WITHOUT = {
    "charts draw": "draws a picture for each chart written as text, and the project here has none",
    "charts get": "reads one drawn chart, as `tables get` reads one table",
    "add": "asks what to add, and is measured by the `lock inputs` it ends with",
    "catalog disable": "writes one setting",
    "catalog enable": "writes one setting",
    "catalog init": "asks questions, once",
    "catalog migrate": "is run once, on a catalog of an earlier form",
    "catalog open": "opens a browser",
    "config": "asks questions",
    "docs open": "opens a browser",
    "index diff": "reads the two files it is given",
    "init": "makes a new project, with the network",
    "install agents": "copies one file, once",
    "install claude-skill": "copies a few files, once",
    "push": "was removed: it says what to type",
    "store add": "writes one setting",
    "store export": "copies every byte of what it is asked for",
    "store forget": "writes one setting",
    "store import": "copies every byte of what it is given",
    "store migrate": "is run once, on a store of an earlier form",
    "store move": "copies and checks every byte of what it moves",
    "store own": "writes one note",
    "store remove": "deletes what it is asked to",
}


def _commands(command=main, path=()):
    if isinstance(command, click.Group):
        for name, one in sorted(command.commands.items()):
            yield from _commands(one, (*path, name))
        if command.invoke_without_command:
            yield " ".join(path)
    else:
        yield " ".join(path)


def _command_of(args: str) -> str:
    """The command that a line runs: ``ls versions`` of ``ls versions --json``, and ``path`` of ``path chart/x``."""
    command, path = main, []
    for word in args.split():
        if not isinstance(command, click.Group) or word not in command.commands:
            break
        command = command.commands[word]
        path.append(word)
    return " ".join(path)


#: What each count is of, as a message says it
COUNTED = {"opens": "opened files and folders", "stats": "looked at files", "git": "asked git", "programs": "started other programs"}


def _asked(what: str, cost: dict) -> str:
    """What is behind a count, a line each: the commands that were started, or the files that were opened and how often."""
    if what == "opens":
        often = Counter(cost["opened"])
        lines = [f"{times} x {name}" if times > 1 else name for name, times in sorted(often.items(), key=lambda one: (-one[1], one[0]))]
        return ":" + "".join(f"\n    {line}" for line in lines)
    lines = [line for line in cost["started"] if (what == "git") == line.lower().lstrip('"').startswith("git")] if what in ("git", "programs") else []
    return ":" + "".join(f"\n    {line}" for line in lines) if lines else ""


class TestEveryCommandHasABudget:
    def test_none_is_left_out(self):
        budgeted = {_command_of(budget.args) for budget in BUDGETS}
        every = set(_commands())
        assert not every - budgeted - set(WITHOUT), (
            "These commands have no speed budget. Give each a line in BUDGETS, or in WITHOUT with why it needs none"
        )
        assert not set(WITHOUT) - every, "WITHOUT names a command that is no longer there"
        assert not budgeted & set(WITHOUT)

    def test_each_keeps_to_its_budget(self, tmp_path):
        """All of them in one test, since they share two scratch computers that take seconds to make; every excess is said at once."""
        with ThreadPoolExecutor(2) as pool:
            small, large = pool.map(lambda n: _all_measured(_world(tmp_path.resolve() / str(n), n)), (SMALL, LARGE))
        wrong = []
        for budget, here, there in zip(BUDGETS, small, large):
            said = f"chartbook {budget.args}"
            if here["code"] or there["code"]:
                wrong.append(f"{said}: exit {here['code']} and {there['code']}: {here['said']}{there['said']}")
                continue
            looked = 1.5 if sys.platform == "win32" else 1  # Windows' own path functions ask more often
            for what, (least, each) in {
                "opens": (budget.opens + (budget.windows if sys.platform == "win32" else 0), budget.each), "stats": (budget.stats[0] * looked, budget.stats[1] * looked),
                "git": budget.git, "programs": budget.programs,
            }.items():
                more = (there[what] - here[what]) / (LARGE - SMALL)
                if here[what] > least:
                    wrong.append(f"{said}: {COUNTED[what]} {here[what]} times, and may {least:g}{_asked(what, here)}")
                if more > each + 0.5:  # one more for each is one too many; a file or two at random is not
                    wrong.append(f"{said}: {COUNTED[what]} {more:g} times more for each other pipeline in the store, and may {each:g}{_asked(what, there)}")
            allowed = budget.seconds * (3 if sys.platform == "win32" else 1)
            if min(here["seconds"], there["seconds"]) > allowed:
                wrong.append(f"{said}: took {here['seconds']:.1f} s and {there['seconds']:.1f} s, and may take {allowed:g} s")
            more = set(here["modules"]) - set(budget.imports)
            if more:
                wrong.append(f"{said}: imported {', '.join(sorted(more))}, for which it has no use")
        # `store gc` skips a store that is another person's, and then costs nothing
        assert "yours" in small[[budget.args for budget in BUDGETS].index("store gc --dry-run")]["said"]
        assert not wrong, "\n".join(["Slower than its budget:", *wrong])

    def test_a_gc_that_clears_twice_as_many_snapshots_costs_twice_as_much(self, tmp_path):
        """It read every record of the store again for each one it cleared: a thousand took a million looks at the disk."""
        world = _world(tmp_path.resolve(), 1)
        store = Path(world.env["CHARTBOOK_STORE"])
        newest = max((store / "snapshots" / "acme+up").glob("*Z_*"))
        _done(world, world.project, "store", "gc", "--yes")  # what the scratch store itself can let go of
        looks = []
        for many in (20, 40, 80):
            for number in range(many):  # snapshots of that many earlier commits, which nothing uses
                commit, name = f"{number + 1:02x}" * 20, f"2020-01-01T0000{number % 60:02d}Z_" + f"{number + 1:02x}" * 6
                folder = store / "snapshots" / "acme+up" / name
                shutil.copytree(newest, folder)
                record = folder / "_chartbook" / "snapshot.json"
                document = json.loads(record.read_text(encoding="utf-8").replace(newest.name, name))
                document["code"]["commit"], document["made_at"] = commit, f"2020-01-01T00:00:{number % 60:02d}.{number:06d}Z"
                record.chmod(0o644)
                record.write_text(json.dumps(document), encoding="utf-8", newline="\n")
            cost = _measure(world, ("store", "gc", "--yes"))
            assert cost["code"] == 0 and f"Moved {many} snapshots" in cost["said"], cost["said"]
            looks.append(cost["stats"] + cost["store"])
        assert looks[2] - looks[1] < 2.3 * (looks[1] - looks[0]), f"looked at the disk {looks} times to clear 20, 40 and 80 snapshots"

    @pytest.mark.parametrize(
        ("args", "seconds"), [("run", 2.5), ("run --check", 1.5), ("lock --check", 0.8), ("lineage", 0.6), ("path dataframe/copy", 0.6)]
    )
    def test_what_is_typed_most_in_a_project_answers_soon(self, project, args, seconds):
        """A ceiling in seconds too, three times what a laptop takes, for a cost that opens no file. Best of three."""
        best = float("inf")
        for _ in range(3):
            start = time.perf_counter()
            measured = _measure(project, args.split())
            best = min(best, time.perf_counter() - start)
            assert measured["code"] == 0, measured["said"]
        allowed = seconds * (3 if sys.platform == "win32" else 1)
        assert best < allowed, f"chartbook {args} took {best:.2f} s, and may take {allowed:.1f} s"


@pytest.fixture(scope="module")
def project(tmp_path_factory) -> World:
    return _world(tmp_path_factory.mktemp("typed").resolve(), SMALL)


def _all_measured(world: World) -> list[dict]:
    return [_measure(world, budget.args.split()) for budget in BUDGETS]
