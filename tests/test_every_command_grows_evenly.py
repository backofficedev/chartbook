"""A project of twice as many assets costs each command twice as much, and no function of ChartBook four times as much.

``test_every_command_is_fast.py`` holds each command to a budget beside a store of more pipelines. This holds it beside more
of the project itself: more assets of every kind, and more files in a folder of parts. A loop over
every asset inside a loop over every asset is nothing at ten and half a minute at a thousand (``chartbook upgrade``, 2026-12).

What is counted is calls, by Python's own profiler, so a slow runner counts the same. Each command is run in projects of
three sizes, each twice the one before. What a function costs for each asset doubles from step to step, and what it costs
for each pair of assets quadruples: each function is told by itself, with who calls it, so that a small one is not lost in
all that a command does.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from chartbook.refs import KIND_TABLES
from chartbook.writers import react
from tests import sites
from tests.every_command import commands
from tests.fixtures import copy_under_test
from tests.test_cli_speed import _cli_env
from tests.test_every_command_is_fast import STAND_IN, _write

#: Small enough that each snapshot's record is under `store._PARSED_RECORD_MAX_BYTES`: past it, a record is read another way, which is a step and no growth
SIZES = (8, 16, 32)
#: How many times more the second step may cost than the first: 2 is even growth, and 4 is a loop in a loop
MOST = 3.0
#: Calls in the second step below which a count says nothing
FEW = 300

#: Types each command it is given, one after the other in one process, and writes what each called
PROBE = """
import cProfile, json, os, shlex, sys
from chartbook.cli import main
ours = os.sep + "chartbook" + os.sep
def name(code):
    if isinstance(code, str):
        return code.split(" at 0x")[0]  # a function of Python itself
    file = code.co_filename
    return f"{file.rsplit(ours, 1)[-1] if ours in file else os.path.basename(file)}:{code.co_firstlineno}({code.co_name})"
def typed(line):
    print("$ chartbook", line, flush=True)
    profile = cProfile.Profile()
    code = 0
    try:
        profile.runcall(main.main, args=shlex.split(line), prog_name="chartbook", standalone_mode=True)
    except SystemExit as stop:
        code = stop.code or 0
    calls = {}
    # Of the profiler itself, not of pstats: two functions of one line and one name (a generator in a generator, the __init__
    # of each dataclass) are one there, with the count of whichever came last. Here they are added up
    for caller in profile.getstats():
        if isinstance(caller.code, str) or caller.code.co_name != "_in_base_36":  # one step for each digit of this process's number, which the system hands out
            for held in caller.calls or ():
                pair = f"{name(held.code)} from {name(caller.code)}"
                calls[pair] = calls.get(pair, 0) + held.callcount
    return {"line": line, "code": code, "calls": calls}
costs = [typed(line) for line in sys.argv[1:]]
with open(os.environ["PROBE_OUT"], "w", encoding="utf-8") as f:
    json.dump(costs, f)
"""

BUILD = """
import datetime as dt
from pathlib import Path
import polars as pl
frames, few = {n}, {few}
for i in range(frames):
    for file in (f"_data/group_{{i % 3}}/frame_{{i:03d}}.parquet", f"_data/parts/part_{{i:03d}}.parquet"):
        Path(file).parent.mkdir(parents=True, exist_ok=True)
        pl.DataFrame({{"date": [dt.date(2026, 1, 1) + dt.timedelta(days=i)], "x": [float(i)]}}).write_parquet(file)
    Path("_output").mkdir(exist_ok=True)
    Path(f"_output/chart_{{i:03d}}.html").write_text(f"<html><body>{{i}}</body></html>", encoding="utf-8")
for i in range(few):
    Path(f"_output/model_{{i:03d}}.bin").write_bytes(b"m%d" % i)
    Path(f"_output/file_{{i:03d}}.txt").write_text(f"{{i}}", encoding="utf-8")
"""

#: In the order they are run: a project as it is made, built, and shown. Those of one line are typed in one process, to save its start
COMMANDS = [
    ["run"], ["run"], ["run --check", "lock --check"], ["lock outputs --update"], ["snapshot"], ["snapshot"],
    ["ls", "ls dataframes", "ls --json", "ls versions", "search frame", "get-docs acme/grown:dataframe/frame_001", "lineage"],
    ["audit", "audit --impact dataframe/frame_001"], ["docs build -f"], ["catalog build"], ["catalog build"],
    ["store verify", "store info", "store ls", "store gc --dry-run", "publish", "create-data-glimpses", "export tex out.tex"],
    [
        "claims unlinked --all", "claims audit", "claims check-tex paper.tex", "claims get claim/claim_001#v", "claims show claim/claim_001",
        *(f"ls {kind}" for kind in KIND_TABLES.values()), "ls pipelines", "ls stores", "path dataframe/frame_001", "restore", "lock inputs",
        "tables get table/table_001#a/value", "tables show table/table_001", "review ls", "index diff docs/index.json docs/index.json",
        "claims write claim/claim_001 --set v=1.5", "review add claim/claim_002 --scope text --verdict approved --set reviewer=Ann", "store export acme/grown --latest --to sent",
    ],
    ["upgrade"], ["upgrade --write"],  # last, of a manifest written for ChartBook 0.6 (:func:`_as_written_before`)
]
LINES = [line for typed in COMMANDS for line in typed]


#: Commands that no line above types, and why: what they do does not grow with the assets of a project
NOT_HERE = {
    **dict.fromkeys(("add", "link", "trust", "config"), "of one dependency, one folder or one setting"),
    **dict.fromkeys(("catalog disable", "catalog enable", "catalog init", "catalog migrate"), "of the catalog, which lists pipelines"),
    **dict.fromkeys(("catalog open", "docs open"), "opens a page"),
    "push": "is refused",
    "charts draw": "draws each chart by itself, from its own columns",
    "charts get": "reads one chart, as `claims get` does one claim",
    "tables write": "writes one table, as `claims write` does one claim",
    **dict.fromkeys(("init", "install agents", "install claude-skill"), "writes files of ChartBook's own"),
    **dict.fromkeys(("data get-path", "data get-docs", "data get-docs-path"), "of another project's one dataframe, as `get-docs` reads"),
    **dict.fromkeys(("store add", "store forget", "store import", "store migrate", "store move", "store own", "store remove"), "of a whole store"),
}


def test_every_command_is_here():
    typed = {max((one for one in commands() if f"{line} ".startswith(f"{one} ")), key=len) for line in LINES}
    assert set(commands()) - typed == set(NOT_HERE), "give a new command a line in COMMANDS, or say in NOT_HERE why it needs none"


def _project(folder: Path, n: int) -> None:
    few = n // 2
    tables = ['[project]\nid = "acme/grown"\nname = "Grown"\ntex_files = ["paper.tex"]\n[scripts]\nbuild = "python build.py"\n']
    tables.append('[dataframes.parts]\nname = "Parts"\npath = "_data/parts"\ndate_col = "date"\ndocs = "A folder of files."\n')
    for i in range(n):  # a dataframe and its chart side by side, as a person writes them, and not a kind at a time
        tables.append(
            f'[dataframes.frame_{i:03d}]\nname = "Frame {i}"\npath = "_data/group_{i % 3}/frame_{i:03d}.parquet"\ndate_col = "date"\n'
            f'docs = "See [another](cb:dataframe/frame_{i * 7 % n:03d}) and [a chart](cb:chart/chart_{i * 5 % n:03d})."\n'
            f'[dataframes.frame_{i:03d}.series.x]\nname = "X {i}"\nrange = {{ min = 0 }}\n'
            f'[charts.chart_{i:03d}]\nname = "Chart {i}"\npath = "_output/chart_{i:03d}.html"\ndocs = "[Beside it](README.md)."\n'
            f'depends_on = ["dataframe/frame_{i:03d}", "dataframe/frame_{(i + 1) % n:03d}"]\n'
        )
    for i in range(few):
        tables.append(
            f'[models.model_{i:03d}]\nname = "Model {i}"\npath = "_output/model_{i:03d}.bin"\ndepends_on = ["dataframe/frame_{i:03d}"]\n'
            f'[notes.note_{i:03d}]\nname = "Note {i}"\npath = "notes/note_{i:03d}.md"\n'
            f'[files.file_{i:03d}]\nname = "File {i}"\npath = "_output/file_{i:03d}.txt"\n'
            f'[claims.claim_{i:03d}]\nname = "Claim {i}"\nbody = "It is [{i}.5](#v)."\ndata_path = "claims/claim_{i:03d}.toml"\n'
            f'[tables.table_{i:03d}]\nname = "Table {i}"\npath = "tables/table_{i:03d}.csv"\nkey_col = "key"\ndocs = "Numbers."\n'
            f'[notes.book_{i:03d}]\nname = "Book {i}"\npath = "notes/book_{i:03d}.ipynb"\n'
        )
        _write(folder / "notes" / f"note_{i:03d}.md", f"# Note {i}\n\nSee [it](cb:dataframe/frame_{i:03d}) and [that](note_{(i + 1) % few:03d}.md).\n")
        _write(folder / "notes" / f"book_{i:03d}.ipynb", sites.notebook(f"# Book {i}\n\nWords."))
        _write(folder / "tables" / f"table_{i:03d}.csv", f"key,value\na,{i}\n")
        _write(folder / "claims" / f"claim_{i:03d}.toml", f"v = {i}.5\n")
    _write(folder / "chartbook.toml", "\n".join(tables))
    _write(folder / "paper.tex", "\n".join(f"\\cbcheck{{{i}.5}}{{claim/claim_{i:03d}#v}} and {i}.7." for i in range(few)))
    _write(folder / "reviews/all.toml", "\n".join(
        f'[[review]]\nasset = "claim/claim_{i:03d}"\nscope = "value"\ntarget_hash = "sha256:{"a" * 64}"\n'
        f'reviewer = "Ann"\nverdict = "approved"\nreviewed_at = "2026-01-02T03:04:05Z"\n' for i in range(few)
    ))
    _write(folder / "README.md", "# Grown\n\nMany assets.\n")
    _write(folder / ".gitignore", "_data/\n_output/\ndocs/\n_docs/\nout.tex\n")
    _write(folder / "build.py", BUILD.format(n=n, few=few))


def _as_written_before(manifest: Path) -> None:
    """Each chart's dataframes under the key they had before ChartBook 0.7."""
    text = re.sub(r'^depends_on = \["dataframe/(\w+)", "dataframe/(\w+)"\]$', r'dataframe = ["\1", "\2"]', manifest.read_text(encoding="utf-8"), flags=re.M)
    assert text.count("\ndataframe = ") == text.count("[charts.")
    _write(manifest, text)


def _costs(root: Path, n: int) -> list[dict]:
    """What each command calls in a project of *n* dataframes and as many charts, in a scratch home and store of its own."""
    folder = root / "grown"
    _project(folder, n)
    kept = ("CHARTBOOK_CACHE", "CHARTBOOK_SYSTEM_SETTINGS")
    env = {name: value for name, value in _cli_env(root).items() if name in kept or not name.startswith(("CHARTBOOK_", "GIT_"))}
    env.update(
        CHARTBOOK_STORE=str(root / "store"), GIT_CONFIG_GLOBAL=str(root / "gitconfig"), GIT_CONFIG_NOSYSTEM="1", PROBE_OUT=str(root / "probe.json"),
        PATH=str(Path(sys.executable).parent) + os.pathsep + env["PATH"], PYTHONPATH=copy_under_test(root / "stand-in"),
    )
    _write(root / "gitconfig", "[user]\n\tname = t\n\temail = t@example.invalid\n[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n")
    _write(root / "stand-in" / "sitecustomize.py", STAND_IN.format(shell=str(root / "shell")))
    for name in (*react.SHELL_FILES, "assets/app.js"):
        _write(root / "shell" / react.SHELL_DIR / name, f"/* {name} */\n")

    def ran(*command: str) -> str:
        done = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        assert done.returncode == 0, f"{command[-3:]}: {done.stdout[-2000:]}{done.stderr[-2000:]}"
        return done.stdout + done.stderr

    chartbook = (sys.executable, "-c", PROBE)
    ran("git", "init", "-q", "-b", "main")
    ran(*chartbook, "trust")
    costs = []
    for place, lines in enumerate(COMMANDS):
        if lines == ["upgrade --write"]:
            _as_written_before(folder / "chartbook.toml")
        said = ran(*chartbook, *lines)
        for cost in json.loads((root / "probe.json").read_text(encoding="utf-8")):
            assert cost["code"] == 0, f"chartbook {cost['line']}: {said[-3000:]}"
            costs.append(cost["calls"])
        if place == 0:
            ran("git", "add", "-A")
            ran("git", "commit", "-q", "-m", "Work")
    return costs


def _grown_too_much(here: dict, there: dict, last: dict) -> list[str]:
    """The pairs of a function and its caller whose calls grew by more than :data:`MOST` from the second step to the third, with their counts."""
    wrong = []
    for pair, count in last.items():
        if "<frozen importlib." in pair:
            continue  # whether a module was compiled already is a matter of which of the three came first
        if " from <method 'acquire' of '_thread." in pair:
            continue  # what another thread ran while one waited for a lock: a matter of when the system let each run
        first, second = there.get(pair, 0) - here.get(pair, 0), count - there.get(pair, 0)
        if second > FEW and second > MOST * max(first, 1):
            wrong.append(f"{pair}: {here.get(pair, 0)}, {there.get(pair, 0)}, {count} calls")
    return wrong


def test_what_a_waiting_thread_let_run_is_no_cost_and_a_loop_in_a_loop_is():
    """Seen once on Windows with Python 3.15, in `chartbook snapshot`: 0, 0 and 407 calls "from" the wait for a lock."""
    waited = "<method 'run' of '_contextvars.Context' objects> from <method 'acquire' of '_thread.lock' objects>"
    loop = "check.py:10(one) from check.py:20(every)"
    said = _grown_too_much({waited: 0, loop: 100}, {waited: 0, loop: 400}, {waited: 407, loop: 1600})
    assert said == [f"{loop}: 100, 400, 1600 calls"]


def test_no_function_costs_four_times_as_much_in_a_project_twice_as_large(tmp_path):
    with ThreadPoolExecutor(len(SIZES)) as pool:
        small, middle, large = pool.map(lambda n: _costs(tmp_path.resolve() / str(n), n), SIZES)
    wrong = [f"chartbook {args}: {said}" for args, *counts in zip(LINES, small, middle, large) for said in _grown_too_much(*counts)]
    assert not wrong, "\n".join([f"More than twice the cost for twice the project ({', '.join(map(str, SIZES))} dataframes):", *wrong])
