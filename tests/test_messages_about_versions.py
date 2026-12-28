"""What ChartBook says of its own versions is short, and ends in one command that is alone on its line and works as it is typed.

Somebody reads it who wanted to do something else, and may never have
upgraded anything. So, whichever command they typed and however ChartBook was
installed: one sentence of what is wrong, and then ``Upgrade: `` or
``Install: `` and the command. No choice of two, no backquotes to leave out,
no period to copy by mistake. docs_src/contributing.md has the rules for
what every command prints.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import chartbook_cli
import pytest
from click.testing import CliRunner

from chartbook import _installs, _launcher, manifest
from chartbook.cli import main
from tests.fixtures import commit_pipeline
from tests.small_client import make_environment
from tests.test_every_command_is_fast import BUDGETS

#: The most letters in a line of one, less the folders in it and a snapshot's name, whose length is nobody's choice
MOST = 125
#: What a line to type begins with: the program, which may be named by where it is
A_COMMAND = re.compile(r'(uv|pipx|pip|chartbook|"?[^ "`]*python[\d.]*(\.exe)?"?) [a-z-][^`]*[^`.,; ]')
LABELS = ("Upgrade: ", "Install: ", "To raise it: ")
#: What used to be said, which left the reader to choose, or said a specifier for a sentence
NO_MORE = ("in a uv project", "requires ChartBook", "this version of ChartBook reads", "Install one that meets it")

#: What is printed for a program has the same words, in one string
COMMANDS = sorted({budget.args for budget in BUDGETS if "--json" not in budget.args} - {"--help", "--version"})

MANIFEST = """\
[project]
id = "acme/study"
{requires}
[scripts]
build = "true"

[dataframes.copy]
path = "_output/copy.csv"
docs = "x"

[charts.plot]
path = "_output/plot.html"
docs = "x"

[claims.slope]
body = "The slope is [0.42](#slope)."
data_path = "claims/slope.toml"

[tables.fit]
path = "tables/fit.toml"
"""
FILES = {
    "_output/copy.csv": "a\n1\n", "_output/plot.html": "<html></html>", "claims/slope.toml": "slope = 0.42\n",
    "tables/fit.toml": "[ols]\nbeta = 0.42\n", "paper.tex": "\\cbcheck{0.42}{claim/slope#slope}\n", "README.md": "# x\n", ".gitignore": "_output/\n",
}


def is_well_said(text: str, *folders) -> bool:
    """Whether every message about versions in what a command wrote is as it should be; asserts what is not.

    :returns: Whether there was one at all.
    """
    for folder in folders:
        text = text.replace(str(folder), "")
    lines = re.sub(r"\d{4}-\d\d-\d\dT\d{6}Z_[0-9a-f]{12}", "", text).splitlines()
    for number, line in enumerate(lines):
        assert not any(old in line for old in NO_MORE), line
        for label in LABELS:
            if label not in line:
                continue
            assert line.startswith(label), f"The command is not on a line of its own: {line!r}"
            assert A_COMMAND.fullmatch(line[len(label):]), f"More than a command, or none: {line!r}"
            above = lines[number - 1]
            assert number and above.endswith("."), f"No sentence is before it: {above!r}"
            assert len(above) <= MOST, f"{len(above)} letters: {above!r}"
            assert not any(above.startswith(one) for one in LABELS), f"Two commands to choose from: {above!r}, {line!r}"
    return any(line.startswith(LABELS) for line in lines)


@pytest.fixture
def study(tmp_path):
    """Makes a project that has something of a later ChartBook's."""

    def make(of: str) -> Path:
        folder, store = tmp_path / "study", Path(os.environ["CHARTBOOK_STORE"])
        files = {**FILES, "chartbook.toml": MANIFEST.format(requires='requires_chartbook = ">=99.0"' if of == "manifest" else "")}
        if of == "lockfile":
            files["chartbook.lock"] = json.dumps({"schema": "chartbook/lock/v99", "root": "acme/study"})
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        commit_pipeline(folder)
        if of == "snapshot":
            assert CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(folder)]).exit_code == 0
            for path in store.rglob("snapshot.json"):
                record = json.loads(path.read_text(encoding="utf-8"))
                path.chmod(0o644)
                path.write_text(json.dumps({**record, "schema": "chartbook/snapshot/v99"}), encoding="utf-8", newline="\n")
        if of == "store":
            store.mkdir(parents=True, exist_ok=True)
            (store / "store.json").write_text(json.dumps({"schema": "chartbook/store/v99"}), encoding="utf-8", newline="\n")
        return folder

    return make


@pytest.mark.parametrize("of, at_least", [("manifest", 12), ("lockfile", 5), ("store", 5), ("snapshot", 2)])
def test_every_command_that_meets_a_later_one_says_it_well(study, tmp_path, monkeypatch, of, at_least):
    """Whatever has it to say: a wrapper around an error that puts a sentence after it breaks the line to type."""
    monkeypatch.chdir(study(of))
    said_by = []
    for command in COMMANDS:
        words = command.replace("acme/up", "acme/study").replace("dataframe/returns", "dataframe/copy").split()
        done = CliRunner().invoke(main, words, input="")
        assert done.exception is None or isinstance(done.exception, SystemExit), f"chartbook {command}: {done.exception!r}"
        if is_well_said(done.output, tmp_path, os.path.realpath(tmp_path), os.environ["CHARTBOOK_STORE"]):
            said_by.append(command)
    assert len(said_by) >= at_least, said_by


@pytest.fixture(params=["pip", "conda and another environment", "uv venv", "uv project", "uv tool", "uv tool at a version", "pipx", "pipx at a version"])
def installed(request, tmp_path, monkeypatch):
    """An environment with the tool, by each of the ways there are."""
    here = tmp_path / ".venv"
    here.mkdir()
    monkeypatch.setattr(sys, "prefix", str(here))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("UV", "/bin/uv")
    if request.param.startswith("uv tool"):
        version = ', specifier = "==0.9.0"' if "version" in request.param else ""
        receipt = f'[tool]\nrequirements = [{{ name = "chartbook-cli"{version} }}]\n'
        (here / "uv-receipt.toml").write_text(receipt, encoding="utf-8", newline="\n")
    elif request.param.startswith("pipx"):
        asked = f"chartbook-cli{'==0.9.0' if 'version' in request.param else ''}"
        (here / "pipx_metadata.json").write_text(json.dumps({"main_package": {"package_or_url": asked}}), encoding="utf-8", newline="\n")
    elif request.param == "uv project":
        monkeypatch.setattr(_installs, "uv_project", lambda *_: str(tmp_path))
    elif request.param == "uv venv":
        monkeypatch.setattr(_installs, "_made_by_uv", lambda *_: True)
    elif request.param != "pip":
        monkeypatch.setattr(_installs, "_its_pip_is_first", lambda *_: False)
    return request.param


def _raised(error, call) -> str:
    with pytest.raises(error) as raised:
        call()
    return str(raised.value)


@pytest.mark.parametrize("tool", [True, False])
def test_every_message_is_well_said_however_it_was_installed(installed, monkeypatch, tool):
    monkeypatch.setattr(_installs, "has_tool", lambda: tool)
    for asked in (">=99.0", "==99.1", "~=99.1", "<0.9", "==0.8.*", ">=0.5,<0.7"):
        said = _raised(manifest.RequiresChartbookError, lambda: manifest.require_chartbook({"project": {"requires_chartbook": asked}}))
        assert is_well_said(said.split("\nThen, in place")[0]) and len(said.splitlines()) <= 3, said
        assert said.startswith("this project needs ")
    assert is_well_said(manifest.later_form_said("chartbook.lock", "chartbook/lock/v99", "chartbook/lock/v4"))
    monkeypatch.setattr(chartbook_cli, "__version__", "0.0.1")
    assert is_well_said(_raised(_launcher.NotTheToolError, lambda: _launcher.which_tool({})))


def test_no_tool_is_said_in_five_lines(monkeypatch, tmp_path):
    """It is the first thing seen by whoever upgrades from the one package there was, and typed a command that worked."""
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(_installs, "has_tool", lambda: False)
    receipt = '[tool]\nrequirements = [{ name = "chartbook", extras = ["sphinx"] }]\n'
    for older in (False, True):
        if older:
            (tmp_path / "uv-receipt.toml").write_text(receipt, encoding="utf-8", newline="\n")
        lines = [line for line in _launcher._how_to_install().splitlines() if line]
        assert len(lines) <= 5 and all(len(line) <= 80 for line in lines), lines
        typed = [line for line in lines if line.startswith("    ")]
        assert len(typed) == (2 if older else 1) and all(A_COMMAND.fullmatch(line.strip()) for line in typed)


@pytest.mark.parametrize("of", ["manifest", "lockfile"])
def test_a_script_ends_with_the_same_two_lines(study, tmp_path, of):
    """Python's own account of where it was is above them; the last two lines are what a person reads."""
    folder = study(of)
    toml = folder / "chartbook.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + '\n[dependencies]\n"acme/up" = {}\n', encoding="utf-8", newline="\n")
    python = make_environment(tmp_path / "small")
    done = subprocess.run(
        [str(python), "-c", "from chartbook import data\ndata.load('acme/up:returns')"], cwd=folder, capture_output=True, text=True, encoding="utf-8",
    )
    assert done.returncode == 1 and done.stderr.startswith("Traceback")
    last = "\n".join(done.stderr.splitlines()[-2:])
    assert is_well_said(re.sub(r"^chartbook\.\w+\.\w+: ", "", last), tmp_path, os.path.realpath(tmp_path)), last
    assert last.splitlines()[-1].endswith(('install -U "chartbook>=99.0"', "install -U chartbook"))


def test_what_these_tests_would_not_let_by():
    """The forms there have been, and one with a sentence put after it."""
    for bad in (
        "This project requires ChartBook >=99.0.",
        "It needs a later one. Upgrade: uv tool upgrade chartbook-cli",
        "It needs a later one.\nUpgrade: uv tool upgrade chartbook-cli. Nothing after it was run.",
        "It needs a later one.\nUpgrade: `uv tool upgrade chartbook-cli`",
        "It needs a later one.\nUpgrade: uv tool upgrade chartbook-cli\nUpgrade: pipx upgrade chartbook-cli",
        f"It needs a later one, {'since ' * 20}.\nUpgrade: uv tool upgrade chartbook-cli",
    ):
        with pytest.raises(AssertionError):
            is_well_said(bad)
