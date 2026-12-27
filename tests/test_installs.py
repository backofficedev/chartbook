"""What is said to install or upgrade ChartBook: a line that works where it is read, and takes nothing away."""

import json
import sys

import chartbook_cli
import pytest

from chartbook import _installs, _launcher, manifest
from chartbook.__about__ import __version__


@pytest.fixture
def here(tmp_path, monkeypatch):
    """An environment that is nobody's tool, until a test writes what an installer would."""
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    return tmp_path


def _uv(folder, *requirements):
    (folder / "uv-receipt.toml").write_text(f"[tool]\nrequirements = [{', '.join(requirements)}]\n", encoding="utf-8", newline="\n")


def _pipx(folder, asked):
    said = json.dumps({"main_package": {"package_or_url": asked}, "injected_packages": {}})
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

    def test_anywhere_else_there_is_nothing_to_take_out(self, here, monkeypatch):
        _client(monkeypatch)
        assert _launcher._how_to_install() == _launcher.INSTALL_IT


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
