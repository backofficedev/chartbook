"""Reading JSON that something else wrote: a person, another tool, a sync that stopped half way.

:func:`json.loads` raises ``ValueError`` for what is no JSON, and every reader here says so in words, or passes over a note it can do without.
Two things got past them:

- JSON nested past what Python follows raises ``RecursionError``, which is no ``ValueError``: one such record in a store ended every command that
  reads the store in a traceback.
- A byte-order mark, which Windows PowerShell 5.1 begins a UTF-8 file with, was called no JSON.

So everything in ChartBook that reads JSON reads it through here, and ``tests/test_every_command_with_a_broken_file.py`` holds it to that.
"""

from __future__ import annotations

import json
from typing import Any, Union

#: What a text that is no JSON raises: a ``ValueError``.
JSONDecodeError = json.JSONDecodeError


def loads(text: Union[str, bytes, bytearray]) -> Any:
    """What a JSON text holds, a byte-order mark at its start read past.

    :raises JSONDecodeError: If it is no JSON, or is nested too deep to be read.
    :raises UnicodeDecodeError: If it is bytes that are no text.
    """
    if isinstance(text, str) and text.startswith("\ufeff"):
        text = text[1:]
    try:
        return json.loads(text)
    except RecursionError:
        shown = text if isinstance(text, str) else ""
        raise JSONDecodeError("Lists or tables nested too deep to be read", shown, 0) from None


def load(stream) -> Any:
    """What a JSON file opened for reading holds, as text or as bytes: :func:`loads`."""
    return loads(stream.read())
