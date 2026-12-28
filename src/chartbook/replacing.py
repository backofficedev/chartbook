"""Putting a file or folder in place on Windows, where something else may hold it for a moment.

A virus scanner, the search indexer, or a sync client such as Google
Drive for desktop opens a file just written to read it, and while it does
Windows refuses to replace or rename it: "Access is denied". It lets go in
a moment, so the move is tried again for two seconds before that is said.
On any other system the first refusal is said at once.

:func:`replace_when_let` writes over what is at its target, as
``os.replace`` does. Where nothing may be written over,
:func:`replace_when_free` looks before every try: what holds a file may
write at the target while the rename waits.
"""

from __future__ import annotations

import contextlib
import errno
import os
import shutil
import stat
import sys
import time
import uuid
from os.path import lexists as _lexists  # by its own name: a test stands in for `os` here, with `replace` alone
from pathlib import Path
from typing import Union

_TRIES = 40
_WAIT_SECONDS = 0.05


def replace_when_let(source: Union[str, Path], target: Union[str, Path]) -> None:
    """``os.replace(source, target)``, tried again for a moment where Windows refuses it."""
    for attempt in range(_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if sys.platform != "win32" or attempt == _TRIES - 1:
                raise
            time.sleep(_WAIT_SECONDS)


def rewrite_when_let(source: Union[str, Path], target: Union[str, Path]) -> None:
    """:func:`replace_when_let` for the new text of a file a person keeps: with the mode of the one that is there, if one is, so that a file kept to oneself stays so."""
    with contextlib.suppress(OSError):
        shutil.copymode(target, source)
    try:
        replace_when_let(source, target)
    except OSError:
        # Windows neither replaces a read-only file nor removes one: what was to take its place is let go of by whoever made it
        with contextlib.suppress(OSError):
            os.chmod(source, stat.S_IMODE(os.stat(source).st_mode) | stat.S_IWUSR)
        raise


def write_whole(path: Union[str, Path], content: bytes) -> None:
    """Write a file so that it is whole or as it was, whatever stops it: to one beside it, moved over it. A link's own file is the one written.

    One in a folder that takes no new file is written over where it is.

    :raises PermissionError: If the file is read-only.
    """
    target = Path(os.path.realpath(path))
    if target.is_file():
        if not os.access(target, os.W_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(target))
        if not os.access(target.parent, os.W_OK):
            target.write_bytes(content)
            return
    beside = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        beside.write_bytes(content)
        rewrite_when_let(beside, target)
    except BaseException:
        with contextlib.suppress(OSError):
            beside.unlink(missing_ok=True)
        raise


def unlink_when_let(target: Union[str, Path], *, missing_ok: bool = True) -> None:
    """``Path(target).unlink(missing_ok=missing_ok)``, tried again for a moment where Windows refuses it."""
    path = Path(target)
    for attempt in range(_TRIES):
        try:
            path.unlink(missing_ok=missing_ok)
            return
        except PermissionError:
            if sys.platform != "win32" or attempt == _TRIES - 1:
                raise
            time.sleep(_WAIT_SECONDS)


def rename_when_let(source: Union[str, Path], target: Union[str, Path]) -> None:
    """``os.rename(source, target)`` of a folder just made, tried again for a moment where Windows refuses it.

    A *target* that has come to be there meanwhile, made by another
    process, is not waited on: the refusal is said, for the caller to
    take what is there.
    """
    for attempt in range(_TRIES):
        try:
            os.rename(source, target)
            return
        except PermissionError:
            if sys.platform != "win32" or attempt == _TRIES - 1 or os.path.exists(target):
                raise
            time.sleep(_WAIT_SECONDS)


def replace_when_free(source: Union[str, Path], target: Union[str, Path]) -> bool:
    """Rename *source* to *target* where nothing is there, tried again for a moment where Windows refuses it; whether it was renamed.

    For a rename that must never land on a file (``chartbook store
    migrate`` removes nothing of anyone's). ``os.replace`` writes over
    what is at its target, and while a rename is refused and waited for,
    whatever holds the file may write there: a sync client that is
    bringing the same file. So every try looks first, and what has come
    to be at *target* stays: the caller is told, and does what it does
    for a target that was taken before it began.
    """
    for attempt in range(_TRIES):
        if _lexists(target):
            return False
        try:
            os.replace(source, target)
            return True
        except PermissionError:
            if sys.platform != "win32" or attempt == _TRIES - 1:
                raise
            time.sleep(_WAIT_SECONDS)
    return False
