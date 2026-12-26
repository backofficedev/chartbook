"""A pinned structured table's display file and preview, which the lockfile names by their hashes (issue #359).

They are named beside the table's ``content_hash`` and never in it. A read
is given the file the lockfile names, or none.
"""

import json
import os
import stat
from pathlib import Path

import jsonschema
import pytest
from click.testing import CliRunner

from chartbook import built, hashing, lineage, lock, snapshot, standins, tables
from chartbook.cli import main
from chartbook.errors import AssetNotPinnedError
from chartbook.resolve import parse_asset_ref, pinned_companion, reads_only
from chartbook.store import FolderStore
from tests.test_tables import _commit, _drop_pin_snapshots, _events, _reader, _without_displays
from tests.test_tables import store, work  # noqa: F401 - fixtures

MADE_AT = ("2026-12-01T09:15:00.000000Z", "2026-12-02T09:15:00.000000Z", "2026-12-03T09:15:00.000000Z")
REF = "acme/mix:table/shown"
DEPENDENCIES = {
    "snapshot": '{ path = "../mix" }',
    "git": '{ git = "../mix" }',
    "git results": '{ git = "../mix", mode = "results" }',
    "path results": '{ path = "../mix", mode = "results" }',
}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _draw(folder: Path, text: str, preview: str = "", into: str = "out") -> None:
    _write(folder / into / "ts.tex", f"display {text}\n")
    _write(folder / into / "ts.svg", f"<svg>{preview or text}</svg>\n")


def _ignored(folder: Path) -> None:
    """Have git ignore the display file and the preview, as what a build draws anew each time is."""
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    _write(folder / "chartbook.toml", text.replace("./out/", "./ignored/"))
    _draw(folder, "one", into="ignored")
    _commit(folder, "Drawn by a build")


@pytest.fixture
def mix(work):  # noqa: F811
    """A pipeline of one table with its data, a display file and a preview, which git tracks."""
    folder = work / "mix"
    _write(
        folder / "chartbook.toml",
        '[project]\nid = "acme/mix"\n\n[tables.shown]\npath = "./out/ts.tex"\npreview_path = "./out/ts.svg"\n'
        'data_path = "./tables/ts.csv"\nkey_col = "k"\n',
    )
    _write(folder / "README.md", "# mix\n")
    _write(folder / ".gitignore", "/chartbook.lock\n/ignored/\n")
    _write(folder / "tables" / "ts.csv", "k,v\na,1\n")
    _draw(folder, "one")
    _commit(folder)
    return folder


def _again(store) -> FolderStore:  # noqa: F811
    """The store as another process opens it."""
    return FolderStore(store.root)


def _make(mix: Path, store, at: int = 0, **kwargs):  # noqa: F811
    return snapshot.make(mix, store=_again(store), made_at=MADE_AT[at], ask=False, **kwargs).snapshot


def _pinned(work, mix, store, how: str) -> Path:  # noqa: F811
    if how == "snapshot":
        _make(mix, store)
    reader = _reader(work, DEPENDENCIES[how], of="acme/mix")
    assert lock.pin(reader, _again(store)).problems == []
    return reader


def _record(reader: Path) -> dict:
    return lock.read_lock(reader).assets[REF]


def _kept_files(store, name: str) -> list:  # noqa: F811
    return sorted(path for path in (store.root / "snapshots").rglob(name) if path.is_file())


def _change_kept(path: Path, data: bytes) -> None:
    """Change a file a store keeps, which is read-only, with its time as it was."""
    was = path.stat()
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    path.write_bytes(data)
    os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))


def _replace_with_a_matching_record(store, which: str = "display", text: str = "somebody else's\n") -> None:  # noqa: F811
    """Put another file in the place of a table's stored display file, in every snapshot, and make its record say so."""
    for file in sorted((store.root / "snapshots").rglob("snapshot.json")):
        document = json.loads(file.read_text(encoding="utf-8"))
        for record in document["records"]:
            if which not in record:
                continue
            part = record[which]
            (kept,) = part["stored"]["files"]
            stored = file.parent.parent / kept["path"]
            _change_kept(stored, text.encode())
            made = hashing.hash_file(stored)
            part.update(content_hash=made.content_hash, size_bytes=made.size_bytes)
            kept.update(content_hash=made.content_hash, size_bytes=made.size_bytes)
        _change_kept(file, json.dumps(document).encode())
        snapshot.forget(file)


def _lose(store, name: str) -> None:  # noqa: F811
    for path in _kept_files(store, name):
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        path.unlink()


def _cli(*arguments: str):
    return CliRunner().invoke(main, list(arguments))


# What the lockfile holds


@pytest.mark.parametrize("how", DEPENDENCIES)
class TestTheLockfileNamesThem:
    def test_beside_the_tables_hash(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        record = _record(reader)
        for which, name in (("display", "ts.tex"), ("preview", "ts.svg")):
            made = hashing.hash_file(mix / "out" / name)
            assert record[which] == {"path": f"./out/{name}", "content_hash": made.content_hash, "size_bytes": made.size_bytes}
        document = json.loads((reader / "chartbook.lock").read_text(encoding="utf-8"))
        assert document["schema"] == "chartbook/lock/v4"
        jsonschema.validate(document, json.loads(lock.schema_path().read_text(encoding="utf-8")))
        assert record["display"]["content_hash"] in lock.read_lock(reader).hashes()
        # The table's own hash is its data's, and the dependency's is over those
        assert record["content_hash"] == hashing.hash_table({"path": "./out/ts.tex", "data_path": "./tables/ts.csv", "key_col": "k"}, mix)[1].content_hash
        (entry,) = lock.read_lock(reader).dependencies
        assert entry["pinned_hash"] == lock.pinned_hash([{"id": REF, "content_hash": record["content_hash"]}])

    def test_a_read_gives_each(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        _draw(mix, "two")  # the working folder is never read
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"
        assert tables.path(REF, project_dir=reader).name == "ts.tex"
        preview = pinned_companion(parse_asset_ref(REF, kind="table"), "preview", [reader])
        assert preview.read_text(encoding="utf-8") == "<svg>one</svg>\n"
        shown = _cli("path", REF, "--project-dir", str(reader))
        assert shown.exit_code == 0 and Path(shown.output.strip()).read_text(encoding="utf-8") == "display one\n"

    def test_a_pin_again_changes_nothing(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        before = (reader / "chartbook.lock").read_text(encoding="utf-8")
        held = sorted((store.root / "snapshots").rglob("snapshot.json"))
        for again in (lock.pin, lock.update):
            report = again(reader, store=_again(store))
            assert not report.written and _events(report, "kept") == {REF}
        assert (reader / "chartbook.lock").read_text(encoding="utf-8") == before
        assert sorted((store.root / "snapshots").rglob("snapshot.json")) == held

    def test_a_check_and_a_deep_check_pass(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        checked = lock.verify(reader, _again(store))
        assert checked.problems == [] and checked.warnings == []
        assert lineage.walk(reader, _again(store), rehash=True).gaps() == []


class TestALockfileNotOfChartBook:
    @pytest.mark.parametrize(
        "part", ["x", {"path": "./out/ts.tex"}, {"path": 3, "content_hash": "sha256:" + "0" * 64}, {"path": "", "content_hash": "sha256:0"},
                 {"path": "a", "content_hash": "sha256:0", "size_bytes": -1}],
    )
    def test_a_display_of_another_shape_is_refused(self, work, mix, store, part):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        path = reader / "chartbook.lock"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["inputs"]["records"][0]["display"] = part
        _write(path, json.dumps(document))
        with pytest.raises(lock.LockError, match="display"):
            lock.read_lock(reader)

    def test_a_path_that_reaches_outside_is_not_read(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        path = reader / "chartbook.lock"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["inputs"]["records"][0]["display"]["path"] = "../../ts.tex"
        _write(path, json.dumps(document))
        with pytest.raises(AssetNotPinnedError, match="not a plain path"):
            tables.path(REF, project_dir=reader)


# A file replaced in the store


@pytest.mark.parametrize("how", ["snapshot", "git"])
class TestAReplacedFile:
    """The stored file is another, and the snapshot's record was made to match."""

    def test_a_read_stops_and_gives_no_other(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        _replace_with_a_matching_record(store)
        with pytest.raises(AssetNotPinnedError) as error:
            tables.path(REF, project_dir=reader)
        assert error.value.reason == "not_in_store"
        assert "its display file ./out/ts.tex is pinned at sha256:" in str(error.value)
        assert "chartbook lock inputs" in str(error.value)
        # Its data is what was pinned, and reads
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1
        shown = _cli("path", REF, "--project-dir", str(reader))
        assert shown.exit_code != 0 and "display file" in shown.output

    def test_the_checks_say_it(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        _replace_with_a_matching_record(store)
        (problem,) = lock.verify(reader, _again(store)).problems
        assert problem.asset == REF and "display file ./out/ts.tex" in problem.message
        said = _cli("lock", "inputs", "--check", "--project-dir", str(reader))
        assert said.exit_code == 1 and "display file ./out/ts.tex" in said.output
        assert any("display file" in gap for _, gap in lineage.walk(reader, _again(store)).gaps())
        assert _cli("lineage", "--rehash", "--check", "--project-dir", str(reader)).exit_code == 1

    def test_the_preview_too(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        _replace_with_a_matching_record(store, "preview")
        with pytest.raises(AssetNotPinnedError, match="its preview file ./out/ts.svg is pinned at"):
            pinned_companion(parse_asset_ref(REF, kind="table"), "preview", [reader])
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"
        (problem,) = lock.verify(reader, _again(store)).problems
        assert "preview file ./out/ts.svg" in problem.message


class TestAFlippedByte:
    """The size and the record are as they were: only a check that reads the bytes can tell."""

    @pytest.mark.parametrize("name, which", [("ts.tex", "display"), ("ts.svg", "preview")])
    @pytest.mark.parametrize("how", DEPENDENCIES)
    def test_rehash_reads_it(self, work, mix, store, how, name, which):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        for kept in _kept_files(store, name):
            data = bytearray(kept.read_bytes())
            data[0] ^= 1
            _change_kept(kept, bytes(data))
        gaps = [gap for _, gap in lineage.walk(reader, _again(store), rehash=True).gaps()]
        assert len(gaps) == 1 and name in gaps[0] and "is no longer what its record says" in gaps[0]
        assert _cli("lineage", "--rehash", "--check", "--project-dir", str(reader)).exit_code == 1
        # Without it, names and sizes are compared and no byte is read, as for data
        assert lineage.walk(reader, _again(store)).gaps() == []


# A file the store has lost, or has in part


class TestALostFile:
    def test_of_a_snapshot_is_said_by_every_command(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        _lose(store, "ts.tex")
        with pytest.raises(AssetNotPinnedError, match="does not have it"):
            tables.path(REF, project_dir=reader)
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1
        assert lock.verify(reader, _again(store)).problems
        report = lock.pin(reader, _again(store))
        assert report.problems and "display file" in report.problems[0].detail
        assert not report.written

    def test_an_update_takes_no_snapshot_that_lost_it(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        _draw(mix, "two")
        _commit(mix, "Redraw")
        newest = _make(mix, store, 1)
        kept = Path(newest.path).parent.parent / "out" / "ts.tex"
        os.chmod(kept, stat.S_IREAD | stat.S_IWRITE)
        kept.unlink()
        before = (reader / "chartbook.lock").read_text(encoding="utf-8")
        report = lock.update(reader, store=_again(store))
        assert report.problems and "display file" in report.problems[0].detail
        assert (reader / "chartbook.lock").read_text(encoding="utf-8") == before
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"

    def test_a_file_in_part_is_not_read(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        for kept in _kept_files(store, "ts.tex"):
            _change_kept(kept, b"disp")
        monkeypatch.setattr("chartbook.store._found_whole", set())  # as another process, which has not looked yet
        with pytest.raises(AssetNotPinnedError) as error:
            tables.path(REF, project_dir=reader)
        assert error.value.reason == "not_synced" and "display file" in str(error.value)
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1

    @pytest.mark.parametrize("how", ["git", "git results", "path results"])
    def test_of_git_is_put_back_by_a_pin(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        before = (reader / "chartbook.lock").read_text(encoding="utf-8")
        _drop_pin_snapshots(_again(store))
        _make(mix, store)  # the data again, and the display with it
        _lose(store, "ts.tex")
        report = lock.pin(reader, _again(store))
        assert report.problems == [], report.problems
        assert (reader / "chartbook.lock").read_text(encoding="utf-8") == before
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"

    @pytest.mark.parametrize("how", ["git results", "path results"])
    def test_a_read_of_a_results_pin_gets_it_from_git(self, work, mix, store, how, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        monkeypatch.setenv("CHARTBOOK_STORE", str(work / "fresh"))
        with reads_only():
            assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"
        assert not _kept_files(FolderStore(work / "fresh"), "ts.tex")
        assert lock.verify(reader, FolderStore(work / "fresh"), read_results=True).problems == []
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"
        assert lock.verify(reader, FolderStore(work / "fresh"), fetch=True).problems == []

    def test_a_display_a_build_of_a_clone_drew_is_a_warning(self, work, mix, store, monkeypatch):  # noqa: F811
        """git does not hold it, so nothing puts it back: the data is met, and a check passes."""
        text = (mix / "chartbook.toml").read_text(encoding="utf-8").replace("./out/ts.tex", "./ignored/ts.tex")
        _write(mix / "chartbook.toml", text)
        _commit(mix, "Drawn by a build")
        reader = _reader(work, DEPENDENCIES["git"], of="acme/mix")
        lock.pin(reader, _again(store))
        assert "display" not in _record(reader) and "preview" in _record(reader)
        with pytest.raises(AssetNotPinnedError) as error:
            tables.path(REF, project_dir=reader)
        assert error.value.reason == "results_only_no_display"
        assert lock.verify(reader, _again(store)).problems == []
        # As a build of ChartBook's clone leaves it
        document = json.loads((reader / "chartbook.lock").read_text(encoding="utf-8"))
        document["inputs"]["records"][0]["display"] = {"path": "./ignored/ts.tex", "content_hash": "sha256:" + "1" * 64, "size_bytes": 3}
        _write(reader / "chartbook.lock", json.dumps(document, indent=2) + "\n")
        checked = lock.verify(reader, _again(store))
        assert checked.problems == [] and "git does not hold it" in checked.warnings[0].message
        report = lock.pin(reader, _again(store))
        assert report.problems == [] and _events(report, "display_away") == {REF}


class TestYourOwnBuild:
    """The store does not have the snapshot pinned, and has your own build of that commit: its data is the pinned data, its display file another."""

    @pytest.fixture
    def apart(self, work, mix, store, monkeypatch):  # noqa: F811
        _ignored(mix)
        reader = _pinned(work, mix, store, "snapshot")
        mine = FolderStore(work / "mine")
        monkeypatch.setenv("CHARTBOOK_STORE", str(mine.root))
        _draw(mix, "drawn here", into="ignored")
        snapshot.make(mix, store=mine, made_at=MADE_AT[1], ask=False)
        return reader, mine

    def test_it_is_not_given_for_the_pinned_one(self, apart):
        reader, mine = apart
        with pytest.raises(AssetNotPinnedError, match="your own build of .* drew another"):
            tables.path(REF, project_dir=reader)
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1

    def test_no_check_and_no_pin_fails_for_it(self, apart):
        reader, mine = apart
        checked = lock.verify(reader, _again(mine))
        assert checked.problems == [] and all("drew another" in warned.message for warned in checked.warnings)
        assert {warned.asset for warned in checked.warnings} == {REF}
        report = lock.pin(reader, _again(mine))
        assert report.problems == [] and not report.written
        (event,) = [event for event in report.events if event.asset == REF]  # one, for both files
        assert event.status == "display_away" and "Nor does it have its preview file" in event.detail
        said = _cli("lock", "inputs", "--check", "--project-dir", str(reader))
        assert said.exit_code == 0 and "warning:" in said.output

    def test_an_update_takes_it_and_says_so(self, apart):
        reader, mine = apart
        report = lock.update(reader, store=_again(mine))
        assert _events(report, "redrawn") == {REF}
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display drawn here\n"


# Drawn again upstream, over the same data


class TestARedraw:
    def _redraw(self, mix, store, how: str, preview: str = "") -> None:  # noqa: F811
        _draw(mix, "two" if not preview else "one", preview or "two")
        _commit(mix, "Redraw")
        if how == "snapshot":
            _make(mix, store, 1)

    @pytest.mark.parametrize("how", DEPENDENCIES)
    def test_a_pin_stays_and_an_update_moves(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        was = _record(reader)
        self._redraw(mix, store, how)
        # A newer snapshot is there, and the pin has not moved: the pinned one is read
        report = lock.pin(reader, _again(store))
        assert not report.written and report.problems == []
        if how in ("snapshot", "path results"):  # a git pin asks its repository only for an update
            (event,) = [event for event in report.events if event.asset == REF]
            assert event.status == "stale" and event.detail == "its display and preview files, and not its data"
        assert _record(reader) == was
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"

        said = _cli("lock", "inputs", "--update", "--project-dir", str(reader))
        assert said.exit_code == 0, said.output
        assert "1 drawn again upstream, with the same data" in said.output
        assert "its display file, sha256:" in said.output and "its preview file, sha256:" in said.output
        now = _record(reader)
        assert now["content_hash"] == was["content_hash"]
        assert now["display"]["content_hash"] == hashing.hash_file(mix / "out" / "ts.tex").content_hash
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display two\n"
        assert lock.verify(reader, _again(store)).problems == []
        report = lock.update(reader, store=_again(store))
        assert not report.written and _events(report, "kept") == {REF}

    def test_a_preview_alone(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        self._redraw(mix, store, "snapshot", preview="another")
        (event,) = [event for event in lock.pin(reader, _again(store)).events if event.status == "stale"]
        assert event.detail == "its preview file, and not its data"
        (event,) = [event for event in lock.update(reader, store=_again(store)).events if event.status == "redrawn"]
        assert "preview" in event.detail and "display" not in event.detail
        assert event.new == hashing.hash_file(mix / "out" / "ts.svg").content_hash

    def test_a_display_no_longer_drawn_is_let_go_by_an_update(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        (mix / "out" / "ts.tex").unlink()
        _commit(mix, "No display")
        _make(mix, store, 1)
        (event,) = [event for event in lock.update(reader, store=_again(store)).events if event.status == "redrawn"]
        assert "its display file is not in what this moved to" in event.detail
        assert "display" not in _record(reader) and "preview" in _record(reader)
        with pytest.raises(AssetNotPinnedError) as error:
            tables.path(REF, project_dir=reader)
        assert error.value.reason == "results_only_no_display"

    def test_gc_keeps_the_pinned_drawing(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        self._redraw(mix, store, "snapshot")
        lock.run_gc(lock.plan_gc(_again(store), recent_seconds=0, keep_days=0), _again(store))
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"

    def test_a_lockfile_merged_from_two_is_a_gap(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        one = _record(reader)["display"]
        self._redraw(mix, store, "snapshot")
        lock.update(reader, store=_again(store))
        path = reader / "chartbook.lock"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["inputs"]["records"][0]["display"] = one  # of the other branch
        _write(path, json.dumps(document, indent=2) + "\n")
        (gap,) = snapshot.lineage_gaps(reader, _again(store))
        assert "the display file the lockfile names is not the one its snapshot" in gap


# A lockfile written before


@pytest.mark.parametrize("how", DEPENDENCIES)
class TestALockfileWrittenBefore:
    def test_it_reads_and_checks_as_it_did(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        _without_displays(reader)
        assert tables.path(REF, project_dir=reader).read_text(encoding="utf-8") == "display one\n"
        checked = lock.verify(reader, _again(store))
        assert checked.problems == [] and checked.warnings == []

    def test_the_next_pin_names_them_and_says_so(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        written = (reader / "chartbook.lock").read_text(encoding="utf-8")
        _without_displays(reader)
        said = _cli("lock", "inputs", "--project-dir", str(reader))
        assert said.exit_code == 0, said.output
        assert "1 already pinned" in said.output and "1 table has its display file or preview recorded in the lockfile now" in said.output
        assert json.loads((reader / "chartbook.lock").read_text(encoding="utf-8")) == json.loads(written)
        report = lock.pin(reader, _again(store))
        assert not report.written and report.companions_now == []

    def test_it_takes_those_of_the_pin_and_not_newer_ones(self, work, mix, store, how):  # noqa: F811
        reader = _pinned(work, mix, store, how)
        one = _record(reader)["display"]
        _without_displays(reader)
        _draw(mix, "two")
        _commit(mix, "Redraw")
        _make(mix, store, 1)
        lock.pin(reader, _again(store))
        assert _record(reader)["display"] == one


class TestALockfileWrittenBeforeAndABuild:
    def test_naming_them_is_no_change_to_what_a_build_read(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        named = (reader / "chartbook.lock").read_text(encoding="utf-8")
        _without_displays(reader)
        path = reader / "chartbook.lock"
        note = built._as_it_is(path, is_root_lock=True)
        _write(path, named)
        assert not built._is_another(path, note, None, is_root_lock=True)
        # Another display is: the build may have read the one before
        note = built._as_it_is(path, is_root_lock=True)
        document = json.loads(named)
        document["inputs"]["records"][0]["display"]["content_hash"] = "sha256:" + "2" * 64
        _write(path, json.dumps(document, indent=2) + "\n")
        assert built._is_another(path, note, None, is_root_lock=True)

    def test_where_the_pinned_snapshot_is_gone_no_other_file_is_named(self, work, mix, store):  # noqa: F811
        _ignored(mix)
        reader = _pinned(work, mix, store, "snapshot")
        before = _without_displays(reader)
        mine = FolderStore(work / "mine")
        _draw(mix, "drawn here", into="ignored")
        snapshot.make(mix, store=mine, made_at=MADE_AT[1], ask=False)
        lock.pin(reader, _again(mine))
        assert (reader / "chartbook.lock").read_text(encoding="utf-8") == before


def test_a_part_synced_display_stops_no_stand_in(work, mix, store, monkeypatch):  # noqa: F811
    """What a build of yours is compared by is the data."""
    reader = _pinned(work, mix, store, "snapshot")
    taken = _make(mix, store)
    for kept in _kept_files(store, "ts.tex"):
        _change_kept(kept, b"disp")
    monkeypatch.setattr("chartbook.store._found_whole", set())
    found = standins.compare(taken, lock.read_lock(reader).assets, _again(store))
    assert set(found.met) == {REF} and not found.unmet
