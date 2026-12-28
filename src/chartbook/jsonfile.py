"""Reading JSON that may be anyone's: a snapshot's record, a lockfile, a notebook, a claim's data.

Python's own reader raises two things that nobody expects of a file:

- ``RecursionError`` for lists nested tens of thousands deep. It is no
  ``ValueError``, so a command that reads each snapshot of a store ended in
  a traceback over one such record in it. It is a ``ValueError`` here, as
  any other JSON that cannot be read is.
- Nothing at all for half of a character (``"\\ud800"``), which no file, no
  hash and no terminal then takes. A record that ChartBook itself writes
  has none, so one that does is refused (:func:`record`).

Everything that reads JSON reads it through here
(``tests/test_source_rules.py``).
"""

from __future__ import annotations

import json
import re
from typing import Any

#: The escape of half of a character. Two make a whole one, so what was read is looked at before it is refused
_HALF = re.compile(r"\\u[dD][89a-fA-F]")


def loads(text) -> Any:
    """What a JSON text holds.

    :raises ValueError: If it is not JSON, or is nested deeper than Python reads.
    """
    try:
        return json.loads(text)
    except RecursionError:
        raise json.JSONDecodeError("Nested too deep to be read", "", 0) from None


def load(stream) -> Any:
    """What a JSON file open for reading holds (:func:`loads`)."""
    return loads(stream.read())


def record(text: str) -> Any:
    """What the JSON of a record holds: one that ChartBook wrote, whose names go into paths, hashes and messages.

    :raises ValueError: As :func:`loads`, and if a text in it is half of a character.
    """
    found = loads(text)
    if _HALF.search(text):
        try:
            json.dumps(found, ensure_ascii=False).encode("utf-8")
        except (UnicodeEncodeError, RecursionError):
            raise json.JSONDecodeError("A text in it holds half of a character", "", 0) from None
    return found
