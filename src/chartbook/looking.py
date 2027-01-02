"""Whether a file or a folder is there, where "it could not be looked at" is no answer of "no".

``Path.exists()``, ``is_dir()`` and ``is_file()`` changed in Python 3.14: for a
place inside a folder that may not be opened, or on a share that stopped
answering, they say False, where an earlier Python raised the system's error.
The same command then said two things: with one Python, that a store may not be
opened; with the next, that there is nothing in it, and it ended well.

What is asked here has one answer on every Python: True, False where the
system says that nothing is there, and the system's error for anything else.
It is for the places where "not there" makes a command go on: a store's own
folder, and the files a pipeline declares.

Nor is anything fetched to be looked at, but by what builds: a command that
only reads uses what is on this computer, and says what is not
(:func:`fetches`).
"""

from __future__ import annotations

import contextlib
import contextvars
import errno
import os
import stat
from typing import Optional

#: What the system says of a place where nothing is: no such file, a file where a folder would be, a link to itself, a name longer than any can be
_NOTHING_THERE = (errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP, errno.ENAMETOOLONG)
#: And Windows: a drive with nothing in it, a name that no file can have, a link that cannot be followed
_NOTHING_THERE_ON_WINDOWS = (21, 123, 1921)


def _mode(path) -> Optional[int]:
    """The mode of what is at *path*, a link followed; None where nothing is.

    :raises OSError: If the place cannot be looked at.
    """
    try:
        return os.stat(path).st_mode
    except OSError as error:
        if error.errno in _NOTHING_THERE or getattr(error, "winerror", None) in _NOTHING_THERE_ON_WINDOWS:
            return None
        raise
    except ValueError:  # a name that no path can be
        return None


def refuse_unless_listed(folder) -> None:
    """Stop where a folder is there and what is in it cannot be listed.

    :raises OSError: What the system says of it. Not where no folder is there.
    """
    try:
        with os.scandir(folder):
            pass
    except OSError as error:
        if error.errno not in _NOTHING_THERE:
            raise


def closed_below(folder) -> Optional[OSError]:
    """The system's error for the first folder, at any depth, that cannot be listed, or whose files cannot be asked about; None where all can.

    For what goes by every file of a folder, and puts the folder away after: a
    question of Python's says "no snapshot is here" of a folder it may not open.
    A link is not followed.
    """
    closed: list = []

    def note(error: OSError) -> None:
        if error.errno not in _NOTHING_THERE:
            closed.append(error)

    for here, _, names in os.walk(folder, onerror=note):
        if names:
            try:
                os.lstat(os.path.join(here, names[0]))  # refused in a folder that may be listed and not entered
            except OSError as error:
                note(error)
        if closed:
            break
    return closed[0] if closed else None


def exists(path) -> bool:
    """Whether anything is at *path*. :raises OSError: If the place cannot be looked at."""
    return _mode(path) is not None


def is_dir(path) -> bool:
    """Whether a folder is at *path*. :raises OSError: If the place cannot be looked at."""
    mode = _mode(path)
    return mode is not None and stat.S_ISDIR(mode)


def is_file(path) -> bool:
    """Whether a file is at *path*. :raises OSError: If the place cannot be looked at."""
    mode = _mode(path)
    return mode is not None and stat.S_ISREG(mode)


#: Whether what runs now builds, and may bring here what it reads of another repository
_fetching: "contextvars.ContextVar[bool]" = contextvars.ContextVar("chartbook_may_fetch", default=False)


@contextlib.contextmanager
def fetches():
    """What builds (a run, a site, a snapshot, a drawing) may fetch the commit of a git dependency that it reads, for as long as it runs.

    Everything else reads without the network: ``review ls``, ``audit``, a check.
    """
    token = _fetching.set(True)
    try:
        yield
    finally:
        _fetching.reset(token)


def may_fetch() -> bool:
    """Whether a commit that is not on this computer may be fetched now (:func:`fetches`)."""
    return _fetching.get()
