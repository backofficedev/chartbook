"""A built file under a path longer than Windows takes stops the command: a snapshot was made without it, and nothing was said."""

import os
from pathlib import Path

import pytest

from chartbook import config, hashing
from chartbook import store as stores
from tests.test_two_coauthors import _chartbook, _commit, _project


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    (tmp_path / "store").mkdir()
    return tmp_path.resolve()


@pytest.mark.skipif(os.name != "nt" or stores.long_paths_enabled(), reason="a path may be of any length here")
class TestAPathLongerThanWindowsTakes:
    """Some programs write one all the same, and Python then says that it is not there: a snapshot was made without it."""

    @pytest.fixture
    def parts(self, work) -> Path:
        far = "x" * 120
        for at in (work / "parts" / "1.txt", work / "parts" / far / far / "2.txt"):
            os.makedirs(stores._long_form(at.parent), exist_ok=True)
            Path(stores._long_form(at)).write_text("1", encoding="utf-8")
        return work / "parts"

    @pytest.mark.parametrize("declared", ["", "**/*.txt", "x*/*/2.txt"])
    def test_it_stops_and_says_what_to_do(self, parts, declared):
        with pytest.raises(stores.PathTooLongError, match="characters long, and Windows refuses .* keep the project in a shorter folder"):
            hashing.find_files(parts / declared)

    def test_one_that_is_no_part_of_the_output_stops_nothing(self, parts):
        assert [file.name for file in hashing.find_files(parts / "*.txt").files] == ["1.txt"]
        assert hashing.find_files(parts / "**" / "*.csv") is None

    def test_the_commands_stop(self, work):
        folder = _project(work / "p", {
            "project": {"id": "acme/p"}, "files": {"f": {"path": "./_o", "keep": True}}, "scripts": {"build": "echo built"},
        }, "/_o/\n")
        far = folder / "_o" / ("x" * 120) / ("x" * 120)
        os.makedirs(stores._long_form(far))
        for at in (folder / "_o" / "1.txt", far / "2.txt"):
            Path(stores._long_form(at)).write_text("1", encoding="utf-8")
        _commit(folder)
        for typed in (["run"], ["snapshot", "--as-is"], ["run", "--check"]):
            told = _chartbook(folder, *typed)
            assert told.exit_code == 1 and "keep the project in a shorter folder" in told.output, told.output
            assert "Traceback" not in told.output


@pytest.mark.parametrize("declared", ["d", "d/*.txt", "d/**/*.txt", "d/[1-2].txt", "d/s/../1.txt", "d/none*"])
def test_the_same_files_are_found_whichever_way_they_are_asked_for(tmp_path, monkeypatch, declared):
    """On Windows without long paths a glob is asked for from its root: what it finds is what it found."""
    for name in ("1.txt", "2.txt", "s/3.txt", "s/[a]/4.txt", ".hidden/5.txt"):
        (tmp_path / "in [2026]" / "d" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "in [2026]" / "d" / name).write_text(name, encoding="utf-8")
    path = tmp_path / "in [2026]" / declared
    found = []
    for limits in (True, False):
        monkeypatch.setattr(stores, "limits_paths", lambda limits=limits: limits)
        files = hashing.find_files(path)
        found.append(None if files is None else (files.root, files.single, sorted(map(os.path.normpath, files.files))))
    assert found[0] == found[1]
