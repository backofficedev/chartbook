"""Regression tests for the twenty-eighth pre-release 0.6.0 audit: the project `chartbook init` renders, and `chartbook publish`."""

from __future__ import annotations

import re
import subprocess
import sys

import pytest

from chartbook import scaffold

WITH_CHARTBOOK = {
    "project_name": "Audit Project",
    "project_slug": "audit_project",
    "include_jupyter_notebooks": True,
    "include_chartbook": True,
}


def _render(tmp_path, **answers):
    return scaffold.render(tmp_path, no_input=True, answers={**WITH_CHARTBOOK, **answers}).project_dir


def _readme_test_command(project):
    """The command the README gives under "Unit Tests"."""
    readme = (project / "README.md").read_text(encoding="utf-8")
    section = readme[readme.index("#### Unit Tests"):]
    return re.search(r"```\n(.+?)\n```", section, re.S).group(1).strip()


class TestAudit28TheReadmesTestCommandPasses:
    """The README and the pixi task gave `pytest --doctest-modules`, which stops at collecting the
    example notebook's `.ipynb.py` and, past it, runs doctests that are not Python. They give the
    command `doit run_pytest` runs."""

    @pytest.mark.parametrize("manager", ["pip", "uv", "conda", "pixi"])
    def test_the_command_is_the_one_doit_runs(self, tmp_path, manager):
        project = _render(tmp_path, environment_manager=manager)
        command = _readme_test_command(project)
        if manager == "pixi":
            assert command == "pixi run test"
            assert re.search(r'^test = "pytest"$', (project / "pixi.toml").read_text(encoding="utf-8"), re.M)
        else:
            assert command == "pytest"
        assert '["pytest", f"--junitxml={test_output}"]' in (project / "dodo.py").read_text(encoding="utf-8")

    def test_the_command_collects_every_test_of_the_project(self, tmp_path):
        project = _render(tmp_path, environment_manager="pixi")
        task = re.search(r'^test = "(.+)"$', (project / "pixi.toml").read_text(encoding="utf-8"), re.M).group(1)
        argv = task.split()
        assert argv[0] == "pytest"
        result = subprocess.run(
            [sys.executable, "-m", *argv, "--collect-only", "-q", "-p", "no:cacheprovider"],
            cwd=project, capture_output=True, text=True, encoding="utf-8",
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "test_misc_tools.py" in result.stdout


class TestAudit28TheRTasksNeedNoUncommenting:
    """The README told a project with R to uncomment the RMarkdown task in dodo.py: it is there
    and active whenever R is chosen."""

    @pytest.mark.parametrize("manager", ["conda", "pixi"])
    def test_r_project(self, tmp_path, manager):
        project = _render(tmp_path, environment_manager=manager, include_r_scripts=True)
        readme = (project / "README.md").read_text(encoding="utf-8")
        dodo = (project / "dodo.py").read_text(encoding="utf-8")
        assert "uncomment" not in readme.lower()
        assert "uncomment" not in dodo.lower()
        assert re.search(r"^def task_knit_RMarkdown_files\(\):", dodo, re.M)
        assert "### Running R Code" in readme

    def test_no_r_project(self, tmp_path):
        project = _render(tmp_path, environment_manager="pip")
        assert "task_knit_RMarkdown_files" not in (project / "dodo.py").read_text(encoding="utf-8")
        assert "Running R Code" not in (project / "README.md").read_text(encoding="utf-8")
