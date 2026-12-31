"""A git dependency that `chartbook run` builds gets its keys from the `.env` of the project that depends on it.

It is built in ChartBook's own copy of its commit, which has none: git leaves
a `.env` out. The message said to make one there, in a folder that the next
commit replaces.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from chartbook import config, jsonfile, run
from tests.test_run import _git, _pipeline, work  # noqa: F401

KEY = "CB_TEST_OF_A_KEY"
ASKS = f"""\
import os, pathlib, sys
from chartbook import env

pathlib.Path("_data").mkdir(exist_ok=True)
said = []
for name in ({KEY!r}, "DATA_DIR", "BASE_DIR", "MY_FOLDER"):
    try:
        said.append(f"{{name}}={{env.get(name)}}")
    except Exception as error:
        said.append(f"{{name}}: {{error}}")
pathlib.Path("_data/built.csv").write_text("a\\n1\\n", encoding="utf-8", newline="\\n")
pathlib.Path("_data/said.txt").write_text("\\n".join(said) + "\\n", encoding="utf-8", newline="\\n")
"""


@pytest.fixture(autouse=True)
def _none_set(monkeypatch):
    for name in (KEY, "DATA_DIR", "BASE_DIR", "MY_FOLDER", config.ASKED_BY_ENV_VAR):
        monkeypatch.delenv(name, raising=False)


def _asking(folder: Path, dependencies=None, code: str = ASKS) -> Path:
    """A pipeline whose build writes what `chartbook.env.get` gives it."""
    _pipeline(folder, {"build": f'"{sys.executable}" build.py'}, dependencies, dataframes={"built": {"path": "./_data/built.csv", "docs": "d"}})
    (folder / "build.py").write_text(code, encoding="utf-8", newline="\n")
    (folder / "requirements.txt").write_text("chartbook\n", encoding="utf-8", newline="\n")
    (folder / ".gitignore").write_text("/_data/\n.env\n", encoding="utf-8", newline="\n")
    return folder


def _committed(folder: Path) -> Path:
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "A pipeline")
    return folder


def _env(folder: Path, *lines: str) -> Path:
    (folder / ".env").write_text("".join(f"{line}\n" for line in lines), encoding="utf-8", newline="\n")
    return folder


def _built_for(project: Path, name: str = "rates") -> tuple[Path, str]:
    """Run *project*; the copy that the git dependency *name* was built in, and what its build was given."""
    report = run.run(project, echo=lambda line: None)
    assert report.failed is None, report.reason
    copy = next(step.directory for step in report.ran if step.id == name)
    return copy, (copy / "_data" / "said.txt").read_text(encoding="utf-8")


@pytest.fixture
def rates(work):
    return _committed(_asking(work / "rates"))


@pytest.fixture
def outlook(work, rates):
    return _asking(work / "outlook", {"rates": {"git": "../rates"}})


def test_the_key_of_the_project_is_given_and_none_of_its_folders(outlook):
    _env(outlook, f"{KEY}=a-key", f"DATA_DIR={outlook / '_data'}", f"BASE_DIR={outlook}", f"MY_FOLDER={outlook / 'x'}")
    copy, said = _built_for(outlook)
    assert said.startswith(f"{KEY}=a-key\nDATA_DIR={copy / '_data'}\nBASE_DIR={copy}\nMY_FOLDER: ")
    assert f"{outlook / '.env'} has it, as a folder of that project, and the build of a dependency takes none" in said
    assert (outlook / "_data" / "said.txt").read_text(encoding="utf-8").startswith(f"{KEY}=a-key\nDATA_DIR={outlook / '_data'}\n")


@pytest.mark.parametrize("folder", ["_elsewhere", "../shared"])
def test_nor_the_folder_of_its_data_wherever_that_is(outlook, work, folder):
    """A dependency that wrote its tables into another project's data folder would replace the ones of the same name."""
    _env(outlook, f"DATA_DIR={folder}", f"OUTPUT_DIR={work / 'out'}")
    copy, said = _built_for(outlook)
    assert f"\nDATA_DIR={copy / '_data'}\n" in said


def test_its_own_file_goes_first(outlook, rates):
    (rates / ".gitignore").write_text("/_data/\n", encoding="utf-8", newline="\n")
    _env(rates, f"{KEY}=its-own")
    _git(rates, "add", "-A")
    _git(rates, "commit", "--quiet", "-m", "A key for a test")
    _env(outlook, f"{KEY}=of-the-project")
    assert _built_for(outlook)[1].startswith(f"{KEY}=its-own\n")


@pytest.mark.parametrize("there", [False, True])
def test_a_name_that_is_nowhere_is_to_be_put_in_the_file_of_the_project(outlook, there):
    if there:
        _env(outlook, "ANOTHER=1")
    copy, said = _built_for(outlook)
    mine = outlook / ".env"
    where = f"nor in {mine}. Add a line to that file:" if there else f"and the project that depends on this one has no .env file. Make {mine}, with the line:"
    assert said.startswith(f"{KEY}: {KEY} not found. It is not in the environment, {where}\n  {KEY}=...\n"), said
    assert str(copy / ".env") not in said


def test_a_git_dependency_of_one_has_them_of_the_same_project(work, rates):
    middle = _committed(_asking(work / "middle", {"rates": {"git": str(rates)}}))
    top = _env(_asking(work / "top", {"middle": {"git": str(middle)}}), f"{KEY}=a-key")
    assert _built_for(top)[1].startswith(f"{KEY}=a-key\n")
    assert _built_for(top, "top")[1].startswith(f"{KEY}=a-key\n")


def test_a_project_in_a_worktree_gives_the_keys_of_its_main_checkout(work, rates):
    main = _env(_committed(_asking(work / "main", {"rates": {"git": str(rates)}})), f"{KEY}=a-key", f"MY_FOLDER={work / 'main' / 'x'}")
    other = work / "worktree"
    _git(main, "worktree", "add", "--quiet", str(other))
    copy, said = _built_for(other)
    assert said.startswith(f"{KEY}=a-key\nDATA_DIR={copy / '_data'}\n") and f"{main / '.env'} has it, as a folder" in said


def test_a_build_of_a_folder_is_told_of_no_other_project(outlook, work, monkeypatch):
    """Whatever the shell says: the variable is for one copy, and a build in any other folder does not get it."""
    other = _env(_asking(work / "other"), f"{KEY}=of-another")
    monkeypatch.setenv(config.ASKED_BY_ENV_VAR, jsonfile.dumps([str(work / "copy"), str(other)]))
    assert _built_for(outlook, "outlook")[1].startswith(f"{KEY}: ")
    environment = {**os.environ, config.ASKED_BY_ENV_VAR: jsonfile.dumps([str(work / "copy"), str(other)])}
    subprocess.run([sys.executable, "build.py"], cwd=outlook, env=environment, check=True)
    assert (outlook / "_data" / "said.txt").read_text(encoding="utf-8").startswith(f"{KEY}: ")


def test_the_variable_is_set_for_the_copy_alone(outlook, monkeypatch):
    given = []
    monkeypatch.setattr(run, "_execute", lambda script, directory, environment: given.append((directory, environment)) or 1)
    monkeypatch.setenv(config.ASKED_BY_ENV_VAR, "nonsense")
    monkeypatch.setenv("BASE_DIR", str(outlook))  # the folder of the project that asks, in a shell of its own
    run.run(outlook, echo=lambda line: None)
    (copy, environment), = given
    assert jsonfile.loads(environment[config.ASKED_BY_ENV_VAR]) == [str(copy), str(outlook)] and "BASE_DIR" not in environment
    run.execute("true", outlook, "build")
    assert config.ASKED_BY_ENV_VAR not in given[1][1] and given[1][1]["BASE_DIR"] == str(outlook)


def test_a_run_within_the_build_keeps_the_project(outlook, work, monkeypatch):
    """`build = "chartbook run analyze"` in a dependency, and a git dependency that such a run builds."""
    copy = work / "copy"
    monkeypatch.setenv(config.ASKED_BY_ENV_VAR, jsonfile.dumps([str(copy), str(outlook)]))
    inside = run._keys_from(dict(os.environ), copy, None)
    assert jsonfile.loads(inside[config.ASKED_BY_ENV_VAR]) == [str(copy), str(outlook)]
    below = run._keys_from(dict(os.environ), work / "another", copy)
    assert jsonfile.loads(below[config.ASKED_BY_ENV_VAR]) == [str(work / "another"), str(outlook)]


def test_nothing_is_built_and_no_key_given_for_a_project_that_is_not_trusted(outlook, monkeypatch):
    """Naming a git dependency in a pipeline that is trusted to run is the trust for its code."""
    _env(outlook, f"{KEY}=a-key")
    monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(run, "_execute", lambda *given: pytest.fail("a script was run"))
    with pytest.raises(run.NotTrustedError):
        run.run(outlook, echo=lambda line: None)
    assert config.ASKED_BY_ENV_VAR not in run._keys_from({}, outlook.parent / "copy", outlook)
    config.record_trust(outlook, "render")
    assert config.ASKED_BY_ENV_VAR not in run._keys_from({}, outlook.parent / "copy", outlook)
    config.record_trust(outlook, "run")
    assert config.ASKED_BY_ENV_VAR in run._keys_from({}, outlook.parent / "copy", outlook)
