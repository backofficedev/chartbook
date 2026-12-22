"""Build the rates_paper example. This file uses the `doit` Python package.

Six steps: pin what the paper cites, make its results, write the values
for LaTeX, check every number the paper cites, compile the PDF if TeX is
installed, and build the site.

ChartBook needs no TeX. `chartbook export tex` writes a plain text file
of macros; only compiling the PDF needs pdflatex, and that step is skipped,
with a line saying so, where it is not installed.
"""

import shutil
import subprocess
from pathlib import Path

from doit.tools import config_changed

from chartbook import assets

DOIT_CONFIG = {
    "backend": "sqlite3",
    "dep_file": "./.doit-db.sqlite",
    "verbosity": 2,
}

LOCK_FILE = "./chartbook.lock"
PAPER = Path("./paper/main.tex")
EXPORT = "./paper/chartbook-values.tex"
APPENDIX = "./paper/fact-check.tex"
APPENDIX_XLSX = "./paper/fact-check.xlsx"
#: What the build writes that is committed in git: the numbers of the paper's claims and of Table 1
RESULTS = ["./claims/error_growth.toml", "./claims/forecast_band.toml", "./tables/rmse_by_horizon.csv"]
#: Reviews, recorded with `chartbook review add`: the site shows them
REVIEWS = sorted(Path("./reviews").glob("*.toml"))
#: The write-ups the site shows
DOCS = sorted(path for path in Path("./docs_src").rglob("*") if path.is_file())
#: What it writes that is not
EXHIBITS = [
    assets.path("table/rmse_by_horizon"),
    assets.path("chart/rmse_by_horizon"),
    assets.path("chart/rmse_by_horizon").with_suffix(".png"),
]


def pins_hold(task, values):
    """An uptodate check: whether `chartbook pin --check` passes, so that `chartbook pin` would change nothing."""
    chartbook = shutil.which("chartbook")
    return bool(chartbook) and subprocess.run([chartbook, "pin", "--check"], capture_output=True).returncode == 0


def task_pin():
    """Pin the commits of yield_curve and rate_forecast whose results the paper cites"""
    return {
        # `mode = "results"`: the pin is a commit, and reads committed files
        # there. `chartbook pin` never moves a pin; `chartbook pin --update` does.
        # Up to date while the lockfile pins every dependency, from where
        # [dependencies] says: `chartbook run` pins before it runs doit the first time
        "actions": ["chartbook pin"],
        "targets": [LOCK_FILE],
        "uptodate": [pins_hold],
    }


def task_results():
    """Make the paper's claims, Table 1 and Figure 1 from the pinned results"""
    return {
        "actions": ["python ./src/build_results.py"],
        "file_dep": ["./src/build_results.py", LOCK_FILE],
        "targets": [*RESULTS, *EXHIBITS],
    }


def task_export_tex():
    """Write the values and exhibits the paper inputs"""
    return {
        # It reads the paper too: a value of another pipeline is exported
        # where the paper cites it, with \\cbval or \\cbcheck
        "actions": [f"chartbook export tex {EXPORT}"],
        "file_dep": ["./chartbook.toml", LOCK_FILE, PAPER, *RESULTS, *EXHIBITS],
        "targets": [EXPORT],
    }


def task_fact_check():
    """Check every number the paper cites, and write the fact-checker's appendix"""
    return {
        # Fails the build on a number that no longer matches its source. After
        # the export, so that Table 1, which the paper inputs through it, is read too
        "actions": [f"chartbook claims check-tex --appendix {APPENDIX} --appendix {APPENDIX_XLSX}"],
        "file_dep": ["./chartbook.toml", LOCK_FILE, PAPER, EXPORT, *RESULTS, *EXHIBITS],
        "targets": [APPENDIX, APPENDIX_XLSX],
    }


def tex():
    """The TeX this machine has to compile the paper with: latexmk, pdflatex, or None."""
    return next((name for name in ("latexmk", "pdflatex") if shutil.which(name)), None)


def compile_pdf():
    """Compile paper/main.tex where TeX is installed; otherwise say it is skipped."""
    if shutil.which("latexmk"):
        command = ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", PAPER.name]
    elif shutil.which("pdflatex"):
        command = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", PAPER.name]
    else:
        print("paper/main.pdf: skipped, no pdflatex or latexmk on PATH. Everything else is built.")
        return True
    runs = 1 if command[0] == "latexmk" else 2  # pdflatex twice, for the references
    for _ in range(runs):
        done = subprocess.run(command, cwd=PAPER.parent, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode != 0:
            # TeX says what went wrong at the end of what it printed
            print("\n".join(done.stdout.splitlines()[-30:]))
            print(f"paper/main.pdf: {command[0]} failed. The whole log is paper/main.log.")
            return False
    print(f"Wrote {PAPER.with_suffix('.pdf')}")
    return True


def task_paper_pdf():
    """Compile the paper, if TeX is installed"""
    return {
        "actions": [compile_pdf],
        "file_dep": [PAPER, EXPORT, APPENDIX, *EXHIBITS],
        # With no TeX there is no PDF to make, and nothing is out of date: the
        # step is not run again until TeX is installed, which changes this
        "targets": [PAPER.with_suffix(".pdf")] if tex() else [],
        "uptodate": [config_changed({"tex": tex()})],
    }


def task_compile_sphinx_docs():
    """Compile the documentation site"""
    return {
        "actions": ["chartbook docs build -f"],
        "targets": ["./docs/index.html"],
        "file_dep": ["./README.md", "./chartbook.toml", LOCK_FILE, PAPER, *RESULTS, *EXHIBITS, *REVIEWS, *DOCS],
        "clean": True,
    }
