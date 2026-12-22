"""``hashing.parts_below`` and ``hashing.real_path``: what ``relative_to`` and ``realpath`` say, asked once a file without their cost."""

from __future__ import annotations

import itertools
import os
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from chartbook.hashing import parts_below, real_path


def _relative_parts(path, folder):
    try:
        return path.relative_to(folder).parts
    except ValueError:
        return None


@pytest.mark.parametrize(
    "kind, anchors",
    [
        (PurePosixPath, ["/", "/r", "r", ".", "//srv"]),
        (PureWindowsPath, ["C:\\", "C:\\R", "c:\\r", "\\\\srv\\share\\", "x", "\\\\?\\C:\\r", "\\\\?\\UNC\\srv\\share\\"]),
    ],
)
def test_parts_below_is_relative_to(kind, anchors):
    """Every pair of short paths of each kind, in either case on Windows: the same parts, or None where relative_to refuses."""
    names = ["a", "b", "A", "ab", ".x", "c d"]
    paths = [kind(anchor, *combo) for anchor in anchors for k in range(3) for combo in itertools.product(names, repeat=k)]
    for path, folder in itertools.product(paths, paths):
        assert parts_below(path, folder) == _relative_parts(path, folder), (path, folder)


def test_parts_below_takes_a_folder_as_written():
    for path, folder in [("/x", "/x/"), ("/x/y", "/x//"), ("/x/y", "/x/./"), ("a/b", "./a"), ("/x/y", "/x/y/")]:
        assert parts_below(Path(path), folder) == _relative_parts(Path(path), folder), (path, folder)


@pytest.mark.skipif(os.name == "nt", reason="links need a privilege on Windows, where real_path is realpath itself")
def test_real_path_is_realpath(tmp_path):
    """Links to folders and to files, a chain of links, a broken one, ``.`` and ``..``: each where realpath says it is."""
    (tmp_path / "real" / "sub").mkdir(parents=True)
    (tmp_path / "other").mkdir()
    for name in ("real/a", "real/sub/b", "other/c"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "linkdir").symlink_to("real")
    (tmp_path / "real" / "clink").symlink_to("../other/c")
    (tmp_path / "real" / "chain").symlink_to("clink")
    (tmp_path / "real" / "broken").symlink_to("nowhere")
    (tmp_path / "real" / "sublink").symlink_to("sub")
    folders: dict = {}
    for folder in ["real", "linkdir", "other", "real/sub", "real/sublink", "linkdir/sublink", "."]:
        for name in ["a", "b", "c", "clink", "chain", "broken", "missing", "..", ".", "sub", "sublink"]:
            for path in (os.path.join(tmp_path, folder, name), os.path.join(tmp_path, folder, "..", folder.split("/")[0], name)):
                assert real_path(path, folders) == os.path.realpath(path), path
