"""Settings and catalog commands, second pass: found by a bug hunt, each reproduced first."""

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, snapshot, tomlfile
from chartbook.cli import main
from chartbook.multi_store import Stores
from chartbook.store import FolderStore
from tests.test_several_stores import pipeline


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    return home


def _catalog(home, **tables):
    path = home / "catalog.toml"
    path.write_text(tomli_w.dumps({"project": {"name": "Catalog"}, **tables}), encoding="utf-8", newline="\n")
    return path


class TestTheFirstStoreAdded:
    def test_keeps_the_store_a_catalog_without_stores_was_reading(self, home, tmp_path, monkeypatch):
        """A catalog that lists no store reads the settings' one; the first `store add` hid every snapshot there."""
        catalog = _catalog(home)
        folder = pipeline(tmp_path)
        snapshot.make(folder, FolderStore(home / "store"), made_at="2026-01-01T00:00:00Z")
        team = tmp_path / "team"
        team.mkdir()
        result = CliRunner().invoke(main, ["store", "add", "team", str(team)])
        assert result.exit_code == 0, result.output
        stores = tomlfile.read(catalog)["stores"]
        assert list(stores) == ["default", "team"]  # new snapshots go where they went: the one added takes none by itself (#412)
        assert "Also listed default" in result.output
        found, _ = snapshot.readable_snapshots(Stores.configured(catalog))
        assert {taken.pipeline for taken in found} == {"acme/upstream"}

    def test_the_settings_store_added_by_hand_is_not_listed_twice(self, home, tmp_path):
        catalog = _catalog(home)
        (home / "store").mkdir()
        result = CliRunner().invoke(main, ["store", "add", "mine", str(home / "store")])
        assert result.exit_code == 0, result.output
        assert list(tomlfile.read(catalog)["stores"]) == ["mine"]

    def test_the_environment_store_is_not_written_in(self, home, tmp_path, monkeypatch):
        catalog = _catalog(home)
        snapshot.make(pipeline(tmp_path), FolderStore(home / "store"), made_at="2026-01-01T00:00:00Z")
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "for-this-shell"))
        team = tmp_path / "team"
        team.mkdir()
        assert CliRunner().invoke(main, ["store", "add", "team", str(team)]).exit_code == 0
        assert tomlfile.read(catalog)["stores"]["default"]["url"] == str(home / "store")


    def test_so_is_one_that_holds_nothing_yet(self, home, tmp_path):
        """One's first snapshot goes to one's own store, and not to a team's that was added before it (#412)."""
        catalog = _catalog(home)
        team = tmp_path / "team"
        team.mkdir()
        result = CliRunner().invoke(main, ["store", "add", "team", str(team)])
        assert result.exit_code == 0, result.output
        assert list(tomlfile.read(catalog)["stores"]) == ["default", "team"]
        assert str(Stores.configured(catalog).default()) == str(home / "store")

    def test_a_shared_catalog_gets_no_path_of_this_machine(self, home, tmp_path):
        """A shared catalog with no stores means each machine's own; one machine's path would be wrong on the next."""
        _catalog(home)
        snapshot.make(pipeline(tmp_path), FolderStore(home / "store"), made_at="2026-01-01T00:00:00Z")
        shared = tmp_path / "shared"
        shared.mkdir()
        team_catalog = _catalog(shared)
        team = tmp_path / "team"
        team.mkdir()
        result = CliRunner().invoke(main, ["store", "add", "team", str(team), "--catalog", str(team_catalog)])
        assert result.exit_code == 0, result.output
        assert list(tomlfile.read(team_catalog)["stores"]) == ["team"]


class TestNoCatalogIsMadeWhereNoneIs:
    def test_a_catalog_path_that_is_not_there(self, home, tmp_path):
        (tmp_path / "s").mkdir()
        result = CliRunner().invoke(main, ["store", "add", "s", str(tmp_path / "s"), "--catalog", str(tmp_path / "new" / "catalog.toml")])
        assert result.exit_code == 1
        assert "There is no catalog at" in result.output
        assert not (tmp_path / "new").exists()

    def test_a_pipeline_folder(self, home, tmp_path):
        folder = pipeline(tmp_path)
        (tmp_path / "s").mkdir()
        result = CliRunner().invoke(main, ["store", "add", "s", str(tmp_path / "s"), "--catalog", str(folder)])
        assert result.exit_code == 1
        assert not (folder / "catalog.toml").exists()

    def test_disable_with_no_catalog_says_so_plainly(self, home, tmp_path):
        result = CliRunner().invoke(main, ["catalog", "disable", "acme/x", "--catalog", str(tmp_path / "missing" / "catalog.toml")])
        assert result.exit_code == 1
        assert "There is no catalog at" in result.output and "Errno" not in result.output

    def test_migrate_with_nothing_to_migrate_says_so_plainly(self, home, tmp_path):
        result = CliRunner().invoke(main, ["catalog", "migrate", "--catalog", str(tmp_path / "nonexist")])
        assert result.exit_code == 1
        assert "no old catalog to migrate" in result.output and "Errno" not in result.output


class TestMessagesNameTheFileAndTheFault:
    def test_a_damaged_catalog_is_named_when_a_store_is_added(self, home, tmp_path):
        (home / "catalog.toml").write_text("[project\n", encoding="utf-8")
        (tmp_path / "s").mkdir()
        result = CliRunner().invoke(main, ["store", "add", "s", str(tmp_path / "s"), "--catalog", str(home / "catalog.toml")])
        assert result.exit_code == 1
        assert f"{home / 'catalog.toml'} is not valid TOML" in result.output

    def test_a_store_entry_that_is_not_a_table(self, home):
        catalog = _catalog(home, stores={"main": "/x"})
        with pytest.raises(ValueError, match=r"catalog.toml: \[stores.main\] must be a table"):
            Stores.configured(catalog)

    def test_an_unknown_key_is_named(self, home):
        catalog = _catalog(home, stores={"main": {"url": "/x", "colour": 1}})
        with pytest.raises(ValueError, match=r"has 'colour'"):
            Stores.configured(catalog)

    def test_a_url_that_is_not_a_string(self, home):
        catalog = _catalog(home, stores={"main": {"url": 5}})
        with pytest.raises(ValueError, match=r"needs a url.*not a string"):
            Stores.configured(catalog)

    def test_a_duplicate_names_the_store_it_repeats(self, home, tmp_path):
        catalog = _catalog(home, stores={"teamA": {"url": str(tmp_path)}, "teamB": {"url": str(tmp_path) + "/"}})
        with pytest.raises(ValueError, match=r"'teamB' names a store already listed, as 'teamA'"):
            Stores.configured(catalog)

    def test_a_store_that_is_a_file(self, home, tmp_path):
        _catalog(home)
        (tmp_path / "afile").write_text("x", encoding="utf-8")
        result = CliRunner().invoke(main, ["store", "add", "f", str(tmp_path / "afile")])
        assert result.exit_code == 1
        assert "is a file, not a folder" in result.output


class TestTheSettingsFileIsEditedInPlace:
    def test_chartbook_config_keeps_comments(self, home, monkeypatch):
        _catalog(home)
        settings = home / "settings.toml"
        settings.write_text('# my comment\n[store]\nurl = "/somewhere"  # keep\n', encoding="utf-8")
        monkeypatch.setattr(config, "get_global_settings_path", lambda: settings)
        result = CliRunner().invoke(main, ["config"], input=f"  {home / 'catalog.toml'}  \n")
        assert result.exit_code == 0, result.output
        text = settings.read_text(encoding="utf-8")
        assert "# my comment" in text and "# keep" in text
        assert tomlfile.read(settings)["catalog"]["path"] == str((home / "catalog.toml").resolve())

    @pytest.mark.skipif(__import__("os").name == "nt", reason="a symlink needs privileges on Windows")
    def test_a_linked_settings_file_is_written_through_and_stays_private(self, home, tmp_path, monkeypatch):
        import os
        import stat

        _catalog(home)
        dotfiles = tmp_path / "dotfiles"
        dotfiles.mkdir()
        real = dotfiles / "settings.toml"
        real.write_text("# mine\n", encoding="utf-8")
        os.chmod(real, 0o600)
        link = home / "settings.toml"
        link.symlink_to(real)
        monkeypatch.setattr(config, "get_global_settings_path", lambda: link)
        config.set_default_catalog_path(home / "catalog.toml")
        assert link.is_symlink()
        assert "# mine" in real.read_text(encoding="utf-8") and "catalog" in tomlfile.read(real)
        assert stat.S_IMODE(real.stat().st_mode) == 0o600
        assert [p.name for p in dotfiles.iterdir()] == ["settings.toml"]
