"""By default a store and a catalog are one unit.

The first command that needs the catalog makes it, ``~/.chartbook/catalog.toml``,
over the store this machine uses: asked at a terminal, where Enter says yes;
made and said on stderr where nothing can ask. A catalog the settings name,
and an old one that wants ``catalog migrate``, are left as they are.
"""
import re
from pathlib import Path

import tomli
import pytest
from click.testing import CliRunner

from chartbook import _say, cli, config, snapshot
from chartbook.cli import main
from chartbook.store import FolderStore, default_store
from tests.snapshot_lines import COMPLETE, made_at, said_made_for_this_run
from tests.test_several_stores import configure, pipeline


@pytest.fixture
def stored(tmp_path):
    """A pipeline with a snapshot in the machine's (scratch) store, and no catalog yet."""
    folder = pipeline(tmp_path)
    snapshot.make(folder, default_store())
    assert not config.get_global_catalog_path().exists()
    return folder


def _made_line() -> str:
    return f"Made a catalog, {_say.near(config.get_global_catalog_path())}, of your store at {config.get_store_url()}."


def _stores_of(path) -> dict:
    return tomli.loads(path.read_text(encoding="utf-8"))["stores"]


class TestWhereNothingCanAsk:
    def test_ls_makes_the_catalog_and_says_so(self, stored):
        result = CliRunner().invoke(main, ["ls"])
        assert result.exit_code == 0, result.output
        made = config.get_global_catalog_path()
        assert made.is_file()
        assert _made_line() in result.output
        assert "acme/upstream   Test Pipeline\n" in result.output
        assert _stores_of(made) == {"default": {"url": config.get_store_url()}}
        # Once: the next command finds it and says nothing
        again = CliRunner().invoke(main, ["ls"])
        assert again.exit_code == 0, again.output
        assert "Made " not in again.output

    def test_get_docs_makes_it(self, stored):
        result = CliRunner().invoke(main, ["get-docs", "acme/upstream"])
        assert result.exit_code == 0, result.output
        assert config.get_global_catalog_path().is_file()
        assert _made_line() in result.output

    def test_catalog_open_makes_it_and_says_to_build(self, stored):
        result = CliRunner().invoke(main, ["catalog", "open"])
        assert result.exit_code == 1
        assert config.get_global_catalog_path().is_file()
        assert _made_line() in result.output
        assert "Error: The catalog's site has not been built yet.\nTo build it:\n  chartbook catalog build\n" in result.output

    def test_snapshot_makes_it_after_the_snapshot(self, tmp_path, monkeypatch):
        folder = pipeline(tmp_path)
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, ["snapshot"])
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert made_at(lines, COMPLETE) is not None  # a pipeline's first: complete
        assert lines[-3:] == [_made_line(), "To see it in your catalog:", "  chartbook catalog open"]  # the way to see it, once
        assert lines.count("  chartbook catalog open") == 1
        assert config.get_global_catalog_path().is_file()


class TestAtATerminal:
    @pytest.fixture(autouse=True)
    def _a_person(self, monkeypatch):
        monkeypatch.setattr(cli, "_can_ask", lambda: True)

    def test_enter_says_yes(self, stored):
        result = CliRunner().invoke(main, ["ls"], input="\n")
        assert result.exit_code == 0, result.output
        assert "You have no catalog yet, the site that shows your snapshots.\n" in result.output
        assert f"Make one for your store at {config.get_store_url()}? [Y/n]: " in result.output
        assert f"Made {_say.near(config.get_global_catalog_path())}." in result.output
        assert config.get_global_catalog_path().is_file()
        assert "acme/upstream   Test Pipeline\n" in result.output

    def test_the_places_in_your_home_are_said_from_it(self, stored, monkeypatch):
        """The question gave the store's whole path, two lines below one that gave it from ``~``."""
        own = Path("~/.chartbook/store").expanduser()
        monkeypatch.setenv("CHARTBOOK_STORE", str(own))
        snapshot.make(stored, default_store())
        result = CliRunner().invoke(main, ["ls"], input="\n")
        assert f"Make one for your store at {Path('~/.chartbook/store')}? [Y/n]: " in result.output
        assert f"Made {Path('~/.chartbook/catalog.toml')}." in result.output

    def test_nor_do_they_lose_it_in_the_home_folder_itself(self, stored, monkeypatch):
        """A new terminal opens there, and `~/.chartbook/store` read `.chartbook/store`."""
        monkeypatch.setenv("CHARTBOOK_STORE", str(Path("~/.chartbook/store").expanduser()))
        snapshot.make(stored, default_store())
        monkeypatch.chdir(Path.home())
        result = CliRunner().invoke(main, ["ls"], input="\n")
        assert f"Make one for your store at {Path('~/.chartbook/store')}? [Y/n]: " in result.output
        assert f"Made {Path('~/.chartbook/catalog.toml')}." in result.output
        lab = Path("~/Dropbox/lab-store")
        refused = CliRunner().invoke(main, ["store", "add", "lab", "~/Dropbox/lab-store"])
        assert f"Error: There is no folder {lab}." in refused.output

    def test_a_store_is_added_with_no_question(self, tmp_path, monkeypatch):
        """Whoever has only a co-author's folder was asked to make a catalog "for your store", and has none."""
        lab = tmp_path / "lab"
        lab.mkdir()
        result = CliRunner().invoke(main, ["store", "add", "lab", str(lab), "--read-only"])
        assert result.exit_code == 0 and "[Y/n]" not in result.output, result.output
        assert result.output.splitlines() == [
            _made_line(), "Added lab, read-only.", "lab has no snapshots yet. If it is shared, its sync may not be done.",
            f"Your snapshots go to default, at {config.get_store_url()}.",
            "CHARTBOOK_STORE is set, so commands here use that store alone, and not the catalog's: unset it to use this one.",
        ]
        monkeypatch.delenv("CHARTBOOK_STORE")
        listed = CliRunner().invoke(main, ["ls"])
        assert listed.output.splitlines() == [
            "The catalog has no pipelines yet.", "lab has no snapshots yet. If it is shared, its sync may not be done.",
            "To put one in the catalog, in the pipeline's folder:", "  chartbook snapshot",
        ]

    @pytest.mark.parametrize("args", [["ls"], ["ls", "pipelines"], ["ls", "charts"], ["ls", "stores"], ["ls", "versions"]], ids=" ".join)
    def test_a_list_on_a_computer_with_nothing_yet_asks_nothing(self, args, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = CliRunner().invoke(main, args)
        assert result.exit_code == 0 and result.output.splitlines() == [
            "There is nothing to list yet. A project is listed once it has a snapshot.",
            "To make one, in the project's folder:", "  chartbook snapshot",
            "To list what somebody shares with you, add their folder:", "  chartbook store add NAME FOLDER",
        ]
        assert not config.get_global_catalog_path().exists()

    def test_nor_does_one_in_a_project_that_has_no_snapshot(self, tmp_path, monkeypatch):
        folder = pipeline(tmp_path)
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, ["ls", "dataframes"])
        assert result.exit_code == 0 and "[Y/n]" not in result.output and "this folder" in result.output, result.output

    def test_no_stops_a_command_that_needs_one(self, stored):
        result = CliRunner().invoke(main, ["ls"], input="n\n")
        assert result.exit_code == 1
        assert not config.get_global_catalog_path().exists()
        assert "Run `chartbook catalog init` to make one, or `chartbook config` to point at one you have." in result.output

    def test_after_a_first_snapshot_how_to_see_it_comes_last(self, tmp_path, monkeypatch):
        """The way to see it was said first, and the question after it said that there was no catalog."""
        folder = pipeline(tmp_path)
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, ["snapshot"], input="\n")
        assert result.exit_code == 0, result.output
        asked, after = result.output.split("? [Y/n]: ")
        assert asked.endswith(f"You have no catalog yet, the site that shows your snapshots.\nMake one for your store at {config.get_store_url()}")
        assert "chartbook catalog open" not in asked
        assert after.split("\n", 1)[1] == f"Made {_say.near(config.get_global_catalog_path())}.\nTo see it in your catalog:\n  chartbook catalog open\n"

    def test_no_after_a_snapshot_is_not_an_error(self, tmp_path, monkeypatch):
        folder = pipeline(tmp_path)
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, ["snapshot"], input="n\n")
        assert result.exit_code == 0, result.output
        assert "You have no catalog yet, the site that shows your snapshots.\n" in result.output
        assert "chartbook catalog open" not in result.output  # there is none to open
        assert result.output.endswith("? [Y/n]: n\nTo make one later:\n  chartbook catalog init\n")
        assert not config.get_global_catalog_path().exists()
        # Nor is the end of input, or Ctrl-C there
        result = CliRunner().invoke(main, ["snapshot"], input="")
        assert result.exit_code == 0, result.output
        assert result.output.endswith("? [Y/n]: \nTo make one later:\n  chartbook catalog init\n")
        assert not config.get_global_catalog_path().exists()


class TestLeftAlone:
    def test_catalog_init_asks_nothing(self, tmp_path):
        result = CliRunner().invoke(main, ["catalog", "init"])
        assert result.exit_code == 0, result.output
        made = config.get_global_catalog_path()
        assert result.output.splitlines() == [
            _made_line(),
            "To build its site:",
            "  chartbook catalog build",
        ]
        assert tomli.loads(made.read_text(encoding="utf-8"))["project"]["name"] == "My Catalog"
        again = CliRunner().invoke(main, ["catalog", "init"])
        assert again.exit_code == 0 and again.output.startswith("There is a catalog already: ")
        made.unlink()
        titled = CliRunner().invoke(main, ["catalog", "init", "--title", "Team"])
        assert titled.exit_code == 0, titled.output
        assert tomli.loads(made.read_text(encoding="utf-8"))["project"]["name"] == "Team"

    def test_a_catalog_the_settings_name_is_used(self, tmp_path, monkeypatch):
        folder = pipeline(tmp_path)
        store = tmp_path / "elsewhere"
        snapshot.make(folder, FolderStore(store))
        named = configure(tmp_path, monkeypatch, {"mine": {"url": str(store)}})
        result = CliRunner().invoke(main, ["ls"])
        assert result.exit_code == 0, result.output
        assert "Made " not in result.output
        assert "acme/upstream   Test Pipeline\n" in result.output
        assert named.is_file()

    def test_an_old_catalog_is_not_written_over(self, stored):
        old = config.get_global_config_dir() / "chartbook.toml"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text('[project]\nname = "Old"\n', encoding="utf-8")
        result = CliRunner().invoke(main, ["ls"])
        assert result.exit_code != 0
        assert "chartbook catalog migrate" in result.output
        assert not config.get_global_catalog_path().exists()

    def test_the_library_makes_it_once_and_says_so(self, stored, capsys):
        from chartbook import data

        frame = data.load(pipeline="acme/upstream", dataframe="dataframe_0")
        assert frame is not None
        assert config.get_global_catalog_path().is_file()
        assert capsys.readouterr().err.strip() == _made_line()


class TestWhatTheReviewFound:
    def test_catalog_init_refuses_beside_an_old_catalog(self, tmp_path):
        old = config.get_global_config_dir() / "chartbook.toml"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text('[project]\ntype = "catalog"\nname = "Old"\n', encoding="utf-8")
        result = CliRunner().invoke(main, ["catalog", "init"])
        assert result.exit_code != 0
        assert "chartbook catalog migrate" in result.output
        assert not config.get_global_catalog_path().exists()

    def test_a_snapshot_beside_an_old_catalog_is_still_made(self, tmp_path, monkeypatch):
        """CHARTBOOK_STORE names the store, so the snapshot never reads the catalog; the old one is a note, not a failure."""
        folder = pipeline(tmp_path)
        old = config.get_global_config_dir() / "chartbook.toml"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text('[project]\ntype = "catalog"\nname = "Old"\n', encoding="utf-8")
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, ["snapshot"])
        assert result.exit_code == 0, result.output
        assert said_made_for_this_run(result.output, COMPLETE)  # a pipeline's first: complete
        assert "Note: no catalog to show it in:" in result.output and "chartbook catalog migrate" in result.output
        assert not config.get_global_catalog_path().exists()

    def test_an_error_hint_makes_no_catalog(self, tmp_path):
        """A read of an undeclared pipeline asks the catalog where it is, to say so: the catalog that is there, never one made for it."""
        from chartbook import data
        from chartbook.errors import DependencyNotDeclaredError

        folder = pipeline(tmp_path)
        with pytest.raises(DependencyNotDeclaredError):
            data.load("acme/other:thing", project_dir=folder)
        assert not config.get_global_catalog_path().exists()

    def test_store_add_makes_it_first_so_the_machines_store_is_listed_first(self, stored, tmp_path):
        from chartbook.store import FolderStore

        other = FolderStore(tmp_path / "other")
        other._check_layout(create=True)
        result = CliRunner().invoke(main, ["store", "add", "team", str(other.root)])
        assert result.exit_code == 0, result.output
        assert list(_stores_of(config.get_global_catalog_path())) == ["default", "team"]

    def test_ls_stores_makes_it(self, stored):
        result = CliRunner().invoke(main, ["ls", "stores"])
        assert result.exit_code == 0, result.output
        assert _made_line() in result.output
        assert re.search(r"^default +" + re.escape(_say.near(config.get_store_url())) + "$", result.output, re.M), result.output

    def test_two_at_once_make_one(self, stored):
        made = config.get_global_catalog_path()
        first = config.create_global_catalog(title="First")
        with pytest.raises(FileExistsError):
            config.create_global_catalog(title="Second")
        assert first == made and tomli.loads(made.read_text(encoding="utf-8"))["project"]["name"] == "First"
        assert config.make_default_catalog() == (made, False)


class TestSomethingElseInItsPlace:
    """A folder, or a link that leads to no file, where the catalog belongs is no "no catalog".

    Each command took it for a machine with no catalog and answered from the store of the settings alone, exit 0:
    ``ls stores`` listed one store of three, ``store gc --dry-run`` kept and counted that one's snapshots, and
    ``lineage --json`` said a pin was missing that the catalog's other store holds.
    """

    @pytest.fixture(params=["a folder", "a link to itself", "a link to nothing"])
    def broken(self, request, stored, tmp_path, monkeypatch):
        from tests.fixtures import symlinks_work

        monkeypatch.delenv(config.STORE_ENV_VAR, raising=False)  # which names the one store, whatever the catalog lists
        path = config.get_global_catalog_path()
        if request.param == "a folder":
            path.mkdir(parents=True)
            return path, "is a folder, and a file belongs there"
        if not symlinks_work():
            pytest.skip("this user may not make a symlink here (Windows without Developer Mode)")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(path.name if request.param == "a link to itself" else tmp_path / "away" / "catalog.toml")
        return path, "is a link to"

    def test_the_lookup_says_what_is_there(self, broken):
        path, what = broken
        with pytest.raises(ValueError) as said:
            config.get_default_catalog_path()
        assert str(path) in str(said.value) and what in str(said.value)

    @pytest.mark.parametrize("line", ["ls stores", "ls versions", "store gc --dry-run", "store info", "lineage", "audit"])
    def test_a_command_stops_and_names_it(self, broken, stored, line, monkeypatch):
        monkeypatch.chdir(stored)
        result = CliRunner().invoke(main, line.split())
        assert result.exit_code == (2 if line == "lineage" else 1), result.output  # 2 is `lineage` for "could not be walked"
        assert "catalog.toml" in result.output and broken[1] in " ".join(result.output.split()), result.output

    @pytest.mark.parametrize("line", ["ls stores --json", "lineage --json", "audit --json", "store info --json"])
    def test_in_json_too(self, broken, stored, line, monkeypatch):
        import json

        monkeypatch.chdir(stored)
        result = CliRunner().invoke(main, line.split())
        said = json.loads(result.stdout)
        assert result.exit_code == (2 if line.startswith("lineage") else 1) and said["ok"] is False and said["error"]["code"], result.output
        assert "catalog.toml" in said["error"]["message"] and broken[1] in said["error"]["message"]

    def test_a_catalog_that_is_named_and_is_a_folder_of_one_is_read(self, stored, tmp_path):
        """``[catalog] path`` may name the catalog's folder: that is no folder in a file's place."""
        (tmp_path / "shared").mkdir()
        (tmp_path / "shared" / "catalog.toml").write_text("", encoding="utf-8")
        config.write_global_settings({"catalog": {"path": str(tmp_path / "shared")}})
        assert config.get_default_catalog_path() == tmp_path / "shared" / "catalog.toml"

    def test_a_catalog_that_is_named_and_is_a_link_to_itself_is_said(self, stored, tmp_path):
        from tests.fixtures import symlinks_work

        if not symlinks_work():
            pytest.skip("this user may not make a symlink here (Windows without Developer Mode)")
        (tmp_path / "catalog.toml").symlink_to("catalog.toml")
        config.write_global_settings({"catalog": {"path": str(tmp_path / "catalog.toml")}})
        with pytest.raises(ValueError, match="is a link to catalog.toml, which is no file"):
            config.get_default_catalog_path()
        result = CliRunner().invoke(main, ["ls", "stores"])
        assert result.exit_code == 1 and "is a link to" in result.output, result.output
