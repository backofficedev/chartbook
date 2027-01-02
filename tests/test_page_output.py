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
    """Assert that *output* has the lines *shown*, in that order (others may stand between); a page's … stands for anything."""
    printed = [_plain(line) for line in output.splitlines()]
    at = 0
    for line in map(_plain, (line for line in shown if line != "…")):
        said = re.compile(".*".join(map(re.escape, line.split("…"))))
        found = next((n for n in range(at, len(printed)) if said.fullmatch(printed[n])), None)
        assert found is not None, f"The page shows, at this place:\n  {line}\nChartBook prints:\n  " + "\n  ".join(printed)
        at = found + 1


def _no_question(shown: list) -> list:
    """*shown* without the lines of a question, which only a terminal is asked."""
    asked = ("You have no catalog yet", "Make one for your store", "Made ~/.chartbook/catalog.toml", "Write snapshots of ")
    return [line for line in shown if not line.startswith(asked)]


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
    _holds(_chartbook("snapshot"), _no_question(_shown(page, "Snapshot made")))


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
    _holds(_chartbook("snapshot"), _no_question(_shown(page, "Snapshot made")))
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
        self.as_shown(said.replace("\n", "\n" + capfd.readouterr().out, 1), of="paper.tex:6", after="## 4.")
        for name in done:
            self.replace(name, "15.0", "13.0")
        _chartbook("run")


class TestSharingWithCoauthors:
    """Ana's computer and Ben's, each with a home folder of its own, and the folder that they share."""

    PAGE = "guide/catalogs-and-data.md"

    def said(self, *words, ok=True):
        return _chartbook(*words, ok=ok).replace("\\", "/")  # a path as Windows writes it

    def shown(self, of, after):
        return _no_question(_shown(self.PAGE, of, after=after))

    def test_ana_shares_a_folder_and_ben_joins(self, tmp_path, monkeypatch, own_store):
        pytest.importorskip("pandas")
        monkeypatch.setenv("PATH", str(Path(sys.executable).parent), prepend=os.pathsep)

        def at(person, folder=""):
            home = tmp_path / person
            (home / folder).mkdir(parents=True, exist_ok=True)
            for name in ("HOME", "USERPROFILE"):
                monkeypatch.setenv(name, str(home))
            monkeypatch.chdir(home / folder)
            return home

        # Ana, whose catalog has the project already
        ana = at("ana")
        _example("oil-prices", ana / "oil-prices")
        monkeypatch.chdir(ana / "oil-prices")
        Path("plot.py").write_text("open('oil.png', 'wb').write(b'a picture')\n", encoding="utf-8", newline="\n")
        _git("init", "--initial-branch", "main")
        _git("remote", "add", "origin", "https://github.com/ana/oil-prices.git")
        _chartbook("run")
        _git("add", ".")
        _git("commit", "-m", "Add chartbook.toml")
        _chartbook("snapshot")
        _chartbook("catalog", "init")
        (ana / "Dropbox" / "lab-store").mkdir(parents=True)
        _holds(self.said("store", "add", "lab", "~/Dropbox/lab-store"), self.shown("Added lab to", "## 1."))
        # The question of a terminal, answered
        _holds(self.said("snapshot", "--store", "lab"), self.shown("in store lab", "## 1."))

        ben = at("ben", "fuel-costs")
        shutil.copytree(ana / "Dropbox", ben / "Dropbox")  # the sync
        _holds(self.said("store", "add", "lab", "~/Dropbox/lab-store", "--read-only"), self.shown("Added lab, read-only", "## 2."))
        _holds(self.said("ls"), self.shown("The Price of Oil", "## 2.")[:3])
        Path("chartbook.toml").write_text(
            '[project]\nname = "Fuel Costs"\n[scripts]\nbuild = "python costs.py"\n[dataframes.costs]\npath = "costs.csv"\n', encoding="utf-8", newline="\n"
        )
        Path("costs.py").write_text(
            'from chartbook import data\ndata.load("ana/oil_prices:prices").collect().write_csv("costs.csv")\n', encoding="utf-8", newline="\n"
        )
        Path(".gitignore").write_text("costs.csv\n", encoding="utf-8", newline="\n")
        Path("README.md").write_text("# Fuel Costs\n", encoding="utf-8", newline="\n")
        _git("init")
        _holds(self.said("add", "ana/oil_prices"), self.shown("Ask the owner to keep", "## 3."))
        _chartbook("run")
        _git("add", ".")
        _git("commit", "-m", "Fuel costs")
        _holds(self.said("snapshot"), self.shown("fuel_costs at", "## 3."))

        # Ben works on Ana's project: one project, in two stores
        at("ben")
        _git("clone", str(ana / "oil-prices"), "oil-prices")
        monkeypatch.chdir(ben / "oil-prices")
        _git("remote", "set-url", "origin", "https://github.com/ana/oil-prices.git")
        _holds(self.said("run"), self.shown("1 output matches", "## 4.")[1:])
        Path("plot.py").write_text("open('oil.png', 'wb').write(b'a wider picture')\n", encoding="utf-8", newline="\n")
        _chartbook("run")
        _git("commit", "-am", "Draw the chart wider")
        _holds(self.said("snapshot"), self.shown("ana/oil_prices at", "## 4."))
        assert [_plain(line) for line in self.said("ls", "versions").splitlines()] == [_plain(line) for line in self.shown("fuel_costs ", "## 4.")]
        _holds(self.said("ls", "stores"), self.shown("new snapshots go here", "## Where"))
        _holds(self.said("snapshot", "--store", "lab", ok=False), self.shown("Error: lab is read-only", "## Where"))

        # The chart alone has changed, and the pin moves
        monkeypatch.chdir(ben / "fuel-costs")
        moved = [line.replace("in store lab", "in store default") for line in self.shown("moved to its snapshot", "## 5.")]
        _holds(self.said("lock", "inputs", "--update"), moved)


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
        """What the page depends on, as the tutorial's repository has it: six dataframes, a model, a table and a claim, *days* long."""
        parts = ['[project]\nid = "backofficedev/us_treasury_curve"\n[scripts]\nbuild = "python make.py"\n']
        for name in ("fed_yield_curve", "repo_public", "term_premium", "yield_slopes"):
            # The repo rates have weekends too, and only one day of them is there at first
            first = date(2025, 12, 31) if name == "repo_public" else date(2026, 1, 1)
            count = days if name != "repo_public" else days + 1 if days > 100 else 1
            # Five days after the first snapshot have no term premium
            left_out = range(52, 57) if name == "term_premium" else ()
            rows = [f"{first + timedelta(days=n)},4.1" for n in range(count) if n not in left_out]
            self.write(f"{name}.txt", "\n".join(["DATE,value", *rows, ""]))
            parts.append(f'[dataframes.{name}]\npath = "./_data/{name}.csv"\ndate_col = "DATE"\n')
        # One that an update leaves as it is, and one of as many rows as before, with no date
        self.write("nber_recessions.txt", "peak,trough\n2007-12-01,2009-06-01\n2020-02-01,2020-04-01\n")
        self.write("yield_curve_current.txt", "\n".join(["maturity,value", *(f"{n},{days}" for n in range(1, 31)), ""]))
        parts += [f'[dataframes.{name}]\npath = "./_data/{name}.csv"\n' for name in ("nber_recessions", "yield_curve_current")]
        self.write("model.txt", f'{{"slope": {days}}}\n')
        parts.append('[models.term_premium_ar1]\npath = "./_data/model.json"\n')
        Path("claims").mkdir(exist_ok=True)
        self.write("claims/curve_at_end.toml", f"ten_year = {days}\n")
        parts.append('[claims.curve_at_end]\nbody = "It slopes up."\ndata_path = "./claims/curve_at_end.toml"\n')
        Path("tables").mkdir(exist_ok=True)
        self.write("tables/year_end_yields.csv", f"year,ten_year\n2025,{days}\n")
        parts.append('[tables.year_end_yields]\npath = "./tables/year_end_yields.csv"\nkey_col = "year"\n')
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
        _holds(_chartbook("lock", "inputs", "--update"), _shown(self.PAGE, "8 moved"))

    def test_a_coauthor_builds_the_same_data(self, curve):
        _holds(_chartbook("run"), _shown(self.PAGE, "Locked 1 output in"))
        self.days(122)
        _holds(_chartbook("run"), _shown(self.PAGE, "✓ fed_yield_curve"))
        self.days(122, first="3.9")
        _holds(_chartbook("run"), _shown(self.PAGE, "✗ fed_yield_curve"))
