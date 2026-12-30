"""``chartbook.looking``: nothing there is no; what cannot be told is the system's error. On every system, with no permission bits.

The commands that go by it: ``tests/test_a_place_that_may_not_be_looked_at.py``.
"""

import errno
import os
import sys

import pytest

from chartbook import looking

QUESTIONS = [looking.exists, looking.is_dir, looking.is_file]


def test_what_is_there(tmp_path):
    (tmp_path / "file").write_text("x")
    assert looking.exists(tmp_path) and looking.is_dir(tmp_path) and not looking.is_file(tmp_path)
    assert looking.exists(tmp_path / "file") and looking.is_file(tmp_path / "file") and not looking.is_dir(tmp_path / "file")


@pytest.mark.parametrize("asked", QUESTIONS)
def test_where_nothing_is(tmp_path, asked):
    (tmp_path / "file").write_text("x")
    for name in ("gone", "gone/further", "file/under", "a\0b", "n" * 5000, 'a?b*"c'):
        assert asked(tmp_path / name) is False, name[:20]


@pytest.mark.skipif(sys.platform != "win32", reason="drives and servers are Windows' own")
@pytest.mark.parametrize("place", ["Q:\\store", "\\\\127.0.0.1\\no-such-share\\store", "C:\\a:b\\store"])
def test_a_drive_a_share_or_a_name_that_is_not_there_on_windows(place):
    for asked in QUESTIONS:
        assert asked(place) is False, asked.__name__


@pytest.mark.parametrize("asked", QUESTIONS)
@pytest.mark.parametrize("fault", [errno.EACCES, errno.EIO, errno.ETIMEDOUT])
def test_what_cannot_be_told_is_not_no(tmp_path, monkeypatch, asked, fault):
    def stat(path, *args, **kwargs):
        raise OSError(fault, os.strerror(fault), str(path))

    with monkeypatch.context() as patch:
        patch.setattr(looking.os, "stat", stat)
        with pytest.raises(OSError) as raised:
            asked(tmp_path / "store")
    assert raised.value.errno == fault


def test_every_folder_that_can_be_listed_is_not_closed(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "file").write_text("x")
    assert looking.closed_below(tmp_path) is None and looking.closed_below(tmp_path / "gone") is None
    looking.refuse_unless_listed(tmp_path)
    looking.refuse_unless_listed(tmp_path / "gone")
