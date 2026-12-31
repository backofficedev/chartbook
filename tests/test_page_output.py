"""What the pages show the commands print, held to what they print.

The commands of the page are typed in its order, in projects as it has them,
and each block of output it shows must be there, line by line and in that
order. What differs on every computer (commits, hashes, times, sizes and
folders) is left out of the comparison. It takes a few seconds.
"""

import os
import re
import shutil
import subprocess
import sys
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


def _example(name, folder):
    """A guide's own small project, as docs_src/_examples has it, in a git repository of *folder*'s name."""
    shutil.copytree(DOCS / "_examples" / name, folder, ignore=shutil.ignore_patterns("*.parquet", "*.png", "chartbook.lock", "docs", "claims"))
    return folder


def test_bringing_a_project_you_already_have(tmp_path, monkeypatch, own_store):
    pytest.importorskip("pandas")
    page = "guide/convert-a-project.md"
    folder = _example("oil-prices", tmp_path / "oil-prices")
    monkeypatch.chdir(folder)
    # The drawing is left out, as the Quickstart's is
    (folder / "plot.py").write_text("open('oil.png', 'wb').write(b'a picture')\n", encoding="utf-8", newline="\n")
    _git("init")
    shown = _shown(page, "Locked 1 output in")
    _holds(_chartbook("run"), shown[shown.index("oil_prices: build"):])  # above it is the question of a terminal
    _git("add", ".")
    _git("commit", "-m", "Add chartbook.toml")
    _holds(_chartbook("snapshot"), _shown(page, "Snapshot made")[:-2])
    said = _chartbook("run", "--check").splitlines()
    for line in _shown(page, "recommended fields are empty"):  # a line too long for the page ends in …
        assert any(one.startswith(line.rstrip("…")) for one in said), line


class TestNumbersInAPaper:
    PAGE = "guide/numbers-in-a-paper.md"

    def as_shown(self, output, *, of, after):
        """*output* is what the page shows, which breaks a long line where a terminal would."""
        assert " ".join(output.split()) == " ".join(" ".join(_shown(self.PAGE, of, after=after)).split())

    def replace(self, name, old, new):
        text = Path(name).read_text(encoding="utf-8")
        assert old in text
        Path(name).write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    def test_one_number_from_its_placeholder_to_the_refresh(self, tmp_path, monkeypatch, own_store, capfd):
        folder = _example("oil-note", tmp_path / "oil-note")
        monkeypatch.chdir(folder)
        # `chartbook` in the build's line is the one of the reader's terminal
        monkeypatch.setenv("PATH", str(Path(sys.executable).parent), prepend=os.pathsep)
        _git("init")
        done = {name: Path(name).read_text(encoding="utf-8") for name in ("chartbook.toml", "notes/summary.md", "paper.tex")}

        page = (DOCS / self.PAGE).read_text(encoding="utf-8")
        first = re.search(r"^```\{code-block\} toml\n:caption: [^\n]*\n\n(.*?)^```", page, flags=re.S | re.M)[1]
        Path("chartbook.toml").write_text(first, encoding="utf-8", newline="\n")
        Path("paper.tex").unlink()
        self.as_shown(_chartbook("run", ok=False), of="[0.0%]", after="## 1.")
        self.replace("chartbook.toml", "[0.0%]", "[15.0%]")
        self.replace("chartbook.toml", "[January 1, 2000]", "[February 29, 2024]")
        self.as_shown(_chartbook("run"), of="Built oil_note.", after="Put the two values in")

        Path("chartbook.toml").write_text(done["chartbook.toml"].replace(" && chartbook export tex chartbook-values.tex", ""), encoding="utf-8", newline="\n")
        self.replace("chartbook.toml", 'tex_files = ["paper.tex"]\n', "")
        self.replace("notes/summary.md", "15.0%", "13.4%")
        self.as_shown(_chartbook("run", ok=False), of="notes/summary.md:3", after="## 2.")

        for name, text in done.items():
            Path(name).write_text(text, encoding="utf-8", newline="\n")
        assert _chartbook("run").endswith("  chartbook snapshot\n")
        self.as_shown(_chartbook("claims", "check-tex"), of="OK: 1", after="## 3.")
        self.replace("paper.tex", "15.0", "13.4")
        self.as_shown(_chartbook("claims", "check-tex", ok=False), of="FAIL", after="## 3.")
        self.replace("paper.tex", "13.4", "15.0")

        self.replace("build.py", "80.5", "79.1")
        capfd.readouterr()
        said = _chartbook("run", ok=False)
        # What a step of the build prints goes past the runner, straight to the terminal: put it where a reader sees it
        self.as_shown(said.replace("\n", "\n" + capfd.readouterr().out, 1), of="paper.tex:6", after="## 5.")
        for name in done:
            self.replace(name, "15.0", "13.0")
        _chartbook("run")


@pytest.mark.parametrize("page", [*sorted(DOCS.glob("*.md")), *sorted((DOCS / "guide").glob("*.md")), *sorted((DOCS / "tutorials").glob("*.md"))], ids=lambda p: p.stem)
def test_a_caption_is_no_web_address(page):
    """`:caption: README.md` was a link to http://README.md, since .md and .py are countries' names too: a file's name stands in backticks."""
    captions = re.findall(r"^:caption: (.*)$", page.read_text(encoding="utf-8"), flags=re.M)
    assert [said for said in captions if re.search(r"\w\.(?:md|py|sh|rs|pl)\b", re.sub(r"`[^`]*`", "", said))] == []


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

    def whole(self, days):
        """What the page depends on, as the tutorial's repository has it: four dataframes, a model and a claim, *days* long."""
        parts = ['[project]\nid = "backofficedev/us_treasury_curve"\n[scripts]\nbuild = "python make.py"\n']
        for name in ("fed_yield_curve", "repo_public", "term_premium", "yield_slopes"):
            # The repo rates have weekends too, and only one day of them is there at first
            first = date(2025, 12, 31) if name == "repo_public" else date(2026, 1, 1)
            count = days if name != "repo_public" else days + 1 if days > 100 else 1
            rows = [f"{first + timedelta(days=n)},4.1" for n in range(count)]
            self.write(f"{name}.txt", "\n".join(["DATE,value", *rows, ""]))
            parts.append(f'[dataframes.{name}]\npath = "./_data/{name}.csv"\ndate_col = "DATE"\n')
        self.write("model.txt", f'{{"slope": {days}}}\n')
        parts.append('[models.term_premium_ar1]\npath = "./_data/model.json"\n')
        Path("claims").mkdir(exist_ok=True)
        self.write("claims/curve_at_end.toml", f"ten_year = {days}\n")
        parts.append('[claims.curve_at_end]\nbody = "It slopes up."\ndata_path = "./claims/curve_at_end.toml"\n')
        self.write("chartbook.toml", "".join(parts))
        self.write("make.py", "import os, shutil\nfrom pathlib import Path\nos.makedirs('_data', exist_ok=True)\n"
                   "for file in Path('.').glob('*.txt'):\n"
                   "    shutil.copy(file, '_data/' + file.stem + ('.json' if file.stem == 'model' else '.csv'))\n")

    def test_a_dependency_is_added_and_moved(self, curve, tmp_path, monkeypatch):
        self.whole(52)
        _chartbook("run")
        self.snapshot("first")
        forecasts = tmp_path / "treasury-rate-forecasts"
        forecasts.mkdir()
        monkeypatch.chdir(forecasts)
        self.write("chartbook.toml", '[project]\nid = "backofficedev/treasury_rate_forecasts"\n')
        _holds(_chartbook("add", "backofficedev/us_treasury_curve"), _shown(self.PAGE, "Added to [dependencies]"))
        monkeypatch.chdir(curve)
        self.whole(181)
        _chartbook("run")
        _chartbook("lock", "outputs", "--update")
        self.snapshot("more days")
        monkeypatch.chdir(forecasts)
        _holds(_chartbook("lock", "inputs", "--update"), _shown(self.PAGE, "6 moved"))

    def test_a_coauthor_builds_the_same_data(self, curve):
        _holds(_chartbook("run"), _shown(self.PAGE, "Locked 1 output in"))
        self.days(122)
        _holds(_chartbook("run"), _shown(self.PAGE, "✓ fed_yield_curve"))
        self.days(122, first="3.9")
        _holds(_chartbook("run"), _shown(self.PAGE, "✗ fed_yield_curve"))
