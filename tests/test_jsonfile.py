"""The reader of JSON that may be anyone's (src/chartbook/jsonfile.py)."""

from __future__ import annotations

import os

import pytest

from chartbook import hashing, jsonfile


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
