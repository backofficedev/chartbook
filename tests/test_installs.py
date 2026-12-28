"""What is said to install or upgrade ChartBook: a line that works where it is read, and takes nothing away."""

import json
import os
import shutil
import subprocess
import sys

from pathlib import Path

import chartbook_cli
import pytest

from chartbook import _installs, _launcher, _surroundings, manifest
from chartbook.__about__ import __version__


#: The functions themselves, which tests/fixtures.py answers for in every test
MADE_BY_UV, UV_PROJECT, ITS_PIP_IS_FIRST = _installs._made_by_uv, _installs.uv_project, _installs._its_pip_is_first


@pytest.fixture
def here(tmp_path, monkeypatch):
    """An environment that is nobody's tool, until a test writes what an installer would."""
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    return tmp_path


def _uv(folder, *requirements):
    (folder / "uv-receipt.toml").write_text(f"[tool]\nrequirements = [{', '.join(requirements)}]\n", encoding="utf-8", newline="\n")


def _pipx(folder, asked, **injected):
    said = json.dumps({"main_package": {"package_or_url": asked}, "injected_packages": {n: {"package_or_url": u} for n, u in injected.items()}})
    (folder / "pipx_metadata.json").write_text(said, encoding="utf-8", newline="\n")


def _by_path(program):
    """A program's path as it is typed: Git Bash reads two backslashes as the one that the other shells of Windows take them for."""
    return str(program).replace("\\", "\\\\")


def _client(monkeypatch):
    monkeypatch.setattr(_installs, "has_tool", lambda: False)


def _on_the_path(monkeypatch, tmp_path, *names):
    """A ``PATH`` that has these commands, and no other."""
    folder = tmp_path / "another environment" / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        command = folder / (f"{name}.exe" if sys.platform == "win32" else name)
        command.write_text("", encoding="utf-8", newline="\n")
        command.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.delenv("UV", raising=False)


class TestInAnyOtherEnvironment:

    def test_pip_says_the_package_that_is_here(self, here, monkeypatch):
        assert _installs.install_line("sphinx") == 'pip install "chartbook-cli[sphinx]"'
        assert _installs.install_line(upgrade=True) == "pip install -U chartbook-cli"
        assert _installs.install_line(again=True) == "pip install --force-reinstall chartbook-cli"
        assert _installs.install_said("s3") == '`pip install "chartbook-cli[s3]"`'
        _client(monkeypatch)
        assert _installs.install_said("s3") == '`pip install "chartbook[s3]"`'
        assert _installs.install_said(upgrade=True) == "`pip install -U chartbook`"
        assert _installs.upgrade_said("polars") == "`pip install -U polars`"

    def test_one_that_uv_made_has_no_pip(self, here, monkeypatch, tmp_path):
        """The pip a shell finds there is another environment's, and would install into that one."""
        monkeypatch.setattr(_installs, "_made_by_uv", MADE_BY_UV)
        _on_the_path(monkeypatch, tmp_path, "uv")
        monkeypatch.setenv("VIRTUAL_ENV", str(here))
        for name in ("CHARTBOOK_RUN_DIR", "UV_RUN_RECURSION_DEPTH"):
            monkeypatch.delenv(name, raising=False)
        (here / "pyvenv.cfg").write_text("home = /usr/bin\nuv = 0.13.6\n", encoding="utf-8", newline="\n")
        assert _installs.install_line(upgrade=True) == "uv pip install -U chartbook-cli"
        assert _installs.install_line(again=True) == "uv pip install --reinstall chartbook-cli"
        _client(monkeypatch)
        assert _installs.install_said("sql") == '`uv pip install "chartbook[sql]"`'
        assert _installs.add_said("numpy", "pyarrow") == "`uv pip install numpy pyarrow`"
        monkeypatch.delenv("VIRTUAL_ENV")  # uv would take another one
        assert _installs.add_said("numpy") == f"`uv pip install --python {_installs._from_here(str(here))} numpy`"
        (here / "pyvenv.cfg").write_text("home = /opt/uv/bin\n", encoding="utf-8", newline="\n")
        assert _installs.install_line("sql") == 'pip install "chartbook[sql]"'

    def test_uv_is_not_named_where_there_is_none_to_type(self, here, monkeypatch, tmp_path):
        """An environment that uv made, in an image or on a server that has only what it made."""
        monkeypatch.setattr(_installs, "_made_by_uv", MADE_BY_UV)
        (here / "pyvenv.cfg").write_text("uv = 0.13.6\n", encoding="utf-8", newline="\n")
        _on_the_path(monkeypatch, tmp_path)
        assert _installs.install_line(upgrade=True) == "pip install -U chartbook-cli"

    def test_a_pip_that_is_anothers_is_not_the_one_named(self, here, monkeypatch, tmp_path):
        """The tool in conda's base, and a project's own environment active: `pip` there is the project's."""
        monkeypatch.setattr(_installs, "_its_pip_is_first", ITS_PIP_IS_FIRST)
        for name in ("CHARTBOOK_RUN_DIR", "UV_RUN_RECURSION_DEPTH"):  # with either, no pip is looked at
            monkeypatch.delenv(name, raising=False)
        _on_the_path(monkeypatch, tmp_path, "pip")
        monkeypatch.setattr(sys, "executable", str(tmp_path / "Scripts" / "python.exe"))
        named = f"{here.name}/Scripts/python.exe".replace("/", "\\\\" if sys.platform == "win32" else "/")
        monkeypatch.chdir(here.parent)
        assert _installs.install_line(upgrade=True) == f"{named} -m pip install -U chartbook-cli"
        if sys.platform == "win32":  # a uv takes the folder in quotes, which every shell reads
            _on_the_path(monkeypatch, tmp_path, "pip", "uv")
            assert _installs.install_line(upgrade=True) == f"uv pip install --python {here.name} -U chartbook-cli"

    @pytest.mark.parametrize("mark", [f"lib/python{sys.version_info[0]}.{sys.version_info[1]}", "Lib"])
    def test_a_system_python_is_told_to_take_it(self, here, monkeypatch, mark):
        """Debian's, or Homebrew's: `pip install` alone ends in "externally-managed-environment" (PEP 668)."""
        (here / mark).mkdir(parents=True)
        (here / mark / "EXTERNALLY-MANAGED").write_text("[externally-managed]\n", encoding="utf-8", newline="\n")
        assert _installs.install_line(upgrade=True) == "pip install --break-system-packages -U chartbook-cli"
        (here / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8", newline="\n")
        assert _installs.install_line(upgrade=True) == "pip install -U chartbook-cli"  # an environment made from it takes what it is given


class TestInAUvProject:
    """Seen by its files, so nobody is asked which of two lines is for them."""

    @pytest.fixture
    def project(self, tmp_path, monkeypatch):
        monkeypatch.setattr(_installs, "uv_project", UV_PROJECT)
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".venv").mkdir()
        (tmp_path / "uv.lock").write_text("version = 1\n", encoding="utf-8", newline="\n")
        monkeypatch.setattr(sys, "prefix", str(tmp_path / ".venv"))
        _client(monkeypatch)
        return tmp_path

    def _says(self, project, text):
        (project / "pyproject.toml").write_text(text, encoding="utf-8", newline="\n")

    def test_it_is_uv_add_which_writes_it_down(self, project):
        self._says(project, '[project]\nname = "x"\ndependencies = ["chartbook[sql]>=0.9"]\n')
        assert _installs.install_line("sql") == 'uv add "chartbook[sql]"'
        assert _installs.install_line(version=">=0.10", upgrade=True) == 'uv add "chartbook>=0.10"'
        # `uv add chartbook` leaves the one that is there, and `==0.9.0` would hold an upgrade of the lockfile alone
        assert _installs.install_line(upgrade=True, to="0.9.2") == 'uv add "chartbook>=0.9.2"'
        assert _installs.install_line(upgrade=True) == f'uv add "chartbook>{__version__}"'
        assert _installs.install_line(again=True) == "uv sync --reinstall-package chartbook"
        assert _installs.add_said("numpy", "pyarrow") == "`uv add numpy pyarrow`"
        assert _installs.upgrade_said("polars") == "`uv sync --upgrade-package polars`"

    @pytest.mark.parametrize("listed, option", [
        ('[dependency-groups]\ndev = ["ruff", "chartbook>=0.9"]\n', "--dev "),
        ('[dependency-groups]\nwork = [{include-group = "dev"}, "ChartBook"]\ndev = []\n', "--group work "),
        ('[project.optional-dependencies]\ndata = ["chartbook"]\n', "--optional data "),
        ("", ""),
    ])
    def test_it_is_changed_where_the_project_lists_it(self, project, listed, option):
        """Without the option, uv would list it a second time."""
        self._says(project, f'[project]\nname = "x"\n{listed}')
        assert _installs.install_line(version=">=0.10", upgrade=True) == f'uv add {option}"chartbook>=0.10"'

    def test_from_another_folder_it_names_the_project(self, project, monkeypatch, tmp_path_factory):
        self._says(project, '[project]\nname = "x"\n')
        monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
        assert _installs.install_line() == f"uv add --project {_installs._as_typed(str(project))} chartbook"

    @pytest.mark.skipif(sys.platform != "win32", reason="its shells read a sign in double quotes")
    def test_one_whose_folder_no_quotes_keep_is_given_no_command(self, project, monkeypatch, tmp_path_factory):
        """uv before 0.12 passes over a project that is not there, and changes the one it is typed in."""
        named = tmp_path_factory.mktemp("work") / "it$x"
        monkeypatch.chdir(named.parent)
        project.rename(named)
        monkeypatch.setattr(sys, "prefix", str(named / ".venv"))
        assert _installs.install_line() == f"in {named}, type: uv add chartbook"

    @pytest.mark.skipif(sys.platform != "win32", reason="Git Bash takes a bare backslash for an escape")
    @pytest.mark.parametrize("name", ["one", "my work", "a&b"])
    def test_its_folder_is_in_quotes_on_windows(self, project, monkeypatch, tmp_path_factory, name):
        """`--project C:\\work\\one` reached uv as C:workone, and it changed the project it was typed in."""
        named = tmp_path_factory.mktemp("work") / name
        monkeypatch.chdir(named.parent)
        project.rename(named)
        monkeypatch.setattr(sys, "prefix", str(named / ".venv"))
        monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
        assert _installs.install_line() == f'uv add --project "{named}" chartbook'

    def test_which_folder_is_one(self, project):
        assert UV_PROJECT(sys.prefix) == str(project)
        (project / "uv.lock").unlink()
        self._says(project, '[project]\nname = "x"\n[tool.uv]\n')
        assert UV_PROJECT(sys.prefix) == str(project)
        for text in ('[project]\nname = "x"\n', "[tool.uv]\n", "not toml"):  # uv: "missing a [project] table"
            self._says(project, text)
            assert UV_PROJECT(sys.prefix) == ""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has three shells, and no one way to start a program by its path")
@pytest.mark.parametrize("folder", ["work", "my work", "a&b"])
def test_a_program_named_by_its_path_starts_in_each_shell_or_is_no_command(tmp_path, monkeypatch, folder):
    monkeypatch.setattr(_installs, "_its_pip_is_first", ITS_PIP_IS_FIRST)
    environment = tmp_path / folder / ".venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(environment)], check=True)
    git, which = shutil.which("git"), shutil.which
    monkeypatch.setattr(_installs.shutil, "which", lambda name, **more: None if name in ("uv", "pip") else which(name, **more))
    monkeypatch.delenv("UV", raising=False)
    bash = next((one for one in (Path(top) / "bin" / "bash.exe" for top in Path(git).parents) if one.is_file()), None) if git else None
    for here in (tmp_path, environment.parent):
        monkeypatch.chdir(here)
        line = _installs.line_in(str(environment))
        if folder != "work" and here == tmp_path:
            assert line == f"with {folder}\\.venv active, type: python -m pip install chartbook"
            continue
        assert line.endswith(" -m pip install chartbook")
        line = line.replace("-m pip install chartbook", "-V")
        (tmp_path / "typed.sh").write_text(line + "\n", encoding="utf-8", newline="\n")  # bash.exe reads the backslashes of `-c` itself
        for shell in (f"cmd /d /c {line}", ["powershell", "-NoProfile", "-Command", line], *([[str(bash), (tmp_path / "typed.sh").as_posix()]] if bash else [])):
            said = subprocess.run(shell, capture_output=True, text=True, encoding="utf-8", errors="replace")
            assert said.stdout.startswith("Python 3."), (shell, said)


@pytest.mark.skipif(sys.platform != "win32", reason="its shells read a sign in double quotes")
@pytest.mark.parametrize("folder", ["it$x", "it`x", "it%PATH%x"])
def test_an_environment_whose_folder_no_quotes_keep_is_to_be_active(tmp_path, monkeypatch, folder):
    monkeypatch.setattr(_installs, "_its_pip_is_first", ITS_PIP_IS_FIRST)
    environment = tmp_path / folder / ".venv"
    (environment / "Scripts").mkdir(parents=True)
    (environment / "Scripts" / "python.exe").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    _on_the_path(monkeypatch, tmp_path, "uv")
    assert _installs.line_in(str(environment)) == f"with {folder}\\.venv active, type: uv pip install chartbook"


class TestAToolOfUvs:
    """`uv tool install` installs what it is asked for and nothing else: one extra named alone takes out the others."""

    def test_what_it_has_is_kept(self, here):
        _uv(here, '{ name = "chartbook-cli", extras = ["s3"] }', '{ name = "pytest", specifier = ">=8" }', '{ name = "plugin", path = "/a b/p.whl" }')
        with_them = '--with "pytest>=8" --with "/a b/p.whl" '
        assert _installs.install_line("sphinx") == f'uv tool install {with_them}"chartbook-cli[s3,sphinx]"'
        assert _installs.install_line(version=">=1.0", upgrade=True) == "uv tool upgrade chartbook-cli"  # which keeps them itself
        assert _installs.install_line(again=True) == f'uv tool install --reinstall {with_them}"chartbook-cli[s3]"'
        assert _installs.install_said("sphinx") == f"`{_installs.install_line('sphinx')}`"

    def test_an_upgrade_is_uvs_own_unless_a_version_was_named(self, here):
        """`uv tool upgrade` keeps to the version that was asked for, and so would do nothing."""
        _uv(here, '{ name = "chartbook-cli", extras = ["sphinx"] }')
        assert _installs.install_line(upgrade=True) == "uv tool upgrade chartbook-cli"
        _uv(here, '{ name = "chartbook-cli", extras = ["sphinx"], specifier = "==0.9.0" }', '{ name = "chartbook", specifier = "==0.9.0" }')
        assert _installs.install_line(upgrade=True) == 'uv tool install --upgrade "chartbook-cli[sphinx]"'
        assert _installs.install_line(version=">=0.10", upgrade=True) == 'uv tool install --upgrade "chartbook-cli[sphinx]"'

    def test_one_from_a_file_is_looked_for_in_the_index(self, here):
        """`uv tool upgrade` would look in the same folder again, and find the same one."""
        _uv(here, '{ name = "chartbook-cli", path = "/trial/chartbook_cli-0.9.0-py3-none-any.whl" }')
        assert _installs.install_line(upgrade=True) == "uv tool install --upgrade chartbook-cli"

    @pytest.mark.parametrize("receipt, typed", [
        ('git = "https://x.org/it?rev=v1.2#0a1b"', '--with "plugin @ git+https://x.org/it@v1.2"'),
        ('git = "ssh://git@x.org/it.git?subdirectory=py&branch=main"', '--with "plugin @ git+ssh://git@x.org/it.git@main#subdirectory=py"'),
        ('url = "https://x.org/plugin-1-py3-none-any.whl"', '--with "plugin @ https://x.org/plugin-1-py3-none-any.whl"'),
        ('extras = ["pdf"], directory = "/a b/it"', '--with "/a b/it[pdf]"'),
        ('editable = "/src/it"', "--with-editable /src/it"),
        ('specifier = ">=1,<2"', '--with "plugin>=1,<2"'),
        ('index = "https://x.org/simple"', '--with "plugin @ (where you had it from)"'),
    ])
    def test_another_package_is_named_with_where_it_came_from(self, here, receipt, typed):
        """By its name alone, the package index would be asked for one, and may have somebody else's."""
        _uv(here, '{ name = "chartbook-cli" }', f'{{ name = "plugin", {receipt} }}')
        assert _installs.install_line(again=True) == f"uv tool install --reinstall {typed} chartbook-cli"

    def test_uvx_has_no_tool_to_upgrade(self, here, monkeypatch):
        monkeypatch.setattr(_surroundings, "_made_for_the_command", lambda: True)
        assert _installs.install_line(upgrade=True) == "uv tool install --upgrade chartbook-cli"

    def test_one_that_cannot_be_read_is_said_the_plain_way(self, here):
        (here / "uv-receipt.toml").write_text("not toml", encoding="utf-8", newline="\n")
        assert _installs.install_line("sphinx") == 'uv tool install "chartbook-cli[sphinx]"'


class TestAToolOfPipxs:

    def test_what_it_has_is_kept(self, here):
        _pipx(here, "chartbook-cli[s3]")
        assert _installs.install_line("sphinx") == 'pipx install --force "chartbook-cli[s3,sphinx]"'
        assert _installs.install_line(upgrade=True) == "pipx upgrade chartbook-cli"
        _pipx(here, "chartbook-cli[s3]==0.9.0")  # which `pipx upgrade` keeps to
        assert _installs.install_line(upgrade=True) == 'pipx install --force "chartbook-cli[s3]"'
        _pipx(here, "/trial/chartbook_cli-0.9.0-py3-none-any.whl")  # and to this
        assert _installs.install_line(upgrade=True) == "pipx install --force chartbook-cli"


class TestAClientThatWasInstalledAsATool:
    """`uv tool install chartbook` was the way until 0.9, and an upgrade leaves only the client there."""

    def test_the_old_one_is_taken_out_first(self, here, monkeypatch):
        _client(monkeypatch)
        _uv(here, '{ name = "chartbook", extras = ["sphinx", "sql"] }')
        assert _installs.lines_to_the_tool() == ["uv tool uninstall chartbook", 'uv tool install "chartbook-cli[sphinx]"']
        said = _launcher._how_to_install()
        assert said.endswith('\n\n    uv tool uninstall chartbook\n    uv tool install "chartbook-cli[sphinx]"\n')
        (here / "uv-receipt.toml").unlink()
        _pipx(here, "chartbook")
        assert _installs.lines_to_the_tool() == ["pipx uninstall chartbook", "pipx install chartbook-cli"]
        _pipx(here, "chartbook", pytest="pytest>=8", ruff="ruff")
        assert _installs.lines_to_the_tool()[2:] == ['pipx inject chartbook-cli "pytest>=8" ruff']

    @pytest.mark.parametrize("found, where, line", [
        (["uv", "pipx"], "Install it once, for every project:", "uv tool install chartbook-cli"),
        (["pipx"], "Install it once, for every project:", "pipx install chartbook-cli"),
        ([], "Install it in this environment:", "pip install chartbook-cli"),
    ])
    def test_anywhere_else_there_is_nothing_to_take_out(self, here, monkeypatch, tmp_path, found, where, line):
        """One road, by what is there to type: a line for each installer would leave the choice to who knows least."""
        _client(monkeypatch)
        monkeypatch.setenv("UV_TOOL_DIR", str(here / "uv"))
        monkeypatch.setenv("PIPX_HOME", str(here / "pipx"))
        _on_the_path(monkeypatch, tmp_path, *found)
        assert _launcher._how_to_install() == f"{_launcher.NO_TOOL}\n{where}\n\n    {line}\n"

    @pytest.mark.parametrize("by", ["uv", "pipx"])
    def test_an_older_tool_is_taken_out_first_when_a_project_asks(self, here, monkeypatch, by):
        """uv refuses a second `chartbook` command, and pipx leaves the old one in its place and says "done"."""
        _client(monkeypatch)
        monkeypatch.setenv("UV_TOOL_DIR", str(here / "uv"))
        monkeypatch.setenv("PIPX_HOME", str(here / "pipx"))
        older = here / "uv" / "chartbook" if by == "uv" else here / "pipx" / "venvs" / "chartbook"
        command = _launcher.command_in(str(older))
        os.makedirs(os.path.dirname(command))
        open(command, "w", encoding="utf-8", newline="\n").close()
        _uv(older, '{ name = "chartbook", extras = ["sphinx"] }') if by == "uv" else _pipx(older, "chartbook[sphinx]")
        said = _launcher._how_to_install()
        lines = {
            "uv": '    uv tool uninstall chartbook\n    uv tool install "chartbook-cli[sphinx]"\n',
            "pipx": '    pipx uninstall chartbook\n    pipx install "chartbook-cli[sphinx]"\n',
        }
        assert said == f"{_launcher.NO_TOOL}\nPut it in the place of the old one, once, for every project:\n\n{lines[by]}"


class TestAToolThatHasLostPackages:

    def test_it_is_put_in_again_with_what_it_had(self, here, monkeypatch, tmp_path):
        """Its own command finds only the client there, which is no `chartbook` of before 0.9 to take out."""
        _client(monkeypatch)
        _uv(here, '{ name = "chartbook-cli", extras = ["s3"], specifier = "==0.9.0" }', '{ name = "six" }')
        again = '    uv tool install --reinstall --with six "chartbook-cli[s3]==0.9.0"'
        assert _launcher._how_to_install().endswith(f"\n\n{again}\n") and "uninstall" not in _launcher._how_to_install()
        assert _launcher._not_a_tool_said("chartbook", named=False).endswith(f"\n\n{again}")

    def test_one_that_does_not_start_is_read_from_here(self, tmp_path):
        """By a project's own `chartbook`, whose environment is another."""
        (tmp_path / "bin").mkdir()
        command = tmp_path / "bin" / "chartbook"
        command.write_text("#!/nowhere/python\n", encoding="utf-8", newline="\n")
        command.chmod(0o755)
        for write, again in ((_uv, "uv tool install --reinstall"), (_pipx, "pipx install --force")):
            write(tmp_path, *(['{ name = "chartbook-cli", extras = ["sphinx"] }'] if write is _uv else ["chartbook-cli[sphinx]"]))
            with pytest.raises(_launcher.NotTheToolError) as raised:
                _launcher.hand_over(str(command), [], "win32")
            assert str(raised.value).endswith(f'Install it again:\n\n    {again} "chartbook-cli[sphinx]"')


def test_a_package_that_the_tool_uses_is_brought_up_to_date_by_what_does_so(here):
    """``pipx upgrade`` left polars as it was: the tool still admitted it."""
    assert _installs.upgrade_said("polars") == "`pip install -U polars`"
    _uv(here, '{ name = "chartbook-cli" }')
    assert _installs.upgrade_said("polars") == "`uv tool upgrade chartbook-cli`"
    (here / "uv-receipt.toml").unlink()
    _pipx(here, "chartbook-cli[s3]")
    assert _installs.upgrade_said("polars") == "`pipx reinstall chartbook-cli`"


def test_two_versions_in_one_environment_stop(monkeypatch):
    """`pip install -U chartbook` beside chartbook-cli leaves them so."""
    assert _launcher.which_tool({}) is None
    monkeypatch.setattr(chartbook_cli, "__version__", "0.0.1")
    with pytest.raises(_launcher.NotTheToolError) as raised:
        _launcher.which_tool({})
    assert str(raised.value) == (
        f"chartbook is {__version__} here and chartbook-cli is 0.0.1, and the two must be one version.\n"
        f'Upgrade: pip install -U "chartbook-cli>={__version__}"'
    )


@pytest.mark.parametrize("asked, said", [
    (">=99.0", 'needs ChartBook 99.0 or later, and this is {v}.\nUpgrade: pip install -U "chartbook-cli>=99.0"'),
    ("==99.7", 'needs ChartBook 99.7, and this is {v}.\nUpgrade: pip install -U "chartbook-cli==99.7"'),
])
def test_a_project_of_a_later_one_upgrades_the_tool(asked, said):
    with pytest.raises(manifest.RequiresChartbookError) as raised:
        manifest.require_chartbook({"project": {"requires_chartbook": asked}})
    assert str(raised.value) == f"this project {said.format(v=__version__)}"


class TestAProjectKeptAtAnEarlierOne:
    """`uv tool install "chartbook-cli>=0.8.5,<0.9.0.dev0"` typed for one project made the tool too old for the next, which said to upgrade it."""

    KEPT = ">=0.9.0.dev0,<0.10"

    @pytest.fixture
    def folder(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("chartbook.__about__.__version__", "0.10.0")
        monkeypatch.setattr(_installs, "is_a_tool", lambda environment="": True)
        return tmp_path

    def _said(self, asked=KEPT):
        with pytest.raises(manifest.RequiresChartbookError) as raised:
            manifest.require_chartbook({"project": {"requires_chartbook": asked}}, "chartbook.toml")
        return str(raised.value).partition("\n")[2]

    def test_it_goes_in_the_projects_own_environment_with_its_command(self, folder, monkeypatch):
        assert self._said() == f'Activate the environment of that project, and install one there.\nInstall: pip install "chartbook-cli{self.KEPT}"'
        monkeypatch.setattr(_installs, "uv_project", UV_PROJECT)
        (folder / "uv.lock").write_text("version = 1\n", encoding="utf-8", newline="\n")
        assert self._said() == f'Install: uv add "chartbook-cli{self.KEPT}"\nThen, in place of chartbook, type: uv run chartbook'

    def test_the_client_alone_is_not_the_command(self, folder):
        """Its `chartbook` starts the tool that is too late, and says this again."""
        command = Path(_launcher.command_in(str(folder / ".venv")))
        command.parent.mkdir(parents=True)
        command.write_text("", encoding="utf-8", newline="\n")
        packages = folder / ".venv" / ("Lib/site-packages" if sys.platform == "win32" else "lib/python3.12/site-packages")
        (packages / "chartbook-0.9.2.dist-info").mkdir(parents=True)
        assert "chartbook-cli" in self._said()
        (packages / "chartbook_cli-0.9.2.dist-info").mkdir()
        assert self._said() == f"Its own environment has 0.9.2. In place of chartbook, type: {_by_path(os.path.relpath(command, folder))}"

    @pytest.mark.parametrize("asked", [">=0.11", "==0.12.*", "!=0.10.0"])
    def test_one_that_a_later_tool_meets_is_as_it_was(self, folder, asked):
        assert "type:" not in self._said(asked) and "that project" not in self._said(asked)


class TestAProjectKeptBefore09:
    """`pip install "chartbook<0.9"` typed where the tool answers, as in conda's base, made every project's command the earlier one."""

    @pytest.fixture
    def folder(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "chartbook.toml").write_text('[project]\nrequires_chartbook = "<0.9"\n', encoding="utf-8", newline="\n")
        return tmp_path

    def _said(self, asked="<0.9"):
        with pytest.raises(manifest.RequiresChartbookError) as raised:
            manifest.require_chartbook({"project": {"requires_chartbook": asked}}, "chartbook.toml")
        first, _, rest = str(raised.value).partition("\n")
        assert first.endswith(f", and this is {__version__}.")
        return rest

    def _its_command(self, folder):
        return os.path.relpath(_launcher.command_in(str(folder / ".venv")), folder)

    @pytest.mark.parametrize("asked", ["<0.9", "==0.8.*"])
    def test_with_no_environment_of_its_own(self, folder, asked):
        assert self._said(asked) == f'Activate the environment of that project, and install one there.\nInstall: pip install "chartbook{asked}"'

    def test_it_goes_in_the_projects_own_environment(self, folder):
        command = folder / self._its_command(folder)
        command.parent.mkdir(parents=True)
        python = command.with_name("python.exe" if sys.platform == "win32" else "python")
        python.write_text("", encoding="utf-8", newline="\n")
        assert self._said() == f'Install: pip install "chartbook<0.9"\nThen, in place of chartbook, type: {_by_path(self._its_command(folder))}'
        # Once it is there, its own command is all there is to say
        command.write_text("", encoding="utf-8", newline="\n")
        packages = folder / ".venv" / ("Lib/site-packages" if sys.platform == "win32" else "lib/python3.12/site-packages")
        (packages / "chartbook-0.8.0.dist-info").mkdir(parents=True)
        assert self._said() == f"Its own environment has 0.8.0. In place of chartbook, type: {_by_path(self._its_command(folder))}"

    def test_in_a_uv_project(self, folder, monkeypatch):
        monkeypatch.setattr(_installs, "uv_project", UV_PROJECT)
        (folder / "uv.lock").write_text("version = 1\n", encoding="utf-8", newline="\n")
        assert self._said() == 'Install: uv add "chartbook<0.9"\nThen, in place of chartbook, type: uv run chartbook'

    def test_where_only_the_client_answers(self, folder, monkeypatch):
        _client(monkeypatch)
        assert self._said().startswith('Install: pip install "chartbook<0.9"\n')
