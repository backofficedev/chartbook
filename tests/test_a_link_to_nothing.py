"""A link that leads to a file that is not there, in an output or in its place, is named in words.

Seen on macOS, through the command line. With such a link inside a ``keep = true`` folder, ``chartbook snapshot``
ended on ``[Errno 2] No such file or directory: 'big/nothing'``, which names where the link leads and neither the
link nor the output; ``run --check`` and the check of locked outputs said the same of the link. With such a link
where a kept output belongs, ``chartbook restore`` said only that the file could not be written where its path says.
"""

import errno
import os
import sys
from pathlib import Path

import pytest

from chartbook import config, hashing
from tests.test_two_coauthors import _chartbook, _commit, _project

BUILD = """
import pathlib
folder = pathlib.Path("_o/shards")
folder.mkdir(parents=True, exist_ok=True)
for name in ("a", "b"):
    (folder / f"{name}.bin").write_text(name * 3, encoding="utf-8")
pathlib.Path("_o/model.bin").write_text("the model", encoding="utf-8")
"""


def _link(link: Path, leads_to: str) -> None:
    try:
        os.symlink(leads_to, link)
    except (OSError, NotImplementedError):
        pytest.skip("this machine lets this user make no link")


def _as_windows_says(path: Path) -> OSError:
    """What Windows raises of a link written with ``/`` when it is read: that the name is wrong, which is no FileNotFoundError."""
    error = OSError(errno.EINVAL, "The filename, directory name, or volume label syntax is incorrect", str(path))
    error.winerror = 123
    return error


@pytest.fixture
def p(tmp_path, monkeypatch) -> Path:
    """A pipeline with a kept folder and a kept file, built, with a snapshot."""
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    (tmp_path / "store").mkdir()
    folder = _project(tmp_path.resolve() / "p", {
        "project": {"id": "acme/p", "lock_outputs": False},
        "models": {"shards": {"path": "./_o/shards", "keep": True}, "one": {"path": "./_o/model.bin", "keep": True}},
        "scripts": {"build": f'"{Path(sys.executable).as_posix()}" build.py'},
    }, "/_o/\n")
    (folder / "build.py").write_text(BUILD, encoding="utf-8", newline="\n")
    _commit(folder)
    for typed in (["run"], ["snapshot"]):
        told = _chartbook(folder, *typed)
        assert told.exit_code == 0, told.output
    return folder


class TestHashing:
    def test_a_file_names_the_link_and_where_it_leads(self, tmp_path):
        _link(tmp_path / "x.bin", "nothing.bin")
        with pytest.raises(FileNotFoundError) as told:
            hashing.hash_file(tmp_path / "x.bin")
        assert "x.bin is a link to a file that is not there (nothing.bin)" in str(told.value)
        assert isinstance(told.value, hashing.LinkToNothing) and told.value.filename == str(tmp_path / "x.bin")

    def test_a_folder_names_the_link(self, tmp_path):
        (tmp_path / "f").mkdir()
        (tmp_path / "f" / "a.bin").write_text("a", encoding="utf-8")
        _link(tmp_path / "f" / "x.bin", "../nothing.bin")
        with pytest.raises(FileNotFoundError) as told:
            hashing.hash_path(tmp_path / "f")
        assert "x.bin is a link to a file that is not there" in str(told.value)

    def test_a_file_that_is_not_there_is_said_as_it_was(self, tmp_path):
        """By the system's own error, in whatever words it has there: one that says no file is there, and names it."""
        with pytest.raises(FileNotFoundError) as told:
            hashing.hash_file(tmp_path / "x.bin")
        assert not isinstance(told.value, hashing.LinkToNothing)
        assert told.value.errno == errno.ENOENT and Path(os.fspath(told.value.filename)) == tmp_path / "x.bin"

    def test_a_link_that_windows_cannot_follow_is_named_as_one(self, tmp_path, monkeypatch):
        """Seen on Windows: a link written with ``/`` ended the hash of a folder on ``[WinError 123]``, which no handler of a file that is not there took."""
        (tmp_path / "f").mkdir()
        link = tmp_path / "f" / "x.bin"
        _link(link, "../nothing.bin")
        named = hashing.not_there(link, _as_windows_says(link))
        assert isinstance(named, hashing.LinkToNothing) and "x.bin is a link to a file that is not there" in str(named)
        real = Path.stat

        def stat(self, **how):
            if self.name == "x.bin":
                raise _as_windows_says(self)
            return real(self, **how)

        monkeypatch.setattr(Path, "stat", stat)
        with pytest.raises(hashing.LinkToNothing):
            hashing.HashCache().file_hex(link)

    def test_an_error_of_a_link_that_leads_somewhere_is_left_as_it_is(self, tmp_path):
        """The same words of Windows, of a link whose file is there: the trouble is another."""
        (tmp_path / "a.bin").write_text("a", encoding="utf-8")
        _link(tmp_path / "x.bin", "a.bin")
        error = _as_windows_says(tmp_path / "x.bin")
        assert hashing.not_there(tmp_path / "x.bin", error) is error

    @pytest.mark.parametrize("error", [
        PermissionError(errno.EACCES, "Permission denied"),
        OSError(errno.EINVAL, "It is a pipe or a device, not a regular file"),
        OSError(errno.EIO, "Input/output error"),
    ], ids=["may not be read", "a pipe", "a disk that fails"])
    def test_an_error_that_says_something_else_is_left_as_it_is(self, tmp_path, error):
        """A link to nothing is not said of what the system did not say was missing."""
        _link(tmp_path / "x.bin", "nothing.bin")
        assert hashing.not_there(tmp_path / "x.bin", error) is error

    def test_no_link_is_said_of_a_file_that_is_no_link(self, tmp_path):
        (tmp_path / "x.bin").write_text("a", encoding="utf-8")
        error = _as_windows_says(tmp_path / "x.bin")
        assert hashing.not_there(tmp_path / "x.bin", error) is error

    def test_a_link_to_a_file_is_read(self, tmp_path):
        (tmp_path / "a.bin").write_text("a", encoding="utf-8")
        _link(tmp_path / "x.bin", "a.bin")
        assert hashing.hash_file(tmp_path / "x.bin") == hashing.hash_file(tmp_path / "a.bin")


class TestSnapshot:
    def test_names_the_output_and_the_link(self, p):
        _link(p / "_o" / "shards" / "c.bin", "../../nothing.bin")
        told = _chartbook(p, "snapshot", "--as-is")
        assert told.exit_code == 1, told.output
        said = " ".join(told.output.split())
        assert "model/shards: " in said and "c.bin is a link to a file that is not there" in said, told.output
        assert "nothing.bin). Remove the link, or make the file it names. No snapshot was made." in said, told.output
        assert "Errno" not in told.output


class TestRestore:
    def test_says_a_link_is_where_the_file_belongs(self, p):
        (p / "_o" / "model.bin").unlink()
        _link(p / "_o" / "model.bin", "elsewhere.bin")
        told = _chartbook(p, "restore")
        assert told.exit_code == 1, told.output
        said = " ".join(told.output.split())
        assert "model/one was not put back: ./_o/model.bin is a link to a file or a folder that is not there (elsewhere.bin)" in said, told.output
        assert "remove the link" in said
        assert os.path.islink(p / "_o" / "model.bin"), "the link was written over, or through"
        assert not (p / "_o" / "elsewhere.bin").exists()

    def test_says_a_link_is_where_the_folder_belongs(self, p):
        for file in (p / "_o" / "shards").iterdir():
            file.unlink()
        (p / "_o" / "shards").rmdir()
        _link(p / "_o" / "shards", "elsewhere")
        told = _chartbook(p, "restore")
        assert told.exit_code == 1, told.output
        assert "./_o/shards is a link to a file or a folder that is not there (elsewhere)" in " ".join(told.output.split()), told.output
        assert not (p / "_o" / "elsewhere").exists()

    def test_puts_it_back_once_the_link_is_gone(self, p):
        (p / "_o" / "model.bin").unlink()
        _link(p / "_o" / "model.bin", "elsewhere.bin")
        assert _chartbook(p, "restore").exit_code == 1
        (p / "_o" / "model.bin").unlink()
        told = _chartbook(p, "restore")
        assert told.exit_code == 0, told.output
        assert (p / "_o" / "model.bin").read_text(encoding="utf-8") == "the model"
