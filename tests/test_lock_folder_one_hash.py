"""An asset that is a folder has one fingerprint in ``chartbook.lock``, and no list of its files.

The lockfile is committed to git, and the hash of the listing names the
folder exactly (:func:`chartbook.lock.locked_form`). Its record keeps an
empty ``files``, which says that it is a folder, and ``file_count``. The
snapshot in the store keeps every file's path, size and hash, and that is
what a read, and the check for a sync not finished, go by.
"""

import json
import os
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import jsonschema
import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import assets, config, data, hashing, index, lock, snapshot
from chartbook import store as store_module
from chartbook.cli import main
from chartbook.errors import AssetNotPinnedError, NoSinglePathError
from chartbook.gitcache import GitCache
from chartbook.lock import LOCK_FILE, LockError
from chartbook.store import FolderStore, StoreError
from tests.fixtures import (
    clear_keeping_its_bytes, commit_pipeline, pin_from_snapshots, snapshot_dependencies, update_from_snapshots,
)

MANY = 400


def _write_manifest(directory: Path, table: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")


def _parquet(path: Path, values: list) -> None:
    """A real parquet file, as a new file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    pl.DataFrame({"x": values}).write_parquet(temporary)
    os.replace(temporary, path)


def _git(directory: Path, *arguments: str) -> str:
    said = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", *said, *arguments], cwd=directory, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()


def _commit(directory: Path, message: str) -> str:
    if not (directory / ".git").exists():
        _git(directory, "init", "--quiet", "-b", "main")
    _git(directory, "add", "-A")
    _git(directory, "commit", "--quiet", "-m", message)
    return _git(directory, "rev-parse", "HEAD")


def _document(project: Path) -> dict:
    return json.loads((project / LOCK_FILE).read_text(encoding="utf-8"))


def _write_document(project: Path, document: dict) -> None:
    (project / LOCK_FILE).write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


def _record(project: Path, name: str) -> dict:
    """An asset's record, as the lockfile's own JSON has it."""
    return next(r for r in _document(project)["inputs"]["records"] if r["id"].endswith(":" + name))


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    return FolderStore(work / "store")


FOLDERS = {
    "dataframes": {
        "hive": {"path": "./_data/hive", "docs": "d"},
        "one": {"path": "./_data/one", "docs": "d"},
        "by_glob": {"path": "./_data/hive/**/*.parquet", "docs": "d"},
        "single": {"path": "./_data/single.parquet", "docs": "d"},
    },
    "models": {"net": {"path": "./_models/net"}},
    "files": {"many": {"path": "./_data/many", "lock": True}},
}


@pytest.fixture
def rates(work):
    """An upstream pipeline: a Hive-style folder, a folder of one file, a glob, one file, a model in nested folders, and a folder of many files."""
    directory = work / "rates"
    _write_manifest(directory, {"project": {"id": "rates"}, **FOLDERS})
    _parquet(directory / "_data" / "hive" / "y=1" / "p.parquet", [1, 2])
    _parquet(directory / "_data" / "hive" / "y=2" / "p.parquet", [3])
    _parquet(directory / "_data" / "one" / "y=1" / "p.parquet", [7, 8, 9])
    _parquet(directory / "_data" / "single.parquet", [5])
    (directory / "_models" / "net" / "a" / "b").mkdir(parents=True)
    (directory / "_models" / "net" / "config.json").write_bytes(b"{}")
    (directory / "_models" / "net" / "a" / "b" / "best.pt").write_bytes(b"w" * 100)
    (directory / "_data" / "many").mkdir()
    for number in range(MANY):
        (directory / "_data" / "many" / f"{number:04}.txt").write_bytes(b"%d" % number)
    return directory


@pytest.fixture
def downstream(work, rates):
    directory = work / "downstream"
    _write_manifest(directory, {"project": {"id": "downstream"}, "dependencies": {"rates": {"path": "../rates"}}})
    return directory


@pytest.fixture
def pinned(downstream, store):
    pin_from_snapshots(downstream, store)
    return downstream


def _as_0_8_0_wrote_it(project: Path, store) -> None:
    """Put each folder's list of files back in the lockfile, as ChartBook 0.8.0 wrote it."""
    (taken,) = snapshot.readable_snapshots(store)[0]
    document = _document(project)
    for record in document["inputs"]["records"]:
        if "file_count" in record:
            del record["file_count"]
            record["files"] = taken.assets[snapshot.local_name(record)]["files"]
            assert record["files"]
    _write_document(project, document)


class TestTheRecord:
    def test_a_folder_of_many_files_takes_no_more_room_than_a_glob(self, pinned, store):
        many, by_glob = _record(pinned, "file/many"), _record(pinned, "by_glob")
        assert len(json.dumps(many, indent=2)) < 1000
        assert many["file_count"] == MANY and many["files"] == []
        assert "files" not in by_glob and "file_count" not in by_glob
        # The store keeps the list, and the hash is of it
        (taken,) = snapshot.readable_snapshots(store)[0]
        listed = taken.assets["file/many"]["files"]
        assert len(listed) == MANY and "file_count" not in taken.assets["file/many"]
        entries = [hashing.FileEntry(f["path"], f["size_bytes"], f["content_hash"]) for f in listed]
        assert hashing.hash_listing(entries).content_hash == many["content_hash"]

    def test_only_a_folder_has_files_and_a_count(self, pinned):
        counts = {r["id"].split(":", 1)[1]: r.get("file_count") for r in _document(pinned)["inputs"]["records"]}
        assert counts == {"hive": 2, "one": 1, "by_glob": None, "single": None, "model/net": 2, "file/many": MANY}
        for record in _document(pinned)["inputs"]["records"]:
            assert ("files" in record) == ("file_count" in record)

    def test_it_fits_the_schemas(self, pinned):
        document = _document(pinned)
        assert document["schema"] == "chartbook/lock/v4"
        jsonschema.validate(document, json.loads(lock.schema_path().read_text(encoding="utf-8")))
        for record in document["inputs"]["records"]:
            jsonschema.validate(record, json.loads(index.schema_path(record["kind"]).read_text(encoding="utf-8")))

    def test_pinning_again_writes_nothing(self, pinned, store):
        before = (pinned / LOCK_FILE).read_bytes()
        assert not lock.pin(pinned, store).written
        assert not lock.update(pinned, store=store).written
        assert (pinned / LOCK_FILE).read_bytes() == before

    def test_a_claim_and_a_structured_table_keep_their_files(self):
        files = [{"path": "definition.json", "size_bytes": 2, "content_hash": "sha256:00"}]
        claim = {"kind": "Claim", "location": {"kind": "claim"}, "files": files}
        table = {"kind": "Table", "location": {"kind": "table_bundle"}, "files": files}
        assert lock.locked_form(claim) is claim and lock.locked_form(table) is table

    @pytest.mark.parametrize("count", [0, -1, True, "2"])
    def test_a_count_that_is_none_is_said(self, pinned, count):
        document = _document(pinned)
        next(r for r in document["inputs"]["records"] if "file_count" in r)["file_count"] = count
        _write_document(pinned, document)
        with pytest.raises(LockError, match="file_count that is not a whole number above zero"):
            lock.read_lock(pinned)


class TestReading:
    @pytest.mark.parametrize("name, xs, ys", [("hive", [1, 2, 3], [1, 1, 2]), ("one", [7, 8, 9], [1, 1, 1])])
    def test_a_hive_folder(self, pinned, rates, name, xs, ys):
        """The keys of its folders are columns, also where it holds one file, which is still a folder."""
        table = data.load(f"rates:{name}", project_dir=pinned, format="polars")
        table = (table.collect() if isinstance(table, pl.LazyFrame) else table).sort("x")
        assert table["x"].to_list() == xs and [int(y) for y in table["y"].to_list()] == ys
        found = data.files(f"rates:{name}", project_dir=pinned)
        assert [p.parent.name + "/" + p.name for p in found] == [f"y={y}/p.parquet" for y in sorted(set(ys))]
        assert all(rates not in path.parents for path in found)
        with pytest.raises(NoSinglePathError):
            data.path(f"rates:{name}", project_dir=pinned)

    def test_the_index_of_its_files(self, pinned):
        for name, paths in {"hive": ["y=1/p.parquet", "y=2/p.parquet"], "one": ["y=1/p.parquet"]}.items():
            listed = assets.index(f"rates:{name}", kind="dataframe", project_dir=pinned).collect()
            assert ["/".join(Path(path).parts[-2:]) for path in listed["path"].to_list()] == paths
        assert len(assets.index("rates:file/many", project_dir=pinned).collect()) == MANY

    def test_nested_folders(self, pinned):
        with assets.gathered("rates:model/net", project_dir=pinned) as folder:
            held = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
        assert held == {"a/b/best.pt", "config.json"}


class TestNotWhole:
    """A file the store does not have yet, or not all of, is noticed from the store's own record."""

    @pytest.mark.parametrize("name", ["hive", "one", "by_glob"])
    @pytest.mark.parametrize("short", [False, True])
    @pytest.mark.parametrize("unowned", [False, True])
    def test_a_missing_and_a_short_file(self, pinned, store, name, short, unowned):
        content_hash = _record(pinned, name)["content_hash"]
        if unowned:  # an object no snapshot's record names: the lockfile's size_bytes is all there is to go by
            (taken,) = snapshot.readable_snapshots(store)[0]
            clear_keeping_its_bytes(store, taken)
        file = store.files(content_hash).files[-1].location
        os.chmod(file.parent, 0o700)
        os.chmod(file, 0o600)
        if short:
            file.write_bytes(file.read_bytes()[:-1])
        else:
            file.unlink()
        store_module._found_whole.clear()
        with pytest.raises(AssetNotPinnedError) as error:
            data.files(f"rates:{name}", project_dir=pinned)
        if name != "one" or short:  # with its one file gone, the store has nothing of `one` at all
            assert error.value.reason == "not_synced"
        assert any(problem.asset and problem.asset.endswith(f":{name}") for problem in lock.verify(pinned, store).problems)
        statuses = {event.asset: event.status for event in lock.pin(pinned, store).events}
        assert statuses[f"rates:{name}"] in ("unsynced", "lost")


class TestAFileChanges:
    def _update(self, pinned, store, change):
        before = _record(pinned, "hive")
        change()
        report = update_from_snapshots(pinned, store=store)
        assert {e.asset: e.status for e in report.events if e.asset}["rates:hive"] == "moved"
        after = _record(pinned, "hive")
        assert after["content_hash"] != before["content_hash"] and after["files"] == []
        return after, report

    def test_one_changed_one_new_and_one_gone(self, pinned, rates, store):
        hive = rates / "_data" / "hive"
        after, report = self._update(pinned, store, lambda: _parquet(hive / "y=1" / "p.parquet", [1, 20]))
        assert after["file_count"] == 2
        assert report.files_said == {"rates:hive": "1 file changed (y=1/p.parquet)"}  # a glob's record lists none
        after, report = self._update(pinned, store, lambda: _parquet(hive / "y=3" / "p.parquet", [4]))
        assert after["file_count"] == 3 and report.files_said["rates:hive"] == "1 new file (y=3/p.parquet)"
        after, report = self._update(pinned, store, (hive / "y=2" / "p.parquet").unlink)
        assert after["file_count"] == 2 and report.files_said["rates:hive"] == "1 file gone (y=2/p.parquet)"

    def test_the_command_says_which(self, pinned, rates, store):
        for number in range(5):
            (rates / "_data" / "many" / f"{number:04}.txt").write_bytes(b"changed")
        (rates / "_data" / "many" / "new.txt").write_bytes(b"new")
        snapshot_dependencies(pinned, store)
        said = CliRunner().invoke(main, ["lock", "inputs", "--update", "--project-dir", str(pinned)]).output
        assert "5 files changed (0000.txt, 0001.txt, 0002.txt, …), 1 new file (new.txt)" in said

    def test_without_the_snapshot_it_was_pinned_to_only_that_it_moved(self, pinned, rates, store):
        (taken,) = snapshot.readable_snapshots(store)[0]
        clear_keeping_its_bytes(store, taken)
        _, report = self._update(pinned, store, lambda: _parquet(rates / "_data" / "hive" / "y=1" / "p.parquet", [1, 20]))
        assert report.files_said == {}


class TestALockfileOf080:
    def test_it_is_read_and_takes_the_new_form_when_written(self, pinned, store):
        new = (pinned / LOCK_FILE).read_bytes()
        _as_0_8_0_wrote_it(pinned, store)
        old = (pinned / LOCK_FILE).read_bytes()
        assert len(old) > 5 * len(new)
        assert len(data.files("rates:hive", project_dir=pinned)) == 2
        assert len(data.files("rates:one", project_dir=pinned)) == 1
        assert not lock.verify(pinned, store).problems
        assert (pinned / LOCK_FILE).read_bytes() == old  # reading and checking write nothing
        report = lock.pin(pinned, store)
        assert report.written and {e.status for e in report.events if e.asset} == {"kept"}
        assert (pinned / LOCK_FILE).read_bytes() == new

    def test_a_run_writes_it_in_the_new_form_once(self, pinned, store):
        """Of a clean checkout too, which then has a lockfile to commit; `--check` writes nothing."""
        new = (pinned / LOCK_FILE).read_bytes()
        manifest = {"project": {"id": "downstream"}, "scripts": {"build": f'"{sys.executable}" -c "pass"'}}
        _write_manifest(pinned, {**manifest, "dependencies": {"rates": {"path": "../rates"}}})
        _as_0_8_0_wrote_it(pinned, store)
        old = (pinned / LOCK_FILE).read_bytes()

        def ran(*arguments: str):
            done = CliRunner().invoke(main, [*arguments, "--project-dir", str(pinned)])
            assert done.exit_code == 0, done.output

        ran("lock", "inputs", "--check")
        assert (pinned / LOCK_FILE).read_bytes() == old
        for _ in range(2):
            ran("run")
            assert (pinned / LOCK_FILE).read_bytes() == new

    def test_reading_and_writing_it_alone_changes_nothing(self, pinned, store):
        """As `chartbook lock outputs` does with the inputs: only a pin, which asks the store, drops a list."""
        _as_0_8_0_wrote_it(pinned, store)
        old = _document(pinned)
        locked = lock.read_lock(pinned)
        lock.write_lock(locked, pinned / LOCK_FILE)
        assert _document(pinned) == old


def _rename_a_partition(folder: Path) -> None:
    (folder / "y=2").rename(folder / "y=9")


def _swap_two_files(folder: Path) -> None:
    first, second = folder / "y=1" / "p.parquet", folder / "y=2" / "p.parquet"
    one, two = first.read_bytes(), second.read_bytes()
    first.write_bytes(two)
    second.write_bytes(one)


def _rename_an_extension(folder: Path) -> None:
    (folder / "y=1" / "p.parquet").rename(folder / "y=1" / "p.csv")


def _add_a_file(folder: Path) -> None:
    (folder / "y=2" / "p (1).parquet").write_bytes((folder / "y=2" / "p.parquet").read_bytes())


def _remove_a_file(folder: Path) -> None:
    (folder / "y=2" / "p.parquet").unlink()


CHANGES = [_rename_a_partition, _swap_two_files, _rename_an_extension, _add_a_file, _remove_a_file]


class TestAFolderNoSnapshotNames:
    """Bytes in the store that no snapshot's record names (a store moved from an earlier layout): the lockfile alone says what they are."""

    @pytest.fixture
    def large(self, rates, downstream, store):
        """A folder of two files of different sizes, 500 rows and 2, pinned."""
        _parquet(rates / "_data" / "hive" / "y=1" / "p.parquet", list(range(500)))
        _parquet(rates / "_data" / "hive" / "y=2" / "p.parquet", [501, 502])
        pin_from_snapshots(downstream, store)
        return downstream

    @staticmethod
    def _let_go(project: Path, store) -> Path:
        """Remove the snapshot's record, keep the bytes, and give the folder's own place in the store."""
        (taken,) = snapshot.readable_snapshots(store)[0]
        clear_keeping_its_bytes(store, taken)
        content_hash = _record(project, "hive")["content_hash"]
        folder = store.unowned_path(content_hash)
        assert store.listing(content_hash, False) is None and folder.is_dir()
        for path in [folder, *folder.rglob("*")]:
            os.chmod(path, 0o700 if path.is_dir() else 0o600)
        store_module._found_whole.clear()
        return folder

    @staticmethod
    def _refused(project: Path, store) -> None:
        with pytest.raises(AssetNotPinnedError) as error:
            data.load("rates:hive", project_dir=project, format="polars")
        assert error.value.reason == "not_synced"
        assert "rates:hive" in {problem.asset for problem in lock.verify(project, store).problems}

    @pytest.mark.parametrize("change", CHANGES)
    @pytest.mark.parametrize("listed", [True, False], ids=["the lockfile lists its files", "the lockfile has its hash alone"])
    def test_a_change_to_it_is_refused(self, large, store, change, listed):
        if listed:
            _as_0_8_0_wrote_it(large, store)
        folder = self._let_go(large, store)
        assert data.load("rates:hive", project_dir=large, format="polars").lazy().collect().height == 502
        assert "rates:hive" not in {problem.asset for problem in lock.verify(large, store).problems}
        store_module._found_whole.clear()
        change(folder)
        self._refused(large, store)

    @staticmethod
    def _add(folder: Path, name: str, data: bytes) -> None:
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_bytes(data)

    @pytest.mark.parametrize("name, data", [
        (".stfolder", b""), ("y=1/.syncthing.p.parquet.tmp", b"half"), (".stversions/p.parquet", b"old"),
    ])
    def test_what_a_sync_leaves_in_it_is_no_change(self, large, store, name, data):
        """By the hash alone, as by a list: a file whose name starts with "." that was not pinned is no reason to refuse."""
        folder = self._let_go(large, store)
        self._add(folder, name, data)
        assert _load(large).height == 502 and _load(large)["x"].sum() == sum(range(500)) + 1003
        # And hides nothing
        store_module._found_whole.clear()
        _rename_a_partition(folder)
        self._refused(large, store)

    def test_a_dot_file_that_was_pinned_is_part_of_it(self, rates, downstream, store):
        _parquet(rates / "_data" / "hive" / "y=1" / "p.parquet", [1])
        (rates / "_data" / "hive" / ".zmeta").write_bytes(b"ab")
        pin_from_snapshots(downstream, store)
        folder = self._let_go(downstream, store)
        assert _load(downstream).height == 2
        for change in (lambda: (folder / ".zmeta").write_bytes(b"ba"), (folder / ".zmeta").unlink):
            store_module._found_whole.clear()
            change()
            self._refused(downstream, store)

    @pytest.mark.parametrize("pinned_as, now", [("NFC", "NFD"), ("NFD", "NFC")])
    def test_a_name_in_the_other_unicode_form_is_no_change(self, work, pinned_as, now):
        """A sync between systems may write an accented name in the other form."""
        folder = work / "folder"
        folder.mkdir()
        (folder / unicodedata.normalize(now, "caf\u00e9.txt")).write_bytes(b"one")
        (folder / "other.txt").write_bytes(b"two")
        hashes = {name: hashing.hash_file(path).content_hash for path in folder.iterdir() for name in [path.name]}
        listing = [hashing.FileEntry(unicodedata.normalize(pinned_as, name), 3, value) for name, value in hashes.items()]
        content_hash = hashing.hash_listing(listing).content_hash
        assert store_module._not_the_folder(folder, 6, content_hash) is None
        (folder / "other.txt").rename(folder / "another.txt")
        assert store_module._not_the_folder(folder, 6, content_hash) == (store_module.NOT_AS_PINNED, False)

    def test_what_is_said_of_a_changed_folder(self, large, store):
        """Not to wait for a sync, which mends nothing here; of one short of bytes, that."""
        folder = self._let_go(large, store)
        _rename_a_partition(folder)
        with pytest.raises(AssetNotPinnedError) as error:
            _load(large)
        assert "does not hold the files that were pinned" in str(error.value) and "synced" not in str(error.value)
        said = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(large)]).output
        assert "not as pinned: rates:hive: " in said and "not fully synced" not in said
        _remove_a_file(folder.joinpath("y=9").rename(folder / "y=2").parent)
        with pytest.raises(AssetNotPinnedError, match="not fully synced yet"):
            _load(large)

    def test_its_list_stays_in_the_lockfile(self, large, store):
        """Nothing else says what its files are, so a lockfile written again keeps the list."""
        _as_0_8_0_wrote_it(large, store)
        old = (large / LOCK_FILE).read_bytes()
        self._let_go(large, store)
        lock.pin(large, store)
        assert (large / LOCK_FILE).read_bytes() == old
        # And goes once a snapshot of the pipeline names the folder again
        pin_from_snapshots(large, store)
        assert _record(large, "hive")["files"] == [] and _record(large, "hive")["file_count"] == 2

    def test_another_pipelines_snapshot_of_the_same_bytes_does_not_say(self, large, rates, store, work):
        """A read never takes another pipeline's copy, so its record is no reason to drop the list."""
        _as_0_8_0_wrote_it(large, store)
        self._let_go(large, store)
        other = work / "other"
        _write_manifest(other, {"project": {"id": "other"}, "dataframes": {"same": {"path": "./_data/hive", "docs": "d"}}})
        for year in (1, 2):
            target = other / "_data" / "hive" / f"y={year}" / "p.parquet"
            target.parent.mkdir(parents=True)
            target.write_bytes((rates / "_data" / "hive" / f"y={year}" / "p.parquet").read_bytes())
        commit_pipeline(other)
        snapshot.make(other, store=store)
        assert store.listing(_record(large, "hive")["content_hash"], False) is not None
        lock.pin(large, store)
        assert len(_record(large, "hive")["files"]) == 2

    def test_gc_keeps_the_snapshot_that_lists_a_pinned_folder(self, large, rates, store, monkeypatch):
        """Not its bytes alone: the lockfile has no list, and the snapshot's record is what a read goes by."""
        content_hash = _record(large, "hive")["content_hash"]
        (pinned_to,) = snapshot.readable_snapshots(store)[0]
        _parquet(rates / "_data" / "hive" / "y=1" / "p.parquet", [1])
        snapshot.make(rates, store=store, complete=True)  # an increment would keep the one it builds on
        monkeypatch.setattr(FolderStore, "age_of", lambda self, h, now=None: lock.RECENT_SECONDS * 2)
        lock.run_gc(lock.plan_gc(store, keep_days=0), store)
        assert pinned_to.path.is_file() and len(store.listing(content_hash, False)) == 2
        assert not store.unowned_path(content_hash).exists()
        assert "rates:hive" not in {problem.asset for problem in lock.verify(large, store).problems}

    def test_gc_of_a_folder_no_note_names_leaves_no_bytes_behind(self, large, rates, store, monkeypatch):
        """A lockfile the store has no note of (a clone on another machine): the folder is gone whole, and said to be."""
        content_hash = _record(large, "hive")["content_hash"]
        _parquet(rates / "_data" / "hive" / "y=1" / "p.parquet", [1])
        snapshot.make(rates, store=store, complete=True)  # an increment would keep the one it builds on
        for root in store.roots():
            store.remove_note(root.note)
        monkeypatch.setattr(FolderStore, "age_of", lambda self, h, now=None: lock.RECENT_SECONDS * 2)
        lock.run_gc(lock.plan_gc(store, keep_days=0), store)
        assert not store.has(content_hash) and not store.unowned_path(content_hash).exists()
        with pytest.raises(AssetNotPinnedError):
            data.load("rates:hive", project_dir=large, format="polars")

    def test_gc_of_the_snapshot_beside_a_folder_no_snapshot_names(self, large, rates, store, monkeypatch):
        """The store had the same bytes both ways, and the lockfile was shortened by the snapshot: what is left is still checked."""
        (taken,) = snapshot.readable_snapshots(store)[0]
        content_hash = _record(large, "hive")["content_hash"]
        with_bytes = taken.path.read_bytes()
        folder = self._let_go(large, store)
        taken.path.write_bytes(with_bytes)
        assert _record(large, "hive")["files"] == [] and store.listing(content_hash, False) is not None
        _parquet(rates / "_data" / "hive" / "y=1" / "p.parquet", [1])
        snapshot.make(rates, store=store, complete=True)  # an increment would keep the one it builds on
        for root in store.roots():
            store.remove_note(root.note)
        # The object was put a moment ago, and is spared; the snapshot goes
        lock.run_gc(lock.plan_gc(store, keep_days=0), store)
        assert not taken.path.exists() and store.listing(content_hash, False) is None and folder.is_dir()
        store_module._found_whole.clear()
        assert data.load("rates:hive", project_dir=large, format="polars").lazy().collect().height == 502
        store_module._found_whole.clear()
        _rename_a_partition(folder)
        self._refused(large, store)


def _load(project: Path) -> pl.DataFrame:
    return data.load("rates:hive", project_dir=project, format="polars").lazy().collect()


class TestSeveralStores:
    """A read is of a store that has the asset whole, wherever another store with a damaged copy is in the catalog."""

    @pytest.fixture
    def two(self, rates, downstream, store, work, tmp_path, monkeypatch):
        """The project pinned, and a function that puts a damaged store and a good one in a catalog."""
        from tests.test_several_stores import configure

        _parquet(rates / "_data" / "hive" / "y=1" / "p.parquet", list(range(500)))
        _parquet(rates / "_data" / "hive" / "y=2" / "p.parquet", [501, 502])
        pin_from_snapshots(downstream, store)
        shutil.copytree(store.root, work / "good")
        good = FolderStore(work / "good")

        def set_up(damaged_first: bool, listed: bool, good_unowned: bool, damaged: tuple):
            if listed:
                _as_0_8_0_wrote_it(downstream, store)
            for one in (store, good) if good_unowned else (store,):
                (taken,) = snapshot.readable_snapshots(one)[0]
                clear_keeping_its_bytes(one, taken)
            for name in damaged:
                folder = store.unowned_path(_record(downstream, name)["content_hash"])
                for path in [folder, *folder.rglob("*")]:
                    os.chmod(path, 0o700 if path.is_dir() else 0o600)
                if name == "single":
                    (folder / "single.parquet").write_bytes(b"short")
                else:
                    _rename_a_partition(folder)
            entries = [("bad", store), ("good", good)] if damaged_first else [("good", good), ("bad", store)]
            configure(tmp_path, monkeypatch, {name: {"url": str(one.root)} for name, one in entries})
            store_module._found_whole.clear()
            return downstream, good

        return set_up

    @pytest.mark.parametrize("damaged_first", [True, False])
    @pytest.mark.parametrize("listed", [True, False])
    @pytest.mark.parametrize("good_unowned", [True, False])
    def test_every_reader_reads_the_whole_one(self, two, damaged_first, listed, good_unowned):
        project, good = two(damaged_first, listed, good_unowned, ("hive", "single"))
        assert _record(project, "by_glob")["content_hash"] == _record(project, "hive")["content_hash"]  # one object
        for name in ("hive", "by_glob"):
            table = data.load(f"rates:{name}", project_dir=project, format="polars").lazy().collect()
            assert table.height == 502 and {int(y) for y in table["y"].unique()} == {1, 2}
            files = data.files(f"rates:{name}", project_dir=project)
            assert len(files) == 2 and all(good.root in file.parents for file in files)
        rows = data.sql("select y, count(*) as n from {rates:hive} group by y", project_dir=project)
        rows = rows.lazy().collect() if hasattr(rows, "lazy") else rows.pl()
        assert {int(y): n for y, n in rows.iter_rows()} == {1: 500, 2: 2}
        assert data.load("rates:single", project_dir=project, format="polars").lazy().collect()["x"].to_list() == [5]
        assert good.root in Path(data.path("rates:single", project_dir=project)).parents
        said = CliRunner().invoke(main, ["path", "rates:dataframe/single", "--project-dir", str(project)])
        assert said.exit_code == 0 and str(good.root) in said.output, said.output
        assert not lock.verify(project).problems

    @pytest.mark.parametrize("listed", [True, False])
    def test_with_no_whole_one_it_is_refused(self, two, listed):
        project, good = two(True, listed, True, ("hive",))
        folder = good.unowned_path(_record(project, "hive")["content_hash"])
        for path in [folder, *folder.rglob("*")]:
            os.chmod(path, 0o700 if path.is_dir() else 0o600)
        _swap_two_files(folder)
        with pytest.raises(AssetNotPinnedError):
            _load(project)
        with pytest.raises(AssetNotPinnedError):
            data.files("rates:by_glob", project_dir=project)
        assert {"rates:hive", "rates:by_glob"} <= {problem.asset for problem in lock.verify(project).problems}


class TestAGitDependency:
    @pytest.fixture
    def upstream(self, work):
        directory = work / "upstream"
        _write_manifest(directory, {"project": {"id": "upstream"}, "dataframes": {
            "hive": {"path": "./data/hive", "docs": "d"}, "one": {"path": "./data/one", "docs": "d"},
        }})
        _parquet(directory / "data" / "hive" / "y=1" / "p.parquet", [1])
        _parquet(directory / "data" / "hive" / "y=2" / "p.parquet", [2])
        _parquet(directory / "data" / "one" / "y=1" / "p.parquet", [3])
        _commit(directory, "First")
        return directory

    def test_the_lockfile_has_one_hash_and_the_snapshot_a_pin_makes_has_the_list(self, work, upstream, store):
        project, cache = work / "project", GitCache(work / "clones")
        _write_manifest(project, {"project": {"id": "project"}, "dependencies": {"up": {"git": upstream.as_uri(), "rev": "main"}}})
        lock.pin(project, store, git_cache=cache)
        for name, count in (("hive", 2), ("one", 1)):
            assert _record(project, name)["files"] == [] and _record(project, name)["file_count"] == count
            assert len(data.files(f"up:{name}", project_dir=project)) == count

        def listed() -> dict:
            (path,) = store.pinned_snapshot_files()
            records = json.loads(path.read_text(encoding="utf-8"))["records"]
            assert all("file_count" not in record for record in records)
            return {r["id"].split(":", 1)[1]: [f["path"] for f in r["files"]] for r in records}

        whole = {"hive": ["y=1/p.parquet", "y=2/p.parquet"], "one": ["y=1/p.parquet"]}
        assert listed() == whole
        # Put back in a store that lost it, from the lockfile's record alone, and the list with it
        written = (project / LOCK_FILE).read_bytes()
        (path,) = store.pinned_snapshot_files()
        store.remove_snapshot(path)
        assert {e.status for e in lock.pin(project, store, git_cache=cache).events if e.asset} == {"restored"}
        assert listed() == whole and (project / LOCK_FILE).read_bytes() == written
        # And moved
        _parquet(upstream / "data" / "one" / "y=2" / "p.parquet", [4])
        _commit(upstream, "Second")
        lock.update(project, store=store, git_cache=cache)
        assert _record(project, "one")["files"] == [] and _record(project, "one")["file_count"] == 2


    def test_a_pin_the_store_took_with_no_snapshot_keeps_the_list(self, work, upstream, store, monkeypatch):
        """Where the snapshot a pin makes cannot be begun, the bytes are put with no record of them."""

        def refuses(self, *arguments, **options):
            raise StoreError("no")

        monkeypatch.setattr(FolderStore, "begin", refuses)
        project, cache = work / "project", GitCache(work / "clones")
        _write_manifest(project, {"project": {"id": "project"}, "dependencies": {"up": {"git": upstream.as_uri(), "rev": "main"}}})
        lock.pin(project, store, git_cache=cache)
        record = _record(project, "hive")
        assert [file["path"] for file in record["files"]] == ["y=1/p.parquet", "y=2/p.parquet"] and "file_count" not in record
        assert len(data.files("up:hive", project_dir=project)) == 2


class TestAPathThatLeadsOut:
    """The paths come from the store's record, which anyone who can write to the store may have written."""

    @pytest.mark.parametrize("which", ["stored", "files"])
    def test_a_path_with_two_dots_is_refused(self, pinned, store, work, which):
        (work / "secret.parquet").write_bytes(b"secret")
        (taken,) = snapshot.readable_snapshots(store)[0]
        document = json.loads(taken.path.read_text(encoding="utf-8"))
        record = next(r for r in document["records"] if r["id"].endswith(":one"))
        climbs = "../" * 12 + (work / "secret.parquet").relative_to(work.anchor).as_posix()
        secret = {"size_bytes": 6, "content_hash": hashing.format_hash(hashing.hashlib.sha256(b"secret").hexdigest())}
        # A listing whose hash is the asset's, so that the path is all that is wrong with it
        made = hashing.hash_listing([hashing.FileEntry(climbs, 6, secret["content_hash"])]).content_hash
        record["content_hash"] = made
        if which == "stored":
            record["stored"]["files"] = [{"path": f"{record['stored']['at']}/{climbs}", **secret}]
        record["files"] = [{"path": climbs, **secret}]
        os.chmod(taken.path, 0o600)
        taken.path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
        locked = _document(pinned)
        next(r for r in locked["inputs"]["records"] if r["id"] == "rates:one")["content_hash"] = made
        _write_document(pinned, locked)
        with pytest.raises((AssetNotPinnedError, StoreError)):
            data.files("rates:one", project_dir=pinned)
        with pytest.raises(snapshot.SnapshotError, match="not a plain path"):
            snapshot.read(taken.path)


class TestOutputLocks:
    @pytest.mark.parametrize("years", [[2024], [2023, 2024]])
    def test_a_folder_this_pipeline_builds(self, work, store, years):
        project = work / "own"
        _write_manifest(project, {
            "project": {"id": "own"}, "scripts": {"build": f'"{sys.executable}" build.py'},
            "dataframes": {"parts": {"path": "./_data/parts", "docs": "d"}},
        })
        (project / ".gitignore").write_text("/_data/\n", encoding="utf-8", newline="\n")
        (project / "README.md").write_text("# Own\n", encoding="utf-8", newline="\n")
        (project / "build.py").write_text(
            "from pathlib import Path\nimport polars as pl\n"
            f"for year in {years}:\n"
            "    folder = Path('_data/parts') / f'y={year}'\n"
            "    folder.mkdir(parents=True, exist_ok=True)\n"
            "    pl.DataFrame({'x': [year]}).write_parquet(folder / 'p.parquet')\n",
            encoding="utf-8", newline="\n",
        )
        _commit(project, "First")

        def ran(*arguments: str):
            return CliRunner().invoke(main, [*arguments, "--project-dir", str(project)])

        first = ran("run")
        assert first.exit_code == 0, first.output
        (record,) = _document(project)["outputs"]["records"]
        assert "files" not in record and "file_count" not in record
        kept, document = (project / LOCK_FILE).read_bytes(), _document(project)
        document["outputs"]["records"][0]["file_count"] = 2
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(document, json.loads(lock.schema_path().read_text(encoding="utf-8")))
        _write_document(project, document)
        with pytest.raises(LockError, match="must not include a file_count"):
            lock.read_lock(project)
        (project / LOCK_FILE).write_bytes(kept)
        _commit(project, "The lockfile")
        for command in (("run", "--check"), ("lock", "outputs", "--check"), ("lock", "outputs")):
            done = ran(*command)
            assert done.exit_code == 0, (command, done.output)
        _parquet(project / "_data" / "parts" / f"y={years[0]}" / "p.parquet", [0])
        assert ran("lock", "outputs", "--check").exit_code == 1 and ran("run", "--check").exit_code == 1
        done = ran("lock", "outputs", "--update", "--as-is")
        assert done.exit_code == 0, done.output
        assert ran("lock", "outputs", "--check").exit_code == 0
