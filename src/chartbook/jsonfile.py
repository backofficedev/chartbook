"""Reading JSON that may be anyone's: a snapshot's record, a lockfile, a notebook, a claim's data.

Python's own reader does three things that nobody expects of a file:

- ``RecursionError`` for lists nested tens of thousands deep. It is no
  ``ValueError``, so a command that reads each snapshot of a store ended in
  a traceback over one such record in it. It is a ``ValueError`` here, as
  any other JSON that cannot be read is.
- A byte-order mark, which Windows PowerShell 5.1 begins a UTF-8 file with,
  is no JSON to it. It is read past here.
- It says nothing at all of half of a character (``"\\ud800"``), which no file, no
  hash and no terminal then takes. A record that ChartBook itself writes
  has none, so one that does is refused (:func:`record`).

Everything that reads JSON reads it through here
(``tests/test_source_rules.py``, ``tests/test_every_command_with_a_broken_file.py``).

And what it writes, with :func:`dumps` and :func:`dump`. Python's own writer
writes ``NaN`` and ``Infinity`` bare, which is no JSON: a browser, ``jq`` and
DuckDB refuse the whole file for the one score of a model whose training
diverged. Here each is the word, as text, ``"NaN"``, as a page shows it.

And a file of a shared folder may be no file: a pipe, which is waited on
for ever, or a link to a device, whose bytes do not end and fill the
memory. What a store keeps is opened as a regular file or not at all
(:func:`regular`), and a record no larger than any that ChartBook writes
(:func:`small`).
"""

from __future__ import annotations

import errno
import json
import math
import os
import re
import stat
from typing import Any, Optional, Union

#: What a text that is no JSON raises: a ``ValueError``.
JSONDecodeError = json.JSONDecodeError

#: The escape of half of a character. Two make a whole one, so what was read is looked at before it is refused
_HALF = re.compile(r"\\u[dD][89a-fA-F]")


#: The most a record, a note or a marker is read of. A snapshot of a million files has a record about this long
RECORD_LIMIT = 512 * 1024 * 1024


class NoFileError(ValueError):
    """Raised when something that is no file is where a file of ChartBook's own belongs: a folder, a link that leads to no file.

    Attributes:
        path: The place.
        said: What is there, as the rest of a sentence about the place: ``is a folder, and a file belongs there``.
        seen: Whether the place could be looked at: False where the folder it is in lets nobody in.
    """

    def __init__(self, path, said: str, role: str = "", seen: bool = True):
        self.path = path
        self.said = said
        self.seen = seen
        super().__init__(f"{path}{f', {role},' if role else ''} {said}.")


def is_file(path, role: str = "") -> bool:
    """Whether a file of ChartBook's own is at *path*: the one place that decides that one is not there.

    A file that is not there is the ordinary state of a computer that has
    not written it yet, and is no fault. Something else in its place is
    one: a folder, a link that leads to no file or to itself, a pipe, a
    place that may not be looked at. Taken for "not there", each made a
    command answer as if nothing had ever been set or stored, without a
    word (``tests/test_every_command_with_a_broken_file.py``).

    One look at the path itself, so a file that is whole and one that is
    not there cost what asking ``os.path.isfile`` cost. A link is followed.

    :param role: What the file is, for the message: ``the catalog``.
    :raises NoFileError: If something else is there; the message names the place and says what is there.
    """
    try:
        mode = os.lstat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):  # not there, or under a file where a folder would be
        return False
    except OSError as error:
        raise NoFileError(path, f"cannot be looked at: {error.strerror or error}", role, seen=False) from None
    except ValueError:  # a name that no path can be
        return False
    if stat.S_ISLNK(mode):
        try:
            mode = os.stat(path).st_mode
        except OSError:  # it leads nowhere, to itself, or where Windows does not follow it
            raise NoFileError(path, "is a link that leads to no file", role) from None
    if stat.S_ISREG(mode):
        return True
    raise NoFileError(path, f"is {'a folder' if stat.S_ISDIR(mode) else 'a pipe or a device'}, and a file belongs there", role)


def regular(path, flags: int, limit: Optional[int] = None) -> int:
    """The ``opener`` of an ``open()`` that reads a regular file and nothing else: a pipe is not waited on, a device not read.

    One ``open`` and one ``fstat``, as Python's own, so it costs a store on a
    network drive nothing. A link is followed, to a regular file.

    :raises OSError: If it is not a regular file, or is longer than ``limit`` bytes.
    """
    descriptor = os.open(path, flags | getattr(os, "O_NONBLOCK", 0))
    try:
        opened = os.fstat(descriptor)
        if stat.S_ISDIR(opened.st_mode):
            raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), str(path))
        if not stat.S_ISREG(opened.st_mode):
            raise OSError(errno.EINVAL, "It is a pipe or a device, not a regular file", str(path))
        if limit is not None and opened.st_size > limit:
            raise OSError(errno.EFBIG, f"It is longer than {limit // 1024 ** 2} MB, which no such file is", str(path))
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def small(path, flags: int) -> int:
    """:func:`regular`, for a file that is read whole into memory: at most :data:`RECORD_LIMIT` bytes."""
    return regular(path, flags, RECORD_LIMIT)


def read_text(path, errors: str = "strict") -> str:
    """The text of a store's own file, opened with :func:`small`.

    :raises OSError: As :func:`regular`.
    :raises UnicodeDecodeError: If it is not UTF-8.
    """
    with open(path, encoding="utf-8", errors=errors, opener=small) as f:
        return f.read()


def loads(text: Union[str, bytes, bytearray]) -> Any:
    """What a JSON text holds, a byte-order mark at its start read past.

    :raises JSONDecodeError: If it is not JSON, or is nested deeper than Python reads.
    :raises UnicodeDecodeError: If it is bytes that are no text.
    """
    if isinstance(text, str) and text.startswith("\ufeff"):
        text = text[1:]
    try:
        return json.loads(text)
    except RecursionError:
        raise JSONDecodeError("Lists or tables nested too deep to be read", text if isinstance(text, str) else "", 0) from None


def load(stream) -> Any:
    """What a JSON file open for reading holds (:func:`loads`)."""
    return loads(stream.read())


def record(text: str, keys: Optional[frozenset] = None) -> Any:
    """What the JSON of a record holds: one that ChartBook wrote, whose names go into paths, hashes and messages.

    :param keys: The keys at its top that ChartBook reads, where another may
        be there: half of a character under that one troubles nothing.
    :raises ValueError: As :func:`loads`, and if a text in it is half of a character.
    """
    found = loads(text)
    if _HALF.search(text):
        try:
            read = {key: value for key, value in found.items() if key in keys} if keys is not None and isinstance(found, dict) else found
            json.dumps(read, ensure_ascii=False).encode("utf-8")
        except (UnicodeEncodeError, RecursionError):
            raise JSONDecodeError("A text in it holds half of a character", "", 0) from None
    return found


def in_words(value: Any) -> Any:
    """*value* with each number in it that JSON has no form for as its word: ``"NaN"``, ``"Infinity"``, ``"-Infinity"``."""
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity"
    if isinstance(value, dict):
        return {in_words(key): in_words(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [in_words(item) for item in value]
    return value


def dumps(value: Any, **options: Any) -> str:
    """*value* as JSON that any reader takes, ``json.dumps`` with its *options* (:func:`in_words`)."""
    try:
        return json.dumps(value, allow_nan=False, **options)
    except ValueError as error:
        if "ircular" in str(error):
            raise
    try:
        return json.dumps(in_words(value), allow_nan=False, **options)
    except RecursionError:
        raise ValueError("A value in circular reference, or nested too deep to be written") from None


def dump(value: Any, stream: Any, **options: Any) -> None:
    """Write *value* to a file open for text, as :func:`dumps` has it."""
    stream.write(dumps(value, **options))
