"""Reading a TOML or JSON file as a person's editor saved it.

``chartbook.toml``, ``catalog.toml``, the settings files, ``chartbook.lock``
and ``chartbook.links.toml`` are UTF-8 text, and are opened in editors. Two
things an editor does to such a file, on Windows above all:

- It begins the file with a byte-order mark ("UTF-8 with BOM", which
  Windows PowerShell 5.1's ``-Encoding utf8`` and Visual Studio write). The
  file is UTF-8, and is read: the mark is read past. A TOML parser takes it
  for a character of the first line, and said ``Invalid statement (at line
  1, column 1)`` of a file with nothing wrong in it.
- It saves the file in another encoding (UTF-16 from PowerShell 5.1's ``>``,
  a code page from an older editor). That is refused, in one line that
  names the file and says to save it as UTF-8 (:class:`NotUtf8Error`):
  ``'utf-8' codec can't decode byte 0xff`` names no file.

Everything that reads one of these files reads it through here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, BinaryIO, Optional, Union

import tomli

from chartbook import jsonfile

#: The byte-order mark, as text: what a UTF-8 file that begins with ``EF BB BF`` decodes to first.
BOM = "﻿"

#: What a file that is UTF-8 and not TOML raises, as ``tomli`` raises it.
TOMLDecodeError = tomli.TOMLDecodeError


class NotUtf8Error(ValueError):
    """Raised when a file that is to be UTF-8 text is not: the message names the file and says how to save it.

    Attributes:
        path: The file, or None where what was read has no name.
        reason: What decoding it raised.
    """

    def __init__(self, path: Optional[Union[str, Path]], reason: UnicodeError):
        self.path = path
        self.reason = reason
        named = str(path) if path is not None else "The file"
        super().__init__(
            f"{named} is not UTF-8 text ({reason}). Save it as UTF-8: in Windows PowerShell 5.1, `>` and "
            f"`Out-File` write UTF-16, and an editor's \"Save with Encoding\" writes UTF-8."
        )


def text_of(data: bytes, path: Optional[Union[str, Path]] = None) -> str:
    """A file's bytes as its text, without the byte-order mark an editor may have begun it with.

    :param path: The file, named in the error.
    :raises NotUtf8Error: If the bytes are not UTF-8.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeError as error:
        raise NotUtf8Error(path, error) from None
    return text[1:] if text.startswith(BOM) else text


def unmarked(text: str) -> str:
    """A text without the byte-order mark it may begin with: for one that was decoded somewhere else (what ``git show`` printed)."""
    return text[1:] if text.startswith(BOM) else text


def read_text(path: Union[str, Path]) -> str:
    """The text of the file at *path*, without a byte-order mark: for an edit that keeps its comments.

    :raises OSError: If it cannot be opened.
    :raises NotUtf8Error: If it is not UTF-8 text.
    """
    with open(path, "rb", opener=jsonfile.small) as f:
        return text_of(f.read(), path)


def _meant(said: str, rest: str, *, after_line: bool) -> Optional[str]:
    """What the parser's message most often means, for somebody who has not met TOML before; None where it says enough.

    :param said: The parser's message.
    :param rest: The line from the place it names on.
    :param after_line: Whether that place is the end of a line.
    """
    if said == "Unclosed array":
        return "a comma between two items, or the closing ], is missing before this place"
    if said == "Unclosed inline table":
        return "a comma between two entries, or the closing }, is missing before this place"
    if said.startswith("Expected ']' at the end of a table") and not after_line:
        return "a name in [ ] is made of the letters a to z, digits, _ and -, with no space"
    if said.startswith("Illegal character '\\n'"):
        return "the closing quote of this line is missing"
    if said.startswith(("Unescaped '\\'", "Invalid hex value")):
        return "in a path, write / and not \\, on Windows too; in a formula, write each \\ twice, or put the text in single quotes"
    if said.startswith("Expected '=' after a key"):
        if rest.startswith("/"):
            return "a name with a / in it goes in quotes, as in \"acme/rates\" = {}"
        return "write `key = value`, with = and not :" if rest.startswith(":") else "write `key = value`, and no space inside the key"
    if said.startswith("Expected newline or end of document"):
        return "one line holds one `key = value`, and a quote inside a text is written \\\""
    if said == "Invalid statement" and rest.startswith("//"):
        return "a comment begins with #"
    if said.startswith("Cannot mutate immutable namespace"):
        return "this name has a value already, a list or a table in braces, and a second line cannot add to it. Write all of it one way, such as y.dgs10 = {} and y.slope = \"dgs10 - dgs2\""
    if said == "Cannot overwrite a value":
        return "this key is written twice"
    if said == "Invalid value":
        if rest.startswith(("\u201c", "\u201d", "\u2018", "\u2019")):
            return "these quotes are curly: type straight ones"
        if rest.split("#")[0].strip() in ("True", "False", "TRUE", "FALSE"):
            return "true and false are written in small letters"
        return "text goes in quotes" if rest.strip() else "nothing is written after ="
    return None


def loads(text: str) -> dict[str, Any]:
    """What a TOML text holds, a byte-order mark at its start read past.

    :raises TOMLDecodeError: If it is not TOML.
    """
    text = text[1:] if text.startswith(BOM) else text
    try:
        return tomli.loads(text)
    except TOMLDecodeError as error:
        marks = [number for number, line in enumerate(text.splitlines(), start=1) if line.startswith(("<<<<<<< ", ">>>>>>> "))]
        if not marks:
            meant = _meant(error.msg, text[error.pos:].partition("\n")[0], after_line=text[error.pos:error.pos + 1] in ("\n", ""))
            if meant is None:
                raise
            raise TOMLDecodeError(f"{error.msg}: {meant}", text, error.pos) from None
        # As tomli's own, so that what reads a place out of it still does
        raise TOMLDecodeError(f"Git's conflict marks are in it, at line {marks[0]}: edit it to what it should say, and take them out", text, error.pos) from None
    except RecursionError as error:
        # Arrays or tables nested past what the parser follows: said as TOML it cannot read, as any other fault is
        raise TOMLDecodeError(str(error), text, 0) from None


def load(stream: BinaryIO, path: Optional[Union[str, Path]] = None) -> dict[str, Any]:
    """What a TOML file opened for reading bytes holds.

    :param path: The file, named in the error; the stream's own name by default.
    :raises NotUtf8Error: If it is not UTF-8 text.
    :raises TOMLDecodeError: If it is not TOML.
    """
    return loads(text_of(stream.read(), path if path is not None else getattr(stream, "name", None)))


def read(path: Union[str, Path]) -> dict[str, Any]:
    """What the TOML file at *path* holds.

    :raises OSError: If it cannot be opened.
    :raises NotUtf8Error: If it is not UTF-8 text.
    :raises TOMLDecodeError: If it is not TOML.
    """
    with open(path, "rb", opener=jsonfile.small) as f:
        return load(f, path)


def editable(text: str):
    """A TOML text as a :mod:`tomlkit` document, for an edit that keeps its comments.

    :raises ValueError: If it is not TOML, in the words of :func:`loads`: tomlkit's own say "Empty key" of a line that git's merge left.
    """
    import tomlkit

    try:
        return tomlkit.parse(text)
    except Exception as error:  # noqa: BLE001 - tomlkit's own errors have more than one base
        loads(text)
        raise ValueError(str(error)) from None


def parse_for_edit(path: Union[str, Path]):
    """The TOML file at *path* as a :mod:`tomlkit` document, for an edit that keeps its comments.

    :raises OSError: If it cannot be opened.
    :raises ValueError: If it is not TOML (or not UTF-8 text); the message names the file.
    """
    text = read_text(path)
    try:
        return editable(text)
    except ValueError as error:  # which names no file
        raise ValueError(f"{path} is not valid TOML: {error}") from None
