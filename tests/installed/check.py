"""The two packages as people install them: the tool once, by `uv tool`, and the client in each project.

    python tests/installed/check.py DIST [--polars 1.31.0] [--python 3.10]

DIST has the wheels of both packages. It is not a test pytest collects: it
installs real environments, with none of the suite's in them, and everything
it makes, settings and stores too, is in a temporary folder. It needs uv and
git, and nothing but the standard library.

A line that ChartBook says is typed here as it is said, since what is wrong
with one is found only so: it upgrades another environment, or nothing.
"""

import argparse
import base64
import contextlib
import hashlib
import http.server
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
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
with urllib.request.urlopen("https://pypi.org/pypi/chartbook-cli/json", timeout=60) as _answer:
    _ON_PYPI = set(json.load(_answer)["releases"]) | {"0.8.0"}  # which was one package
if LAST_RELEASE not in _ON_PYPI or f'"{LAST_RELEASE}"' in (Path(__file__).resolve().parents[2] / "src" / "chartbook" / "__about__.py").read_text(encoding="utf-8"):
    # The commit of a release, or one after it, and PyPI does not have it yet: the newest before it that PyPI has, as the changelog has them
    print(f"ChartBook {LAST_RELEASE} is not on PyPI yet, or is this one: the coworker has the release before it.")
    changes = (Path(__file__).resolve().parents[2] / "docs_src" / "changelog.md").read_text(encoding="utf-8")
    LAST_RELEASE = next(v for v in re.findall(r"^## \[(\d+\.\d+\.\d+)\] - ", changes, re.M) if v != LAST_RELEASE and v in _ON_PYPI)

#: All that a project gets with ChartBook. polars is in two packages since 1.35, and click has colorama on Windows.
SMALL = {
    "chartbook", "click", "colorama", "packaging", "polars", "polars-runtime-32", "python-decouple", "tomli", "tomli-w", "tomlkit",
}


def pretend_a_later_one(dist: Path, to: Path, version: str) -> str:
    """Write both wheels again as if they were the release after this one, and give its version.

    The code is the same: what is tried with them is what happens where the
    tool is upgraded and a project is not, or the other way round.
    """
    major, minor = re.match(r"(\d+)\.(\d+)", version).groups()
    later = f"{major}.{int(minor) + 1}.0"
    to.mkdir()
    for name in ("chartbook", "chartbook_cli"):
        (wheel,) = dist.glob(f"{name}-{version}-*.whl")
        record = f"{name}-{later}.dist-info/RECORD"
        lines = []
        with zipfile.ZipFile(wheel) as was, zipfile.ZipFile(to / wheel.name.replace(version, later), "w", zipfile.ZIP_DEFLATED) as now:
            for item in was.namelist():
                content, written = was.read(item), item.replace(f"-{version}.", f"-{later}.")
                if written == record:
                    continue
                if written.endswith((".dist-info/METADATA", "/__about__.py", "chartbook_cli/__init__.py")):
                    content = content.replace(version.encode(), later.encode())
                now.writestr(written, content)
                digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
                lines.append(f"{written},sha256={digest},{len(content)}")
            now.writestr(record, "\n".join([*lines, f"{record},,", ""]))
    return later


@contextlib.contextmanager
def an_index(*versions):
    """An index of the tool's releases at an address of this computer, as PyPI has one; gives the address."""
    files = [{"filename": f"chartbook_cli-{version}-py3-none-any.whl", "requires-python": ">=3.10", "yanked": False} for version in versions]
    said = json.dumps({"files": files}).encode()

    class Index(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        def log_message(self, *_):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Index) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/simple/chartbook-cli/"
        finally:
            server.shutdown()


def at_a_terminal(command, folder, environment) -> str:
    """What a command writes where a person reads it: a pseudo-terminal, which Windows has none of that is this simple."""
    import pty

    print(f"$ {' '.join(map(str, command))}    (at a terminal)", flush=True)
    ours, theirs = pty.openpty()
    process = subprocess.Popen(list(map(str, command)), cwd=folder, env=environment, stdin=theirs, stdout=theirs, stderr=theirs)
    os.close(theirs)
    said = b""
    while True:
        try:
            piece = os.read(ours, 65536)
        except OSError:  # Linux says so where the other end is closed, and macOS gives nothing
            break
        if not piece:
            break
        said += piece
    os.close(ours)
    process.wait()
    return re.sub(r"\x1b\[[0-9;]*m", "", said.decode("utf-8", errors="replace")).replace("\r\n", "\n")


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
        "CHARTBOOK_NO_UPDATE_CHECK": "1",  # PyPI is never asked from here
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

    print("\n--- And with Sphinx and MkDocs, from the libraries that are the newest today")
    # uv.lock holds the suite to those of the day it was made: linkify-it-py 3.0.0 broke each new installation, and no test saw it
    (report / "README.md").write_text("# report\n\nSee https://example.org, and `code`.\n", encoding="utf-8")
    for writer in ("sphinx", "mkdocs"):
        run("uv", "venv", "-q", str(root / writer))
        its_own = root / writer / ("Scripts/chartbook.exe" if os.name == "nt" else "bin/chartbook")
        run("uv", "pip", "install", "-q", f"chartbook=={version}", f"chartbook-cli[{writer}]=={version}", given={**environment, "VIRTUAL_ENV": str(root / writer)})
        run(its_own, "docs", "build", "-f", folder=report, given={**environment, "CHARTBOOK_SITE_WRITER": writer})
        if "example.org" not in (report / "docs" / "index.html").read_text(encoding="utf-8"):
            raise Failed(f"The site made with {writer} has not the README")
    (report / "README.md").write_text("# report\n", encoding="utf-8")

    later = pretend_a_later_one(dist, root / "later", version)
    environment["UV_FIND_LINKS"] = f"{dist},{root / 'later'}"

    def typed(line):
        """The words of a line that was said, as this system's shell takes them: a backslash is part of a path on Windows."""
        return [word.strip("\"'") for word in shlex.split(line, posix=False)] if os.name == "nt" else shlex.split(line)

    def as_it_says(said, begins, folder, given=None):
        """Type the line that begins so, as it is: alone on its line, after `Upgrade: ` or `Install: `."""
        line = next((one for one in re.findall(r"^(?:Upgrade|Install): (.+)$", said, re.MULTILINE) if one.startswith(begins)), None)
        if line is None:
            raise Failed(f"No line that begins with {begins!r} is in what was said:\n{said}")
        run(*typed(line), folder=folder, given=given)

    print(f"\n--- The tool says once that there is {later}, and the line it gives")
    noticed = {
        name: value for name, value in environment.items()
        if name not in ("CHARTBOOK_NO_UPDATE_CHECK", "NO_UPDATE_NOTIFIER", "CI", "NO_COLOR")  # as a person's shell is, and no runner's
    } | {
        "UV_TOOL_DIR": str(root / "noticed"), "UV_TOOL_BIN_DIR": str(root / "noticed" / "commands"), "CHARTBOOK_CACHE": str(root / "noticed-cache"),
        "PATH": os.pathsep.join([str(root / "noticed" / "commands"), environment["PATH"]]),
    }
    run("uv", "tool", "install", "--with", f"chartbook=={version}", f"chartbook-cli=={version}", given=noticed)
    its = root / "noticed" / "chartbook-cli" / ("Scripts" if os.name == "nt" else "bin")
    notice = f"ChartBook {later} is available (you have {version})\nUpgrade: "

    def note():
        return list((root / "noticed-cache").rglob("newest-*.json"))

    with an_index(version, later) as address:
        noticed["CHARTBOOK_TESTS_UPDATE_INDEX"] = address
        if os.name == "nt":
            # What a command does at its end, less the question whether a person is there
            ask = "from chartbook import _newer as n; f = n._folder(); n._is_the_first(f, 'asked') and n._is_a_release() and n._start_asking(f)"
            run(its / "python.exe", "-c", ask, given=noticed)
        elif "available" in at_a_terminal([its / "chartbook", "store", "info"], root, noticed):
            raise Failed("It says a later release before anything was asked")
        end = time.monotonic() + 60
        while not note():
            if time.monotonic() > end:
                raise Failed("The process that asks for the releases noted none in a minute")
            time.sleep(0.1)
    if "available" in run("chartbook", "store", "info", given=noticed):
        raise Failed("It says a later release where no person is there to read it")
    if os.name != "nt":
        has(at_a_terminal([its / "chartbook", "store", "info"], root, noticed), f"\n\n{notice}")
        if "available" in at_a_terminal([its / "chartbook", "store", "info"], root, noticed):
            raise Failed("It says a later release twice in a day")
    # Asked by a client that has a person at its terminal, as `uv run chartbook --version` asks
    said = run("chartbook", "--version", given={**noticed, "CHARTBOOK_SAYS_VERSION_FOR_A_CLIENT": "1"})
    has(said, notice)
    as_it_says(said, "uv tool ", root, noticed)
    has(run("chartbook", "--version", given={**noticed, "CHARTBOOK_SAYS_VERSION_FOR_A_CLIENT": "1"}), f"version {later}")
    if "available" in run("chartbook", "--version", given={**noticed, "CHARTBOOK_SAYS_VERSION_FOR_A_CLIENT": "1"}):
        raise Failed("It says that there is a later release than the newest")

    print(f"\n--- One project is brought to a later release, {later}, before the tool")
    run("uv", "add", f"chartbook=={later}", folder=report)
    (report / "src" / "analysis.py").write_text(REPORT.replace("12.75", "11.75"), encoding="utf-8")  # what it pins now
    has(run("chartbook", "run", "--force", folder=report), "total 11.75")
    run("chartbook", "lock", "outputs", "--update", folder=report)
    lockfile = (report / "chartbook.lock").read_bytes()
    has(run("uv", "run", "chartbook", "--version", folder=report), f"chartbook {later} (client", f"chartbook-cli {version} (tool")
    run("uv", "run", "chartbook", "lock", "--check", folder=report)

    print("\n--- It then asks for the later one, and the tool says how to have it")
    manifest = report / "chartbook.toml"
    manifest.write_text(REPORT_TOML.replace('name = "Report"\n', f'name = "Report"\nrequires_chartbook = ">={later}"\n'), encoding="utf-8")
    as_it_says(run("chartbook", "run", folder=report, fails=True), "uv tool ", root)
    has(run("chartbook", "--version"), f"version {later}")
    has(run("chartbook", "run", "--force", folder=report), "total 11.75")
    run("chartbook", "lock", "--check", folder=report)

    print("\n--- The tool is now later than the other project, which is the project's choice, until it asks for more")
    if "Upgrade: " in run("chartbook", "run", "--force", folder=rates):
        raise Failed("A project is told of a later release that it does not ask for")
    (rates / "chartbook.toml").write_text(RATES_TOML.replace('name = "Rates"\n', f'name = "Rates"\nrequires_chartbook = ">={later}"\n'), encoding="utf-8")
    said = run("chartbook", "run", "--force", folder=rates, fails=True)
    has(said, f"acme/rates needs ChartBook {later} or later, and its own environment has {version}.\nUpgrade: ")
    as_it_says(said, "uv add ", rates)
    run("chartbook", "run", "--force", folder=rates)
    run("chartbook", "lock", "--check", folder=rates)
    if (report / "chartbook.lock").read_bytes() != lockfile:
        raise Failed(f"ChartBook {later} beside {version} changed chartbook.lock")

    print("\n--- Both in one environment, and one of them upgraded alone")
    run("uv", "venv", "-q", str(root / "one"))
    one = {**environment, "VIRTUAL_ENV": str(root / "one")}
    both = root / "one" / ("Scripts/chartbook.exe" if os.name == "nt" else "bin/chartbook")
    run("uv", "pip", "install", "-q", f"chartbook=={version}", f"chartbook-cli=={version}", given=one)
    run("uv", "pip", "install", "-q", "-U", "chartbook", given=one)
    as_it_says(run(both, "ls", given=one, fails=True), "uv pip install ", root, one)
    has(run(both, "--version", given=one), f"version {later}")


if __name__ == "__main__":
    sys.exit(main())
