"""What two pages show the commands print, held to what they print.

The commands of the page are typed in its order, in projects as it has them,
and each block of output it shows must be there, line by line and in that
order. What differs on every computer (commits, hashes, times, sizes and
folders) is left out of the comparison. It takes a few seconds.
"""

import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main

DOCS = Path(__file__).parent.parent / "docs_src"
CURVE = "https://github.com/backofficedev/us-treasury-curve"


def _shown(page: str, of: str, *, after: str = "") -> list:
    """The lines of the first block of *page* after the text *after* that has the line *of* in it, its command left out."""
    text = (DOCS / page).read_text(encoding="utf-8")
    text = text[text.index(after):]
    for block in re.findall(r"^```(?:console|text)\n(.*?)^```", text, flags=re.S | re.M):
        if of in block:
            return [line for line in block.splitlines() if not line.startswith("$ ")]
    raise AssertionError(f"{page} shows no output with {of!r}")


def _plain(line: str) -> str:
    line = re.sub(r"(?:[A-Z]:)?[/\\][^\s\"]*?[/\\](chartbook\.toml|store)\b", r"FOLDER/\1", line)
    line = re.sub(r"sha256:[0-9a-f]+", "HASH", line)
    line = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d UTC", "TIME", line)
    line = re.sub(r"\b[0-9a-f]{7}\b", "COMMIT", line)
    line = re.sub(r"[\d.]+ (?:bytes|[KM]B)", "SIZE", line)
    return re.sub(r"\b(?:acme|backofficedev)/", "", line).rstrip()


def _holds(output: str, shown: list) -> None:
    """Assert that *output* has the lines *shown*, in that order (others may stand between)."""
    printed = [_plain(line) for line in output.splitlines()]
    at = 0
    for line in map(_plain, shown):
        assert line in printed[at:], f"The page shows, at this place:\n  {line}\nChartBook prints:\n  " + "\n  ".join(printed)
        at = printed.index(line, at) + 1


def _chartbook(*words, ok=True) -> str:
    result = CliRunner().invoke(main, list(words))
    assert (result.exit_code == 0) is ok, result.output
    return result.output


def _git(*words):
    subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *words], check=True, capture_output=True)


@pytest.fixture
def own_store(tmp_path, monkeypatch):
    """No store or catalog named: this test's home has none yet, as a reader's has not."""
    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "Ann")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "ann@example.invalid")


def test_the_quickstart(tmp_path, monkeypatch, own_store):
    pytest.importorskip("pandas")
    page = "getting-started.md"
    folder = tmp_path / "my-pipeline"
    shutil.copytree(DOCS / "_examples" / "quickstart", folder, ignore=shutil.ignore_patterns("_data", "_output", "chartbook.lock", "docs"))
    monkeypatch.chdir(folder)
    # The drawing is matplotlib's work, which looks through every font of the computer first (20 s)
    script = folder / "src" / "build_chart.py"
    code, drawing, _ = script.read_text(encoding="utf-8").partition("fig, ax = ")
    assert drawing
    code = code.replace("import matplotlib.pyplot as plt\n", "") + "Path('_output/random_walks.png').write_bytes(b'a picture')\n"
    script.write_text(code, encoding="utf-8", newline="\n")
    _git("init")
    _holds(_chartbook("run"), _shown(page, "Locked 1 output in"))
    _git("add", "-A")
    _git("commit", "-m", "First pipeline")
    # Its last two lines are the question of a terminal
    _holds(_chartbook("snapshot"), _shown(page, "Snapshot made")[:-2])


class TestDependingOnPipelines:
    PAGE = "guide/depending-on-pipelines.md"

    @pytest.fixture
    def curve(self, tmp_path, monkeypatch, own_store):
        """The page's us_treasury_curve, whose build writes as many days as `days.txt` says."""
        folder = tmp_path / "us-treasury-curve"
        folder.mkdir()
        monkeypatch.chdir(folder)
        self.write("chartbook.toml", '[project]\nname = "Curve"\n[scripts]\nbuild = "python make.py"\n'
                   '[dataframes.fed_yield_curve]\npath = "./_data/curve.csv"\ndate_col = "DATE"\n')
        self.write("make.py", "import os, shutil\nos.makedirs('_data', exist_ok=True)\nshutil.copy('days.csv', '_data/curve.csv')\n")
        self.write(".gitignore", "_data/\n")
        self.days(100)
        _git("init")
        _git("remote", "add", "origin", CURVE)
        return folder

    def write(self, name, text):
        Path(name).write_text(text, encoding="utf-8", newline="\n")

    def days(self, count, first="4.0"):
        rows = [f"{date(2026, 1, 1) + timedelta(days=n)},{first if n == 0 else '4.1'}" for n in range(count)]
        self.write("days.csv", "\n".join(["DATE,SVENY10", *rows, ""]))

    def snapshot(self, message):
        _git("add", "-A")
        _git("commit", "--allow-empty", "-m", message)
        _chartbook("snapshot")

    def test_a_dependency_is_added_and_moved(self, curve, tmp_path, monkeypatch):
        """The project on the page has six things to pin, and this one has one of them."""
        self.days(52)
        _chartbook("run")
        self.snapshot("first")
        forecasts = tmp_path / "treasury-rate-forecasts"
        forecasts.mkdir()
        monkeypatch.chdir(forecasts)
        self.write("chartbook.toml", '[project]\nid = "backofficedev/treasury_rate_forecasts"\n')
        _holds(_chartbook("add", "backofficedev/us_treasury_curve").replace(": 1 pinned", ": 6 pinned"), _shown(self.PAGE, "Added to [dependencies]"))
        monkeypatch.chdir(curve)
        self.days(181)
        _chartbook("run")
        _chartbook("lock", "outputs", "--update")
        self.snapshot("more days")
        monkeypatch.chdir(forecasts)
        shown = [line for line in _shown(self.PAGE, "6 moved") if not re.match(r"  (?!fed_yield_curve|From )", line)]
        assert len(shown) == 4
        _holds(_chartbook("lock", "inputs", "--update").replace(": 1 moved", ": 6 moved"), shown)

    def test_a_coauthor_builds_the_same_data(self, curve):
        _holds(_chartbook("run"), _shown(self.PAGE, "Locked 1 output in"))
        self.days(122)
        _holds(_chartbook("run"), _shown(self.PAGE, "✓ fed_yield_curve"))
        self.days(122, first="3.9")
        _holds(_chartbook("run"), _shown(self.PAGE, "✗ fed_yield_curve"))
