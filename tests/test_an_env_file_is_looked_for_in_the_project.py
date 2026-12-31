"""``chartbook.env.get`` reads the ``.env`` of the project it runs in, and no other.

With none there, python-decouple looked by itself, in the folders above the
file that asked it: ChartBook's own. So a ``.env`` above the installation (in
the project that holds the environment, or in a home folder) gave its values
to every project that had none, and nothing said so.
"""

import importlib.util
import os
import shutil
from pathlib import Path

import decouple
import pytest

import chartbook.env

NAME = "CB_TEST_OF_THE_ENV_FILE"


@pytest.fixture
def ask(tmp_path, monkeypatch):
    """Import `chartbook.env` as one installed below *tmp_path*, with a folder as the working directory, and ask it for a value."""
    installed = tmp_path / "installed" / "lib" / "chartbook"
    installed.mkdir(parents=True)
    shutil.copy(chartbook.env.__file__, installed / "env.py")
    monkeypatch.delenv("BASE_DIR", raising=False)
    monkeypatch.delenv(NAME, raising=False)

    def asked(folder: Path) -> str:
        folder.mkdir(parents=True, exist_ok=True)
        monkeypatch.chdir(folder)
        monkeypatch.setattr(decouple, "config", decouple.AutoConfig())  # which keeps the first file it finds for as long as Python runs
        spec = importlib.util.spec_from_file_location("env_installed_elsewhere", installed / "env.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.get(NAME, default="none")

    return asked


def _env(folder: Path, value: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".env").write_text(f"{NAME}={value}\n", encoding="utf-8", newline="\n")


def _project(folder: Path, *marks: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for mark in marks:
        if mark == ".git":
            (folder / mark).mkdir()
        else:
            (folder / mark).write_text("", encoding="utf-8", newline="\n")
    return folder


def test_one_above_the_installation_is_not_read(ask, tmp_path):
    _env(tmp_path / "installed", "of another project")
    assert ask(_project(tmp_path / "work" / "project", ".git", "chartbook.toml") / "src") == "none"


def test_a_settings_ini_above_the_installation_is_not_read(ask, tmp_path):
    (tmp_path / "installed" / "settings.ini").write_text(f"[settings]\n{NAME}=of another project\n", encoding="utf-8", newline="\n")
    assert ask(_project(tmp_path / "work" / "project", ".git")) == "none"


@pytest.mark.parametrize("marks", [(".git",), ("chartbook.toml",), (".git", "chartbook.toml"), ("pyproject.toml",), ("requirements.txt",)])
def test_one_above_the_project_is_not_read(ask, tmp_path, marks):
    _env(tmp_path / "work", "of the folder above")
    project = _project(tmp_path / "work" / "project", *marks)
    assert ask(project) == "none"
    assert ask(project / "src" / "pull") == "none"


@pytest.mark.parametrize("marks", [(".git",), ("chartbook.toml",), ("pyproject.toml",), ()])
def test_the_projects_own_is_read_from_any_folder_of_it(ask, tmp_path, marks):
    project = _project(tmp_path / "work" / "project", *marks)
    _env(project, "of the project")
    for folder in (project, project / "src", project / "src" / "pull"):
        assert ask(folder) == "of the project", folder


def test_the_nearest_one_is_read(ask, tmp_path):
    """A project in a folder of a repository may have its own, and else has the repository's."""
    repository = _project(tmp_path / "repository", ".git")
    _env(repository, "of the repository")
    project = _project(repository / "rates", "chartbook.toml", "requirements.txt")
    assert ask(project / "src") == "of the repository"
    _env(project, "of the project")
    assert ask(project / "src") == "of the project"


def test_base_dir_says_where_the_project_is(ask, tmp_path, monkeypatch):
    project = _project(tmp_path / "project", ".git")
    _env(project, "of the project")
    monkeypatch.setenv("BASE_DIR", str(project))
    assert ask(tmp_path / "somewhere" / "else") == "of the project"
    monkeypatch.setenv("BASE_DIR", str(_project(project / "part")))
    assert ask(project / "part" / "src") == "none"


def test_the_environment_goes_before_the_file(ask, tmp_path, monkeypatch):
    project = _project(tmp_path / "project", ".git")
    _env(project, "of the file")
    monkeypatch.setitem(os.environ, NAME, "of the environment")
    assert ask(project) == "of the environment"
    (project / ".env").unlink()
    assert ask(project) == "of the environment"


def test_a_name_that_is_nowhere_says_so(ask, tmp_path):
    ask(_project(tmp_path / "project", ".git"))
    with pytest.raises(decouple.UndefinedValueError, match="CB_TEST_NOWHERE not found"):
        chartbook.env.get("CB_TEST_NOWHERE")
