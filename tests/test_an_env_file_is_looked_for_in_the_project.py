"""``chartbook.env.get`` reads the ``.env`` of the project it runs in, and no other.

With none there, python-decouple looked by itself, in the folders above the
file that asked it: ChartBook's own. So a ``.env`` above the installation (in
the project that holds the environment, or in a home folder) gave its values
to every project that had none, and nothing said so. The places a project does
keep one are all looked in: `chartbook.env.get` lists them.
"""

import importlib.util
import os
import shutil
import subprocess
import sys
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
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    def asked(folder: Path, script: Path = Path("none.py"), **options) -> str:
        folder.mkdir(parents=True, exist_ok=True)
        monkeypatch.chdir(folder)
        monkeypatch.setattr(sys, "argv", [str(script)])
        monkeypatch.setattr(decouple, "config", decouple.AutoConfig())  # which keeps the first file it finds for as long as Python runs
        spec = importlib.util.spec_from_file_location("env_installed_elsewhere", installed / "env.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.get(NAME, **(options or {"default": "none"}))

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


@pytest.mark.parametrize("marks", [(".git",), (".git", "chartbook.toml"), ("chartbook.toml", "pyproject.toml"), ("pyproject.toml",), ("requirements.txt",)])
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


def test_pipelines_side_by_side_without_git_share_the_one_of_their_folder(ask, tmp_path):
    _env(tmp_path / "work", "of them all")
    rates = _project(tmp_path / "work" / "rates", "chartbook.toml")
    _project(tmp_path / "work" / "credit", "chartbook.toml")
    assert ask(rates) == ask(rates / "src") == "of them all"
    _env(rates, "of the project")
    assert ask(rates / "src") == "of the project"


def _script(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pull.py").write_text("", encoding="utf-8", newline="\n")
    return folder / "pull.py"


def test_a_script_run_from_another_folder_has_that_of_its_own_project(ask, tmp_path):
    project = _project(tmp_path / "work" / "rates", ".git", "chartbook.toml")
    _env(project, "of the project")
    script = _script(project / "src")
    assert ask(tmp_path / "elsewhere", script) == "of the project"
    assert ask(tmp_path / "elsewhere", Path("..") / "work" / "rates" / "src" / "pull.py") == "of the project"
    other = _project(tmp_path / "work" / "credit", ".git")
    assert ask(other, script) == "of the project"
    _env(other, "of the folder it runs in")  # the nearest first, as ever
    assert ask(other, script) == "of the folder it runs in"


def test_an_installed_command_is_no_script_of_the_project_that_holds_its_environment(ask, tmp_path):
    _env(_project(tmp_path / "tools", ".git"), "of another project")
    environment = _project(tmp_path / "tools" / ".venv", "pyvenv.cfg")
    mine = _project(tmp_path / "work", ".git")
    for script in (_script(environment / "bin"), _script(environment / "lib" / "site-packages" / "doit"), _script(tmp_path / "tools" / "lib" / "site-packages")):
        assert ask(mine, script) == "none", script


def test_python_itself_runs_a_script_from_elsewhere(tmp_path):
    project = _project(tmp_path / "rates", ".git", "chartbook.toml")
    _env(project, "of the project")
    script = _script(project / "src")
    script.write_text(f"import chartbook\nprint(chartbook.env.get({NAME!r}))\n", encoding="utf-8", newline="\n")
    (tmp_path / "elsewhere").mkdir()
    environment = {name: value for name, value in os.environ.items() if name not in ("BASE_DIR", NAME)}
    environment["PYTHONPATH"] = str(Path(chartbook.env.__file__).parents[1])
    ran = subprocess.run([sys.executable, "../rates/src/pull.py"], cwd=tmp_path / "elsewhere", env=environment, capture_output=True, text=True, encoding="utf-8")
    assert ran.stdout.strip() == "of the project", ran.stderr


@pytest.fixture
def worktree(tmp_path) -> tuple[Path, Path]:
    """A repository with a pipeline in `rates`, and a worktree of it in another folder, as git makes them."""
    main, other = tmp_path / "repository", tmp_path / "worktrees" / "feature"
    _project(main / "rates", "chartbook.toml")

    def git(*words):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *words], cwd=main, check=True, capture_output=True)

    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "First")
    git("worktree", "add", "-q", str(other))
    return main, other


def test_a_worktree_has_that_of_the_main_checkout_after_its_own(ask, worktree):
    """Git ignores a `.env`, so a new worktree has none."""
    main, other = worktree
    _env(main, "of the main checkout")
    assert ask(other / "rates" / "src") == "of the main checkout"
    _env(main / "rates", "of the pipeline there")
    assert ask(other / "rates" / "src") == "of the pipeline there"
    _env(other, "of the worktree")
    assert ask(other / "rates" / "src") == "of the worktree"
    assert ask(main / "rates") == "of the pipeline there"


def test_a_script_of_a_worktree_has_it_too(ask, worktree, tmp_path):
    main, other = worktree
    _env(main, "of the main checkout")
    assert ask(tmp_path / "elsewhere", _script(other / "rates" / "src")) == "of the main checkout"


def test_a_folder_that_is_no_worktree_of_the_repository_above_has_none_of_its(ask, tmp_path):
    """A submodule is a repository of its own, and a worktree whose repository is gone says nothing."""
    above = _project(tmp_path / "above", ".git")
    _env(above, "of the repository above")
    (above / ".git" / "modules" / "part").mkdir(parents=True)
    for said in ("gitdir: ../.git/modules/part\n", "gitdir: /gone/.git/worktrees/x\n", "", "\x00"):
        part = _project(above / "part", "chartbook.toml")
        (part / ".git").write_text(said, encoding="utf-8", newline="\n")
        assert ask(part) == "none", said


def test_a_home_folder_kept_in_git_is_not_the_project_of_what_is_below_it(ask, tmp_path):
    home = _project(tmp_path / "home", ".git")
    _env(home, "of the home folder")
    assert ask(home / "work" / "notes") == "none"
    assert ask(_project(home / "work" / "rates", "chartbook.toml")) == "none"
    assert ask(home / "elsewhere", _script(home / "work" / "rates" / "src")) == "none"
    assert ask(home) == "none"
    _project(home, "chartbook.toml")
    assert ask(home) == ask(home / "work" / "notes") == "of the home folder"
    assert ask(home / "work" / "rates") == "none"


def test_a_name_the_nearest_has_not_is_read_from_the_next(ask, tmp_path):
    repository = _project(tmp_path / "repository", ".git")
    _env(repository, "of the repository")
    project = _project(repository / "rates", "chartbook.toml")
    (project / ".env").write_text("ANOTHER=1\n", encoding="utf-8", newline="\n")
    assert ask(project) == "of the repository"


def _refusal(ask, *words) -> str:
    with pytest.raises(decouple.UndefinedValueError) as said:
        ask(*words, cast=str)
    return str(said.value)


def test_a_name_that_is_nowhere_says_where_it_was_looked_for(ask, tmp_path):
    project = _project(tmp_path / "project", ".git", "chartbook.toml")
    assert _refusal(ask, project / "src") == (
        f"{NAME} not found. It is not in the environment, and this project has no .env file. Make {project / '.env'}, with the line:\n  {NAME}=..."
    )
    (project / ".env").write_text("ANOTHER=a-secret\n", encoding="utf-8", newline="\n")
    assert _refusal(ask, project / "src") == f"{NAME} not found. It is not in the environment, nor in {project / '.env'}. Add a line to that file:\n  {NAME}=..."
    (project / "src" / ".env").write_text("THIRD=a-secret\n", encoding="utf-8", newline="\n")
    assert _refusal(ask, project / "src") == (
        f"{NAME} not found. It is not in the environment, nor in any of these files:\n  {project / 'src' / '.env'}\n  {project / '.env'}\n"
        f"Add a line to one of them:\n  {NAME}=..."
    )


def test_the_one_to_make_is_in_the_folder_of_the_pipeline(ask, tmp_path):
    pipeline = _project(_project(tmp_path / "repository", ".git") / "rates", "chartbook.toml")
    assert f"Make {pipeline / '.env'}, with" in _refusal(ask, pipeline / "src")
    assert f"Make {pipeline / '.env'}, with" in _refusal(ask, tmp_path / "elsewhere", _script(pipeline / "src"))
    # A script of no project says nothing of where the project is
    assert f"Make {pipeline / '.env'}, with" in _refusal(ask, pipeline, _script(tmp_path / "loose"))
