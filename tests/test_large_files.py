"""A small file can hold very many rows, and no command may hold them all: a file of 18 MB took ``docs build`` 1.9 GB.

The size limits of a site and of the glimpses are on the file's size, which says little of what is in it: parquet keeps a
column of few values, or of regular ones, in next to nothing. So a command is held to an amount of memory here, whatever it
reads. It runs in a process of its own, which stops itself the moment it has held more. The rows hash has its own tests
(``test_rows_memory.py``), and what runs it (``run``, ``snapshot``, ``audit``) its own limit.
"""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys

import polars as pl
import pytest

from chartbook.writers import react
from tests.fixtures import copy_under_test
from tests.test_every_command_is_fast import STAND_IN

#: In memory the table is 640 MB, and in its file 36
ROWS = 40_000_000
#: The most a command may hold, in bytes. The most seen is 700 MB with polars 2, and 1,110 with polars 1.33 on Linux;
#: a site that read the whole table and sorted it held more than 2,800
LIMIT = 1600 * 1024**2

CHILD = """
import os, resource, sys, threading, time
scale = 1 if sys.platform == "darwin" else 1024  # bytes on macOS, kilobytes elsewhere
def peak():
    if sys.platform.startswith("linux"):  # the count of this program alone: the other begins at what its parent held
        with open("/proc/self/status", encoding="ascii") as said:
            for line in said:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale
def watch():
    while True:
        if peak() > int(sys.argv[1]):
            sys.stderr.write(f"held more than it may: {peak() / 1024**2:.0f} MB")
            sys.stderr.flush()
            os._exit(3)
        time.sleep(0.005)
threading.Thread(target=watch, daemon=True).start()
from chartbook.cli import main
main.main(args=sys.argv[2:], prog_name="chartbook", standalone_mode=True)
"""

MANIFEST = """
[project]
id = "acme/ticks"
name = "Ticks"
[dataframes.ticks]
name = "Ticks"
path = "_data/ticks.parquet"
date_col = "date"
docs = "Very many rows in a small file."
[dataframes.ticks.series.price]
column = "price"
range = { min = 0 }
"""


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ticks")
    (folder / "_data").mkdir()
    (folder / "chartbook.toml").write_text(MANIFEST, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# Ticks\n", encoding="utf-8", newline="\n")
    # A checkout may have no built React shell
    (folder / "stand-in").mkdir()
    (folder / "stand-in" / "sitecustomize.py").write_text(STAND_IN.format(shell=str(folder / "shell")), encoding="utf-8", newline="\n")
    for name in (*react.SHELL_FILES, "assets/app.js"):
        (folder / "shell" / react.SHELL_DIR / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / "shell" / react.SHELL_DIR / name).write_text(f"/* {name} */\n", encoding="utf-8", newline="\n")
    row = pl.int_range(ROWS, dtype=pl.Int32)
    file = folder / "_data" / "ticks.parquet"
    pl.select(
        (pl.lit(dt.date(2000, 1, 1)) + pl.duration(days=row // 4000)).cast(pl.Date).alias("date"),
        (row % 4000).alias("firm"), (row * 0.5).alias("price"),
    ).write_parquet(file)
    assert file.stat().st_size < 50 * 1024**2  # the limit under which a site reads a file
    return folder


@pytest.mark.skipif(os.name == "nt", reason="Windows has no count of a process's peak memory in the standard library")
@pytest.mark.parametrize("command", ["docs build -f", "run --check", "create-data-glimpses", "publish"])
def test_a_command_holds_no_more_than_it_may(project, tmp_path, command):
    done = subprocess.run(
        [sys.executable, "-c", CHILD, str(LIMIT), *command.split()], cwd=project, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={
            **os.environ, "HOME": str(tmp_path), "CHARTBOOK_CACHE": str(tmp_path / "cache"),
            "PYTHONPATH": copy_under_test(project / "stand-in"), "CHARTBOOK_SITE_WRITER": "react", "CHARTBOOK_SITE_THEME": "mono",
        },
        stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, f"chartbook {command}: {done.stdout[-1000:]}{done.stderr[-2000:]}"
