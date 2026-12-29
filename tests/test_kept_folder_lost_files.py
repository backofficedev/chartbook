"""A ``keep = true`` output that is a folder, or a glob, and has lost some of its files is not made again without a word.

Found on Windows and seen again on macOS, through the command line: with one file of three deleted, ``chartbook run``
ran the build, which made that file again at its price, and ``chartbook restore`` said that nothing was missing. An
output that is missing whole always stopped the run.
"""

import shutil
import sys
from pathlib import Path

import pytest
import tomli_w

from chartbook import built, config
from tests.test_two_coauthors import _chartbook, _commit, _project

#: Makes each file that is not there, and writes down which it made
BUILD = """
import pathlib
for name in ("a", "b", "c"):
    for file in (pathlib.Path("_o/shards") / f"{name}.bin", pathlib.Path("_o") / f"part-{name}.txt"):
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(name * 3, encoding="utf-8")
            with open("made.log", "a", encoding="utf-8") as log:
                log.write(file.name + "\\n")
"""


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    (tmp_path / "store").mkdir()
    return tmp_path.resolve()


def _made(folder: Path) -> list:
    log = folder / "made.log"
    return log.read_text(encoding="utf-8").split() if log.exists() else []


def _built(work, snapshot: bool = True) -> Path:
    """A pipeline with a kept folder of three files and a kept glob of three, built, and with a snapshot."""
    folder = _project(work / "p", {
        "project": {"id": "acme/p"},
        "models": {"shards": {"path": "./_o/shards", "keep": True}},
        "files": {"parts": {"path": "./_o/part-*.txt", "keep": True}},
        "scripts": {"build": f'"{Path(sys.executable).as_posix()}" build.py'},
    }, "/_o/\nmade.log\n")
    (folder / "build.py").write_text(BUILD, encoding="utf-8", newline="\n")
    _commit(folder)
    for typed in (["run"], ["snapshot"]) if snapshot else (["run"],):
        told = _chartbook(folder, *typed)
        assert told.exit_code == 0, told.output
    assert len(_made(folder)) == 6
    return folder


@pytest.fixture
def p(work) -> Path:
    return _built(work)


def _forgotten(work) -> None:
    """As on a machine where no build of this folder ever ended: a clone that got part of the folder by a copy."""
    shutil.rmtree(Path(work) / "cache" / built.FOLDER)


class TestTheRunStops:
    def test_for_a_folder_that_lost_a_file(self, p):
        (p / "_o" / "shards" / "b.bin").unlink()
        told = _chartbook(p, "run")
        assert told.exit_code == 1, told.output
        assert "model/shards is kept, and 1 of its 3 files is not on disk (./_o/shards: b.bin)" in told.output
        assert "The store has its version from" in told.output and "chartbook restore" in told.output and "chartbook run --remake" in told.output
        assert len(_made(p)) == 6, "the build ran"

    def test_for_a_glob_that_lost_a_file(self, p):
        (p / "_o" / "part-a.txt").unlink()
        (p / "_o" / "part-c.txt").unlink()
        told = _chartbook(p, "run")
        assert told.exit_code == 1, told.output
        assert "files/parts is kept, and 2 of its 3 files are not on disk (./_o/part-*.txt: part-a.txt, part-c.txt)" in told.output.replace("file/parts", "files/parts")
        assert len(_made(p)) == 6

    def test_where_no_build_here_left_a_note(self, p, work):
        _forgotten(work)
        (p / "_o" / "shards" / "b.bin").unlink()
        told = _chartbook(p, "run")
        assert told.exit_code == 1 and "1 of its 3 files is not on disk (./_o/shards: b.bin)" in told.output, told.output
        assert len(_made(p)) == 6

    def test_where_the_store_is_away(self, p, work, monkeypatch):
        (p / "_o" / "shards" / "b.bin").unlink()
        monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "not-mounted"))
        told = _chartbook(p, "run")
        assert told.exit_code == 1, told.output
        assert "model/shards is kept, and 1 of its 3 files is not on disk (./_o/shards: b.bin). Whether a snapshot holds it cannot be told" in " ".join(told.output.split())
        assert len(_made(p)) == 6

    def test_remake_goes_on(self, p):
        (p / "_o" / "shards" / "b.bin").unlink()
        told = _chartbook(p, "run", "--remake")
        assert told.exit_code == 0, told.output
        assert _made(p)[6:] == ["b.bin"]

    def test_the_check_names_the_files(self, p):
        (p / "_o" / "shards" / "b.bin").unlink()
        told = _chartbook(p, "run", "--check")
        assert "1 of its 3 files is not on disk (./_o/shards: b.bin), which the last build here left" in told.output, told.output
        assert "`chartbook restore` puts them back" in told.output


class TestTheStoreGoesAway:
    """What a version holds is asked of the store after the version was found in it: a store that went away between the two holds nothing that can be told."""

    def test_the_run_stops(self, p, work, monkeypatch):
        from chartbook import snapshot as snapshots
        from chartbook.store import StoreNotAvailableError

        def away(*args, **kwargs):
            raise StoreNotAvailableError("the store does not answer")

        _forgotten(work)
        (p / "_o" / "shards" / "b.bin").unlink()
        monkeypatch.setattr(snapshots, "files_where_whole", away)
        told = _chartbook(p, "run")
        assert told.exit_code == 1, told.output
        assert " is kept, and whether it has lost some of its files cannot be told: the store does not answer" in told.output, told.output
        assert "chartbook run --remake" in told.output
        assert len(_made(p)) == 6, "the build ran, and made the lost file again"


class TestNothingStops:
    def test_a_folder_that_is_whole(self, p):
        told = _chartbook(p, "run")
        assert told.exit_code == 0 and "is kept" not in told.output, told.output

    def test_before_the_first_snapshot(self, work):
        """Nothing is at hand to put back: the build has to make it."""
        folder = _built(work, snapshot=False)
        (folder / "_o" / "shards" / "b.bin").unlink()
        told = _chartbook(folder, "run")
        assert told.exit_code == 0, told.output
        assert _made(folder)[6:] == ["b.bin"]

    @pytest.mark.parametrize("noted", [True, False])
    def test_a_folder_that_something_wrote_again_under_other_names(self, p, work, noted):
        """As a writer of partitions does, which names each file anew: it is another version, and has lost nothing."""
        if not noted:
            _forgotten(work)
        for file in sorted((p / "_o" / "shards").iterdir()):
            file.unlink()
        (p / "_o" / "shards" / "part-0f3a.bin").write_text("new", encoding="utf-8")
        told = _chartbook(p, "run")
        assert told.exit_code == 0 and "is not on disk" not in told.output, told.output

    def test_a_folder_the_last_build_left_with_fewer_files_than_the_store_has(self, p):
        """A build that makes two files now, where the snapshot has three, left it whole."""
        (p / "_o" / "shards" / "c.bin").unlink()
        assert _chartbook(p, "run", "--remake").exit_code == 0
        (p / "_o" / "shards" / "c.bin").unlink()  # as the build of today would leave it
        note = built.note_path(p)
        text = note.read_text(encoding="utf-8")
        assert '"_o/shards/c.bin"' in text
        import json

        said = json.loads(text)
        del said["outputs"]["_o/shards/c.bin"]
        note.write_text(json.dumps(said), encoding="utf-8")
        told = _chartbook(p, "run")
        assert told.exit_code == 0, told.output


class TestRestore:
    def test_puts_the_lost_files_back_beside_the_others(self, p):
        (p / "_o" / "shards" / "b.bin").unlink()
        (p / "_o" / "part-a.txt").unlink()
        kept = (p / "_o" / "shards" / "a.bin").stat().st_mtime_ns
        told = _chartbook(p, "restore")
        assert told.exit_code == 0, told.output
        assert "Put back model/shards" in told.output and "It had lost 1 of its 3 files (b.bin)" in told.output, told.output
        assert (p / "_o" / "shards" / "b.bin").read_text(encoding="utf-8") == "bbb"
        assert (p / "_o" / "part-a.txt").read_text(encoding="utf-8") == "aaa"
        assert (p / "_o" / "shards" / "a.bin").stat().st_mtime_ns == kept, "a file that was there was written again"
        told = _chartbook(p, "run")
        assert told.exit_code == 0 and len(_made(p)) == 6, told.output
        assert "Nothing to restore" in _chartbook(p, "restore").output

    def test_where_no_build_here_left_a_note(self, p, work):
        _forgotten(work)
        (p / "_o" / "shards" / "b.bin").unlink()
        told = _chartbook(p, "restore")
        assert told.exit_code == 0 and "It had lost 1 of its 3 files (b.bin)" in told.output, told.output
        assert (p / "_o" / "shards" / "b.bin").read_text(encoding="utf-8") == "bbb"

    def test_puts_nothing_beside_the_files_of_another_version(self, p):
        """Two versions' files in one folder are a folder that no build made."""
        (p / "_o" / "shards" / "b.bin").unlink()
        (p / "_o" / "shards" / "a.bin").write_text("trained again", encoding="utf-8")
        told = _chartbook(p, "restore")
        assert told.exit_code == 1, told.output
        assert "1 of its 3 files is not on disk (./_o/shards: b.bin), and the files that are there are not those of the store's version" in told.output
        assert "(a.bin is not)" in told.output
        assert "move ./_o/shards to another folder, then:\n  chartbook restore" in told.output and "\n  chartbook run --remake" in told.output
        assert not (p / "_o" / "shards" / "b.bin").exists()
        assert (p / "_o" / "shards" / "a.bin").read_text(encoding="utf-8") == "trained again"

    def test_says_where_the_store_does_not_have_the_files_a_build_left(self, p):
        """A build since the snapshot made a fourth file, which is gone: only a build makes it again."""
        build = p / "build.py"
        build.write_text(build.read_text(encoding="utf-8").replace('("a", "b", "c")', '("a", "b", "c", "d")'), encoding="utf-8", newline="\n")
        assert _chartbook(p, "run").exit_code == 0
        (p / "_o" / "shards" / "d.bin").unlink()
        told = _chartbook(p, "restore")
        assert told.exit_code == 1, told.output
        assert "1 of its 4 files is not on disk (./_o/shards: d.bin), which the last build here left, and the store's version from" in told.output
        assert "does not have them" in told.output and "\n  chartbook run --remake" in told.output

    def test_a_folder_that_is_whole_is_left(self, p):
        told = _chartbook(p, "restore")
        assert told.exit_code == 0 and "Nothing to restore" in told.output, told.output
        told = _chartbook(p, "restore", "model/shards")
        assert told.exit_code == 1 and "on disk at ./_o/shards; nothing is written over" in told.output, told.output
