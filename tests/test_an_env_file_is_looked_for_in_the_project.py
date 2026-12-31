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


@pytest.mark.parametrize("marks", [(".git",), (".git", "chartbook.toml"), ("pyproject.toml",), ("requirements.txt",)])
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


@pytest.mark.parametrize("marks", [("chartbook.toml",), ("chartbook.toml", "pyproject.toml"), ("chartbook.toml", "requirements.txt", ".env.example")])
def test_pipelines_side_by_side_without_git_share_the_one_of_their_folder(ask, tmp_path, marks):
    """`chartbook init` writes a pyproject.toml or a requirements.txt into each."""
    _env(tmp_path / "work", "of them all")
    rates = _project(tmp_path / "work" / "rates", *marks)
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
    assert ask(home / "work" / "notes", default="") == ""


@pytest.mark.parametrize("marks", [(), (".git",), ("pyproject.toml",), ("chartbook.toml",)])
def test_the_home_folder_has_its_own_where_it_is_the_project_or_the_folder_one_is_in(ask, tmp_path, marks):
    """It was said that there is none in it, and to make it."""
    home = _project(tmp_path / "home", *marks)
    _env(home, "of the home folder")
    rates = _project(home / "work" / "rates", "chartbook.toml", "pyproject.toml")
    assert ask(home) == ask(home, _script(home)) == "of the home folder"
    below = "of the home folder" if any(mark.endswith(".toml") for mark in marks) else "none"
    assert ask(home / "scripts") == ask(tmp_path / "elsewhere", _script(home / "scripts")) == below
    assert ask(rates) == "none"
    (home / ".env").write_text("", encoding="utf-8", newline="\n")
    assert _refusal(ask, home).startswith(f"{NAME} not found. It is not in the environment, nor in {home / '.env'}. Add a line")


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


def test_a_thing_that_is_there_and_no_file_is_not_said_to_be_missing(ask, tmp_path):
    project = _project(tmp_path / "project", ".git")
    (project / ".env").mkdir()
    assert "has no .env" not in _refusal(ask, project) and f"{project / '.env'} is no file that can be read" in _refusal(ask, project)


@pytest.fixture
def of_main(ask, worktree, monkeypatch):
    """What `chartbook.env.get` gives in a folder of a worktree, for a name that only the `.env` of the main checkout has."""
    main, other = worktree

    def given(value: str, name: str = "DATA_DIR", at: str = "rates/src", link: bool = False, **options):
        monkeypatch.delenv(name, raising=False)
        (main / ".env").write_text(f"{NAME}=a-key\n{name}={value}\n", encoding="utf-8", newline="\n")
        if link:
            (other / ".env").symlink_to(main / ".env")
        assert ask(other / at) == "a-key"  # the keys are still read
        spec = importlib.util.spec_from_file_location("env_installed_elsewhere", chartbook.env.__file__)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.get(name, **options)

    return given


@pytest.mark.parametrize("value", [
    "{main}/_data", "{main}", "{main}/rates/../_data", "{main}/not/there/yet", '"{main}/_data"', "../../repository/_data",
    pytest.param("{link}/_data", marks=pytest.mark.posix), pytest.param("$TOP/repository/_data", marks=pytest.mark.posix),
])
def test_a_path_in_the_main_checkout_is_not_taken_by_a_worktree(of_main, worktree, monkeypatch, tmp_path, value):
    """A build in the worktree wrote into the main checkout."""
    main, other = worktree
    if "{link}" in value:
        (tmp_path / "link").symlink_to(main, target_is_directory=True)
    monkeypatch.setenv("TOP", str(tmp_path))
    assert of_main(value.format(main=main, link=tmp_path / "link")) == other / "_data"


def test_one_written_from_the_home_folder_is_not_taken_either(of_main, worktree, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert of_main("~/repository/_data") == worktree[1] / "_data"


def test_nor_any_base_dir(of_main, worktree):
    for value in (str(worktree[0]), "..", "/somewhere/else"):
        assert of_main(value, "BASE_DIR") == worktree[1], value


@pytest.mark.parametrize("value", ["file://{main}/x.db", "duckdb:///{main}/x.db", "--out={main}/x", "/data:{main}", "{main}:/data"])
@pytest.mark.posix
def test_nor_an_address_or_a_list_that_has_one_in_it(of_main, worktree, value):
    assert of_main(value.format(main=worktree[0]), "MY_DATABASE", default="mine") == "mine"


@pytest.mark.posix
def test_a_link_in_the_worktree_to_the_file_of_the_main_checkout_is_that_file(of_main, worktree):
    main, other = worktree
    assert of_main(f"{main}/_data", link=True) == other / "_data"


@pytest.mark.parametrize("value", ["_other", "./_other"])
def test_a_relative_path_is_the_worktree_s_own(of_main, worktree, value):
    assert of_main(value) == worktree[1] / "_other"


def test_what_names_nothing_in_the_main_checkout_is_taken(of_main, worktree, tmp_path):
    main, other = worktree
    for value in (str(tmp_path / "shared" / "data"), f"{main}-2/data", str(other / "elsewhere")):
        assert of_main(value) == Path(value)
    for value in ("ab/cd+ef==", "https://example.org/repository?x=/a", "p$ss~word", "a:b", "C:"):
        assert of_main(value, "MY_KEY") == value


def test_a_path_that_is_not_taken_and_has_no_default_is_said(of_main, worktree):
    main, other = worktree
    with pytest.raises(decouple.UndefinedValueError) as said:
        of_main(f"{main}/x", "MY_FOLDER")
    assert str(said.value) == (
        f"MY_FOLDER not found. It is not in the environment. {main / '.env'} has it, as a path in the main checkout, and a worktree takes none: "
        f"what is built here would be written there. Give this worktree its own in {other / 'rates' / '.env'}, with the line:\n  MY_FOLDER=..."
    )


def test_the_main_checkout_itself_takes_what_it_says(worktree, ask):
    main, _ = worktree
    (main / ".env").write_text(f"{NAME}={main}/x\n", encoding="utf-8", newline="\n")
    assert ask(main / "rates") == f"{main}/x"


def test_a_worktree_that_was_moved_to_the_place_of_another_reads_nothing_of_that_repository(ask, worktree, tmp_path):
    """Its `.git` names a folder by its path, where another repository may be by now."""
    main, other = worktree
    _env(main, "of another repository")
    copied = tmp_path / "copied"
    shutil.copytree(other, copied)
    assert ask(copied / "rates") == "none"
    assert ask(other / "rates") == "of another repository"
