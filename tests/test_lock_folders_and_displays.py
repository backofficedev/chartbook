"""One lockfile that pins a folder, by its hash alone, and a table with a display file, by both their hashes: the two changes to ``chartbook.lock`` since ChartBook 0.8.0, together."""

import json
import os
import shutil
from pathlib import Path

import jsonschema
import polars as pl
import pytest

from chartbook import built, data, hashing, lineage, lock, resolve, snapshot, tables
from chartbook import store as store_module
from chartbook.errors import AssetNotPinnedError
from chartbook.resolve import parse_asset_ref, pinned_companion
from chartbook.store import FolderStore
from tests.fixtures import clear_keeping_its_bytes
from tests.test_pinned_displays import (
    DEPENDENCIES, MADE_AT, REF, _again, _at, _building_reader, _change_kept, _draw, _make, _write, mix,  # noqa: F401 - mix is a fixture
)
from tests.test_several_stores import configure
from tests.test_tables import _commit, _without_displays
from tests.test_tables import store, work  # noqa: F401 - fixtures

PARTS = "acme/mix:parts"


def _part(folder: Path, year: int, values: list) -> None:
    path = folder / "_data" / "parts" / f"y={year}" / "p.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"x": values}).write_parquet(path)


@pytest.fixture
def both(mix):  # noqa: F811
    """A pipeline of a table with a display file and a preview, and of a dataframe that is a folder, all of which git tracks."""
    text = (mix / "chartbook.toml").read_text(encoding="utf-8")
    _write(mix / "chartbook.toml", text + '\n[dataframes.parts]\npath = "./_data/parts"\ndocs = "Parts."\n')
    _part(mix, 1, list(range(300)))
    _part(mix, 2, [1, 2])
    _commit(mix, "A folder")
    return mix


@pytest.fixture(params=["snapshot", "git"])
def reader(request, work, both, store, monkeypatch):  # noqa: F811
    """A pipeline that has pinned both and built from them, with all of it committed."""
    if request.param == "snapshot":
        _make(both, store)
    folder = _building_reader(work, DEPENDENCIES[request.param])
    _ran(monkeypatch, folder, "chartbook run")
    _commit(folder, "Pins")
    return folder


def _ran(monkeypatch, folder: Path, command: str) -> str:
    done = _at(monkeypatch, folder, command)
    assert done.exit_code == 0 and "gap: " not in done.output, (command, done.output)
    return done.output


def _records(reader: Path) -> dict:
    document = json.loads((reader / lock.LOCK_FILE).read_text(encoding="utf-8"))
    return {record["id"]: record for record in document["inputs"]["records"]}


def _as_0_8_0_wrote_it(reader: Path, store) -> bytes:  # noqa: F811
    """Rewrite the lockfile as ChartBook 0.8.0 wrote it: each folder's files listed, and no display file or preview named."""
    _without_displays(reader)
    path = reader / lock.LOCK_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    listed = {
        record["content_hash"]: record["files"]
        for file in [*store.all_snapshot_files(), *store.pinned_snapshot_files()]
        for record in json.loads(Path(file).read_text(encoding="utf-8"))["records"] if record.get("files")
    }
    for record in document["inputs"]["records"]:
        if record.pop("file_count", None):
            record["files"] = listed[record["content_hash"]]
    _write(path, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    return path.read_bytes()


def _reads(reader: Path, years=(1, 2), shown: str = "display one\n") -> None:
    assert sorted(path.parent.name for path in data.files(PARTS, project_dir=reader)) == [f"y={year}" for year in years]
    assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == shown
    assert tables.load(REF, project_dir=reader)["a/v"].value == 1


class TestFromALockfileOf080:
    def test_it_is_read_and_checked_as_it_is(self, reader, store, monkeypatch):  # noqa: F811
        old = _as_0_8_0_wrote_it(reader, _again(store))
        _reads(reader)
        for command in ("chartbook lock inputs --check", "chartbook lineage --rehash"):
            _ran(monkeypatch, reader, command)
        assert (reader / lock.LOCK_FILE).read_bytes() == old

    @pytest.mark.parametrize("command", ["chartbook lock inputs", "chartbook run", "chartbook lock inputs --update"])
    def test_one_command_writes_both_new_forms_once(self, reader, store, monkeypatch, command):  # noqa: F811
        new = (reader / lock.LOCK_FILE).read_bytes()
        records = _records(reader)
        assert records[PARTS]["files"] == [] and records[PARTS]["file_count"] == 2
        assert set(records[REF]) >= {"display", "preview"} and "file_count" not in records[REF]
        jsonschema.validate(json.loads(new), json.loads(lock.schema_path().read_text(encoding="utf-8")))
        _as_0_8_0_wrote_it(reader, _again(store))
        said = _ran(monkeypatch, reader, command)
        assert "1 table has its display file or preview recorded in the lockfile now" in said
        folder = "1 folder has one hash in the lockfile now, in place of a list of its files."
        assert folder in said
        assert (reader / lock.LOCK_FILE).read_bytes() == new
        assert folder not in _ran(monkeypatch, reader, command)
        assert (reader / lock.LOCK_FILE).read_bytes() == new
        for check in ("chartbook lock inputs --check", "chartbook run --check", "chartbook lineage --rehash"):
            _ran(monkeypatch, reader, check)
        _reads(reader)

    def test_a_folder_that_moved_is_not_one_that_only_lost_its_list(self, tmp_path, capsys):
        """What is said is of the folders that kept their pin, whatever else moved with them; and a read that writes the lockfile says it too."""
        def of(records):
            return lock.Lock("down", assets={name: {"id": name, "content_hash": content, **more} for name, content, more in records})

        listed, short = {"files": [{"path": "a"}, {"path": "b"}]}, {"files": [], "file_count": 2}
        before = of([("up:a", "sha256:1", listed), ("up:b", "sha256:2", listed), ("up:moved", "sha256:3", listed), ("up:one", "sha256:4", {})])
        after = of([("up:a", "sha256:1", short), ("up:b", "sha256:2", short), ("up:moved", "sha256:5", short), ("up:one", "sha256:6", {})])
        assert lock.folders_shortened_now(after, before) == ["up:a", "up:b"]
        assert lock.folders_shortened_now(after, after) == []
        said = lock.folders_now_said(["up:a", "up:b"], tmp_path)
        assert said.startswith("2 folders have one hash each in the lockfile now") and "their pins are the same" in said
        report = lock.PinReport(tmp_path / lock.LOCK_FILE, written=True, folders_now=["up:a"])
        resolve._pinned_now(report, "up")
        assert "1 folder has one hash in the lockfile now" in capsys.readouterr().err

    def test_a_snapshot_of_what_was_built_from_it_is_made(self, reader, store, monkeypatch):  # noqa: F811
        """The lockfile has another form, and the same pins: the build read what it names."""
        path = reader / lock.LOCK_FILE
        new = path.read_bytes()
        _as_0_8_0_wrote_it(reader, _again(store))
        note = json.loads(built.note_path(reader).read_text(encoding="utf-8"))
        note["source"][lock.LOCK_FILE] = built._as_it_is(path, is_root_lock=True)
        built.note_path(reader).write_text(json.dumps(note), encoding="utf-8")
        _commit(reader, "The lockfile of 0.8.0")
        _ran(monkeypatch, reader, "chartbook lock inputs")
        assert path.read_bytes() == new
        _commit(reader, "The lockfile in its new form")
        _ran(monkeypatch, reader, "chartbook snapshot")

    @pytest.mark.parametrize("change", ["hash", "count of another hash", "commit", "table"])
    def test_and_not_of_another_pin(self, reader, store, change):  # noqa: F811
        path = reader / lock.LOCK_FILE
        document = json.loads(path.read_text(encoding="utf-8"))
        _as_0_8_0_wrote_it(reader, _again(store))
        note = built._as_it_is(path, is_root_lock=True)
        _write(path, json.dumps(document, indent=2) + "\n")
        assert not built._is_another(path, note, None, is_root_lock=True)
        records = {record["id"]: record for record in document["inputs"]["records"]}
        if change == "hash":
            records[PARTS]["content_hash"] = "sha256:" + "1" * 64
        elif change == "count of another hash":
            records[PARTS]["content_hash"], records[PARTS]["file_count"] = records[REF]["content_hash"], 1
        elif change == "commit":
            document["inputs"]["dependencies"][0]["location"]["commit"] = "1" * 40
        else:
            records[REF]["content_hash"] = "sha256:" + "1" * 64
        _write(path, json.dumps(document, indent=2) + "\n")
        assert built._is_another(path, note, None, is_root_lock=True)

    def test_a_note_that_has_the_folder_short_and_no_display(self, reader):
        """0.8.0 keeps a folder's short form where it finds it, and names no display file."""
        path = reader / lock.LOCK_FILE
        new = path.read_text(encoding="utf-8")
        _without_displays(reader)
        note = built._as_it_is(path, is_root_lock=True)
        _write(path, new)
        assert not built._is_another(path, note, None, is_root_lock=True)


class TestAnUpdate:
    def test_both_move_and_each_is_said(self, reader, both, store, monkeypatch):  # noqa: F811
        before = _records(reader)
        _part(both, 3, [9])
        _draw(both, "two")
        _commit(both, "Later")
        if "snapshot" in json.loads((reader / lock.LOCK_FILE).read_text(encoding="utf-8"))["inputs"]["dependencies"][0]:
            _make(both, store, 1)
            files_said = "1 new file (y=3/p.parquet)"
        else:
            files_said = ""  # a git dependency gets the hashes alone
        said = _ran(monkeypatch, reader, "chartbook lock inputs --update")
        assert files_said in said and "its display file, " in said and "its preview file, " in said
        after = _records(reader)
        assert after[PARTS]["file_count"] == 3 and after[PARTS]["files"] == []
        assert after[REF]["content_hash"] == before[REF]["content_hash"]
        assert after[REF]["display"]["content_hash"] != before[REF]["display"]["content_hash"]
        _reads(reader, (1, 2, 3), "display two\n")
        _ran(monkeypatch, reader, "chartbook lineage --rehash")


class TestWhatTheStoreHas:
    def _kept(self, store, name: str) -> list:  # noqa: F811
        return sorted(path for kept in ("snapshots", "increments") for path in (store.root / kept).rglob(name) if path.is_file())

    @pytest.mark.parametrize("name, said", [("ts.tex", "the display file of"), ("p.parquet", "parts")])
    def test_rehash_finds_a_byte_changed_in_either(self, reader, store, monkeypatch, name, said):  # noqa: F811
        for path in self._kept(store, name):
            _change_kept(path, path.read_bytes()[:-1] + b"?")
        done = _at(monkeypatch, reader, "chartbook lineage --rehash")
        assert "gap: " in done.output and said in done.output, done.output
        assert lineage.walk(reader, _again(store), rehash=True).gaps()

    def test_gc_keeps_both(self, reader, both, store, monkeypatch):  # noqa: F811
        _part(both, 1, [1])
        _draw(both, "two")
        _commit(both, "Later")
        for at in (1, 2):
            _write(both / "README.md", f"# {at}\n")
            _commit(both, f"Later still, {at}")
            _make(both, store, at, complete=True)
        monkeypatch.setattr(FolderStore, "age_of", lambda self, h, now=None: lock.RECENT_SECONDS * 2)
        opened = _again(store)
        removed, _ = lock.run_gc(lock.plan_gc(opened, keep_days=0), opened)
        assert removed == 1  # the one between, which no project uses
        _reads(reader)
        assert _records(reader)[PARTS]["files"] == []
        for command in ("chartbook lock inputs --check", "chartbook lineage --rehash"):
            _ran(monkeypatch, reader, command)


class TestSeveralStores:
    """A display file and a preview are read from a store that has them as pinned, whichever store comes first."""

    @pytest.fixture
    def two(self, work, both, store, monkeypatch, tmp_path):  # noqa: F811
        def set_up(damaged_first: bool, damage: str, named: bool):
            _make(both, store)
            reader = _building_reader(work, DEPENDENCIES["snapshot"])
            assert not lock.pin(reader, _again(store)).problems
            shutil.copytree(store.root, work / "good")
            good = FolderStore(work / "good")
            if not named:
                _as_0_8_0_wrote_it(reader, _again(store))
            if damage == "other bytes, unowned":
                (taken,) = snapshot.readable_snapshots(_again(store))[0]
                clear_keeping_its_bytes(_again(store), taken)
                parts = [part for which, part in store_module.record_companions(taken.assets["table/shown"])]
                for part in parts:
                    # A snapshot's display file with no record of it, as a store moved from an earlier layout has an object
                    folder = store.unowned_path(part["content_hash"])
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / Path(part["path"]).name).write_bytes(b"x" * part["size_bytes"])
            else:
                for name in ("ts.tex", "ts.svg"):
                    for path in sorted((store.root / "snapshots").rglob(name)):
                        if damage == "lost":
                            os.chmod(path, 0o600)
                            path.unlink()
                        else:
                            was = path.read_bytes()
                            _change_kept(path, was[:-2] if damage == "in part" else was[:-2] + b"?\n")
            entries = [("bad", store), ("good", good)] if damaged_first else [("good", good), ("bad", store)]
            configure(tmp_path, monkeypatch, {name: {"url": str(one.root)} for name, one in entries})
            store_module._found_whole.clear()
            return reader, good

        return set_up

    @pytest.mark.parametrize("damaged_first", [True, False])
    @pytest.mark.parametrize("damage", ["lost", "in part", "other bytes", "other bytes, unowned"])
    def test_the_good_one_is_read(self, two, monkeypatch, damaged_first, damage):
        reader, good = two(damaged_first, damage, True)
        shown = tables.path(REF, project_dir=reader)
        assert good.root in shown.parents and shown.read_text(encoding="utf-8") == "display one\n"
        preview = pinned_companion(parse_asset_ref(REF), "preview", [reader])
        assert good.root in preview.parents and preview.read_text(encoding="utf-8") == "<svg>one</svg>\n"
        assert str(good.root) in _ran(monkeypatch, reader, f"chartbook path {REF}")
        said = _ran(monkeypatch, reader, "chartbook lock inputs --check")
        assert "display file" not in said
        _reads(reader)

    @pytest.mark.parametrize("damaged_first", [True, False])
    @pytest.mark.parametrize("damage", ["lost", "in part"])
    def test_so_it_is_where_the_lockfile_names_none(self, two, damaged_first, damage):
        reader, good = two(damaged_first, damage, False)
        shown = tables.path(REF, project_dir=reader)
        assert good.root in shown.parents and shown.read_text(encoding="utf-8") == "display one\n"

    def test_with_none_as_pinned_the_read_stops(self, two):
        reader, good = two(True, "other bytes", True)
        for path in (good.root / "snapshots").rglob("ts.tex"):
            _change_kept(path, b"display ???\n")
        with pytest.raises(AssetNotPinnedError, match="has other bytes"):
            tables.path(REF, project_dir=reader)
