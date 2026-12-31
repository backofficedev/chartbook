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
import shutil
import sys
import traceback

import pytest
from click.testing import CliRunner

from chartbook import config, hashing, looking
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.every_command import Line, new_computer
from tests.fixtures import remove_tree

pytestmark = pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="permission bits")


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
    for nothing in ("gone", "gone/further", "file/under", "around", "nowhere", "a\0b", "x" * 300):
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


def test_files_that_cannot_be_looked_at_are_not_files_that_are_not_there(tmp_path):
    inside = tmp_path / "data" / "closed"
    inside.mkdir(parents=True)
    (tmp_path / "data" / "open.csv").write_text("a\n")
    (inside / "more.csv").write_text("b\n")
    assert len(hashing.find_files(tmp_path / "data").files) == 2
    os.chmod(inside, 0)
    try:
        for path in ("data", "data/closed", "data/closed/more.csv", "data/closed/*.csv"):
            with pytest.raises(PermissionError):
                hashing.find_files(tmp_path / path)
        for path in ("gone", "gone/further.csv", "data/open.csv/under", "data/*.parquet", "x" * 300):
            assert hashing.find_files(tmp_path / path) is None, path
    finally:
        os.chmod(inside, 0o755)


@pytest.mark.parametrize("args", ["snapshot --store default", "snapshot --as-is --store default"])
def test_no_snapshot_is_made_without_what_could_not_be_looked_at(computer, closed, args):
    """It said "not built" of each, and ended well: the newest version of the project was one with no data."""
    with computer.as_the_person():
        before = computer.snapshots()
        ended = computer.run(Line(args))
        assert ended.code == 1 and not ended.crash and "Permission denied" in ended.said, ended.crash + ended.said
        assert "not built" not in ended.said and computer.snapshots() == before


@pytest.fixture(scope="module")
def three_stores(tmp_path_factory):
    """The computer, with a third store in a folder of its own: a copy of the store ``team``."""
    computer = new_computer(tmp_path_factory.mktemp("several"))
    share = computer.here / "share"
    share.mkdir()
    shutil.copytree(computer.team, share / "extra")
    with computer.as_the_person():
        added = computer.run(Line(f"store add extra {share / 'extra'}", "home"))
        assert added.code == 0, added.said
        assert computer.run(Line("ls stores")).code == 0
        computer.keep()
    return computer


@pytest.mark.parametrize("args, code", [
    ("ls", 0), ("ls pipelines", 0), ("search returns", 0), ("get-docs acme/up", 0), ("data get-path --pipeline acme/up --dataframe returns", 0),
    ("lineage", 0), ("run --check", 0), ("lock inputs --check", 0), ("catalog build", 0), ("store verify", 1), ("store migrate --dry-run --store extra", 1),
])
def test_one_store_of_several_that_may_not_be_opened_is_away_and_the_others_are_read(three_stores, args, code):
    share = three_stores.here / "share"
    os.chmod(share, 0)
    try:
        with three_stores.as_the_person():
            ended = three_stores.run(Line(args))
    finally:
        os.chmod(share, 0o755)
        three_stores.put_back()
    assert not ended.crash and ended.code == code, ended.crash + ended.said
    assert "extra" in ended.said and "cannot be reached" in ended.said, ended.said


def test_a_list_of_stores_does_not_say_that_one_that_may_not_be_opened_is_gone(three_stores):
    share = three_stores.here / "share"
    os.chmod(share, 0)
    try:
        with three_stores.as_the_person():
            for args in ("ls stores", "store info"):
                ended = three_stores.run(Line(args))
                assert ended.code == 0 and "cannot be reached (Permission denied)" in ended.said, ended.crash + ended.said
    finally:
        os.chmod(share, 0o755)


def test_nothing_goes_while_one_store_of_several_may_not_be_opened(three_stores):
    share, before = three_stores.here / "share", three_stores.snapshots()
    os.chmod(share, 0)
    try:
        with three_stores.as_the_person():
            ended = three_stores.run(Line("store gc --yes --keep-days 0"))
    finally:
        os.chmod(share, 0o755)
    assert ended.code == 1 and not ended.crash and "Permission denied" in ended.said and "Nothing was moved" in ended.said, ended.crash + ended.said
    assert three_stores.snapshots() == before


@pytest.mark.parametrize("place, goes", [("notes", False), ("cache", True)])
def test_gc_ends_whole_or_does_not_begin(computer, place, goes):
    """What is being made is not known where its notes may not be listed; and a cache that may not be opened stopped a gc after its first record."""
    folder = computer.team / "_chartbook" / "tmp" if place == "notes" else computer.cache
    folder.mkdir(exist_ok=True)
    with computer.as_the_person():
        before = computer.snapshots()
        os.chmod(folder, 0)
        try:
            ended = computer.run(Line("store gc --yes --keep-days 0"))
        finally:
            os.chmod(folder, 0o755)
        after, broken = computer.snapshots(), computer.not_whole()
        computer.put_back()
    assert not ended.crash and ended.code == (0 if goes else 1), ended.crash + ended.said
    assert (after != before) is goes and not broken, broken


def test_another_projects_closed_folder_stops_no_command_here(computer, monkeypatch):
    """This project depends on the one beside it, whose folder lets nobody in: the check names what it could not look at, or goes on."""
    monkeypatch.chdir(computer.study)
    os.chmod(computer.up, 0)
    try:
        said = [(args, _run(*args)) for args in (["run", "--check"], ["catalog", "build"], ["ls"], ["audit"])]
    finally:
        os.chmod(computer.up, 0o755)
        computer.put_back()
    for args, result in said:
        assert "[Errno" not in result.output, (args, result.output)


def test_whether_a_closed_folder_is_a_repository_is_no_error(closed_store):
    from chartbook.identity import _has_git_dir

    assert _has_git_dir(str(closed_store)) in (True, False)


@pytest.fixture
def shut(computer):
    """Closes a folder of the computer, and opens each again at the end."""
    folders = []

    def close(folder):
        folders.append(folder)
        os.chmod(folder, 0)

    yield close
    for folder in folders:
        os.chmod(folder, 0o755)
    computer.put_back()


READS = ["ls", "ls pipelines", "search returns", "lineage", "audit --impact claim/slope", "catalog build"]


@pytest.mark.parametrize("args", [*READS, "get-docs acme/lone:dataframe/few"])
def test_a_store_whose_own_folder_is_closed_is_away_as_one_under_a_closed_folder_is(computer, shut, args):
    """It stopped every read of the other stores: "Cannot read team/store.json: Permission denied"."""
    shut(computer.team)
    ended = computer.run(Line(args))
    assert not ended.crash and ended.code == 0, ended.crash + ended.said
    assert "The store team cannot be reached: " in ended.said and "(Permission denied)" in ended.said, ended.said


def test_a_check_of_every_store_names_the_closed_one_and_fails(computer, shut):
    shut(computer.team)
    ended = computer.run(Line("store verify"))
    assert not ended.crash and ended.code == 1 and "cannot be reached: team" in ended.said, ended.crash + ended.said
    assert "Skipping store team: cannot be reached (Permission denied)" in ended.said, ended.said


@pytest.mark.parametrize("args, says", [
    ("store ls", "team: cannot be reached (Permission denied)"), ("store ls --json", "Permission denied"),
    ("store migrate", "it cannot be opened (Permission denied)"),
])
def test_a_list_of_stores_says_why_one_is_not_read(computer, shut, args, says):
    """`store migrate` said that the folder is not there."""
    shut(computer.team)
    ended = computer.run(Line(args))
    assert not ended.crash and says in ended.said and "is not there" not in ended.said, ended.crash + ended.said


def test_nothing_goes_while_a_store_is_closed(computer, shut):
    before = computer.snapshots()
    shut(computer.team)
    ended = computer.run(Line("store gc --yes --keep-days 0"))
    os.chmod(computer.team, 0o755)
    assert ended.code == 1 and not ended.crash and "Nothing was moved" in ended.said, ended.crash + ended.said
    assert computer.snapshots() == before


@pytest.mark.parametrize("args", ["lock inputs", "add acme/lone", "run"])
def test_a_note_a_closed_folder_refuses_is_said_and_stops_nothing(computer, shut, args):
    """It ended the command with an error on Python 3.13 and earlier."""
    shut(computer.team / "_chartbook")
    ended = computer.run(Line(args))
    assert not ended.crash and ended.code == 0, ended.crash + ended.said
    assert "Note: team is read-only for you" in ended.said, ended.said


def test_the_check_goes_by_the_pins_where_the_folder_beside_is_closed(computer, shut):
    """The check ended with the system's error on Python 3.13 and earlier."""
    shut(computer.up)
    ended = computer.run(Line("run --check"))
    assert not ended.crash and ended.code == 0 and "Errno" not in ended.said, ended.crash + ended.said


def test_a_store_whose_state_cannot_be_looked_at_is_not_one_with_nothing_to_move(computer, shut):
    """It said "Nothing to move" on Python 3.14."""
    shut(computer.team / "_chartbook")
    ended = computer.run(Line("store migrate --dry-run --store team"))
    assert not ended.crash and ended.code == 1 and "Permission denied" in ended.said, ended.crash + ended.said
    assert "Nothing to move" not in ended.said


def test_an_object_that_cannot_be_looked_for_is_not_one_that_is_not_there(computer, shut):
    """Python 3.14 said that the store has no such object. Earlier ones passed over the whole store, whose snapshots can be read."""
    store = FolderStore(computer.team)
    nowhere = hashing.format_hash("0" * 64)
    shut(computer.team / "_chartbook")
    assert store.has(nowhere) is False
    with pytest.raises(PermissionError):
        store.files(nowhere)


@pytest.mark.parametrize("args", ["ls versions", "lineage", "search returns", "data get-path --pipeline acme/up --dataframe returns"])
def test_a_store_whose_snapshots_can_be_read_is_read(computer, shut, args):
    """A folder of its own that is closed had the store passed over on Python 3.13 and earlier, and what it has newest with it."""
    open_ = computer.run(Line(args))
    computer.put_back()
    shut(computer.team / "_chartbook")
    ended = computer.run(Line(args))
    assert not ended.crash and ended.code == 0 and "cannot be reached" not in ended.said, ended.crash + ended.said
    assert ended.said == open_.said


@pytest.mark.parametrize("forgotten", [False, True], ids=["seen here", "with the cache cleared"])
def test_what_the_first_store_has_is_not_said_to_be_in_none_while_it_is_closed(computer, shut, forgotten):
    """`chartbook restore` said "no snapshot of this pipeline holds it" and ended well, and a run made it again."""
    (computer.lone / "_data" / "big.bin").unlink(missing_ok=True)
    if forgotten:
        remove_tree(computer.cache / "stores-seen")
    shut(computer.default)
    ended = computer.run(Line("restore", where="lone"))
    assert not ended.crash and ended.code == 1, ended.crash + ended.said
    assert "cannot be told while the store 'default'" in ended.said and "(Permission denied)" in ended.said.splitlines()[-1], ended.said


def test_an_older_version_put_back_is_said_to_be_perhaps_not_the_newest_while_a_store_is_closed(computer, shut):
    """It was put back with no word of it, where a store whose folder is missing has always been named."""
    (computer.up / "_data" / "costly.csv").unlink()
    shut(computer.team)
    ended = computer.run(Line("restore", where="up"))
    assert not ended.crash and "There may be a newer version" in ended.said and "'team'" in ended.said, ended.crash + ended.said


def test_a_move_of_the_stores_says_of_a_closed_one_that_it_was_not_looked_at(computer, shut):
    """It said that the folder is not there, and that no store has anything to move."""
    shut(computer.team)
    ended = computer.run(Line("store migrate --dry-run"))
    assert not ended.crash and "it cannot be opened (Permission denied)" in ended.said, ended.crash + ended.said
    assert "none of those that could be looked at" in ended.said and "not there (" not in ended.said, ended.said


def test_a_read_of_a_pin_says_which_store_could_not_be_looked_in(computer, shut):
    """It said that the pin is not in the stores, though the one that has it was closed."""
    from chartbook import data
    from chartbook.errors import AssetNotPinnedError

    shut(computer.team)
    shut(computer.default)
    computer.forget_what_was_read()
    with pytest.warns(UserWarning, match="cannot be reached"), pytest.raises(AssetNotPinnedError) as refused:
        data.load("acme/up:dataframe/returns", project_dir=computer.study)
    assert "default, team cannot be reached, and may have it" in str(refused.value), refused.value
    assert "is not in your stores" not in str(refused.value)


def test_a_pin_moved_to_a_store_whose_own_folder_is_closed_says_that_its_owner_cannot_see_it(computer, shut):
    """The store that the pin was moved to was called unreachable halfway, and that its owner may clear the snapshot was not said."""
    shut(computer.team / "_chartbook")
    ended = computer.run(Line("lock inputs --update"))
    assert not ended.crash and ended.code == 0 and "in store team" in ended.said, ended.crash + ended.said
    assert "cannot be reached" not in ended.said and "Note: team is read-only for you" in ended.said, ended.said
    assert "1 new row, through" in ended.said, ended.said  # which it tells by the snapshot pinned before


@pytest.mark.parametrize("args", ["lock inputs --check", "path acme/up:dataframe/returns", "lineage --check"])
def test_a_pin_in_no_snapshot_is_not_called_lost_with_no_word_of_the_folder_that_was_not_looked_in(computer, shut, args):
    """What no snapshot holds is in the store's own folder: with that closed, the pins were said to be in no store, and nothing else."""
    for root in (computer.team, computer.default):
        for record in root.glob("*/acme+up/*/_chartbook/snapshot.json"):
            remove_tree(record.parent.parent)
    shut(computer.team / "_chartbook")
    before = computer.pins()
    ended = computer.run(Line(args))
    assert not ended.crash and ended.code == 1 and computer.pins() == before, ended.crash + ended.said
    assert ended.said.count("Store 'team' was read in part") == 1 and "(Permission denied)" in ended.said, ended.said
