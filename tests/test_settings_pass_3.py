"""Found by a third pass over the settings layers, each by trying it.

- A catalog the settings name, and not there (a synced folder not mounted), sent `ls stores`, `store info`
  and every snapshot and pin quietly to ~/.chartbook/store.
- A relative CHARTBOOK_STORE was written as typed into the catalog made over it, and read from there named
  another folder.
- A CHARTBOOK_STORE of spaces hid the catalog's stores in `store info` and `store ls`, and nowhere else.
- A catalog.toml that is not TOML was said without its name.
"""

import pytest
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main
from chartbook.multi_store import Stores


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".chartbook").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv(config.STORE_ENV_VAR, raising=False)
    monkeypatch.setenv("CHARTBOOK_SYSTEM_SETTINGS", str(tmp_path / "no-system.toml"))
    return home


def _settings(home, text):
    (home / ".chartbook" / "settings.toml").write_text(text, encoding="utf-8", newline="\n")


def test_a_named_catalog_not_there_stops_every_command(home):
    _settings(home, '[catalog]\npath = "nope/catalog.toml"\n')
    with pytest.raises(ValueError, match="the catalog your settings name"):
        Stores.configured()
    for args in (["ls", "stores"], ["store", "info"]):
        result = CliRunner().invoke(main, args)
        assert result.exit_code != 0, (args, result.output)
        assert "is not there" in result.output


def test_a_relative_store_variable_is_recorded_as_its_folder(home, tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv(config.STORE_ENV_VAR, "relstore")
    config.create_global_catalog()
    from pathlib import Path

    from chartbook import tomlfile

    url = tomlfile.read(home / ".chartbook" / "catalog.toml")["stores"]["default"]["url"]
    assert Path(url).is_absolute()
    assert Path(url).resolve() == (work / "relstore").resolve()


def test_a_store_variable_of_spaces_is_unset_for_store_info(home, tmp_path, monkeypatch):
    (home / ".chartbook" / "catalog.toml").write_text(
        f'[stores.a]\nurl = "{(tmp_path / "a").as_posix()}"\n\n[stores.b]\nurl = "{(tmp_path / "b").as_posix()}"\n',
        encoding="utf-8", newline="\n",
    )
    monkeypatch.setenv(config.STORE_ENV_VAR, "  ")
    result = CliRunner().invoke(main, ["store", "info"])
    assert "Store a" in result.output and "Store b" in result.output, result.output


def test_a_catalog_not_toml_is_named(home):
    path = home / ".chartbook" / "catalog.toml"
    path.write_text("[stores\nurl=1\n", encoding="utf-8")
    result = CliRunner().invoke(main, ["ls", "stores"])
    assert result.exit_code != 0
    assert str(path) in result.output and "is not valid TOML" in result.output
