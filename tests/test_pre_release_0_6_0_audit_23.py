"""Regression tests for the nineteenth pre-release 0.6.0 audit: `chartbook restore`, and what a store of 0.5 is told."""

from __future__ import annotations

import builtins
import os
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
    """Everything under a name a restore gives what it is still writing, anywhere in a pipeline's folder."""
    return sorted(path.relative_to(directory).as_posix() for path in directory.rglob(".*") if hashing.is_arriving(path.name))


def _a_process_that_is_gone() -> int:
    """The number of a process of this machine that has ended."""
    import sys

    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    return done.pid


def _as_left_by_the_dead(directory: Path) -> list:
    """Give what a restore left in a pipeline's folder the names a process that is gone would have left it under; the new paths."""
    renamed = []
    for relative in _arriving_left(directory):
        path = directory / relative
        if hashing.under_arriving(path.parent, directory):
            continue  # inside a staging folder that is itself renamed
        gone = path.with_name(snapshot._arriving_name(process=_a_process_that_is_gone()))
        path.rename(gone)
        renamed.append(gone)
    return renamed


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
    """Nothing is cleaned up after the interruption, as after a kill or a power cut: what was being written stays as it is.

    What stays is under this test's own process's number, which is
    running: :func:`_as_left_by_the_dead` renames it as a process that
    has ended would have left it.
    """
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
        (left,) = _as_left_by_the_dead(clone)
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
        (staging,) = _as_left_by_the_dead(clone)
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

    def test_interrupted_as_its_files_are_put_in_place_they_all_arrive_and_it_is_passed_on(self, clone, store, monkeypatch):
        """That last step takes no time: an interruption then is held until every file is in place, so the asset is whole, and raised after."""
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        real, calls = snapshot._put_in_place, [0]

        def stopping(temporary, target):
            calls[0] += 1
            if calls[0] == 2:
                raise KeyboardInterrupt()
            return real(temporary, target)

        monkeypatch.setattr(snapshot, "_put_in_place", stopping)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert _files_under(parts) == {**PARTS, "notes.txt": b"mine"} and _arriving_left(clone) == []

    def test_interrupted_twice_as_its_files_are_put_in_place_none_stays(self, clone, store, monkeypatch):
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        real, calls = snapshot._put_in_place, [0]

        def stopping(temporary, target):
            calls[0] += 1
            if calls[0] in (2, 3):
                raise KeyboardInterrupt()
            return real(temporary, target)

        monkeypatch.setattr(snapshot, "_put_in_place", stopping)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert _files_under(parts) == {"notes.txt": b"mine"} and _arriving_left(clone) == []

    def test_killed_while_copying_into_a_folder_that_is_there_leaves_only_what_no_asset_counts(self, clone, store, monkeypatch):
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        _interrupted_at(monkeypatch, 3)
        _killed(monkeypatch)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert len(_as_left_by_the_dead(clone)) == 3
        assert hashing.find_files(clone / "_data" / "parts" / "**" / "*.parquet") is None
        assert [file.name for file in hashing.directory_files(parts)] == ["notes.txt"]
        assert "parts" in [name for name, _, _ in run.kept_missing(clone, store)]
        snapshot.restore(clone, ["parts"], store=store)
        assert _files_under(parts) == {**PARTS, "notes.txt": b"mine"}

    def test_an_empty_folder_at_the_path_is_restored_into(self, clone, store):
        (clone / "_data" / "shards").mkdir(parents=True)
        said = snapshot.restore(clone, ["file/shards"], store=store)
        assert [name for name, *_ in said.put_back] == ["file/shards"]
        assert _files_under(clone / "_data" / "shards") == SHARDS and _arriving_left(clone) == []

    def test_nothing_is_written_over_and_a_leftover_of_an_asset_that_is_there_goes(self, clone, store):
        data = clone / "_data"
        data.mkdir()
        (data / "embeddings.bin").write_bytes(b"my own work")
        (data / snapshot._arriving_name(process=_a_process_that_is_gone())).write_bytes(b"part of a restore that was killed")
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
        assert ":\n  chartbook store migrate --store old" in str(refused.value)

    def test_the_only_store_of_a_catalog_and_the_one_the_environment_names_keep_the_bare_command(self, catalog_of, monkeypatch):
        from chartbook import config
        from chartbook.multi_store import Stores
        from chartbook.store import EarlierLayoutError, default_store, migrate_command

        roots = catalog_of("old")
        (entry,) = Stores.configured().entries
        assert entry.store.catalog_name is None and migrate_command(entry.store) == "chartbook store migrate"
        with pytest.raises(EarlierLayoutError) as refused:
            entry.store.check_writable()
        assert str(refused.value).endswith(":\n  chartbook store migrate")
        catalog_of("mine", "old")
        monkeypatch.setenv(config.STORE_ENV_VAR, str(roots["old"]))
        with pytest.raises(EarlierLayoutError) as refused:
            default_store().check_writable()
        assert str(refused.value).endswith(":\n  chartbook store migrate")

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
        assert "Say which" not in said.output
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
        assert "has the layout of ChartBook 0.5, which this ChartBook reads and does not write.\nTo move it to this version's" in said.output
        assert NOT_BUILT not in said.output

    def test_among_several_stores_it_names_the_one_and_its_command(self, unbuilt, catalog_of):
        from click.testing import CliRunner

        from chartbook.cli import main

        catalog_of("old", "mine")  # the first store is where a pipeline the catalog sends nowhere is written
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1 and ":\n  chartbook store migrate --store old" in said.output, said.output
        assert NOT_BUILT not in said.output
        # Sent to the other store by name, there is nothing of the store's to say: the build is what is asked for
        other = CliRunner().invoke(main, ["snapshot", "--store", "mine", "--project-dir", str(unbuilt)])
        assert other.exit_code == 1 and NOT_BUILT in other.output and "ChartBook 0.5" not in other.output, other.output

    def test_a_store_that_may_only_be_read_is_said_first_too(self, unbuilt, catalog_of):
        from click.testing import CliRunner

        from chartbook.cli import main

        catalog_of("class", read_only=("class",))
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1 and "class is read-only" in said.output, said.output
        assert "  chartbook store add default " in said.output  # the way out, said where it is needed
        assert NOT_BUILT not in said.output
        # With one of one's own beside it there is nothing to say of the class's, and the build is what is missing
        catalog_of("class", "mine", read_only=("class",))
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1 and NOT_BUILT in said.output and "read-only" not in said.output, said.output

    def test_a_store_that_takes_one_still_asks_for_the_build(self, unbuilt, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook import config
        from chartbook.cli import main

        monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path.resolve() / "store"))
        said = CliRunner().invoke(main, ["snapshot", "--project-dir", str(unbuilt)])
        assert said.exit_code == 1 and NOT_BUILT in said.output, said.output
        taken = CliRunner().invoke(main, ["snapshot", "--as-is", "--project-dir", str(unbuilt)])
        assert taken.exit_code == 0 and "Snapshot made" in taken.output, taken.output


class TestAudit23TwoRestoresAtOnce:
    """The first fix gave every restore one temporary name, and began by removing it: a second restore removed the first one's work part way, and a partial folder was put in place."""

    def test_each_restores_temporary_is_its_own(self, tmp_path):
        target = tmp_path / "embeddings.bin"
        first, second = snapshot._arriving(target), snapshot._arriving(target)
        assert first != second and first.parent == second.parent == tmp_path
        assert hashing.is_arriving(first.name) and hashing.is_arriving(second.name)
        assert hashing.arriving_parts(first.name)[1] == os.getpid()
        assert len(first.name) <= 40  # as long for every file, whatever its own name

    def test_a_second_restore_of_a_folder_while_the_first_copies_leaves_it_whole(self, clone, store, monkeypatch):
        """The first is part way through its copies when a second one begins and ends; then the first goes on."""
        real = snapshot._copy_staged
        calls, between = [0], []

        def with_a_second_restore_part_way(source, target, *why):
            calls[0] += 1
            if calls[0] == 3 and not between:
                between.append(None)  # the second one's own copies pass through here, and start no third
                between.append(snapshot.restore(clone, ["file/shards"], store=store))
            return real(source, target, *why)

        monkeypatch.setattr(snapshot, "_copy_staged", with_a_second_restore_part_way)
        first = snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        second = between[1]
        assert [name for name, *_ in second.put_back] == ["file/shards"]
        # The first finds the folder there when it comes to put its own in place: on disk, and nothing of it replaced
        assert _files_under(clone / "_data" / "shards") == SHARDS and _arriving_left(clone) == []
        assert first.put_back == [] or [name for name, *_ in first.put_back] == ["file/shards"]

    def test_a_second_restore_of_a_file_while_the_first_writes_does_not_put_half_a_file_in_place(self, clone, store, monkeypatch):
        real_open = builtins.open
        between = []

        class WithASecondRestoreHalfWay:
            def __init__(self, path):
                self._file = real_open(path, "xb")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self._file.close()

            def write(self, data):
                half = len(data) // 2
                self._file.write(data[:half])
                self._file.flush()
                if not between:
                    between.append(None)
                    between.append(snapshot.restore(clone, ["file/embeddings"], store=store))
                    assert (clone / "_data" / "embeddings.bin").read_bytes() == EMBEDDINGS  # the second one's, whole
                self._file.write(data[half:])

        def opening(path, mode="r", *args, **kwargs):
            if mode == "xb" and not between:
                return WithASecondRestoreHalfWay(path)
            return real_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", opening)
        first = snapshot.restore(clone, ["file/embeddings"], store=store)
        monkeypatch.undo()
        assert [name for name, *_ in between[1].put_back] == ["file/embeddings"]
        assert (clone / "_data" / "embeddings.bin").read_bytes() == EMBEDDINGS and _arriving_left(clone) == []
        # The one that lost is told the asset is on disk
        assert first.put_back == [] and first.left == [("file/embeddings", "on disk at ./_data/embeddings.bin; nothing is written over")]

    def test_a_file_that_appears_as_the_copy_ends_is_not_written_over(self, clone, store, monkeypatch):
        """A build writes the file between the copy and the step that puts it in place: that step refuses the name, as opening it to create it did."""
        target = clone / "_data" / "embeddings.bin"
        real = snapshot._copy_to_arriving

        def then_a_build_writes_it(source, destination, *why):
            temporary = real(source, destination, *why)
            target.write_bytes(b"what the build wrote just now")
            return temporary

        monkeypatch.setattr(snapshot, "_copy_to_arriving", then_a_build_writes_it)
        said = snapshot.restore(clone, ["file/embeddings"], store=store)
        monkeypatch.undo()
        assert target.read_bytes() == b"what the build wrote just now" and _arriving_left(clone) == []
        assert said.put_back == [] and said.left == [("file/embeddings", "on disk at ./_data/embeddings.bin; nothing is written over")]

    def test_where_a_disk_has_no_second_names_a_file_is_put_in_place_and_never_over_one(self, tmp_path, monkeypatch):
        """exFAT, and some network and synced folders, make no hard link: the name is taken first, and the whole file moved over what took it."""
        import errno
        import sys

        if sys.platform == "win32":
            pytest.skip("a rename refuses a name that is taken there, and no second name is made")

        def no_links(source, target, **kwargs):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        monkeypatch.setattr(os, "link", no_links)
        source = tmp_path / "source.bin"
        source.write_bytes(EMBEDDINGS)
        assert snapshot._copy_regular_file(source, tmp_path / "there.bin") is True
        assert (tmp_path / "there.bin").read_bytes() == EMBEDDINGS and _arriving_left(tmp_path) == []
        temporary = snapshot._copy_to_arriving(source, tmp_path / "taken.bin")
        (tmp_path / "taken.bin").write_bytes(b"mine")
        assert snapshot._put_in_place(temporary, tmp_path / "taken.bin") is False
        assert (tmp_path / "taken.bin").read_bytes() == b"mine" and temporary.read_bytes() == EMBEDDINGS

    def test_a_staged_folder_is_not_put_over_one_that_came_to_hold_something(self, clone, store, monkeypatch):
        """A folder with a file of the asset's and one of someone's comes to be at the path while the copies are made: both stay, and the rest arrive beside them."""
        from chartbook import replacing

        shards = clone / "_data" / "shards"
        real = replacing.rename_when_let

        def then_a_folder_is_there(source, target):
            if Path(target) == shards and not shards.exists():
                shards.mkdir()
                (shards / "theirs.txt").write_bytes(b"theirs")
                (shards / "shard-0.bin").write_bytes(b"written by a build")
            return real(source, target)

        monkeypatch.setattr(replacing, "rename_when_let", then_a_folder_is_there)
        said = snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        assert [name for name, *_ in said.put_back] == ["file/shards"]
        assert _files_under(shards) == {**SHARDS, "theirs.txt": b"theirs", "shard-0.bin": b"written by a build"}
        assert _arriving_left(clone) == []

    def test_an_empty_folder_that_came_to_be_there_gives_way_or_is_filled(self, clone, store, monkeypatch):
        """It holds nothing to write over. A rename takes its place where the system lets one (POSIX); where it does not (Windows), each file is put into it."""
        from chartbook import replacing

        shards = clone / "_data" / "shards"
        real = replacing.rename_when_let

        def then_an_empty_folder_is_there(source, target):
            if Path(target) == shards and not shards.exists():
                shards.mkdir()
            return real(source, target)

        monkeypatch.setattr(replacing, "rename_when_let", then_an_empty_folder_is_there)
        said = snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        assert [name for name, *_ in said.put_back] == ["file/shards"]
        assert _files_under(shards) == SHARDS and _arriving_left(clone) == []

    def test_a_staging_folder_that_something_removed_part_way_is_not_put_in_place_in_part(self, clone, store, monkeypatch):
        import shutil

        real, calls = snapshot._copy_staged, [0]

        def with_the_folder_removed_part_way(source, target, *why):
            calls[0] += 1
            if calls[0] == 3:
                for left in _arriving_left(clone):
                    shutil.rmtree(clone / left, ignore_errors=True)
            return real(source, target, *why)

        monkeypatch.setattr(snapshot, "_copy_staged", with_the_folder_removed_part_way)
        said = snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        assert said.put_back == [] and said.left[0][0] == "file/shards"
        assert not (clone / "_data" / "shards").exists() and _arriving_left(clone) == []

    def test_what_another_process_may_be_writing_is_left_and_said(self, clone, store):
        """A temporary of a process that is running, and one that another machine wrote: neither is provably dead."""
        from click.testing import CliRunner

        from chartbook.cli import main

        data = clone / "_data"
        data.mkdir()
        running = data / snapshot._arriving_name(process=os.getppid())
        running.write_bytes(b"being written by another restore on this machine")
        elsewhere = data / snapshot._arriving_name(process=_a_process_that_is_gone(), machine="0a0b0c")
        (elsewhere / "sub").mkdir(parents=True)
        (elsewhere / "sub" / "shard-0.bin").write_bytes(b"being written on another machine")
        gone = data / snapshot._arriving_name(process=_a_process_that_is_gone())
        gone.write_bytes(b"left by a restore that was killed")
        said = snapshot.restore(clone, ["file/embeddings"], store=store)
        assert [name for name, *_ in said.put_back] == ["file/embeddings"]
        assert running.read_bytes() == b"being written by another restore on this machine"
        assert (elsewhere / "sub" / "shard-0.bin").is_file() and not gone.exists()
        assert sorted(said.arriving) == sorted([running, elsewhere])
        result = CliRunner().invoke(main, ["restore", "file/shards", "--project-dir", str(clone)], env={"CHARTBOOK_STORE": str(store.root)})
        assert result.exit_code == 0, result.output
        assert f"{running} is what a `chartbook restore` writes before it puts an asset in place: process {os.getppid()} of this machine began it" in result.output
        assert f"{elsewhere} is what a `chartbook restore` writes before it puts an asset in place: a restore on another machine began it" in result.output
        assert "Where no restore is running, remove it." in result.output

    def test_a_thing_of_the_users_own_is_never_taken_for_a_temporary(self, clone, store):
        """Only the whole form is one: the name the first fix used, and names like it, are a person's."""
        data = clone / "_data"
        (data / "._embeddings.bin.restoring").mkdir(parents=True)
        (data / "._embeddings.bin.restoring" / "kept-notes.txt").write_bytes(b"a folder of the user's")
        (data / ".cb-restoring-notes").write_bytes(b"mine")
        (data / ".cb-restoring-zzzzzz-1-abcd").write_bytes(b"mine too")
        said = snapshot.restore(clone, store=store)
        assert len(said.put_back) == 3 and said.arriving == []
        assert (data / "._embeddings.bin.restoring" / "kept-notes.txt").read_bytes() == b"a folder of the user's"
        assert (data / ".cb-restoring-notes").read_bytes() == b"mine" and (data / ".cb-restoring-zzzzzz-1-abcd").read_bytes() == b"mine too"


class TestAudit23AnEmptyFolderWhereItsParentTakesNoNewName:
    """The first fix staged a folder beside an empty one and renamed it over: where the parent takes no new name (read-only, or the folder is where another disk is mounted) nothing arrived."""

    def test_an_empty_folder_in_a_folder_that_may_not_be_written_is_restored_into(self, clone, store):
        import sys

        if sys.platform == "win32" or os.geteuid() == 0:
            pytest.skip("a folder's mode keeps nobody out here")
        shards = clone / "_data" / "shards"
        shards.mkdir(parents=True)
        os.chmod(clone / "_data", 0o555)
        try:
            said = snapshot.restore(clone, ["file/shards"], store=store)
            assert [name for name, *_ in said.put_back] == ["file/shards"], said.left
            assert _files_under(shards) == SHARDS
        finally:
            os.chmod(clone / "_data", 0o755)

    def test_nothing_is_staged_beside_a_folder_that_is_there(self, clone, store, monkeypatch):
        """Every byte is written inside the folder itself, which may be another disk than its parent's."""
        shards = clone / "_data" / "shards"
        shards.mkdir(parents=True)
        written = []
        real = snapshot._copy_to_arriving

        def noting(source, target, *why):
            temporary = real(source, target, *why)
            written.append(temporary)
            return temporary

        monkeypatch.setattr(snapshot, "_copy_to_arriving", noting)
        snapshot.restore(clone, ["file/shards"], store=store)
        assert len(written) == len(SHARDS) and all(temporary.parent == shards for temporary in written)


class TestAudit23ATemporaryIsPassedOverEverywhere:
    """What a restore left when it was killed was a change in the folder where `.gitignore` names files, and its staging folder's files were another asset's."""

    def test_it_is_no_change_in_the_folder_whatever_gitignore_says(self, clone):
        from chartbook import built

        (clone / ".gitignore").write_text("*.bin\n*.parquet\n", encoding="utf-8", newline="\n")
        _git(clone, "commit", "--quiet", "-am", "Ignore by name")
        data = clone / "_data"
        data.mkdir()
        (data / snapshot._arriving_name(process=_a_process_that_is_gone())).write_bytes(b"part of embeddings.bin")
        staging = data / snapshot._arriving_name(process=_a_process_that_is_gone())
        staging.mkdir()
        (staging / "notes.txt").write_bytes(b"a file of a folder that was being put back")
        assert _git(clone, "status", "--porcelain", "--untracked-files=all") != ""  # git itself lists them
        assert snapshot.uncommitted(clone) == []
        assert not any(hashing.under_arriving(name) for name in built.source_files(clone))
        (data / "mine.txt").write_bytes(b"a new file of the user's")
        assert snapshot.uncommitted(clone) == ["?? _data/mine.txt"]

    def test_no_assets_files_include_one_or_what_is_in_one(self, tmp_path):
        folder = tmp_path / "out"
        (folder / "inner").mkdir(parents=True)
        (folder / "a.bin").write_bytes(b"a")
        (folder / "inner" / "x.bin").write_bytes(b"x")
        staging = folder / snapshot._arriving_name(process=_a_process_that_is_gone())
        (staging / "deep").mkdir(parents=True)
        (staging / "b.bin").write_bytes(b"part of an asset that was being put back")
        (staging / "deep" / "c.bin").write_bytes(b"more of it")
        (folder / "inner" / snapshot._arriving_name()).write_bytes(b"a file being written")
        assert sorted(file.relative_to(folder).as_posix() for file in hashing.directory_files(folder)) == ["a.bin", "inner/x.bin"]
        found = hashing.find_files(folder)
        assert sorted(file.relative_to(folder).as_posix() for file in found.files) == ["a.bin", "inner/x.bin"]
        whole = hashing.hash_directory(folder).content_hash
        import shutil

        shutil.rmtree(staging)
        assert hashing.hash_directory(folder).content_hash == whole

    def test_a_glob_that_names_dot_files_does_not_reach_into_one(self, tmp_path):
        folder = tmp_path / "out"
        staging = folder / snapshot._arriving_name()
        staging.mkdir(parents=True)
        (staging / ".hidden.bin").write_bytes(b"h")
        (folder / ".kept.bin").write_bytes(b"k")
        found = hashing.find_files(folder / "**" / ".*.bin")
        assert [file.name for file in found.files] == [".kept.bin"]
        assert hashing.find_files(folder / ".cb-restoring-*" / ".*.bin") is None


class TestAudit23ManyFilesIntoAFolderThatIsThere:
    """What one restore wrote differed in four letters drawn at random: two of a folder of a few thousand files came out the same, the second could not be written, and the whole asset was given up."""

    def test_the_names_one_process_draws_for_thousands_of_files_are_all_different(self, tmp_path):
        names = {snapshot._arriving(tmp_path / "shard.bin").name for _ in range(5000)}
        assert len(names) == 5000
        assert all(hashing.is_arriving(name) and len(name) <= 40 for name in names)

    def test_a_folder_of_three_thousand_files_is_restored_into_one_that_is_there(self, tmp_path):
        from types import SimpleNamespace

        kept = tmp_path / "kept"
        kept.mkdir()
        files = []
        for number in range(3000):
            (kept / f"s{number:05}.bin").write_bytes(b"%d" % number)
            files.append(SimpleNamespace(location=kept / f"s{number:05}.bin", relative=f"s{number:05}.bin"))
        target = tmp_path / "shards"
        target.mkdir()
        assert snapshot._copy_kept(SimpleNamespace(files=files), target)
        assert len(list(target.iterdir())) == 3000 and _arriving_left(tmp_path) == []

    @pytest.mark.parametrize("there", [True, False], ids=["into-the-folder", "staged-beside-it"])
    def test_a_name_that_is_taken_is_drawn_again_and_what_holds_it_stays(self, clone, store, monkeypatch, there):
        shards = clone / "_data" / "shards"
        (shards if there else shards.parent).mkdir(parents=True)
        taken = (shards if there else shards.parent) / snapshot._arriving_name(process=os.getppid())
        taken.write_bytes(b"what another restore is writing")
        real, drawn = snapshot._arriving, []

        def first_the_one_that_is_taken(target):
            drawn.append(target)
            return taken if len(drawn) == 1 else real(target)

        monkeypatch.setattr(snapshot, "_arriving", first_the_one_that_is_taken)
        said = snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        assert [name for name, *_ in said.put_back] == ["file/shards"], said.left
        assert taken.read_bytes() == b"what another restore is writing" and said.arriving == [taken]
        assert {name: data for name, data in _files_under(shards).items() if not hashing.is_arriving(name)} == SHARDS
        assert _arriving_left(clone) == [taken.relative_to(clone).as_posix()]


class TestAudit23WhereADiskHasNoHardLinks:
    """Where no hard link can be made, the name was taken first by an empty file and the whole file moved over it: a restore killed between the two left an empty file at the path, which every command took for the asset, and a snapshot recorded."""

    @pytest.fixture
    def no_links(self, monkeypatch):
        import errno
        import sys

        if sys.platform == "win32":
            pytest.skip("a rename refuses a name that is taken there, and no second name is made")

        def no_link(source, target, **kwargs):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        monkeypatch.setattr(os, "link", no_link)

    def test_nothing_but_the_whole_file_is_ever_at_its_path(self, clone, store, monkeypatch, no_links):
        real, seen = os.replace, []

        def killed_here_would_leave(source, target, *args, **kwargs):
            # A kill at this moment leaves at the path whatever is there now
            if str(target).startswith(str(clone / "_data")):
                seen.append((Path(target).name, os.path.lexists(target)))
            return real(source, target, *args, **kwargs)

        monkeypatch.setattr(os, "replace", killed_here_would_leave)
        said = snapshot.restore(clone, store=store)
        monkeypatch.undo()
        assert {name for name, *_ in said.put_back} == {"file/embeddings", "file/shards", "parts"}
        assert ("embeddings.bin", False) in seen and not any(there for _, there in seen)
        assert (clone / "_data" / "embeddings.bin").read_bytes() == EMBEDDINGS
        assert _files_under(clone / "_data" / "shards") == SHARDS and _arriving_left(clone) == []

    def test_a_file_that_is_there_is_not_written_over(self, clone, store, no_links):
        data = clone / "_data"
        data.mkdir()
        (data / "embeddings.bin").write_bytes(b"my own work")
        said = snapshot.restore(clone, ["file/embeddings"], store=store)
        assert said.put_back == [] and (data / "embeddings.bin").read_bytes() == b"my own work"
        assert _arriving_left(clone) == []


class _Ended(BaseException):
    """Stands in for a kill that nothing can hold (SIGKILL, the power): what was begun stays as it is."""


def _ended_while_put_in_place(clone, store, monkeypatch, name: str, at: int) -> None:
    """A restore of *name* into a folder that is there, ended as its *at*-th file is put in place: those before are there, the rest beside them under the names of a process that is gone."""
    real, calls = snapshot._put_in_place, [0]

    def ending(temporary, target):
        calls[0] += 1
        if calls[0] == at:
            raise _Ended()
        return real(temporary, target)

    monkeypatch.setattr(snapshot, "_put_in_place", ending)
    _killed(monkeypatch)
    with pytest.raises(_Ended):
        snapshot.restore(clone, [name], store=store)
    monkeypatch.undo()
    assert _as_left_by_the_dead(clone)


class TestAudit23AFolderCutShortAsItsFilesArePutInPlace:
    """A restore ended while a folder's files were being put in place left some of them, and restore, run, run --check and snapshot took the folder for the whole asset."""

    def test_a_folder_is_not_on_disk_and_the_next_restore_finishes_it(self, clone, store, monkeypatch):
        shards = clone / "_data" / "shards"
        shards.mkdir(parents=True)
        _ended_while_put_in_place(clone, store, monkeypatch, "file/shards", 3)
        there = [file.name for file in hashing.directory_files(shards)]
        assert len(there) == 2 and hashing.cut_short(shards) is not None
        assert "file/shards" in [name for name, _, _ in run.kept_missing(clone, store)]
        said = snapshot.restore(clone, store=store)
        assert {name for name, *_ in said.put_back} == {"file/embeddings", "file/shards", "parts"}
        assert _files_under(shards) == SHARDS and _arriving_left(clone) == []
        assert run.kept_missing(clone, store) == [] and hashing.cut_short(shards) is None

    def test_a_glob_is_not_on_disk_and_the_next_restore_finishes_it(self, clone, store, monkeypatch):
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        _ended_while_put_in_place(clone, store, monkeypatch, "parts", 2)
        assert hashing.find_files(clone / "_data" / "parts" / "**" / "*.parquet") is not None  # one of its three is there
        assert hashing.cut_short(clone / "_data" / "parts" / "**" / "*.parquet") is not None
        assert "parts" in [name for name, _, _ in run.kept_missing(clone, store)]
        snapshot.restore(clone, ["parts"], store=store)
        assert _files_under(parts) == {**PARTS, "notes.txt": b"mine"} and _arriving_left(clone) == []
        assert hashing.cut_short(clone / "_data" / "parts" / "**" / "*.parquet") is None

    def test_a_snapshot_does_not_record_the_files_that_are_there(self, clone, store, monkeypatch):
        shards = clone / "_data" / "shards"
        shards.mkdir(parents=True)
        snapshot.restore(clone, ["file/embeddings"], store=store)
        _ended_while_put_in_place(clone, store, monkeypatch, "file/shards", 3)
        made = snapshot.make(clone, store=store)
        assert not made.snapshot.assets["file/shards"].get("content_hash")
        (why,) = [why for name, why in made.not_built if name.endswith("file/shards")]
        assert "where a `chartbook restore` was cut short, or is running now" in why
        assert "`chartbook restore` puts the rest back" in why

    def test_run_stops_and_run_check_lists_it(self, clone, store, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        shards = clone / "_data" / "shards"
        shards.mkdir(parents=True)
        snapshot.restore(clone, ["file/embeddings", "parts"], store=store)
        _ended_while_put_in_place(clone, store, monkeypatch, "file/shards", 3)
        result = CliRunner().invoke(main, ["run", "--check", "--project-dir", str(clone)], env={"CHARTBOOK_STORE": str(store.root)})
        assert "where a `chartbook restore` was cut short, or is running now" in result.output, result.output
        manifest = clone / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[scripts]\nbuild = "echo built"\n', encoding="utf-8", newline="\n")
        _git(clone, "commit", "--quiet", "-am", "A build")
        result = CliRunner().invoke(main, ["run", "--project-dir", str(clone)], env={"CHARTBOOK_STORE": str(store.root)})
        assert result.exit_code != 0
        assert "file/shards is kept, and a `chartbook restore` of it was cut short, or is running now" in result.output, result.output
        assert "Nothing was built." in result.output

    def test_an_end_asked_for_as_its_files_are_put_in_place_waits_for_the_last(self, clone, store, monkeypatch):
        """SIGTERM, or SIGHUP when the terminal closes, is held as Ctrl-C is, and passed on once every file is there."""
        import signal
        import sys
        import threading

        if sys.platform == "win32" or threading.current_thread() is not threading.main_thread():
            pytest.skip("a signal is sent to this process and taken by a handler only on POSIX, in the main thread")

        def ended(number, frame):
            raise _Ended()

        before = signal.signal(signal.SIGTERM, ended)
        try:
            parts = clone / "_data" / "parts"
            parts.mkdir(parents=True)
            (parts / "notes.txt").write_bytes(b"mine")
            real, calls = snapshot._put_in_place, [0]

            def ended_part_way(temporary, target):
                calls[0] += 1
                if calls[0] == 2:
                    os.kill(os.getpid(), signal.SIGTERM)
                return real(temporary, target)

            monkeypatch.setattr(snapshot, "_put_in_place", ended_part_way)
            with pytest.raises(_Ended):
                snapshot.restore(clone, ["parts"], store=store)
            monkeypatch.undo()
            assert signal.getsignal(signal.SIGTERM) is ended
        finally:
            signal.signal(signal.SIGTERM, before)
        assert _files_under(parts) == {**PARTS, "notes.txt": b"mine"} and _arriving_left(clone) == []


class TestAudit23TheRestoreThatLosesIsToldItIsOnDisk:
    """A second restore of a folder at once said it had put the folder back, where the first had put it in place and the second put nothing there."""

    @pytest.mark.parametrize("name, there", [("file/shards", False), ("file/shards", True), ("parts", True)],
                             ids=["folder-staged", "folder-that-is-there", "glob"])
    def test_the_one_that_put_nothing_there_says_it_is_on_disk(self, clone, store, monkeypatch, name, there):
        declared = {"file/shards": "./_data/shards", "parts": "./_data/parts/**/*.parquet"}[name]
        if there:
            (clone / "_data" / ("shards" if name == "file/shards" else "parts")).mkdir(parents=True)
        copying = "_copy_to_arriving" if there else "_copy_staged"  # a file beside where it goes, or into the staged folder
        real = getattr(snapshot, copying)
        calls, between = [0], []

        def with_a_second_restore_part_way(source, target, *why):
            calls[0] += 1
            if calls[0] == 2 and not between:
                between.append(None)  # the second one's own copies pass through here, and start no third
                between.append(snapshot.restore(clone, [name], store=store))
            return real(source, target, *why)

        monkeypatch.setattr(snapshot, copying, with_a_second_restore_part_way)
        first = snapshot.restore(clone, [name], store=store)
        monkeypatch.undo()
        assert [put for put, *_ in between[1].put_back] == [name]
        assert first.put_back == [] and first.left == [(name, f"on disk at {declared}; nothing is written over")]
        assert _arriving_left(clone) == []


class TestAudit23AStagedFolderIsWrittenStraight:
    """Inside the folder a restore stages a folder in, which is its own, each file still went through a temporary, a hard link and an unlink: a version laid out for the catalog, and a restore of thousands of shards, took twice as long."""

    def test_only_the_staging_folder_has_a_name_of_its_own(self, clone, store, monkeypatch):
        real, drawn = snapshot._arriving, []

        def counted(target):
            drawn.append(target)
            return real(target)

        monkeypatch.setattr(snapshot, "_arriving", counted)
        said = snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        assert [name for name, *_ in said.put_back] == ["file/shards"]
        assert drawn == [clone / "_data" / "shards"]
        assert _files_under(clone / "_data" / "shards") == SHARDS and _arriving_left(clone) == []

    def test_a_version_laid_out_makes_no_second_name_for_a_folders_files(self, clone, store, monkeypatch, tmp_path):
        linked = []
        real = os.link

        def noted(source, target, *args, **kwargs):
            linked.append(Path(target))
            return real(source, target, *args, **kwargs)

        taken = snapshot.history(clone, store)[-1]
        monkeypatch.setattr(os, "link", noted)
        laid = snapshot.materialize(taken, tmp_path / "version", store=store)
        monkeypatch.undo()
        assert {"file/shards", "parts"} <= {ref.split(":")[-1] for ref in laid.assets}
        assert _files_under(tmp_path / "version" / "_data" / "shards") == SHARDS
        assert not [path for path in linked if hashing.under_arriving(path, tmp_path)]  # none into a staged folder

    def test_a_staged_copy_interrupted_leaves_nothing(self, clone, store, monkeypatch):
        _interrupted_at(monkeypatch, 2)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["file/shards"], store=store)
        monkeypatch.undo()
        assert not (clone / "_data" / "shards").exists() and _arriving_left(clone) == []


class TestAudit23InterruptedTwiceJustAfterAFileIsPutInPlace:
    """Ctrl-C a second time just after a file was put in place, before the step had said so, left that file: it was not among those taken back."""

    def test_none_stays(self, clone, store, monkeypatch):
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        (parts / "notes.txt").write_bytes(b"mine")
        real, seen = snapshot._put_in_place, []

        def interrupted_just_after(temporary, target):
            done = real(temporary, target)
            if target not in seen:
                seen.append(target)
                if len(seen) in (2, 3):
                    raise KeyboardInterrupt()  # the second and the third file are there, and this step has not said so
            return done

        monkeypatch.setattr(snapshot, "_put_in_place", interrupted_just_after)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert _files_under(parts) == {"notes.txt": b"mine"} and _arriving_left(clone) == []

    def test_once_the_asset_is_whole(self, clone, store, monkeypatch):
        parts = clone / "_data" / "parts"
        parts.mkdir(parents=True)
        real, seen = snapshot._put_in_place, []

        def interrupted_just_after(temporary, target):
            done = real(temporary, target)
            if target not in seen:
                seen.append(target)
                if len(seen) == 2:
                    raise KeyboardInterrupt()
            return done

        monkeypatch.setattr(snapshot, "_put_in_place", interrupted_just_after)
        with pytest.raises(KeyboardInterrupt):
            snapshot.restore(clone, ["parts"], store=store)
        monkeypatch.undo()
        assert _files_under(parts) == PARTS and _arriving_left(clone) == []
