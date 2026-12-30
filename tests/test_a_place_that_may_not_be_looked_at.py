"""A folder that lets nobody in is not one with nothing in it.

Python 3.14 answers False to ``Path.exists()`` where an earlier one raised
"Permission denied", so ``store gc --undo`` said that a store it could not open
was not the person's and ended well, and ``create-data-glimpses`` wrote a page
of no dataframes over one that listed them. On the earlier ones ``run --check``
and ``store info`` ended in a traceback. Each says so now, on every Python.
"""

import errno
import json
import os
import sys
import traceback

import pytest
from click.testing import CliRunner

from chartbook import config, looking
from chartbook.cli import main
from tests.every_command import new_computer

pytestmark = pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="permission bits")


@pytest.fixture(scope="module")
def computer(tmp_path_factory):
    return new_computer(tmp_path_factory.mktemp("closed"))


@pytest.fixture
def closed(computer, monkeypatch):
    """The study's outputs in a folder that may not be opened."""
    monkeypatch.chdir(computer.study)
    folder = computer.study / "_output"
    os.chmod(folder, 0)
    yield folder
    os.chmod(folder, 0o755)
    computer.put_back()


@pytest.fixture
def closed_store(tmp_path, monkeypatch):
    """A store in a folder that may not be opened."""
    folder = tmp_path / "locked"
    (folder / "store").mkdir(parents=True)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(folder / "store"))
    os.chmod(folder, 0)
    yield folder / "store"
    os.chmod(folder, 0o755)


def _run(*args):
    result = CliRunner().invoke(main, list(args))
    assert result.exception is None or isinstance(result.exception, SystemExit), "".join(traceback.format_exception(*result.exc_info))
    return result


@pytest.mark.parametrize("asked", ["exists", "is_dir", "is_file"])
def test_the_question_has_one_answer_on_every_python(closed_store, tmp_path, asked):
    ask = getattr(looking, asked)
    with pytest.raises(OSError) as raised:
        ask(closed_store)
    assert raised.value.errno == errno.EACCES
    (tmp_path / "file").write_text("x")
    (tmp_path / "around").symlink_to(tmp_path / "around")
    (tmp_path / "nowhere").symlink_to(tmp_path / "gone")
    for nothing in ("gone", "gone/further", "file/under", "around", "nowhere", "a\0b"):
        assert ask(tmp_path / nothing) is False, nothing
    assert ask(tmp_path) is (asked != "is_file") and ask(tmp_path / "file") is (asked != "is_dir")


@pytest.mark.parametrize("args", [["gc"], ["gc", "--dry-run"], ["gc", "--undo"], ["ls"], ["info"], ["own"]], ids=" ".join)
def test_a_store_that_may_not_be_opened_is_not_an_empty_one(closed_store, args):
    result = _run("store", *args)
    assert result.exit_code == 1, result.output
    assert "Permission denied" in result.output and "locked/store" in result.output
    for wrong in ("nothing is there yet", "nothing in it yet", "is not there", "none of these stores is yours"):
        assert wrong.lower() not in result.output.lower()


def test_the_check_says_which_folder_it_cannot_look_into(closed):
    result = _run("run", "--check")
    assert result.exit_code == 1, result.output
    assert "Permission denied" in result.output and "_output/copy.parquet" in result.output
    assert "not built yet" not in result.output
    asked = _run("run", "--check", "--json")
    assert asked.exit_code == 1 and json.loads(asked.stdout)["ok"] is False


def test_a_page_of_dataframes_is_not_written_over_with_none(closed):
    page = closed.parent / "data_glimpses.md"
    page.write_text("what was there")
    try:
        result = _run("create-data-glimpses")
        assert result.exit_code == 1 and "Permission denied" in result.output, result.output
        assert page.read_text() == "what was there"
    finally:
        page.unlink()


@pytest.mark.parametrize("what", [["tables", "write", "fit"], ["claims", "write", "slope"]], ids=" ".join)
def test_values_nested_deeper_than_they_can_be_read_name_their_file(computer, monkeypatch, what):
    """Python's reader takes some two thousand lists in each other, and all that came after it did not: "maximum recursion depth exceeded", and no file."""
    monkeypatch.chdir(computer.study)
    (computer.study / "deep.json").write_text('{"slope": ' + "[" * 2500 + "]" * 2500 + "}")
    try:
        result = _run(*what, "--from-json", "deep.json")
    finally:
        computer.put_back()
    assert result.exit_code == 1 and "deep.json" in result.output and "too deep" in result.output, result.output
