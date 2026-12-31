"""A file that git would commit as it has it already is not one to commit, though ``git status`` lists it (#403)."""
import os
from pathlib import Path

import pytest

from chartbook import snapshot
from tests.test_lock_by_kind import _git


@pytest.fixture
def checkout(tmp_path):
    """A clone made as git for Windows makes one: its tables have CRLF on disk, and LF in git."""
    origin = tmp_path / "origin"
    (origin / "sub" / "tables").mkdir(parents=True)
    _git(origin, "init", "--quiet", "-b", "main")
    _git(origin, "config", "core.autocrlf", "false")
    for name in ("one", "two"):
        (origin / "sub" / "tables" / f"{name}.csv").write_bytes(b"a,b\n1,2\n")
    _git(origin, "add", "-A")
    _git(origin, "commit", "--quiet", "-m", "x")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "--quiet", "-c", "core.autocrlf=true", str(origin), str(clone))
    assert (clone / "sub" / "tables" / "one.csv").read_bytes() == b"a,b\r\n1,2\r\n"
    return clone / "sub"


def _written_by_a_build(folder: Path, content: bytes = b"a,b\n1,2\n") -> None:
    (folder / "tables" / "one.csv").write_bytes(content)


def test_a_table_written_again_with_lf_is_committed_already(checkout):
    _written_by_a_build(checkout)
    assert snapshot._git(checkout, "status", "--porcelain").strip() == "M sub/tables/one.csv", "git status lists it, or there is nothing to test"
    assert snapshot.uncommitted(checkout) == []
    assert snapshot.uncommitted(checkout, only="tables/one.csv") == []


def test_the_answers_of_git_config_do_not_change_it(checkout):
    _git(checkout, "config", "diff.autoRefreshIndex", "false")
    _git(checkout, "config", "diff.relative", "true")
    _written_by_a_build(checkout)
    assert snapshot.uncommitted(checkout) == []
    _written_by_a_build(checkout, b"a,b\n1,3\n")
    assert snapshot.uncommitted(checkout) == [" M sub/tables/one.csv"]


def test_what_did_change_is_listed_and_only_that(checkout):
    _written_by_a_build(checkout)
    (checkout / "tables" / "two.csv").write_bytes(b"a,b\n1,3\n")
    (checkout / "new.txt").write_bytes(b"x")
    assert snapshot.uncommitted(checkout) == [" M sub/tables/two.csv", "?? sub/new.txt"]


def test_one_that_is_staged_or_gone_is_listed(checkout):
    (checkout / "tables" / "one.csv").write_bytes(b"a,b\n1,3\n")
    _git(checkout, "add", "-A")
    (checkout / "tables" / "two.csv").unlink()
    assert sorted(snapshot.uncommitted(checkout)) == [" D sub/tables/two.csv", "M  sub/tables/one.csv"]


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps no executable bit")
def test_a_change_of_mode_is_listed(checkout):
    (checkout / "tables" / "one.csv").chmod(0o755)
    assert snapshot.uncommitted(checkout) == [" M sub/tables/one.csv"]


def test_where_git_does_not_say_all_are_listed(checkout, monkeypatch):
    asked = snapshot._git

    def no_diff(directory, *arguments, **more):
        if "diff" in arguments:
            raise snapshot.SnapshotError("no")
        return asked(directory, *arguments, **more)

    monkeypatch.setattr(snapshot, "_git", no_diff)
    _written_by_a_build(checkout)
    assert snapshot.uncommitted(checkout) == [" M sub/tables/one.csv"]
