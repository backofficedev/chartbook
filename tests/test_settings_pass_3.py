"""Found by a third pass over the settings layers, each by trying it.

- A catalog the settings name, and not there (a synced folder not mounted), sent `ls stores`, `store info`
  and every snapshot and pin quietly to ~/.chartbook/store.
- A relative CHARTBOOK_STORE was written as typed into the catalog made over it, and read from there named
  another folder.
- A CHARTBOOK_STORE of spaces hid the catalog's stores in `store info` and `store ls`, and nowhere else.
- A catalog.toml that is not TOML was said without its name.
"""

import pytest
from pathlib import Path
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
        Stores.configured().for_writing("acme/x")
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
    assert "\na   " in f"\n{result.output}" and "\nb   " in result.output, result.output


def test_a_catalog_not_toml_is_named(home):
    path = home / ".chartbook" / "catalog.toml"
    path.write_text("[stores\nurl=1\n", encoding="utf-8")
    result = CliRunner().invoke(main, ["ls", "stores"])
    assert result.exit_code != 0
    assert str(Path("~/.chartbook/catalog.toml")) in result.output and "is not valid TOML" in result.output


def test_a_read_of_a_pin_goes_on_without_the_named_catalog(home, tmp_path, monkeypatch):
    """A laptop whose synced catalog is not mounted still reads what its lockfile pins from the settings' store."""
    import tomli_w

    from chartbook import data, lock, snapshot
    from chartbook.store import FolderStore
    from tests.test_git_dependencies import _commit, _git

    store_dir = tmp_path / "store"
    rates = tmp_path / "rates"
    rates.mkdir()
    (rates / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "acme/rates"}, "dataframes": {"t": {"path": "./t.csv", "docs": "d", "format": "csv"}}}), encoding="utf-8", newline="\n")
    (rates / "t.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    _git(rates, "init", "--quiet", "-b", "main")
    _commit(rates, "One")
    snapshot.make(rates, store=FolderStore(store_dir))
    report = tmp_path / "report"
    report.mkdir()
    (report / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "acme/report"}, "dependencies": {"acme/rates": {}}}), encoding="utf-8", newline="\n")
    _settings(home, f'[store]\nurl = "{store_dir.as_posix()}"\n')
    lock.pin(report)
    _settings(home, f'[store]\nurl = "{store_dir.as_posix()}"\n\n[catalog]\npath = "nope/catalog.toml"\n')
    monkeypatch.chdir(report)
    assert data.load("acme/rates:t", format="pandas")["a"].tolist() == [1]


def test_the_message_does_not_send_one_to_catalog_init(home):
    _settings(home, '[catalog]\npath = "nope/catalog.toml"\n')
    result = CliRunner().invoke(main, ["ls", "stores"])
    assert "take [catalog] path out of" in result.output
    assert "catalog init` makes one there" not in result.output


def _a_catalog_that_is_away(home, tmp_path, monkeypatch, settings_store="store"):
    """A project that pins ``acme/rates``, made with one store, and settings that name a catalog on no drive: the settings' store stands in."""
    from chartbook import lock, snapshot
    from chartbook.store import FolderStore
    from tests.test_git_dependencies import _commit, _git

    rates, report, store_dir = tmp_path / "rates", tmp_path / "report", tmp_path / "store"
    rates.mkdir()
    report.mkdir()
    (rates / "chartbook.toml").write_text('[project]\nid = "acme/rates"\n[dataframes.t]\npath = "t.csv"\n', encoding="utf-8", newline="\n")
    (rates / "t.csv").write_text("a\n1\n", encoding="utf-8", newline="\n")
    _git(rates, "init", "--quiet", "-b", "main")
    _commit(rates, "One")
    snapshot.make(rates, store=FolderStore(store_dir))
    (report / "README.md").write_text("# Report\n", encoding="utf-8", newline="\n")
    (report / "chartbook.toml").write_text('[project]\nid = "acme/report"\n[scripts]\nbuild = "echo built"\n[dependencies]\n"acme/rates" = {}\n', encoding="utf-8", newline="\n")
    _settings(home, f'[store]\nurl = "{store_dir.as_posix()}"\n')
    lock.pin(report)
    away = tmp_path / "drive" / "cat" / "catalog.toml"
    (tmp_path / settings_store).mkdir(exist_ok=True)
    _settings(home, f'[store]\nurl = "{(tmp_path / settings_store).as_posix()}"\n\n[catalog]\npath = "{away.as_posix()}"\n')
    monkeypatch.chdir(report)
    return away


def _said(result):
    return " ".join(result.output.split())


def test_nothing_is_answered_from_another_store_where_the_named_catalog_is_away(home, tmp_path, monkeypatch):
    """``ls versions`` listed the settings' store, and a read of the newest took it from there, with no word of the catalog."""
    away = _a_catalog_that_is_away(home, tmp_path, monkeypatch)
    (Path.cwd() / "chartbook.lock").unlink()
    outside = tmp_path / "outside"
    outside.mkdir()
    for folder, line in (
        (Path.cwd(), "ls"), (Path.cwd(), "ls versions"), (Path.cwd(), "ls stores"), (Path.cwd(), "store ls"), (Path.cwd(), "search rates"),
        (Path.cwd(), "get-docs acme/rates"), (Path.cwd(), "lock inputs"), (Path.cwd(), "lock inputs --update"), (Path.cwd(), "path acme/rates:dataframe/t"),
        (outside, "path acme/rates:dataframe/t"), (outside, "data get-path --pipeline acme/rates --dataframe t"),
    ):
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, line.split())
        said = _said(result)
        assert result.exit_code == 1 and f"{away}, the catalog your settings name ([catalog] path), is not there" in said.replace("~", str(home)), (line, result.output)
        assert "is not there either: a drive may not be mounted" in said and "Traceback" not in said, (line, result.output)
        assert not list(Path.cwd().glob("chartbook.lock")), line
    # Where the folder is there and the file is not, no drive is spoken of
    away.parent.mkdir(parents=True)
    said = _said(CliRunner().invoke(main, ["ls", "versions"]))
    assert "is not there, so the stores it lists are not known" in said and "is not there either" not in said


def test_a_pin_that_the_store_standing_in_lacks_is_not_said_to_be_lost(home, tmp_path, monkeypatch):
    """It said to build the snapshot again, which the catalog's own store may well have."""
    _a_catalog_that_is_away(home, tmp_path, monkeypatch, settings_store="another")
    for line in ("lock inputs", "lock inputs --check", "path acme/rates:dataframe/t"):
        result = CliRunner().invoke(main, line.split())
        assert result.exit_code == 1 and "the catalog your settings name ([catalog] path), is not there" in _said(result), (line, result.output)
        assert "git checkout" not in result.output and "store add" not in result.output, (line, result.output)


def test_what_reads_no_catalog_goes_on_where_the_named_one_is_away(home, tmp_path, monkeypatch):
    """Pins that are held are read by their hash, the same bytes in any store; and a project's own work asks no store."""
    _a_catalog_that_is_away(home, tmp_path, monkeypatch)
    for line in ("lock inputs", "lock inputs --check", "path acme/rates:dataframe/t", "lineage", "run --check --allow-untracked", "trust", "run", "docs build", "audit", "upgrade"):
        result = CliRunner().invoke(main, line.split())
        assert "the catalog your settings name" not in _said(result), (line, result.output)
        assert result.exit_code == 0, (line, result.output)


def test_a_computer_with_no_catalog_goes_on_as_ever(home, tmp_path, monkeypatch):
    """None is named: the first command that needs one makes it, as it always did."""
    monkeypatch.chdir(tmp_path)
    for line in ("ls versions", "ls", "store ls", "catalog build"):
        result = CliRunner().invoke(main, line.split())
        assert result.exit_code == 0 and "your settings name" not in result.output, (line, result.output)
