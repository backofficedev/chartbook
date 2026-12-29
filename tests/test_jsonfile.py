"""The reader of JSON that may be anyone's (src/chartbook/jsonfile.py)."""

from __future__ import annotations

import os

import pytest

from chartbook import hashing, jsonfile
from tests.fixtures import needs_symlinks


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such file")
@pytest.mark.parametrize("read", [jsonfile.read_text, hashing._file_hex], ids=["a record", "a data file"])
def test_a_link_to_a_device_is_not_read(tmp_path, read):
    """/dev/zero in place of a record filled 16 GB of memory in seconds. /dev/null is as much a device, and a test that fails with it ends."""
    link = tmp_path / "snapshot.json"
    link.symlink_to("/dev/null")
    with pytest.raises(OSError, match="not a regular file"):
        read(link)


def test_a_record_longer_than_any_is_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(jsonfile, "RECORD_LIMIT", 1024 * 1024)
    file = tmp_path / "snapshot.json"
    with open(file, "wb") as f:
        f.truncate(1024 * 1024 + 1)
    with pytest.raises(OSError, match="longer than 1 MB"):
        jsonfile.read_text(file)


class TestIsFile:
    """Whether a file of ChartBook's own is there: not there is no fault, and something else in its place is one."""

    def test_not_there_is_no_and_a_file_is_yes(self, tmp_path):
        (tmp_path / "there.toml").write_text("", encoding="utf-8")
        assert jsonfile.is_file(tmp_path / "there.toml") and not jsonfile.is_file(tmp_path / "gone.toml")
        assert not jsonfile.is_file(tmp_path / "there.toml" / "under-a-file.toml") and not jsonfile.is_file("a\0b")

    def test_a_folder_in_its_place_is_said(self, tmp_path):
        """Asked with ``Path.is_file()``, a folder where catalog.toml belongs was "no catalog", and every command answered from one store."""
        (tmp_path / "catalog.toml").mkdir()
        with pytest.raises(jsonfile.NoFileError) as said:
            jsonfile.is_file(tmp_path / "catalog.toml", "the catalog")
        assert str(said.value) == f"{tmp_path / 'catalog.toml'}, the catalog, is a folder, and a file belongs there."
        assert said.value.seen and isinstance(said.value, ValueError)

    @needs_symlinks
    @pytest.mark.parametrize("leads_to", ["catalog.toml", "gone.toml"], ids=["itself", "nothing"])
    def test_a_link_that_leads_to_no_file_is_said(self, tmp_path, leads_to):
        (tmp_path / "catalog.toml").symlink_to(leads_to)
        with pytest.raises(jsonfile.NoFileError) as said:
            jsonfile.is_file(tmp_path / "catalog.toml")
        assert str(said.value) == f"{tmp_path / 'catalog.toml'} is a link that leads to no file."

    @needs_symlinks
    def test_a_link_to_a_file_is_one(self, tmp_path):
        (tmp_path / "real.toml").write_text("", encoding="utf-8")
        (tmp_path / "catalog.toml").symlink_to("real.toml")
        assert jsonfile.is_file(tmp_path / "catalog.toml")

    @pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="every folder may be looked into here")
    def test_a_folder_that_lets_nobody_in_is_said_and_told_apart(self, tmp_path):
        (tmp_path / "closed").mkdir()
        os.chmod(tmp_path / "closed", 0o000)
        try:
            with pytest.raises(jsonfile.NoFileError, match="cannot be looked at") as said:
                jsonfile.is_file(tmp_path / "closed" / "store.json")
            assert not said.value.seen
        finally:
            os.chmod(tmp_path / "closed", 0o700)

    def test_it_costs_one_look_where_a_file_is_there_or_not(self, tmp_path, monkeypatch):
        """What ``os.path.isfile`` cost: a store on a network drive is asked for its files' state by every command."""
        (tmp_path / "there.toml").write_text("", encoding="utf-8")
        looks = []
        for name in ("stat", "lstat"):
            monkeypatch.setattr(os, name, lambda path, *args, ask=getattr(os, name), **more: looks.append(path) or ask(path, *args, **more))
        jsonfile.is_file(tmp_path / "there.toml")
        jsonfile.is_file(tmp_path / "gone.toml")
        assert len(looks) == 2, looks
