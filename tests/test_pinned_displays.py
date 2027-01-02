"""A pinned structured table's display file and preview, which the lockfile names by their hashes (issue #359).

They are named beside the table's ``content_hash`` and never in it. A read
is given the file the lockfile names, or none; and one the store cannot give
stops that read alone, since nothing else needs it.
"""

import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import built, config, hashing, lineage, lock, snapshot, standins, tables
from chartbook.cli import main
from chartbook.errors import AssetNotPinnedError
from chartbook.resolve import parse_asset_ref, pinned_companion, reads_only
from chartbook.store import FolderStore
from tests.fixtures import commit_pipeline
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
    return sorted(path for kept in ("snapshots", "increments") for path in (store.root / kept).rglob(name) if path.is_file())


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


def _commands(said: str) -> list[str]:
    """The chartbook commands a message gives, in its order."""
    return re.findall(r"`(chartbook [^`]*)`", said)


def _warned(output: str) -> int:
    """How many display files are said to be gone, each in one line and once, with one line after them on what goes on."""
    lines = [line for line in output.splitlines() if "warning: " in line and "/ts." in line]
    assert len(lines) == len(set(lines)) and output.count("(tables.path) stops") == bool(lines), output
    return len(lines)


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
        from chartbook.run import in_its_folder

        reader = _pinned(work, mix, store, how)
        _replace_with_a_matching_record(store)
        with pytest.raises(AssetNotPinnedError) as error:
            tables.path(REF, project_dir=reader)
        assert error.value.reason == "not_in_store"
        assert "does not have its display file ./out/ts.tex (pinned at sha256:" in str(error.value)
        assert _commands(str(error.value)) == [
            "chartbook snapshot" if how == "snapshot" else f"chartbook lock inputs{in_its_folder(reader)}",
        ]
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
        with pytest.raises(AssetNotPinnedError, match="does not have its preview file ./out/ts.svg"):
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
        with pytest.raises(AssetNotPinnedError, match="does not have its display file"):
            tables.path(REF, project_dir=reader)
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1
        checked = lock.verify(reader, _again(store))
        assert [problem.kind for problem in checked.problems] == ["display"] and checked.stops == []
        report = lock.pin(reader, _again(store))
        assert report.problems == [] and not report.written
        assert _events(report, "kept") == {REF} and _events(report, "display_away") == {REF}

    def test_a_first_pin_takes_the_data_and_warns(self, work, mix, store):  # noqa: F811
        _make(mix, store)
        _lose(store, "ts.tex")
        reader = _reader(work, DEPENDENCIES["snapshot"], of="acme/mix")
        said = _cli("lock", "inputs", "--project-dir", str(reader))
        assert said.exit_code == 0 and "1 pinned" in said.output and _warned(said.output) == 1
        assert _record(reader)["display"]["content_hash"] == hashing.hash_file(mix / "out" / "ts.tex").content_hash
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1

    def test_an_update_moves_to_the_newer_data_and_warns(self, work, mix, store):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        _draw(mix, "two")
        _commit(mix, "Redraw")
        newest = _make(mix, store, 1)
        kept = Path(newest.path).parent.parent / "out" / "ts.tex"
        os.chmod(kept, stat.S_IREAD | stat.S_IWRITE)
        kept.unlink()
        said = _cli("lock", "inputs", "--update", "--project-dir", str(reader))
        assert said.exit_code == 0 and _warned(said.output) == 1
        assert _record(reader)["display"]["content_hash"] == hashing.hash_file(mix / "out" / "ts.tex").content_hash
        with pytest.raises(AssetNotPinnedError, match="does not have its display file"):
            tables.path(REF, project_dir=reader)  # and never the one before
        # That one is in the store still, and the lockfile that names it is not in git
        assert "restoring chartbook.lock" not in said.output

    @pytest.mark.parametrize("earlier", [False, True], ids=["named", "a lockfile of 0.8.0"])
    def test_an_update_that_leaves_one_that_reads_says_how_to_go_back(self, work, mix, store, earlier, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        if earlier:
            _without_displays(reader)
        _commit(reader, "Pins")
        _draw(mix, "two")
        _write(mix / "tables" / "ts.csv", "k,v\na,2\n")
        _commit(mix, "Redraw")
        kept = Path(_make(mix, store, 1).path).parent.parent / "out" / "ts.tex"
        os.chmod(kept, stat.S_IREAD | stat.S_IWRITE)
        kept.unlink()
        said = _at(monkeypatch, reader, "chartbook lock inputs --update")
        assert said.exit_code == 0 and _warned(said.output) == 1, said.output
        line = "\n  The display file pinned before is still in the store: restoring chartbook.lock from git goes back to it.\n"
        assert said.output.count(line) == 1, said.output
        # Said by the update that left it, and by no pin after
        assert "restoring" not in _at(monkeypatch, reader, "chartbook lock inputs").output
        _git_out(reader, "checkout", "--", "chartbook.lock")
        assert _shown(reader) == "display one\n" and tables.load(REF, project_dir=reader)["a/v"].value == 1

    def test_an_update_from_one_lost_too_does_not_say_to_go_back(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        _commit(reader, "Pins")
        _draw(mix, "two")
        _commit(mix, "Redraw")
        _make(mix, store, 1)
        _lose(store, "ts.tex")
        said = _at(monkeypatch, reader, "chartbook lock inputs --update")
        assert said.exit_code == 0 and _warned(said.output) == 1 and "restoring" not in said.output

    def test_a_file_in_part_is_not_read(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        for kept in _kept_files(store, "ts.tex"):
            _change_kept(kept, b"disp")
        monkeypatch.setattr("chartbook.store._found_whole", set())  # as another process, which has not looked yet
        with pytest.raises(AssetNotPinnedError) as error:
            tables.path(REF, project_dir=reader)
        assert error.value.reason == "not_synced" and "display file" in str(error.value)
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1

    def test_a_build_goes_on_with_a_file_in_part(self, work, mix, store, monkeypatch):  # noqa: F811
        _make(mix, store)
        reader = _building_reader(work, DEPENDENCIES["snapshot"])
        assert _at(monkeypatch, reader, "chartbook run").exit_code == 0
        for kept in _kept_files(store, "ts.tex"):
            _change_kept(kept, b"disp")
        monkeypatch.setattr("chartbook.store._found_whole", set())
        ran = _at(monkeypatch, reader, "chartbook run")
        assert ran.exit_code == 0 and _warned(ran.output) == 1 and "its sync may not have finished" in ran.output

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
        assert checked.problems == [] and "Git does not hold it" in checked.warnings[0].message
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
        with pytest.raises(AssetNotPinnedError, match="pins the one the store has, of your own build of"):
            tables.path(REF, project_dir=reader)
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1

    def test_no_check_and_no_pin_fails_for_it(self, apart):
        reader, mine = apart
        checked = lock.verify(reader, _again(mine))
        assert checked.problems == [] and all("of your own build of" in warned.message for warned in checked.warnings)
        assert {warned.asset for warned in checked.warnings} == {REF}
        report = lock.pin(reader, _again(mine))
        assert report.problems == [] and not report.written
        (event,) = [event for event in report.events if event.status == "display_away"]  # one, for both files
        assert event.asset == REF and "Its preview file ./ignored/ts.svg is missing too" in event.detail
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

    def test_a_read_of_another_builds_file_says_so(self, work, mix, store, monkeypatch, capsys):  # noqa: F811
        """The data is the pinned data, so the read passed, and gave what another build of the commit had drawn."""
        _ignored(mix)
        reader = _pinned(work, mix, store, "snapshot")
        _without_displays(reader)
        tables.path(REF, project_dir=reader)
        assert "from the build of" not in capsys.readouterr().err
        mine = _machine(monkeypatch, work, "mine")
        _draw(mix, "drawn here", into="ignored")
        snapshot.make(mix, store=mine, made_at=MADE_AT[1], ask=False)
        for _ in range(2):
            assert "drawn here" in tables.path(REF, project_dir=reader).read_text(encoding="utf-8")
        assert capsys.readouterr().err.count("and not from the snapshot pinned") == 1


def test_a_part_synced_display_stops_no_stand_in(work, mix, store, monkeypatch):  # noqa: F811
    """What a build of yours is compared by is the data."""
    reader = _pinned(work, mix, store, "snapshot")
    taken = _make(mix, store)
    for kept in _kept_files(store, "ts.tex"):
        _change_kept(kept, b"disp")
    monkeypatch.setattr("chartbook.store._found_whole", set())
    found = standins.compare(taken, lock.read_lock(reader).assets, _again(store))
    assert set(found.met) == {REF} and not found.unmet


# What goes on without it, and what each message gives: through the commands themselves


#: A build that draws a table's display file anew each time it runs, as one with a time or a random draw in it does
DRAWS = '''import pathlib, uuid
out = pathlib.Path("{into}")
out.mkdir(exist_ok=True)
(out / "ts.tex").write_text(f"drawn {{uuid.uuid4().hex}}\\n", encoding="utf-8", newline="\\n")
(out / "ts.svg").write_text("<svg>one</svg>\\n", encoding="utf-8", newline="\\n")
'''


def _with_a_build(folder: Path, script: str = "pass\n", also: str = "") -> None:
    """Give a pipeline a build, of its own script, and commit it."""
    _write(folder / "make.py", script)
    text = (folder / "chartbook.toml").read_text(encoding="utf-8")
    _write(folder / "chartbook.toml", f"{text}{also}\n[scripts]\nbuild = '''\"{sys.executable}\" make.py'''\n")
    _commit(folder, "A build")


def _drawing(mix: Path, into: str = "out") -> Path:
    """Have the pipeline's build draw its display file anew each time; into ``ignored``, git does not have it."""
    if into == "ignored":
        _ignored(mix)
    _with_a_build(mix, DRAWS.format(into=into))
    return mix


def _building_reader(work: Path, dependency: str) -> Path:  # noqa: F811
    """A pipeline that reads the table's data in a build, makes an output, and can have a snapshot."""
    reader = _reader(work, dependency, of="acme/mix")
    _write(reader / ".gitignore", "/_output/\n")
    _with_a_build(
        reader,
        "import pathlib\npathlib.Path('_output').mkdir(exist_ok=True)\npathlib.Path('_output/o.csv').write_text('a\\n1\\n')\n",
        also='\n[models.o]\npath = "./_output/o.csv"\n',
    )
    return reader


def _at(monkeypatch, folder: Path, command: str):
    """Run a command as it is written, in a folder."""
    words = shlex.split(command)
    assert words[0] == "chartbook"
    monkeypatch.chdir(folder)
    return _cli(*words[1:])


def _machine(monkeypatch, work: Path, name: str) -> FolderStore:  # noqa: F811
    """Another machine: a store, a git cache and a cache of its own."""
    for variable in ("STORE", "GIT_CACHE", "CACHE"):
        monkeypatch.setenv(f"CHARTBOOK_{variable}", str(work / name / variable.lower()))
    return FolderStore(work / name / "store")


def _name_another(reader: Path) -> None:
    """Have the lockfile name a display file that is nowhere here, as one a build of a clone drew on another machine."""
    path = reader / "chartbook.lock"
    document = json.loads(path.read_text(encoding="utf-8"))
    for record in document["inputs"]["records"]:
        record["display"].update(content_hash="sha256:" + "1" * 64, size_bytes=3)
    _write(path, json.dumps(document, indent=2) + "\n")


def _shown(reader: Path) -> str:
    return tables.path(REF, project_dir=reader).read_text(encoding="utf-8")


def _checked(monkeypatch, reader: Path):
    return _at(monkeypatch, reader, "chartbook lock inputs --check")


@pytest.mark.parametrize("how", ["snapshot", "git"])
class TestOnlyAReadOfItStops:
    @pytest.fixture
    def reader(self, work, mix, store, how, monkeypatch):  # noqa: F811
        if how == "snapshot":
            _make(mix, store)
        reader = _building_reader(work, DEPENDENCIES[how])
        assert _at(monkeypatch, reader, "chartbook run").exit_code == 0
        if how == "snapshot":
            _lose(store, "ts.tex")
        else:
            _name_another(reader)  # one git does not hold, so that no run puts it back
        _commit(reader, "Pins")
        return reader

    @pytest.mark.parametrize("command", ["chartbook run", "chartbook run --frozen", "chartbook run --upstream"])
    def test_a_build_goes_on_and_warns_each_time(self, reader, how, command, monkeypatch):
        for _ in range(2):
            ran = _at(monkeypatch, reader, command)
            assert ran.exit_code == 0 and _warned(ran.output) == 1, ran.output
            assert "\n  The data of this table is read as before" in ran.output
        if "--frozen" in command:
            assert "acme/reader: warning: acme/mix:table/shown: " in ran.output
            assert ", the data of all in the store" in ran.output
        with pytest.raises(AssetNotPinnedError, match="does not have its display file"):
            tables.path(REF, project_dir=reader)
        asked = _at(monkeypatch, reader, f"chartbook path {REF}")
        assert asked.exit_code == 1 and "does not have its display file" in asked.output
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1
        checked = _checked(monkeypatch, reader)
        assert checked.output.count("does not have its display file") == 1
        assert checked.exit_code == (how == "snapshot")  # a command can bring that one back

    def test_both_lost_are_said_together(self, reader, how, monkeypatch, store):  # noqa: F811
        _lose(store, "ts.svg")
        if how == "git":
            _write(reader / "chartbook.lock", (reader / "chartbook.lock").read_text(encoding="utf-8").replace(
                _record(reader)["preview"]["content_hash"], "sha256:" + "2" * 64,
            ))
        said = _at(monkeypatch, reader, "chartbook run")
        assert said.exit_code == 0 and _warned(said.output) == 1 and "Its preview file ./out/ts.svg is missing too" in said.output

    def test_a_snapshot_is_made(self, reader, how, monkeypatch, store):  # noqa: F811
        for command in ("chartbook run --snapshot", "chartbook snapshot --as-is", "chartbook snapshot --as-is --deep"):
            made = _at(monkeypatch, reader, command)
            assert made.exit_code == 0 and _warned(made.output) == 1, made.output
        assert any(taken.pipeline == "acme/reader" for taken in snapshot.all_snapshots(_again(store)))

    def test_an_audit_reads_no_display(self, reader, how, monkeypatch):
        said = _at(monkeypatch, reader, "chartbook audit")
        assert said.exit_code == 0 and "display file" not in said.output, said.output

    def test_the_lineage_says_it_once(self, reader, how, monkeypatch, store):  # noqa: F811
        gaps = lineage.walk(reader, _again(store)).gaps()
        assert len(gaps) == (how == "snapshot"), gaps


@pytest.mark.parametrize("into", ["out", "ignored"])
def test_two_machines_whose_builds_draw_it_differently(work, mix, monkeypatch, into):  # noqa: F811
    """Its build draws the file anew each time, whether git tracks it or ignores it: the second machine is not sent round in a circle."""
    _drawing(mix, into)
    _machine(monkeypatch, work, "a")
    reader = _building_reader(work, DEPENDENCIES["git"])
    assert _at(monkeypatch, reader, "chartbook run").exit_code == 0
    drawn = _shown(reader)
    assert drawn.startswith("drawn ")
    _commit(reader, "Pinned on a")

    _machine(monkeypatch, work, "b")
    ran = _at(monkeypatch, reader, "chartbook run")
    assert ran.exit_code == 0 and _warned(ran.output) == 1, ran.output
    assert "puts it back" not in ran.output and "Git does not hold it" in ran.output
    with pytest.raises(AssetNotPinnedError, match="does not have its display file"):
        tables.path(REF, project_dir=reader)
    assert tables.load(REF, project_dir=reader)["a/v"].value == 1
    checked = _checked(monkeypatch, reader)
    assert checked.exit_code == 0 and _warned(checked.output) == 1
    # What it gives, as it is written
    given = _commands(checked.output)
    assert given == ["chartbook lock inputs --update acme/mix", "chartbook run"]
    for command in given:
        assert _at(monkeypatch, reader, command).exit_code == 0
    checked = _checked(monkeypatch, reader)
    assert checked.exit_code == 0 and _warned(checked.output) == 0, checked.output
    assert _shown(reader).startswith("drawn ") and _shown(reader) != drawn


class TestWhatIsGivenWorks:
    """Each command a message gives, run as it is written, where it says."""

    def _gone(self, monkeypatch, reader: Path, *given: str, exit_code: int = 1) -> str:
        """What a check says of a display file that is gone, which gives these commands and no other."""
        checked = _checked(monkeypatch, reader)
        assert checked.exit_code == exit_code and _commands(checked.output) == list(given), checked.output
        return checked.output

    def _met(self, monkeypatch, reader: Path, store) -> None:  # noqa: F811
        checked = _checked(monkeypatch, reader)
        assert checked.exit_code == 0 and _warned(checked.output) == 0, checked.output
        assert lineage.walk(reader, _again(store), rehash=True).gaps() == []

    @pytest.mark.parametrize("how", ["git", "git results", "path results"])
    @pytest.mark.parametrize("command", ["chartbook lock inputs", "chartbook run"])
    def test_put_back_from_git(self, work, mix, store, how, command, monkeypatch):  # noqa: F811
        """By its bytes at the commit pinned, though ChartBook's own copy was built since and drew another."""
        _drawing(mix)
        reader = _building_reader(work, DEPENDENCIES[how])
        lock.pin(reader, _again(store))
        assert _shown(reader) == "display one\n"
        assert _at(monkeypatch, reader, "chartbook run").exit_code == 0
        before = (reader / "chartbook.lock").read_text(encoding="utf-8")
        _lose(store, "ts.tex")
        assert "puts it back from git" in self._gone(monkeypatch, reader, "chartbook lock inputs")
        said = _at(monkeypatch, reader, command)
        assert said.exit_code == 0 and _warned(said.output) == 0, said.output
        assert (reader / "chartbook.lock").read_text(encoding="utf-8") == before
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    def test_where_no_clone_is_here(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "git")
        _lose(store, "ts.tex")
        monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(work / "no_clone"))
        said = self._gone(monkeypatch, reader, "chartbook lock inputs")
        assert "where it can reach the repository" in said
        assert _at(monkeypatch, reader, "chartbook lock inputs").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    def test_where_its_folder_is_not_here(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "path results")
        _lose(store, "ts.tex")
        mix.rename(work / "away")
        self._gone(monkeypatch, reader, "chartbook lock inputs")
        (work / "away").rename(mix)
        assert _at(monkeypatch, reader, "chartbook lock inputs").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    def test_a_snapshot_whose_folder_is_not_here(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        _lose(store, "ts.tex")
        mix.rename(work / "away")
        assert "only its owner can give it" in self._gone(monkeypatch, reader, "chartbook snapshot")
        assert _at(monkeypatch, work / "away", "chartbook snapshot").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    def test_a_snapshot_again_in_its_folder(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "snapshot")
        _lose(store, "ts.tex")
        said = self._gone(monkeypatch, reader, "chartbook snapshot")
        assert f"in {mix}, with {_git_out(mix, 'rev-parse', 'HEAD')[:7]} checked out" in said
        assert _at(monkeypatch, mix, "chartbook snapshot").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    @pytest.mark.parametrize("dependency", [DEPENDENCIES["snapshot"], "{}"], ids=["by its path", "by its ID"])
    def test_a_snapshot_again_after_a_later_build(self, work, mix, store, dependency, monkeypatch):  # noqa: F811
        """Its folder has moved on, and what git ignores there is of the later build: no snapshot says that is the earlier commit's."""
        _git_out(mix, "config", "core.autocrlf", "false")  # Git for Windows gives a file other line ends when it is checked out
        _with_a_build(
            mix, "import pathlib, shutil\npathlib.Path('ignored').mkdir(exist_ok=True)\nshutil.copyfile('source.csv', 'ignored/d.csv')\n",
            also='\n[files.d]\npath = "./ignored/d.csv"\n',
        )
        made = {}
        for number, text in (("one", "x\n1\n"), ("two", "x\n2222\n")):
            _write(mix / "source.csv", text)
            _draw(mix, number)
            _commit(mix, number)
            assert _at(monkeypatch, mix, "chartbook run").exit_code == 0
            assert _at(monkeypatch, mix, "chartbook snapshot").exit_code == 0
            made[_git_out(mix, "rev-parse", "HEAD")] = hashing.hash_file(mix / "ignored" / "d.csv").content_hash
            if number == "one":
                reader = _reader(work, dependency, of="acme/mix")
                assert _at(monkeypatch, reader, "chartbook lock inputs").exit_code == 0
        first = next(iter(made))
        (kept,) = [path for path in _kept_files(store, "ts.tex") if "display one" in path.read_text(encoding="utf-8")]
        os.chmod(kept, stat.S_IREAD | stat.S_IWRITE)
        kept.unlink()
        said = _checked(monkeypatch, reader)
        assert said.exit_code == 1 and "--as-is" not in said.output

        _git_out(mix, "checkout", "--quiet", first)

        def true_ones() -> int:
            taken = [one for one in snapshot.all_snapshots(_again(store)) if one.pipeline == "acme/mix"]
            assert all(one.assets["file/d"]["content_hash"] == made[one.commit] for one in taken)
            return len(taken)

        refused = _at(monkeypatch, mix, "chartbook snapshot")
        assert refused.exit_code == 1 and "chartbook run" in refused.output, refused.output
        assert true_ones() == 2
        # What the refusal gives, and then the snapshot
        assert _at(monkeypatch, mix, "chartbook run").exit_code == 0
        assert _at(monkeypatch, mix, "chartbook snapshot").exit_code == 0
        assert true_ones() == 3
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    def test_an_update_where_a_newer_snapshot_has_one(self, work, mix, store, monkeypatch):  # noqa: F811
        _ignored(mix)
        reader = _pinned(work, mix, store, "snapshot")
        _lose(store, "ts.tex")
        _draw(mix, "two", into="ignored")
        _make(mix, store, 1)
        self._gone(monkeypatch, reader, "chartbook lock inputs --update acme/mix", exit_code=0)
        assert _at(monkeypatch, reader, "chartbook lock inputs --update acme/mix").exit_code == 0
        assert _shown(reader) == "display two\n"
        self._met(monkeypatch, reader, store)

    def test_only_its_owner(self, work, mix, store, monkeypatch):  # noqa: F811
        """git does not hold it, and no newer snapshot does: an update is given only after the owner's snapshot, and works after it."""
        _drawing(mix, "ignored")
        assert _at(monkeypatch, mix, "chartbook run").exit_code == 0
        assert _at(monkeypatch, mix, "chartbook snapshot").exit_code == 0
        reader = _building_reader(work, DEPENDENCIES["snapshot"])
        assert _at(monkeypatch, reader, "chartbook run").exit_code == 0
        drawn = _shown(reader)
        _lose(store, "ts.tex")
        said = self._gone(monkeypatch, reader, "chartbook snapshot", "chartbook lock inputs --update acme/mix", exit_code=0)
        assert "only its owner can give it" in said
        assert _at(monkeypatch, mix, "chartbook run --force").exit_code == 0
        assert _at(monkeypatch, mix, "chartbook snapshot").exit_code == 0
        assert _at(monkeypatch, reader, "chartbook lock inputs --update acme/mix").exit_code == 0
        assert _shown(reader).startswith("drawn ") and _shown(reader) != drawn
        self._met(monkeypatch, reader, store)

    def test_your_own_build_in_its_place(self, work, mix, store, monkeypatch):  # noqa: F811
        _ignored(mix)
        reader = _pinned(work, mix, store, "snapshot")
        mine = _machine(monkeypatch, work, "mine")
        _draw(mix, "drawn here", into="ignored")
        _make(mix, mine, 1)
        self._gone(monkeypatch, reader, "chartbook lock inputs --update acme/mix", exit_code=0)
        assert _at(monkeypatch, reader, "chartbook lock inputs --update acme/mix").exit_code == 0
        assert _shown(reader) == "display drawn here\n"
        self._met(monkeypatch, reader, mine)

    def test_a_commit_git_no_longer_has(self, work, mix, store, monkeypatch):  # noqa: F811
        reader = _pinned(work, mix, store, "path results")
        _write(mix / "README.md", "# another history\n")
        for words in (("add", "-A"), ("commit", "--quiet", "--amend", "-m", "Another"), ("reflog", "expire", "--expire=now", "--all"), ("gc", "--quiet", "--prune=now")):
            _git_out(mix, *words)
        _lose(store, "ts.tex")
        assert "no longer has" in self._gone(monkeypatch, reader, "chartbook lock inputs --update acme/mix")
        assert _at(monkeypatch, reader, "chartbook lock inputs --update acme/mix").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    @pytest.mark.parametrize("how", ["git results", "path results"])
    def test_a_lockfile_that_names_what_git_never_had(self, work, mix, store, how, monkeypatch):  # noqa: F811
        """git tracks the path at the commit pinned, with other bytes: putting it back is not given."""
        reader = _pinned(work, mix, store, how)
        _name_another(reader)
        assert "Git holds another file" in self._gone(monkeypatch, reader, "chartbook lock inputs --update acme/mix")
        assert _at(monkeypatch, reader, "chartbook lock inputs --update acme/mix").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)

    def test_one_kept_in_git_lfs(self, work, mix, store, monkeypatch):  # noqa: F811
        """One machine has the file git's pointer stands for; the other has the pointer, until ``git lfs pull``."""
        file = mix / "out" / "ts.tex"
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize {file.stat().st_size}\n"
        _write(file, pointer)
        _commit(mix, "Kept in LFS")
        _write(file, "display one\n")
        reader = _reader(work, DEPENDENCIES["path results"], of="acme/mix")
        lock.pin(reader, _again(store))
        assert _record(reader)["display"]["content_hash"] == f"sha256:{digest}"
        other = _machine(monkeypatch, work, "other")
        _write(file, pointer)
        assert _at(monkeypatch, reader, "chartbook lock inputs").exit_code == 0
        said = self._gone(monkeypatch, reader, "chartbook lock inputs")
        assert f"`git lfs pull` in {mix}" in said
        _write(file, "display one\n")  # what the pull does
        assert _at(monkeypatch, reader, "chartbook lock inputs").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, other)

    def test_one_whose_bytes_changed(self, work, mix, store, monkeypatch):  # noqa: F811
        """Of its size, so only a read of it can tell: it is not handed out, and what the message gives brings the pinned one back."""
        reader = _pinned(work, mix, store, "git")
        kept = _kept_files(store, "ts.tex")
        for path in kept:
            _change_kept(path, b"display 0ne\n")
        with pytest.raises(AssetNotPinnedError, match="was changed") as error:
            tables.path(REF, project_dir=reader)
        assert tables.load(REF, project_dir=reader)["a/v"].value == 1
        assert _commands(str(error.value)) == ["chartbook lock inputs --check"]
        (named,) = [path for path in kept if str(path) in str(error.value)]
        os.chmod(named, stat.S_IREAD | stat.S_IWRITE)
        named.unlink()
        self._gone(monkeypatch, reader, "chartbook lock inputs")
        assert _at(monkeypatch, reader, "chartbook lock inputs").exit_code == 0
        assert _shown(reader) == "display one\n"
        self._met(monkeypatch, reader, store)


def _git_out(folder: Path, *words: str) -> str:
    asked = subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-C", str(folder), *words],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    return asked.stdout.strip()


# What gc keeps


@pytest.mark.parametrize("how", ["git", "git results", "path results"])
def test_gc_lets_the_owners_old_snapshot_go_where_the_pins_own_has_the_display(work, mix, store, how):  # noqa: F811
    """The owner's holds other assets too: naming a display does not keep those."""
    text = (mix / "chartbook.toml").read_text(encoding="utf-8")
    _write(mix / "chartbook.toml", text + '\n[models.big]\npath = "./ignored/big.bin"\n')
    _commit(mix, "A large model")
    _write(mix / "ignored" / "big.bin", "one" * 1000)
    old = _make(mix, store, complete=True)
    reader = _reader(work, DEPENDENCIES[how], of="acme/mix")
    lock.pin(reader, _again(store))
    for at in (1, 2):
        _draw(mix, str(at))
        _write(mix / "ignored" / "big.bin", str(at) * 1000)
        _commit(mix, "Redraw")
        _make(mix, store, at, complete=True)
    lock.run_gc(lock.plan_gc(_again(store), recent_seconds=0, keep_days=0), _again(store))
    assert not Path(old.path).exists()
    assert len(_kept_files(store, "big.bin")) == 1  # the newest's
    assert _shown(reader) == "display one\n"
    assert lineage.walk(reader, _again(store), rehash=True).gaps() == []


# The display of a lockfile that did not name it


def test_an_earlier_lockfile_gains_the_display_it_was_read_with(work, mix, store, monkeypatch):  # noqa: F811
    """ChartBook's copy of the repository was built again since, for this pipeline or another, and drew another."""
    _drawing(mix)
    reader = _building_reader(work, DEPENDENCIES["git"])
    assert _at(monkeypatch, reader, "chartbook run").exit_code == 0
    drawn = _shown(reader)
    named = _record(reader)["display"]
    _without_displays(reader)
    _commit(reader, "An earlier lockfile")
    assert _shown(reader) == drawn
    assert _at(monkeypatch, reader, "chartbook run --force").exit_code == 0  # its copy of mix is built again
    assert _record(reader)["display"] == named
    assert _shown(reader) == drawn
    _commit(reader, "Named")
    assert _at(monkeypatch, reader, "chartbook snapshot").exit_code == 0


# The data of a git or results pin, hashed again


@pytest.mark.parametrize("how", DEPENDENCIES)
def test_rehash_reads_the_data_of_every_pin(work, mix, store, how):  # noqa: F811
    """A byte of the table's data changed, with its size and time as they were."""
    reader = _pinned(work, mix, store, how)
    fine = _cli("lineage", "--rehash", "--check", "--project-dir", str(reader))
    assert fine.exit_code == 0, fine.output
    kept = _kept_files(store, "data.csv")
    assert kept
    for path in kept:
        _change_kept(path, b"k,v\na,2\n")
    said = _cli("lineage", "--rehash", "--check", "--project-dir", str(reader))
    assert said.exit_code == 1 and said.output.count("which is not what its name says" if how == "snapshot" else "is not what its name says") == 1, said.output
    assert "table/shown" in said.output and "data.csv" in said.output
    assert lineage.walk(reader, _again(store)).gaps() == []


def test_another_pipelines_table_that_is_a_display_file_alone(tmp_path, monkeypatch):
    """It is pinned as a file, and ``tables.path`` gives that file, as ``assets.path`` does."""
    root = tmp_path.resolve()
    monkeypatch.setenv(config.STORE_ENV_VAR, str(root / "store"))
    up, reader = root / "up", root / "reader"
    for folder, manifest in (
        (up, {"project": {"id": "acme/up"}, "tables": {"shown": {"path": "./shown.tex", "docs": "d"}}}),
        (reader, {"project": {"id": "reader"}, "dependencies": {"acme/up": {"path": "../up"}}}),
    ):
        folder.mkdir()
        (folder / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    (up / "shown.tex").write_text("a & b", encoding="utf-8", newline="\n")
    commit_pipeline(up)
    store = FolderStore(root / "store")
    snapshot.make(up, store=store)
    assert lock.pin(reader, store).problems == []
    assert tables.path("acme/up:table/shown", project_dir=reader).read_text(encoding="utf-8") == "a & b"
    for read in (tables.load, tables.data_path):
        with pytest.raises(TypeError, match=r"is a display file alone \(shown\.tex\).* Use tables\.path\('acme/up:table/shown'\)"):
            read("acme/up:table/shown", project_dir=reader)


def test_outside_any_pipeline_it_is_the_newest_snapshots(work, mix, store, monkeypatch, tmp_path):  # noqa: F811
    """A script in no project reads the newest snapshot of a table's data, and was refused its display file as if the name were a bare one."""
    monkeypatch.setenv(config.STORE_ENV_VAR, str(store.root))
    _make(mix, store)
    _draw(mix, "two")
    _commit(mix)
    _make(mix, store, 1)
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    given = tables.path(REF, project_dir=nowhere)
    assert given.name == "ts.tex" and given.read_bytes() == (mix / "out" / "ts.tex").read_bytes()
    said = _cli("path", REF)
    assert said.exit_code == 0 and Path(said.output.strip()) == given, said.output


@pytest.mark.parametrize("how", ["git results", "path results"])
def test_a_display_that_git_never_had_is_not_called_an_edit_by_hand(work, mix, store, monkeypatch, how):  # noqa: F811
    """The pin has the file's hash from a snapshot of that commit: where the store lacks it, `Git holds another file, so chartbook.lock was changed by hand` was false."""
    _ignored(mix)
    _make(mix, store)
    reader = _pinned(work, mix, store, how)
    assert "display" in _record(reader)
    _machine(monkeypatch, work, "mine")
    told = _at(monkeypatch, reader, "chartbook lock inputs")
    assert told.exit_code == 0, told.output
    assert "Git has no such file at" in told.output and "another file" not in told.output and "by hand" not in told.output
    checked = _at(monkeypatch, reader, "chartbook lock inputs --check")
    assert checked.exit_code == 0 and "Git has no such file at" in checked.output, checked.output  # a warning, as of any file git does not hold
    assert _at(monkeypatch, reader, re.search(r"`(chartbook lock inputs --update [^`]+)`", told.output).group(1)).exit_code == 0
    assert "missing" not in _at(monkeypatch, reader, "chartbook lock inputs --check").output and "display" not in _record(reader)


@pytest.mark.parametrize("how", ["git results", "path results"])
def test_a_display_that_git_has_otherwise_is_called_one(work, mix, store, monkeypatch, how):  # noqa: F811
    reader = _pinned(work, mix, store, how)
    lockfile = reader / "chartbook.lock"
    was = _record(reader)["display"]["content_hash"]
    _write(lockfile, lockfile.read_text(encoding="utf-8").replace(was, "sha256:" + "0" * 64))
    checked = _at(monkeypatch, reader, "chartbook lock inputs --check")
    assert checked.exit_code == 1 and "Git holds another file at" in checked.output, checked.output
