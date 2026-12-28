"""What is said to install or upgrade ChartBook: a line that works where it is read, and takes nothing away."""

import json
import os
import sys

import chartbook_cli
import pytest

from chartbook import _installs, _launcher, _surroundings, manifest
from chartbook.__about__ import __version__


#: The function itself, which tests/fixtures.py answers for in every test
MADE_BY_UV = _installs._made_by_uv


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


def _client(monkeypatch):
    monkeypatch.setattr(_installs, "has_tool", lambda: False)


class TestInAnyOtherEnvironment:

    def test_pip_says_the_package_that_is_here(self, here, monkeypatch):
        assert _installs.install_line("sphinx") == 'pip install "chartbook-cli[sphinx]"'
        assert _installs.install_line(upgrade=True) == "pip install -U chartbook-cli"
        assert _installs.install_line(again=True) == "pip install --force-reinstall chartbook-cli"
        assert _installs.install_said("s3") == '`pip install "chartbook-cli[s3]"`, or `uv add "chartbook-cli[s3]"` in a uv project'
        _client(monkeypatch)
        assert _installs.install_said("s3") == '`pip install "chartbook[s3]"`, or `uv add "chartbook[s3]"` in a uv project'
        assert _installs.install_said(upgrade=True) == "`pip install -U chartbook`, or `uv sync --upgrade-package chartbook` in a uv project"


    def test_one_that_uv_made_has_no_pip(self, here, monkeypatch):
        """The pip a shell finds there is another environment's, and would install into that one."""
        monkeypatch.setattr(_installs, "_made_by_uv", MADE_BY_UV)
        (here / "pyvenv.cfg").write_text("home = /usr/bin\nuv = 0.13.6\n", encoding="utf-8", newline="\n")
        assert _installs.install_line(upgrade=True) == "uv pip install -U chartbook-cli"
        assert _installs.install_line(again=True) == "uv pip install --reinstall chartbook-cli"
        _client(monkeypatch)
        assert _installs.install_said("sql") == '`uv pip install "chartbook[sql]"`, or `uv add "chartbook[sql]"` in a uv project'
        assert _installs.add_said("numpy", "pyarrow") == "`uv pip install numpy pyarrow`, or `uv add numpy pyarrow` in a uv project"
        (here / "pyvenv.cfg").write_text("home = /opt/uv/bin\n", encoding="utf-8", newline="\n")
        assert _installs.install_line("sql") == 'pip install "chartbook[sql]"'


class TestAToolOfUvs:
    """`uv tool install` installs what it is asked for and nothing else: one extra named alone takes out the others."""

    def test_what_it_has_is_kept(self, here):
        _uv(here, '{ name = "chartbook-cli", extras = ["s3"] }', '{ name = "pytest", specifier = ">=8" }', '{ name = "plugin", path = "/a b/p.whl" }')
        with_them = '--with "pytest>=8" --with "/a b/p.whl" '
        assert _installs.install_line("sphinx") == f'uv tool install {with_them}"chartbook-cli[s3,sphinx]"'
        assert _installs.install_line(version=">=1.0", upgrade=True) == f'uv tool install --upgrade {with_them}"chartbook-cli[s3]>=1.0"'
        assert _installs.install_line(again=True) == f'uv tool install --reinstall {with_them}"chartbook-cli[s3]"'
        assert _installs.install_said("sphinx") == f"`{_installs.install_line('sphinx')}`"  # and nothing of a uv project

    def test_an_upgrade_is_uvs_own_unless_a_version_was_named(self, here):
        """`uv tool upgrade` keeps to the version that was asked for, and so would do nothing."""
        _uv(here, '{ name = "chartbook-cli", extras = ["sphinx"] }')
        assert _installs.install_line(upgrade=True) == "uv tool upgrade chartbook-cli"
        _uv(here, '{ name = "chartbook-cli", extras = ["sphinx"], specifier = "==0.9.0" }', '{ name = "chartbook", specifier = "==0.9.0" }')
        assert _installs.install_line(upgrade=True) == 'uv tool install --upgrade "chartbook-cli[sphinx]"'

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

    def test_anywhere_else_there_is_nothing_to_take_out(self, here, monkeypatch):
        _client(monkeypatch)
        monkeypatch.setenv("UV_TOOL_DIR", str(here / "uv"))
        monkeypatch.setenv("PIPX_HOME", str(here / "pipx"))
        assert _launcher._how_to_install() == _launcher.INSTALL_IT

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
        assert "from before 0.9" in said and said.endswith(f"\n\n{lines[by]}")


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
    assert _installs.upgrade_said("polars") == "`pip install -U polars`, or `uv sync --upgrade-package polars` in a uv project"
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
    assert str(raised.value).startswith(f"This environment has chartbook {__version__} and chartbook-cli 0.0.1, and the two must be one version.\n")
    assert "`pip install -U chartbook-cli`" in str(raised.value)


@pytest.mark.parametrize("asked, package", [("<0.9", "chartbook"), ("==0.8.*", "chartbook"), (">=99.0", "chartbook-cli"), ("==0.9.7", "chartbook-cli")])
def test_a_project_kept_before_0_9_is_told_of_the_one_package_there_was(asked, package):
    with pytest.raises(manifest.RequiresChartbookError) as raised:
        manifest.require_chartbook({"project": {"requires_chartbook": asked}})
    assert f'"{package}{asked}"' in str(raised.value)
    assert ("in the project's own environment" in str(raised.value)) == (package == "chartbook")


@pytest.mark.parametrize("tool", [True, False])
def test_an_earlier_chartbook_is_not_put_in_the_tools_place(monkeypatch, tool):
    """`pip install "chartbook<0.9"` typed where the tool answers, as in conda's base, made every project's command the earlier one."""
    monkeypatch.setattr(_installs, "has_tool", lambda: tool)
    monkeypatch.setattr(_installs, "_made_by_uv", lambda: False)
    with pytest.raises(manifest.RequiresChartbookError) as raised:
        manifest.require_chartbook({"project": {"requires_chartbook": "<0.9"}})
    assert ('activate that environment and type `pip install "chartbook<0.9"`' in str(raised.value)) == tool
    assert '`uv add "chartbook<0.9"` in a uv project' in str(raised.value)
