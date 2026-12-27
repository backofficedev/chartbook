"""ChartBook installed apart from the project it works on (``chartbook._surroundings``): whose Python runs what."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from chartbook import _surroundings as surroundings
from chartbook import audit, config, run
from tests.test_reviews_and_audit import _init_git, _write_toml

BIN = "Scripts" if os.name == "nt" else "bin"
COMMAND = "chartbook.exe" if os.name == "nt" else "chartbook"
PYTHON = "python.exe" if os.name == "nt" else "python"


@pytest.fixture(autouse=True)
def nothing_active(monkeypatch):
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV", surroundings.TOOL_ENV_VAR):
        monkeypatch.delenv(name, raising=False)


def _environment(prefix: Path, *files: str) -> Path:
    """A folder laid out as an environment, whose Python and ``chartbook`` are empty files that can be found."""
    (prefix / BIN).mkdir(parents=True)
    for name in (PYTHON, COMMAND):
        (prefix / BIN / name).write_text("", encoding="utf-8", newline="\n")
        (prefix / BIN / name).chmod(0o755)
    for name in files:
        (prefix / name).write_text("", encoding="utf-8", newline="\n")
    return prefix


@pytest.fixture
def tool(tmp_path, monkeypatch):
    """ChartBook running from an environment ``uv tool install`` made for it."""
    prefix = _environment(tmp_path / "tools" / "chartbook", "uv-receipt.toml")
    monkeypatch.setattr(sys, "prefix", str(prefix))
    return prefix


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / ".git").mkdir()
    return folder


class TestIsApart:
    def test_installed_into_the_project_it_is_not(self, project, monkeypatch):
        monkeypatch.setattr(sys, "prefix", str(_environment(project / ".venv")))
        assert not surroundings.is_apart(project, {})
        assert surroundings.project_python(project, {}) == [sys.executable]

    def test_in_the_environment_that_is_active_it_is_not(self, project, tmp_path, monkeypatch):
        prefix = _environment(tmp_path / "env")
        monkeypatch.setattr(sys, "prefix", str(prefix))
        assert not surroundings.is_apart(project, {"VIRTUAL_ENV": str(prefix)})
        assert not surroundings.is_apart(project, {"CONDA_PREFIX": str(prefix), "CONDA_DEFAULT_ENV": "work"})

    def test_where_nothing_says_so_it_is_not(self, project, tmp_path, monkeypatch):
        """An environment used by its full path and never activated, as a CI job may."""
        monkeypatch.setattr(sys, "prefix", str(_environment(tmp_path / "env")))
        assert not surroundings.is_apart(project, {})
        base = {"CONDA_PREFIX": str(tmp_path / "conda"), "CONDA_DEFAULT_ENV": "base"}
        assert not surroundings.is_apart(project, base)

    @pytest.mark.parametrize("receipt", ["uv-receipt.toml", "pipx_metadata.json"])
    def test_in_an_environment_made_for_the_command_it_is(self, project, tmp_path, monkeypatch, receipt):
        monkeypatch.setattr(sys, "prefix", str(_environment(tmp_path / "tool", receipt)))
        assert surroundings.is_apart(project, {})

    @pytest.mark.parametrize("folder", ["archive-v0", "environments-v2"])
    def test_under_uvx_it_is(self, project, tmp_path, monkeypatch, folder):
        monkeypatch.setattr(sys, "prefix", str(_environment(tmp_path / "uv" / folder / "09yxVWc0")))
        assert surroundings.is_apart(project, {})

    def test_where_the_project_has_another_it_is(self, project, tmp_path, monkeypatch):
        monkeypatch.setattr(sys, "prefix", str(_environment(tmp_path / "opt")))
        _environment(project / ".venv")
        assert surroundings.is_apart(project, {})


class TestForAScript:
    def test_the_tools_own_commands_go_last_and_stay(self, tool, project):
        path = os.pathsep.join([str(tool / BIN), "/usr/bin", "/bin"])
        given = surroundings.for_a_script({"PATH": path}, project)
        assert given["PATH"].split(os.pathsep) == ["/usr/bin", "/bin", str(tool / BIN)]
        assert given["CHARTBOOK_TOOL"] == str(tool / BIN / COMMAND)

    def test_a_path_without_them_is_as_it_was(self, tool, project):
        path = os.pathsep.join(["/usr/bin", "/bin"])
        assert surroundings.for_a_script({"PATH": path}, project)["PATH"] == path

    def test_in_the_projects_environment_path_is_as_it_was(self, project, monkeypatch):
        prefix = _environment(project / ".venv")
        monkeypatch.setattr(sys, "prefix", str(prefix))
        path = os.pathsep.join([str(prefix / BIN), "/usr/bin"])
        assert surroundings.for_a_script({"PATH": path}, project)["PATH"] == path

    def test_a_shared_environment_keeps_its_place(self, project, tmp_path, monkeypatch):
        """ChartBook in conda's base, and a .venv nobody uses: the build's `python` is still base's."""
        prefix = _environment(tmp_path / "conda")
        monkeypatch.setattr(sys, "prefix", str(prefix))
        _environment(project / ".venv")
        path = os.pathsep.join([str(prefix / BIN), "/usr/bin"])
        assert surroundings.for_a_script({"PATH": path, "CONDA_DEFAULT_ENV": "base"}, project)["PATH"] == path

    def test_another_chartbooks_name_is_not_passed_on(self, project, tmp_path, monkeypatch):
        """Run by module, from an environment with no command: the variable would name a ChartBook that is not this one."""
        (tmp_path / "bare").mkdir()
        monkeypatch.setattr(sys, "prefix", str(tmp_path / "bare"))
        assert "CHARTBOOK_TOOL" not in surroundings.for_a_script({"CHARTBOOK_TOOL": "/other/chartbook"}, project)

    def test_what_it_is_given_is_not_changed(self, tool, project):
        given = {"PATH": str(tool / BIN)}
        surroundings.for_a_script(given, project)
        assert given == {"PATH": str(tool / BIN)}


class TestProjectPython:
    def _on_path(self, folder: Path, *names: str) -> str:
        folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            file = folder / (f"{name}.exe" if os.name == "nt" else name)
            file.write_text("", encoding="utf-8", newline="\n")
            file.chmod(0o755)
        return str(folder)

    def test_uvs_for_a_project_uv_locked(self, tool, project, tmp_path):
        path = self._on_path(tmp_path / "commands", "uv", "python")
        (project / "uv.lock").write_text("", encoding="utf-8", newline="\n")
        _environment(project / ".venv")
        words = surroundings.project_python(project, {"PATH": path})
        assert Path(words[0]).stem == "uv" and words[1:] == ["run", "--project", str(project.resolve()), "python"]

    def test_a_uv_lock_outside_the_repository_is_not_the_projects(self, tool, project, tmp_path):
        path = self._on_path(tmp_path / "commands", "uv")
        (tmp_path / "uv.lock").write_text("", encoding="utf-8", newline="\n")
        _environment(project / ".venv")
        assert surroundings.project_python(project, {"PATH": path}) == [str(project.resolve() / ".venv" / BIN / PYTHON)]

    def test_the_projects_venv_before_the_active_one(self, tool, project, tmp_path):
        active = _environment(tmp_path / "active")
        assert surroundings.project_python(project, {"VIRTUAL_ENV": str(active)}) == [str(active / BIN / PYTHON)]
        _environment(project / ".venv")
        assert surroundings.project_python(project, {"VIRTUAL_ENV": str(active)}) == [
            str(project.resolve() / ".venv" / BIN / PYTHON)
        ]

    def test_the_first_on_path_that_is_not_the_tools(self, tool, project, tmp_path):
        theirs = self._on_path(tmp_path / "commands", "python")
        path = os.pathsep.join([str(tool / BIN), theirs])
        [python] = surroundings.project_python(project, {"PATH": path})
        assert Path(python).parent == Path(theirs)

    def test_with_none_to_be_found_it_is_the_one_running(self, tool, project):
        assert surroundings.project_python(project, {"PATH": str(tool / BIN)}) == [sys.executable]


@pytest.fixture
def two_environments(tmp_path, project, monkeypatch):
    """A project whose .venv is a real one, without pytest, and ChartBook taken to run in a tool's environment.

    This process keeps its own interpreter; only what it takes its environment for is changed.
    """
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(project / ".venv")], check=True)
    tool = _environment(tmp_path / "tools" / "chartbook", "uv-receipt.toml")
    monkeypatch.setattr(sys, "prefix", str(tool))
    return project, tool


def test_a_build_runs_the_projects_python_and_is_told_which_chartbook_runs_it(two_environments, monkeypatch):
    project, tool = two_environments
    # As `uvx` leaves it: the tool's commands first. Its python is an empty file, so a build that took it says nothing
    monkeypatch.setenv("PATH", os.pathsep.join([str(tool / BIN), str(project / ".venv" / BIN), os.environ["PATH"]]))
    (project / "say.py").write_text(
        "import os, sys\nopen('said', 'w', encoding='utf-8').write(sys.prefix + '\\n' + os.environ['CHARTBOOK_TOOL'])\n",
        encoding="utf-8", newline="\n",
    )
    assert run.execute("python say.py", project, "build") == 0
    prefix, command = (project / "said").read_text(encoding="utf-8").splitlines()
    assert os.path.samefile(prefix, project / ".venv")
    assert command == str(tool / BIN / COMMAND)


def test_a_claims_test_runs_in_the_projects_python(two_environments, monkeypatch):
    project, _ = two_environments
    _write_toml(project / "chartbook.toml", {
        "project": {"id": "acme/apart"},
        "claims": {"c": {
            "body": "One is [1](#v).", "data": {"v": {"value": 1, "unit": "count"}},
            "verified_by": [{"tool": "pytest", "target": "test_it.py"}],
        }},
    })
    (project / "test_it.py").write_text("def test_it():\n    pass\n", encoding="utf-8", newline="\n")
    (project / ".gitignore").write_text(".venv/\n", encoding="utf-8", newline="\n")
    (project / ".git").rmdir()
    _init_git(project)
    config.record_trust(project, "run", id="acme/apart")
    spec = {"tool": "pytest", "target": "test_it.py"}

    # Its Python has no pytest, though the one this suite runs in has: the message names the Python and what to add
    ran = audit.run_verifier(spec, project)
    assert ran.status == "failed" and "add pytest to the project's requirements" in ran.message
    assert str(project.resolve() / ".venv") in ran.message

    # Given one, it is that one that runs
    package = next((project / ".venv").rglob("site-packages")) / "pytest"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (package / "__main__.py").write_text("import sys\nprint('ran in', sys.prefix)\n", encoding="utf-8", newline="\n")
    ran = audit.run_verifier(spec, project)
    assert ran.status == "passed" and ".venv" in ran.stdout
