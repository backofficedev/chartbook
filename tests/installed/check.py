"""The two packages as people install them: the tool once, by `uv tool`, and the client in each project.

    python tests/installed/check.py DIST [--polars 1.31.0] [--python 3.10]

DIST has the wheels of both packages. It is not a test pytest collects: it
installs real environments, with none of the suite's in them, and everything
it makes, settings and stores too, is in a temporary folder. It needs uv and
git, and nothing but the standard library.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RATES = """\
import polars as pl
from chartbook import data

frame = pl.DataFrame({"year": [2023, 2024, 2025], "rate": [4.5, 4.25, 4.0]})
frame.write_parquet(data.path("yields"))
frame.write_csv(data.path("yields_csv"))
# A number, and then text: a polars that is too old gives null for the first, and says nothing
data.path("ids").write_text('{"id": 7}\\n{"id": "A8"}\\n', encoding="utf-8")
"""

RATES_TOML = """\
[project]
id = "acme/rates"
name = "Rates"

[scripts]
build = "uv run python src/build.py && uv run chartbook --version"

[dataframes.yields]
path = "./_data/yields.parquet"
docs = "Rates by year."

[dataframes.yields_csv]
path = "./_data/yields.csv"
docs = "The same, as CSV."

[dataframes.ids]
path = "./_data/ids.jsonl"
docs = "Two names."
"""

REPORT = """\
from pathlib import Path
import polars as pl
from chartbook import data

lazy = data.load("rates:yields")
total = lazy.select(pl.col("rate").sum()).collect().item()
text = data.load("rates:yields_csv").collect()
assert text["rate"].sum() == total == 12.75, (text, total)
ids = data.load("rates:ids").collect()["id"].to_list()
assert ids == ["7", "A8"], ids
Path("_output").mkdir(exist_ok=True)
Path("_output/total.csv").write_text(f"total\\n{total}\\n", encoding="utf-8")
print("polars", pl.__version__, "total", total)
"""

REPORT_TOML = """\
[project]
id = "acme/report"
name = "Report"

[dependencies]
"acme/rates" = {}

[scripts]
build = "uv run python src/analysis.py"

[dataframes.total]
path = "./_output/total.csv"
depends_on = ["rates:dataframe/yields"]
docs = "The sum of the rates."
"""

#: What someone reads the first project with, whichever ChartBook they have.
READ_RATES = """\
from chartbook import data
print("total", data.load("rates:yields").collect()["rate"].sum(), "rows", data.load("rates:yields_csv").collect().height)
"""

#: The newest release, which a new project asks for (`_chartbook_version`): a coworker, or another project, still has it.
LAST_RELEASE = json.loads((Path(__file__).resolve().parents[2] / "template" / "cookiecutter.json").read_text(encoding="utf-8"))["_chartbook_version"]

#: All that a project gets with ChartBook. polars is in two packages since 1.35, and click has colorama on Windows.
SMALL = {
    "chartbook", "click", "colorama", "packaging", "polars", "polars-runtime-32", "python-decouple", "tomli", "tomli-w", "tomlkit",
}


class Failed(Exception):
    """Raised where something installed does not do what it should."""


def main() -> int:
    asked = argparse.ArgumentParser()
    asked.add_argument("dist", type=Path)
    asked.add_argument("--polars", default="", help="The projects' polars; the newest without it")
    asked.add_argument("--python", default=f"{sys.version_info.major}.{sys.version_info.minor}")
    given = asked.parse_args()
    dist = given.dist.resolve()
    (wheel,) = dist.glob("chartbook-*.whl")
    version = wheel.name.split("-")[1]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            check(Path(folder).resolve(), dist, version, given.polars, given.python)
        except Failed as failed:
            print(f"\nFAILED: {failed}", file=sys.stderr)
            return 1
    print("\nAll of it works.")
    return 0


def check(root: Path, dist: Path, version: str, polars: str, python: str) -> None:
    home = root / "home"
    home.mkdir()
    (root / "settings.toml").touch()
    kept = {}
    for name, command in (("UV_CACHE_DIR", ["uv", "cache", "dir"]), ("UV_PYTHON_INSTALL_DIR", ["uv", "python", "dir"])):
        kept[name] = subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()
    environment = {
        name: value for name, value in os.environ.items()
        if not name.startswith(("CHARTBOOK_", "CONDA_", "UV_", "PIPX_", "XDG_")) and name not in ("VIRTUAL_ENV", "PYTHONPATH")
    }
    environment |= {
        **kept, "HOME": str(home), "USERPROFILE": str(home), "UV_PYTHON": python, "UV_NO_CONFIG": "1",
        "UV_FIND_LINKS": str(dist),
        "APPDATA": str(home / "AppData" / "Roaming"), "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "UV_TOOL_BIN_DIR": str(root / "commands"), "PYTHONUTF8": "1",
        "CHARTBOOK_STORE": str(root / "store"), "CHARTBOOK_CACHE": str(root / "cache"),
        "CHARTBOOK_GIT_CACHE": str(root / "git"), "CHARTBOOK_SYSTEM_SETTINGS": str(root / "settings.toml"),
        **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in (("NAME", "t"), ("EMAIL", "t@example.invalid"))},
    }
    # As a person's shell has it: the folder where uv puts commands is on PATH
    environment["PATH"] = os.pathsep.join([str(root / "commands"), environment["PATH"]])

    def run(*command, folder=root, fails=False, given=None):
        shown = " ".join(map(str, command))
        print(f"$ {shown}", flush=True)
        # By shutil.which, since Windows looks a command up on this process's PATH and not on the one given
        import shutil

        started = shutil.which(str(command[0]), path=(given or environment)["PATH"]) or command[0]
        done = subprocess.run(
            [str(started), *map(str, command[1:])], cwd=folder, env=given or environment, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        )
        if (done.returncode != 0) != fails:
            raise Failed(f"`{shown}` gave exit code {done.returncode}:\n{done.stdout}")
        return done.stdout

    def has(text, *wanted):
        for one in wanted:
            if one not in text:
                raise Failed(f"{one!r} is not in what was said:\n{text}")

    def project(name, manifest, script, source):
        folder = root / name
        (folder / "src").mkdir(parents=True)
        (folder / "_data").mkdir()
        (folder / "chartbook.toml").write_text(manifest, encoding="utf-8")
        (folder / "README.md").write_text(f"# {name}\n", encoding="utf-8")
        (folder / "src" / script).write_text(source, encoding="utf-8")
        (folder / ".gitignore").write_text(".venv/\n_data/\n_output/\n", encoding="utf-8")
        (folder / "pyproject.toml").write_text(
            f'[project]\nname = "{name}"\nversion = "0"\nrequires-python = ">=3.10"\n'
            f'dependencies = ["chartbook=={version}", "polars{f"=={polars}" if polars else ""}"]\n',
            encoding="utf-8",
        )
        run("git", "init", "-q", folder=folder)
        run("uv", "sync", "--refresh-package", "chartbook", folder=folder)
        run("chartbook", "trust", folder=folder)
        return folder

    print("\n--- The tool, once")
    run("uv", "tool", "install", "--refresh-package", "chartbook", "--refresh-package", "chartbook-cli",
        # An earlier uv (0.5) takes a development version only of a package that is named to it
        "--with", f"chartbook=={version}", f"chartbook-cli=={version}")
    if run("chartbook", "--version").strip() != f"chartbook, version {version}":
        raise Failed("`chartbook --version` is not the tool's")

    print("\n--- A project that has only the client, run by the tool")
    rates = project("rates", RATES_TOML, "build.py", RATES)
    brought = {one["name"] for one in json.loads(run("uv", "pip", "list", "--quiet", "--format", "json", folder=rates).splitlines()[-1])}
    if not {"chartbook", "polars"} <= brought <= SMALL:
        raise Failed(f"The project's environment has {sorted(brought)}, and should have no more than {sorted(SMALL)}")
    # A command in a build is the tool that runs it, whichever `chartbook` the script finds
    has(run("chartbook", "run", folder=rates), f"chartbook-cli {version} (tool")
    run("git", "add", "-A", folder=rates)
    run("git", "commit", "-qm", "First", folder=rates)
    run("chartbook", "snapshot", folder=rates)

    print("\n--- A second one reads the first")
    report = project("report", REPORT_TOML, "analysis.py", REPORT)
    run("chartbook", "lock", "inputs", folder=report)
    by_tool = run("chartbook", "run", folder=report)
    has(by_tool, "total 12.75", *([f"polars {polars}"] if polars else []))
    lockfile = (report / "chartbook.lock").read_bytes()

    print("\n--- The project's own `chartbook` hands over to the same tool")
    has(run("uv", "run", "chartbook", "--version", folder=report), f"chartbook {version} (client", f"chartbook-cli {version} (tool")
    run("uv", "run", "chartbook", "run", "--force", folder=report)
    run("uv", "run", "chartbook", "lock", "inputs", "--check", folder=report)

    print("\n--- Someone with only the client")
    # Nor is a command of it on PATH, where one leads to the tool wherever it is installed
    folders = environment["PATH"].split(os.pathsep)
    path = os.pathsep.join(one for one in folders if not any(Path(one, name).exists() for name in ("chartbook", "chartbook.exe")))
    alone = {**environment, "UV_TOOL_DIR": str(root / "no-tools"), "PATH": path}
    has(run("uv", "run", "python", "src/analysis.py", folder=report, given=alone), "total 12.75")
    has(run("uv", "run", "chartbook", "run", folder=report, given=alone, fails=True), "uv tool install chartbook-cli")
    has(run("uv", "run", "python", "-c", "from chartbook import data; data.sql('select * from {rates:yields}')", folder=report, given=alone, fails=True),
        'uv add "chartbook[sql]"')
    if (report / "chartbook.lock").read_bytes() != lockfile:
        raise Failed("Reading changed chartbook.lock")

    print(f"\n--- A coworker still on ChartBook {LAST_RELEASE}, with the same store and lockfiles")
    run("uv", "venv", "-q", str(root / "last"))
    its = {name: root / "last" / (f"Scripts/{name}.exe" if os.name == "nt" else f"bin/{name}") for name in ("python", "chartbook")}
    run("uv", "pip", "install", "-q", "--python", its["python"], f"chartbook=={LAST_RELEASE}" if LAST_RELEASE == "0.8.0" else f"chartbook-cli=={LAST_RELEASE}")  # 0.8.0 was one package
    has(run(its["python"], "-c", READ_RATES, folder=report), "total 12.75 rows 3")  # what this version pinned
    run(its["chartbook"], "lock", "--check", folder=report)
    (rates / "src" / "build.py").write_text(RATES.replace("4.0]", "3.0]"), encoding="utf-8")
    run(its["chartbook"], "run", folder=rates)
    run(its["chartbook"], "lock", "outputs", "--update", folder=rates)
    run("git", "commit", "-qam", "Made by the last release", folder=rates)
    run(its["chartbook"], "snapshot", folder=rates)
    if (report / "chartbook.lock").read_bytes() != lockfile:
        raise Failed(f"Reading with {LAST_RELEASE} changed chartbook.lock")
    run("chartbook", "lock", "inputs", "--update", folder=report)  # and this version reads what that one made
    has(run("uv", "run", "python", "-c", READ_RATES, folder=report), "total 11.75 rows 3")
    has(run(its["python"], "-c", READ_RATES, folder=report), "total 11.75 rows 3")

    print("\n--- The tool builds a site")
    run("chartbook", "docs", "build", "-f", folder=report)
    if "acme/report" not in (report / "docs" / "index.json").read_text(encoding="utf-8"):
        raise Failed("The site has no index of the project")


if __name__ == "__main__":
    sys.exit(main())
