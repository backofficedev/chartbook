"""A built file under a path longer than Windows takes stops the command: a snapshot was made without it, and nothing was said."""

import os
import subprocess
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

    def test_a_link_to_a_folder_it_is_in_stops_nothing(self, work):
        """Through it a path may be of any length, and the file is a short one."""
        (work / "parts").mkdir()
        (work / "parts" / "1.txt").write_text("1", encoding="utf-8")
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(work / "parts" / "loop"), str(work / "parts")], capture_output=True)
        assert made.returncode == 0
        try:
            found = hashing.find_files(work / "parts" / "**" / "*.txt")
            assert work / "parts" / "1.txt" in found.files
        finally:
            os.rmdir(work / "parts" / "loop")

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
