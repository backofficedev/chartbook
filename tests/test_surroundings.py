"""ChartBook installed apart from the project it works on (``chartbook._surroundings``): whose Python runs what."""

import contextlib
import os
import shlex
import signal
import subprocess
import sys
import time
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
        assert surroundings.project_python(project, "pytest", {}) == sys.executable

    def test_in_the_environment_that_is_active_it_is_not(self, project, tmp_path, monkeypatch):
        prefix = _environment(tmp_path / "env")
        monkeypatch.setattr(sys, "prefix", str(prefix))
        assert not surroundings.is_apart(project, {"VIRTUAL_ENV": str(prefix)})
        assert not surroundings.is_apart(project, {"CONDA_PREFIX": str(prefix), "CONDA_DEFAULT_ENV": "work"})

    @pytest.mark.parametrize("active", [
        {}, {"CONDA_PREFIX": "/conda", "CONDA_DEFAULT_ENV": "base"}, {"VIRTUAL_ENV": "/another"},
    ])
    def test_in_any_other_it_is_not_whatever_is_active(self, project, tmp_path, monkeypatch, active):
        """Conda's base, or an environment used by its full path: the project's .venv may be one nobody uses."""
        monkeypatch.setattr(sys, "prefix", str(_environment(tmp_path / "env")))
        _environment(project / ".venv")
        assert not surroundings.is_apart(project, active)
        assert surroundings.project_python(project, "pytest", active) == sys.executable
        # Nor where this one has no pytest: one that passed elsewhere would say nothing of what the builds use
        assert surroundings.project_python(project, "a_module_nobody_has", active) == sys.executable

    def test_a_conda_environment_activated_over_a_venv(self, project, tmp_path, monkeypatch):
        prefix = _environment(tmp_path / "env", "uv-receipt.toml")
        monkeypatch.setattr(sys, "prefix", str(prefix))
        assert not surroundings.is_apart(project, {"VIRTUAL_ENV": "/another", "CONDA_PREFIX": str(prefix)})

    @pytest.mark.parametrize("receipt", ["uv-receipt.toml", "pipx_metadata.json"])
    def test_in_an_environment_made_for_the_command_it_is(self, project, tmp_path, monkeypatch, receipt):
        monkeypatch.setattr(sys, "prefix", str(_environment(tmp_path / "tool", receipt)))
        assert surroundings.is_apart(project, {})

    @pytest.mark.parametrize("folder", ["archive-v0", "environments-v2"])
    def test_under_uvx_it_is(self, project, tmp_path, monkeypatch, folder):
        monkeypatch.setattr(sys, "prefix", str(_environment(tmp_path / "uv" / folder / "09yxVWc0")))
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


class TestTheProjectsOwnEnvironment:
    """The command is typed in any shell, and the project's environment is often not the active one there."""

    def _given(self, project, active: dict) -> list:
        return surroundings.for_a_script({"PATH": "/usr/bin", **active}, project)

    @pytest.mark.parametrize("active", [{}, {"CONDA_PREFIX": "/conda", "CONDA_DEFAULT_ENV": "base"}])
    def test_it_is_used_where_no_other_was_chosen(self, tool, project, active):
        own = _environment(project / ".venv")
        given = self._given(project, {**active, "PYTHONHOME": "/x"})
        assert given["PATH"] == os.pathsep.join([str(own / BIN), "/usr/bin"])
        assert given["VIRTUAL_ENV"] == str(own) and "PYTHONHOME" not in given

    @pytest.mark.skipif(os.name != "nt", reason="conda keeps its Python in bin elsewhere")
    @pytest.mark.parametrize("folders", [["Scripts"], ["Library/mingw-w64/bin", "Library/usr/bin", "Library/bin", "Scripts", "bin"]])
    def test_one_that_conda_made_has_its_python_at_the_top(self, tool, project, folders):
        """Only Scripts went on PATH, so conda's base built the project, and the run said that its .venv did."""
        own = project / ".venv"
        (own / "Scripts").mkdir(parents=True)
        (own / "python.exe").write_text("", encoding="utf-8", newline="\n")
        if len(folders) > 1:
            (own / "conda-meta").mkdir()
        found = self._given(project, {})["PATH"].split(os.pathsep)
        assert found == [str(own), *(str(own / folder) for folder in folders), "/usr/bin"]

    @pytest.mark.parametrize("variable, folder", [("VIRTUAL_ENV", "/c/Users/O'Brien/venv"), ("CONDA_PREFIX", "/c/work/[a]/env")])
    def test_one_that_git_bash_named_its_own_way(self, monkeypatch, variable, folder):
        """It hands a path with a `'` on as it is, and the one that was active was passed over for the .venv."""
        assert surroundings._active({variable: folder}) == [folder if os.name != "nt" else f"C:{folder[2:]}"]
        monkeypatch.setattr(surroundings, "_WINDOWS", True)
        assert surroundings._active({variable: folder}) == [f"C:{folder[2:]}"]
        assert surroundings._active({variable: "/cygdrive/c/x"}) == ["/cygdrive/c/x"]

    def test_and_not_that_of_the_project_worked_on_last(self, tool, project, tmp_path):
        """Its environment built this project too, and said nothing."""
        own, other = _environment(project / ".venv"), _environment(tmp_path / "other" / ".venv")
        (tmp_path / "other" / "chartbook.toml").write_text("", encoding="utf-8", newline="\n")
        assert self._given(project, {"VIRTUAL_ENV": str(other)})["VIRTUAL_ENV"] == str(own)

    def test_one_that_was_chosen_stays(self, tool, project, tmp_path):
        own, chosen = _environment(project / ".venv"), _environment(tmp_path / "envs" / "thesis")
        path = os.pathsep.join([str(chosen / BIN), str(own / BIN), "/usr/bin"])
        for active in (
            {"VIRTUAL_ENV": str(chosen)}, {"CONDA_PREFIX": str(chosen), "CONDA_DEFAULT_ENV": "thesis"},
            {"VIRTUAL_ENV": str(own), "CONDA_PREFIX": str(chosen), "CONDA_DEFAULT_ENV": "thesis"},  # activated over the project's
        ):
            assert surroundings.for_the_project(project, {**active, "PATH": path}) == (own, str(chosen))
            assert self._given(project, {**active, "PATH": path})["PATH"] == path

    def test_one_whose_python_is_not_the_one_found_was_not_chosen(self, tool, project, tmp_path):
        """A terminal opened inside another keeps VIRTUAL_ENV, and its startup file puts conda's base first again."""
        own, base, gone = _environment(project / ".venv"), _environment(tmp_path / "conda"), tmp_path / "deleted"
        conda = {"CONDA_PREFIX": str(base), "CONDA_DEFAULT_ENV": "base"}
        for active, path in (
            ({"VIRTUAL_ENV": str(own), **conda}, [base / BIN, own / BIN]),
            ({"VIRTUAL_ENV": str(own)}, ["/usr/bin"]),
            ({"VIRTUAL_ENV": str(gone), **conda}, [base / BIN]),
            ({"VIRTUAL_ENV": str(gone)}, [gone / BIN, "/usr/bin"]),
        ):
            given = self._given(project, {**active, "PATH": os.pathsep.join(map(str, path))})
            assert given["PATH"].split(os.pathsep)[0] == str(own / BIN) and given["VIRTUAL_ENV"] == str(own)

    def test_one_with_no_python_left_is_named_and_nothing_is_run(self, two_environments):
        """It was passed over without a word, and the build ran in conda's base."""
        project, _ = two_environments
        _write_toml(project / "chartbook.toml", {"project": {"id": "acme/gone"}, "scripts": {"build": "python say.py"}})
        (project / "say.py").write_text("open('said', 'w').close()\n", encoding="utf-8", newline="\n")
        (project / ".venv" / BIN).rename(project / "elsewhere")
        report = run.run(project, "build", echo=lambda line: None)
        assert report.exit_code == 1 and "has no working Python" in report.reason and str(project / ".venv") in report.reason
        assert not (project / "said").exists()

    @pytest.mark.parametrize("script, needs", [
        ("python src/x.py", True), ("doit", True), ("echo a\npython3 x.py", True), ("cd src && python x.py", True),
        ("uv run python x.py", False), ("echo hello", False), ("Rscript x.R", False), ("pixi run doit", False), ("cat python.txt", False),
        ("bash build.sh", True), ("./build.sh", True), ("just all", True), (".venv/bin/python x.py", True), ("echo python is great", False),
        ("set -e\nA=1 Rscript -e 'a; b' && ls | sort", False), ("uv run a && make", True), ("# python\nuv sync", False),
        ("uv run python x.py \\\n  --verbose", False), ("Rscript a.R 2>&1 | tee build.log", False), ("quarto render", True),
        ("PYTHONPATH=$PWD/src python x.py", True), ("$PYTHON x.py", True), (". ./go.sh", True), ('echo "Building (make sure)"; Rscript a.R', False),
        ("for y in 1 2; do Rscript a.R $y > log.txt; done", False),
        ("if [ -d x ]; then uv run python a.py; fi", False), ('"C:/Program Files/R/Rscript.exe" a.R', False), ('"/a b/.venv/bin/python" x', True),
        ('echo "$(python a.py)"', True), ("for i in 1 2; do python a.py; done", True), ("PYTHONPATH=src python x.py", True),
        ("export X=`python a.py`", True), ("call build.bat", True), ("git add make.py", False), ("source .venv/bin/activate && python x.py", True),
    ])
    def test_a_script_that_does_not_use_the_environment_is_run_without_one(self, script, needs):
        assert surroundings.needs_a_python(script) is needs

    def test_that_of_a_folder_above_is_named_until_the_folder_is_trusted(self, tool, project, monkeypatch):
        """As a uv workspace has: the member's build ran in conda's base, and nothing was said."""
        from chartbook import config

        member = project / "member"
        member.mkdir()
        _environment(project / ".venv")
        (project / "pyproject.toml").write_text("", encoding="utf-8")
        (project / ".git").mkdir(exist_ok=True)
        _write_toml(member / "chartbook.toml", {"project": {"id": "acme/member"}, "scripts": {"build": "bash build.sh"}})
        (member / "build.sh").write_text("echo hello\n", encoding="utf-8", newline="\n")
        said = []
        monkeypatch.setattr(surroundings, "is_apart", lambda *_: True)
        real = config.trust_of
        monkeypatch.setattr(config, "trust_of", lambda folder, *a, **k: "render" if Path(folder) == project.resolve() else real(folder, *a, **k))
        run.run(member, "build", echo=said.append)
        assert any("is not used, since that folder is not trusted to run" in line for line in said), said
        assert not surroundings._is_another_projects(str(project / ".venv"), member)
        _environment(member / ".venv")
        assert surroundings._is_another_projects(str(project / ".venv"), member)  # it has one of its own
        assert surroundings._is_another_projects(str(project / ".venv"), project.parent)

    def test_nothing_is_done_where_it_is_active_or_there_is_none(self, tool, project):
        assert self._given(project, {})["PATH"] == "/usr/bin"
        own = _environment(project / ".venv")
        assert surroundings.for_the_project(project, {"VIRTUAL_ENV": str(own), "PATH": str(own / BIN)}) == (None, None)

    def test_a_run_says_so_and_says_what_was_not_found(self, two_environments, monkeypatch):
        project, _ = two_environments
        _write_toml(project / "chartbook.toml", {"project": {"id": "acme/apart"}, "scripts": {"build": "python say.py", "odd": "no-such-command-here"}})
        (project / "say.py").write_text("import sys\nopen('said', 'w', encoding='utf-8').write(sys.prefix)\n", encoding="utf-8", newline="\n")
        said = []
        assert run.run(project, "build", echo=said.append).exit_code == 0
        assert "acme/apart: build    with the project's .venv" in said and not any(line.startswith("Note:") for line in said)
        assert os.path.samefile((project / "said").read_text(encoding="utf-8"), project / ".venv")
        (project / ".venv").rename(project / "elsewhere")
        report = run.run(project, "odd", echo=said.append)
        assert "a command in it was not found" in report.reason or os.name == "nt"
        # Python is there, and is nobody's environment: "No module named 'pandas'" and the exit code were all it said
        (project / "say.py").write_text("import no_such_package\n", encoding="utf-8", newline="\n")
        monkeypatch.setattr(surroundings, "is_apart", lambda *_: True)
        python = shlex.quote(sys.executable) if os.name != "nt" else f'"{sys.executable}"'
        _write_toml(project / "chartbook.toml", {"project": {"id": "acme/apart"}, "scripts": {"build": f"{python} say.py"}})
        reason = run.run(project, "build", echo=said.append).reason
        assert "the project has no .venv, and no environment is active" in reason and "venv .venv`" in reason, reason
        (project / "elsewhere").rename(project / ".venv")
        assert "No module named" not in run.run(project, "build", echo=said.append).reason


@pytest.mark.skipif(os.name == "nt", reason="a signal is sent to a process group")
def test_ctrl_c_waits_for_the_script_to_put_its_things_away(tmp_path):
    """The prompt came back after a quarter of a second, and the script's own Python went on writing."""
    (tmp_path / "slow.py").write_text(
        "import os, signal, sys, time\n"
        "def stop(*_):\n    time.sleep(1.6); open('done', 'w').close(); sys.exit(3)\n"
        "signal.signal(signal.SIGINT, stop)\nos.write(1, b'ready\\n')\ntime.sleep(60)\n", encoding="utf-8", newline="\n",
    )
    code = f"from chartbook import run\nfrom pathlib import Path\nrun.execute({sys.executable + ' slow.py' + chr(10) + 'true'!r}, Path('.'), 'build')"
    started = subprocess.Popen(
        [sys.executable, "-c", code], cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", start_new_session=True,
    )
    assert started.stdout.readline() == "ready\n"
    os.killpg(started.pid, signal.SIGINT)
    _, err = started.communicate(timeout=30)
    assert (tmp_path / "done").exists() and started.returncode != 0
    assert "Waiting for the script to stop. Ctrl-C again stops it now." in err


@pytest.mark.skipif(os.name == "nt", reason="a signal is sent to a process group")
def test_a_second_ctrl_c_stops_what_the_script_started(tmp_path):
    """It stopped the shell alone: the prompt came back, and the script's Python went on writing."""
    (tmp_path / "deaf.py").write_text(
        "import os, signal, time\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\n"
        "os.write(1, f'{os.getpid()}\\n'.encode())\ntime.sleep(60)\n", encoding="utf-8", newline="\n",
    )
    code = f"from chartbook import run\nfrom pathlib import Path\nrun.execute({sys.executable + ' deaf.py' + chr(10) + 'true'!r}, Path('.'), 'build')"
    started = subprocess.Popen(
        [sys.executable, "-c", code], cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", start_new_session=True,
    )
    deaf = int(started.stdout.readline())
    os.killpg(started.pid, signal.SIGINT)
    said = []
    while "Ctrl-C again" not in (line := started.stderr.readline()):
        said.append(line)
        if not line:
            # Its output ended, and no line will come: reading on would never end
            for pid in (deaf, started.pid):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            started.communicate(timeout=30)
            pytest.fail(f"It ended, with {started.returncode}, before it said what a second Ctrl-C does. It said: {''.join(said)!r}")
    os.killpg(started.pid, signal.SIGINT)
    started.communicate(timeout=30)  # which ends when nothing holds its output open any more
    with pytest.raises(ProcessLookupError):
        for _ in range(100):
            os.kill(deaf, 0)
            time.sleep(0.05)


class TestProjectPython:
    """Asked for a module this Python lacks, unless a test is of one that it has."""

    LACKED = "a_module_nobody_has"

    def _on_path(self, folder: Path) -> str:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / PYTHON).write_text("", encoding="utf-8", newline="\n")
        (folder / PYTHON).chmod(0o755)
        return str(folder)

    def _python(self, prefix: Path) -> str:
        return str(prefix.resolve() / BIN / PYTHON)

    def test_the_projects_own_then_the_active_one(self, tool, project, tmp_path):
        active = _environment(tmp_path / "active")
        given = {"VIRTUAL_ENV": str(active)}
        assert surroundings.project_python(project, "pytest", given) == str(active / BIN / PYTHON)
        _environment(project / ".pixi" / "envs" / "default")
        assert surroundings.project_python(project, "pytest", given) == self._python(project / ".pixi" / "envs" / "default")
        _environment(project / ".venv")
        assert surroundings.project_python(project, "pytest", given) == self._python(project / ".venv")

    def test_a_venv_whose_python_is_gone_is_passed_over(self, tool, project, tmp_path):
        _environment(project / ".venv")
        (project / ".venv" / BIN / PYTHON).unlink()
        active = _environment(tmp_path / "active")
        assert surroundings.project_python(project, "pytest", {"CONDA_PREFIX": str(active)}) == str(active / BIN / PYTHON)

    def test_a_workspaces_venv_only_where_that_folder_is_trusted(self, tool, project, monkeypatch):
        member = project / "packages" / "member"
        member.mkdir(parents=True)
        _environment(project / ".venv")
        monkeypatch.setattr(config, "trust_of", lambda folder: None)
        assert surroundings.project_python(member, "pytest", {}) == sys.executable
        monkeypatch.setattr(config, "trust_of", lambda folder: "run")
        assert surroundings.project_python(member, "pytest", {}) == self._python(project / ".venv")

    def test_nothing_above_the_repository_is_the_projects(self, tool, project, tmp_path, monkeypatch):
        _environment(tmp_path / ".venv")
        monkeypatch.setattr(config, "trust_of", lambda folder: "run")
        assert surroundings.project_python(project, "pytest", {}) == sys.executable

    def test_with_no_environment_the_tools_own_if_it_has_the_module(self, tool, project, tmp_path):
        """`uv tool install chartbook --with pytest`."""
        path = self._on_path(tmp_path / "commands")
        assert surroundings.project_python(project, "pytest", {"PATH": path}) == sys.executable
        assert Path(surroundings.project_python(project, self.LACKED, {"PATH": path})).parent == Path(path)

    def test_condas_base_comes_after_the_tools_own(self, tool, project, tmp_path):
        """It is active in every shell of many computers."""
        base = _environment(tmp_path / "conda")
        given = {"CONDA_PREFIX": str(base), "CONDA_DEFAULT_ENV": "base"}
        assert surroundings.project_python(project, "pytest", given) == sys.executable
        assert surroundings.project_python(project, self.LACKED, given) == str(base / BIN / PYTHON)
        given["CONDA_DEFAULT_ENV"] = "research"
        assert surroundings.project_python(project, "pytest", given) == str(base / BIN / PYTHON)

    def test_the_folder_above_that_is_not_trusted_is_named(self, tool, project, monkeypatch):
        member = project / "packages" / "member"
        member.mkdir(parents=True)
        assert surroundings.passed_over(member) is None
        _environment(project / ".venv")
        monkeypatch.setattr(config, "trust_of", lambda folder: None)
        assert surroundings.passed_over(member) == project.resolve()
        assert surroundings.passed_over(project) is None
        monkeypatch.setattr(config, "trust_of", lambda folder: "run")
        assert surroundings.passed_over(member) is None

    def test_a_relative_entry_of_path_is_made_absolute(self, tool, project, tmp_path, monkeypatch):
        self._on_path(tmp_path / "commands")
        monkeypatch.chdir(project)
        found = surroundings.project_python(project, self.LACKED, {"PATH": os.path.join("..", "commands")})
        assert os.path.isabs(found) and os.path.samefile(found, tmp_path / "commands" / PYTHON)

    def test_the_tools_own_on_path_is_not_the_projects(self, tool, project):
        assert surroundings.project_python(project, self.LACKED, {"PATH": str(tool / BIN)}) == sys.executable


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
    (project / "uv.lock").write_text("", encoding="utf-8", newline="\n")
    before = sorted(file.name for file in project.iterdir())

    # Its Python has no pytest, though the one this suite runs in has: the message names the Python and what to add
    ran = audit.run_verifier(spec, project)
    assert ran.status == "failed" and "Add pytest to the project's requirements" in ran.message
    assert str(project.resolve() / ".venv") in ran.message
    assert sorted(file.name for file in project.iterdir()) == before  # nothing was locked, installed or made

    # Given one, it is that one that runs
    package = next((project / ".venv").rglob("site-packages")) / "pytest"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (package / "__main__.py").write_text("import sys\nprint('ran in', sys.prefix)\n", encoding="utf-8", newline="\n")
    ran = audit.run_verifier(spec, project)
    assert ran.status == "passed" and ".venv" in ran.stdout


class TestAnEnvironmentLeftUnused:
    """ChartBook in conda's base, say: a build ran in that Python, with its packages, and no word that the project's own were not used."""

    @pytest.fixture
    def shared(self, project, tmp_path, monkeypatch):
        """The project has a ``.venv``, and ChartBook runs from a shared environment, which is active."""
        base = tmp_path / "conda"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(base)], check=True)
        own = _environment(project / ".venv")
        monkeypatch.setattr(sys, "prefix", str(base))
        monkeypatch.setenv("CONDA_PREFIX", str(base))
        monkeypatch.setenv("PATH", os.pathsep.join([str(base / BIN), os.environ["PATH"]]))
        return project, own, base

    def _notes(self, project, script):
        _write_toml(project / "chartbook.toml", {"project": {"id": "acme/shared"}, "scripts": {"build": script}})
        said = []
        assert run.run(project, "build", echo=said.append).exit_code == 0
        return [line for line in said if line.startswith("Note:")]

    def test_a_build_says_which_python_it_runs_with(self, shared):
        project, own, base = shared
        (note,) = self._notes(project, 'python -c "1"')
        assert own.name in note and "Activate the project's first" in note
        assert str(base / BIN / PYTHON).lower() in note.lower()  # Windows finds it as `python.EXE`

    @pytest.mark.parametrize("script", [
        ".venv/bin/python src/build.py", ". .venv/bin/activate && doit", "source .venv/bin/activate\npython src/build.py",
        r".venv\Scripts\python.exe src\build.py", r"call .venv\Scripts\activate.bat && python src\build.py",
        "conda activate rates && python src/build.py", "/opt/envs/rates/bin/python3.12 src/build.py",
    ])
    def test_a_script_that_says_which_python_it_runs_in_is_taken_at_its_word(self, script):
        """The note said of `.venv/bin/python src/build.py` that it runs with conda's."""
        assert surroundings.needs_a_python(script) and surroundings.names_its_python(script)

    @pytest.mark.parametrize("script", ["python src/build.py", "doit", "python3 src/python.py", "bash build.sh"])
    def test_another_runs_with_the_first_it_finds(self, script):
        assert not surroundings.names_its_python(script)

    @pytest.mark.skipif(os.name == "nt", reason="a script of bash's")
    def test_a_script_that_makes_the_projects_active_has_no_note(self, shared):
        assert self._notes(shared[0], "PATH=.venv/bin:$PATH python -c '1' || true") == []

    def test_nor_has_one_where_uv_lays_an_environment_over_the_projects(self, shared, tmp_path):
        """`uv run --with chartbook-cli chartbook run` has the project's packages too, and activating its `.venv` changes nothing."""
        project, own, _ = shared
        over = _environment(tmp_path / "cache" / "builds-v0" / ".tmpAbC")
        given = {"VIRTUAL_ENV": str(over), "PATH": str(over / BIN)}
        for under, said in ((tmp_path / "another", True), (own, False)):
            (over / "pyvenv.cfg").write_text(f"home = /usr/bin\nuv = 0.13.6\nextends-environment = {under}\n", encoding="utf-8", newline="\n")
            assert (surroundings.left_unused(project, given) is not None) == said

    @pytest.mark.parametrize("script", ["echo hello", 'echo "uv run python x.py"'])
    def test_a_script_with_no_python_of_its_own_is_run_without_a_word(self, shared, script):
        assert self._notes(shared[0], script) == []

    def test_nor_is_there_one_where_the_projects_is_active(self, shared):
        project, own, _ = shared
        given = {"VIRTUAL_ENV": str(own), "PATH": str(own / BIN)}
        assert surroundings.left_unused(project, given) is None

    def test_nor_where_it_brings_its_own_or_has_none(self, shared, tool, tmp_path):
        assert surroundings.left_unused(shared[0], os.environ) is None  # installed by itself: it uses the project's
        other = tmp_path / "other"
        other.mkdir()
        assert surroundings.left_unused(other, os.environ) is None
