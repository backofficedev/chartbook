"""Regression tests for the nineteenth pre-release 0.6.0 audit: `chartbook restore`, and what a store of 0.5 is told."""

from __future__ import annotations

import builtins
import subprocess
from pathlib import Path

import pytest
import tomli_w

from chartbook import hashing, replacing, run, snapshot
from chartbook.store import FolderStore

SHARDS = {f"shard-{number}.bin": f"shard {number} ".encode() * 40 for number in range(4)}
PARTS = {"year=2020/a.parquet": b"twenty " * 30, "year=2021/a.parquet": b"twenty-one " * 30, "year=2021/b.parquet": b"more " * 30}
EMBEDDINGS = b"embeddings " * 400

KEPT = {
    "project": {"id": "acme/costly"},
    "files": {
        "embeddings": {"path": "./_data/embeddings.bin", "docs": "d", "keep": True},
        "shards": {"path": "./_data/shards", "docs": "d", "keep": True},
    },
    "dataframes": {"parts": {"path": "./_data/parts/**/*.parquet", "docs": "d", "keep": True}},
}


def _git(directory: Path, *arguments: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *arguments],
        cwd=directory, capture_output=True, text=True, check=True, encoding="utf-8", errors="replace",
    )
    return done.stdout.strip()


def _build(directory: Path) -> None:
    data = directory / "_data"
    (data / "shards").mkdir(parents=True, exist_ok=True)
    (data / "embeddings.bin").write_bytes(EMBEDDINGS)
    for name, content in SHARDS.items():
        (data / "shards" / name).write_bytes(content)
    for name, content in PARTS.items():
        (data / "parts" / name).parent.mkdir(parents=True, exist_ok=True)
        (data / "parts" / name).write_bytes(content)


def _files_under(folder: Path) -> dict:
    return {file.relative_to(folder).as_posix(): file.read_bytes() for file in sorted(folder.rglob("*")) if file.is_file()}


def _arriving_left(directory: Path) -> list:
    """Everything under a name a copy has until it is whole, anywhere in a pipeline's folder."""
    return sorted(path.relative_to(directory).as_posix() for path in directory.rglob(f"._*{snapshot.ARRIVING_SUFFIX}"))


@pytest.fixture
def store(tmp_path):
    return FolderStore(tmp_path.resolve() / "store")


@pytest.fixture
def clone(tmp_path, store):
    """A pipeline with a kept file, a kept folder and a kept glob, snapshotted, and then as a fresh clone has it: with none of them on disk."""
    import shutil

    directory = tmp_path.resolve() / "costly"
    directory.mkdir()
    (directory / "chartbook.toml").write_text(tomli_w.dumps(KEPT), encoding="utf-8", newline="\n")
    (directory / ".gitignore").write_text("/_data\n", encoding="utf-8", newline="\n")
    _git(directory, "init", "--quiet", "-b", "main")
    _git(directory, "add", "-A")
    _git(directory, "commit", "--quiet", "-m", "Work")
    _build(directory)
    assert snapshot.make(directory, store=store).snapshot is not None
    shutil.rmtree(directory / "_data")
    return directory


def _interrupted_at(monkeypatch, number: int, error=KeyboardInterrupt):
    """Have the *number*-th file a copy writes stop part way, as Ctrl-C stops it: two bytes are written, and *error* is raised."""
    real_open = builtins.open
    opened = [0]

    class Stopping:
        def __init__(self, path):
            self._file = real_open(path, "xb")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._file.close()

        def write(self, data):
            self._file.write(data[:2])
            self._file.flush()
            raise error()

    def opening(path, mode="r", *args, **kwargs):
        if mode == "xb":
            opened[0] += 1
            if opened[0] == number:
                return Stopping(path)
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", opening)


def _killed(monkeypatch) -> None:
    """Nothing is cleaned up after the interruption, as after a kill or a power cut: what was being written stays as it is."""
    monkeypatch.setattr(snapshot, "_clear_arriving", lambda path: None)
    monkeypatch.setattr(snapshot, "_take_back", lambda *args, **kwargs: None)


class TestAudit23RestoreLeavesNoPartOfAnAsset:
    """`chartbook restore` cut short left part of a kept asset at its declared path, and every later command took it for the asset."""

    def test_a_file_interrupted_is_not_at_its_path_and_the_next_restore_puts_it_back_whole(self, clone, store, monkeypatch):
        _interrupted_at(monkeypatch, 1)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["file/embeddings"], store=store)
        monkeypatch.undo()
        assert not (clone / "_data" / "embeddings.bin").exists()
        assert _arriving_left(clone) == [] and not (clone / "_data").exists()  # what it began is gone, the folder it made too
        assert "file/embeddings" in [name for name, _, _ in run.kept_missing(clone, store)]
        again = snapshot.restore(clone, ["file/embeddings"], store=store)
        assert [name for name, *_ in again.put_back] == ["file/embeddings"]
        assert (clone / "_data" / "embeddings.bin").read_bytes() == EMBEDDINGS

    def test_a_file_whose_restore_was_killed_is_not_taken_for_the_file(self, clone, store, monkeypatch):
        _interrupted_at(monkeypatch, 1)
        _killed(monkeypatch)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["file/embeddings"], store=store)
        monkeypatch.undo()
        left = clone / "_data" / f"._embeddings.bin{snapshot.ARRIVING_SUFFIX}"
        assert left.read_bytes() == EMBEDDINGS[:2] and not (clone / "_data" / "embeddings.bin").exists()
        assert hashing.find_files(clone / "_data" / "embeddings.bin") is None
        assert "file/embeddings" in [name for name, _, _ in run.kept_missing(clone, store)]
        again = snapshot.restore(clone, store=store)  # every kept asset that is not on disk
        assert "file/embeddings" in [name for name, *_ in again.put_back]
        assert (clone / "_data" / "embeddings.bin").read_bytes() == EMBEDDINGS and _arriving_left(clone) == []

    @pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit, OSError])
    def test_a_folder_interrupted_between_its_files_is_not_there_at_all(self, clone, store, monkeypatch, error):
        _interrupted_at(monkeypatch, 3, error)
        if error is OSError:
            said = snapshot.restore(clone, ["file/shards"], store=store)
            assert said.put_back == [] and said.left[0][0] == "file/shards"
        else:
            with pytest.raises(error):
                snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        assert not (clone / "_data" / "shards").exists() and _arriving_left(clone) == []
        assert "file/shards" in [name for name, _, _ in run.kept_missing(clone, store)]
        snapshot.restore(clone, ["file/shards"], store=store)
        assert _files_under(clone / "_data" / "shards") == SHARDS

    def test_a_folder_whose_restore_was_killed_is_not_taken_for_the_folder(self, clone, store, monkeypatch):
        _interrupted_at(monkeypatch, 3)
        _killed(monkeypatch)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        staging = clone / "_data" / f"._shards{snapshot.ARRIVING_SUFFIX}"
        assert staging.is_dir() and not (clone / "_data" / "shards").exists()
        assert "file/shards" in [name for name, _, _ in run.kept_missing(clone, store)]
        again = snapshot.restore(clone, store=store)
        assert {"file/embeddings", "file/shards", "parts"} == {name for name, *_ in again.put_back}
        assert _files_under(clone / "_data" / "shards") == SHARDS and _arriving_left(clone) == []

    def test_a_glob_into_a_folder_that_holds_other_files_arrives_whole_or_not_at_all(self, clone, store, monkeypatch):
        """The folder is there, with a file of someone's in it: nothing of it is written over, and no part of the asset stays."""
        parts = clone / "_data" / "parts"
        (parts / "year=2021").mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        _interrupted_at(monkeypatch, 3)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert _files_under(parts) == {"notes.txt": b"mine"} and _arriving_left(clone) == []
        assert (parts / "year=2021").is_dir() and not (parts / "year=2020").exists()  # only the folders it made are gone
        snapshot.restore(clone, ["parts"], store=store)
        assert _files_under(parts) == {**PARTS, "notes.txt": b"mine"}

    def test_interrupted_as_its_files_are_put_in_place_none_stays(self, clone, store, monkeypatch):
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        real, calls = replacing.replace_when_free, [0]

        def stopping(source, target):
            calls[0] += 1
            if calls[0] == 2:
                raise KeyboardInterrupt()
            return real(source, target)

        monkeypatch.setattr(replacing, "replace_when_free", stopping)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert calls[0] == 2 and _files_under(parts) == {"notes.txt": b"mine"} and _arriving_left(clone) == []

    def test_killed_while_copying_into_a_folder_that_is_there_leaves_only_what_no_asset_counts(self, clone, store, monkeypatch):
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        _interrupted_at(monkeypatch, 3)
        _killed(monkeypatch)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert len(_arriving_left(clone)) == 3
        assert hashing.find_files(clone / "_data" / "parts" / "**" / "*.parquet") is None
        assert [file.name for file in hashing.directory_files(parts)] == ["notes.txt"]
        assert "parts" in [name for name, _, _ in run.kept_missing(clone, store)]
        snapshot.restore(clone, ["parts"], store=store)
        assert _files_under(parts) == {**PARTS, "notes.txt": b"mine"}

    def test_an_empty_folder_at_the_path_takes_the_whole_one(self, clone, store):
        (clone / "_data" / "shards").mkdir(parents=True)
        said = snapshot.restore(clone, ["file/shards"], store=store)
        assert [name for name, *_ in said.put_back] == ["file/shards"]
        assert _files_under(clone / "_data" / "shards") == SHARDS and _arriving_left(clone) == []

    def test_nothing_is_written_over_and_a_leftover_of_an_asset_that_is_there_goes(self, clone, store):
        data = clone / "_data"
        data.mkdir()
        (data / "embeddings.bin").write_bytes(b"my own work")
        (data / f"._embeddings.bin{snapshot.ARRIVING_SUFFIX}").write_bytes(b"part of a restore that was killed")
        said = snapshot.restore(clone, ["file/embeddings"], store=store)
        assert said.put_back == [] and "nothing is written over" in said.left[0][1]
        assert (data / "embeddings.bin").read_bytes() == b"my own work" and _arriving_left(clone) == []

    def test_restored_whole_it_is_what_the_snapshot_holds(self, clone, store):
        said = snapshot.restore(clone, store=store)
        assert {name for name, *_ in said.put_back} == {"file/embeddings", "file/shards", "parts"}
        data = clone / "_data"
        assert (data / "embeddings.bin").read_bytes() == EMBEDDINGS
        assert _files_under(data / "shards") == SHARDS and _files_under(data / "parts") == PARTS
        assert _arriving_left(clone) == [] and run.kept_missing(clone, store) == []


def _store_of_0_5(root: Path) -> Path:
    """A folder store with the layout of ChartBook 0.5 and nothing in it."""
    import json

    (root / "pipelines").mkdir(parents=True)
    (root / "roots").mkdir()
    (root / "store.json").write_text(json.dumps({"schema": "chartbook/store/v2"}) + "\n", encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def catalog_of(tmp_path, monkeypatch):
    """A machine whose catalog names the stores given, each a folder under the test's own, and no ``CHARTBOOK_STORE``; ``old`` and ``older`` are stores of 0.5."""
    from chartbook import backends, config

    work = tmp_path.resolve()

    def made(*names: str, read_only: tuple = ()) -> dict:
        monkeypatch.delenv(config.STORE_ENV_VAR, raising=False)
        home = work / "home"
        home.mkdir(exist_ok=True)
        monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
        monkeypatch.setattr(backends, "get_global_config_dir", lambda: home)
        monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
        stores = {}
        for name in names:
            root = work / f"store-{name}"
            if not root.exists():
                _store_of_0_5(root) if name.startswith("old") else root.mkdir()
            stores[name] = {"url": str(root), **({"read_only": True} if name in read_only else {})}
        (home / "catalog.toml").write_text(tomli_w.dumps({"project": {"name": "Catalog"}, "stores": stores}), encoding="utf-8", newline="\n")
        return {name: Path(spec["url"]) for name, spec in stores.items()}

    return made


class TestAudit23TheMigrateCommandNamesItsStore:
    """In a catalog of several stores `chartbook store migrate` says only to select one, and every message that sent a user to it printed it bare."""

    def test_a_store_of_0_5_among_several_is_told_the_command_with_its_name(self, catalog_of):
        from chartbook.multi_store import Stores
        from chartbook.store import EarlierLayoutError

        catalog_of("mine", "old")
        with pytest.raises(EarlierLayoutError) as refused:
            Stores.configured().named("old").store.check_writable()
        assert "`chartbook store migrate --store old` moves it to this version's" in str(refused.value)

    def test_the_only_store_of_a_catalog_and_the_one_the_environment_names_keep_the_bare_command(self, catalog_of, monkeypatch):
        from chartbook import config
        from chartbook.multi_store import Stores
        from chartbook.store import EarlierLayoutError, default_store, migrate_command

        roots = catalog_of("old")
        (entry,) = Stores.configured().entries
        assert entry.store.catalog_name is None and migrate_command(entry.store) == "chartbook store migrate"
        with pytest.raises(EarlierLayoutError) as refused:
            entry.store.check_writable()
        assert "`chartbook store migrate` moves it" in str(refused.value)
        catalog_of("mine", "old")
        monkeypatch.setenv(config.STORE_ENV_VAR, str(roots["old"]))
        with pytest.raises(EarlierLayoutError) as refused:
            default_store().check_writable()
        assert "`chartbook store migrate` moves it" in str(refused.value)

    def test_a_move_cut_short_and_a_folder_of_two_layouts_name_it_too(self, catalog_of):
        import json

        from chartbook import migrate_0_5
        from chartbook.multi_store import Stores
        from chartbook.store import StoreError

        roots = catalog_of("mine", "old", "older")
        # A move of `old` that was cut short: its journal is there
        (roots["old"] / "_chartbook").mkdir()
        (roots["old"] / migrate_0_5.JOURNAL).write_text(
            json.dumps({"schema": migrate_0_5.JOURNAL_SCHEMA, "machine": "another-machine"}) + "\n", encoding="utf-8", newline="\n"
        )
        with pytest.raises(StoreError) as cut_short:
            list(Stores.configured().named("old").store.records())
        assert "Run `chartbook store migrate --store old` again on the machine another-machine and let it finish" in str(cut_short.value)
        with pytest.raises(migrate_0_5.MoveError) as elsewhere:
            migrate_0_5.run(roots["old"], command="chartbook store migrate --store old")
        assert "(run `chartbook store migrate --store old` again on that machine)" in str(elsewhere.value)
        # `older` says this version's layout, and has at its top what 0.5 keeps there
        (roots["older"] / "store.json").write_text(json.dumps({"schema": "chartbook/store/v3"}) + "\n", encoding="utf-8", newline="\n")
        with pytest.raises(StoreError) as both:
            list(Stores.configured().named("older").store.records())
        assert "Then run `chartbook store migrate --store older`, which moves it in." in str(both.value)

    def test_the_bare_command_says_which_stores_to_move_and_how(self, catalog_of):
        from click.testing import CliRunner

        from chartbook.cli import main

        roots = catalog_of("mine", "old", "older", read_only=("older",))
        said = CliRunner().invoke(main, ["store", "migrate"])
        assert said.exit_code == 1, said.output
        assert "Select a store with --store NAME" not in said.output
        assert "The catalog names 3 stores (mine, old, older), and a store is moved one at a time, by its name." in said.output
        assert f"  old  {roots['old']}\n      chartbook store migrate --store old\n" in said.output
        assert f"  older  {roots['older']}\n      read-only in this catalog" in said.output
        assert "chartbook store migrate --store older" not in said.output and "--store mine" not in said.output
        assert (roots["old"] / "pipelines").is_dir()  # nothing was moved
        # The command it printed moves that store, and says its own name where it is to be run again
        moved = CliRunner().invoke(main, ["store", "migrate", "--store", "old", "--yes"])
        assert moved.exit_code == 0 and "has this version's layout" in moved.output, moved.output
        assert not (roots["old"] / "pipelines").exists()

    def test_the_bare_command_with_nothing_to_move_says_so_and_exits_0(self, catalog_of):
        from click.testing import CliRunner

        from chartbook.cli import main

        catalog_of("mine", "yours")
        said = CliRunner().invoke(main, ["store", "migrate"])
        assert said.exit_code == 0, said.output
        assert "The catalog names 2 stores (mine, yours), and none of them has anything to move" in said.output

    def test_the_command_itself_says_its_name_where_it_is_to_be_run_again(self, catalog_of):
        from click.testing import CliRunner

        from chartbook import migrate_0_5
        from chartbook.cli import main

        roots = catalog_of("mine", "old")
        (roots["old"] / "_chartbook").mkdir()
        (roots["old"] / migrate_0_5.JOURNAL).write_text("not a journal\n", encoding="utf-8", newline="\n")
        said = CliRunner().invoke(main, ["store", "migrate", "--store", "old", "--yes"])
        assert said.exit_code == 1 and "remove that file and run `chartbook store migrate --store old` again" in said.output, said.output


@pytest.fixture
def unbuilt(tmp_path):
    """A pipeline whose files are there and committed, and that `chartbook run` has not built here: as every pipeline is on the day ChartBook is upgraded."""
    directory = tmp_path.resolve() / "rates"
    (directory / "_data").mkdir(parents=True)
    table = {
        "project": {"id": "acme/rates"}, "files": {"raw": {"path": "./_data/raw.txt", "docs": "d"}},
        "scripts": {"build": "echo built"},
    }
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    (directory / ".gitignore").write_text("/_data\n", encoding="utf-8", newline="\n")
    (directory / "_data" / "raw.txt").write_bytes(b"raw")
    _git(directory, "init", "--quiet", "-b", "main")
    _git(directory, "add", "-A")
    _git(directory, "commit", "--quiet", "-m", "Work")
    return directory


NOT_BUILT = "has not been built by `chartbook run` here"


class TestAudit23SnapshotAsksTheStoreFirst:
    """`chartbook snapshot` told a person to build, and only once that was done that its store takes no snapshot."""

    def test_a_store_of_0_5_is_said_before_the_build_is_asked_for(self, unbuilt, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook import config
        from chartbook.cli import main

        monkeypatch.setenv(config.STORE_ENV_VAR, str(_store_of_0_5(tmp_path.resolve() / "old")))
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1, said.output
        assert "has the layout of ChartBook 0.5, which this ChartBook reads and does not write. `chartbook store migrate` moves it" in said.output
        assert NOT_BUILT not in said.output

    def test_among_several_stores_it_names_the_one_and_its_command(self, unbuilt, catalog_of):
        from click.testing import CliRunner

        from chartbook.cli import main

        catalog_of("old", "mine")  # the first store is where a pipeline the catalog sends nowhere is written
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1 and "`chartbook store migrate --store old` moves it" in said.output, said.output
        assert NOT_BUILT not in said.output
        # Sent to the other store by name, there is nothing of the store's to say: the build is what is asked for
        other = CliRunner().invoke(main, ["snapshot", "--store", "mine", "--project-dir", str(unbuilt)])
        assert other.exit_code == 1 and NOT_BUILT in other.output and "ChartBook 0.5" not in other.output, other.output

    def test_a_store_that_may_only_be_read_is_said_first_too(self, unbuilt, catalog_of):
        from click.testing import CliRunner

        from chartbook.cli import main

        catalog_of("class", "mine", read_only=("class",))
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1 and "Store 'class' is read-only" in said.output, said.output
        assert "chartbook snapshot --store mine" in said.output  # the way out it had, said where it is needed
        assert NOT_BUILT not in said.output

    def test_a_store_that_takes_one_still_asks_for_the_build(self, unbuilt, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook import config
        from chartbook.cli import main

        monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path.resolve() / "store"))
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1 and NOT_BUILT in said.output, said.output
        taken = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(unbuilt)])
        assert taken.exit_code == 0 and "Snapshot made" in taken.output, taken.output
