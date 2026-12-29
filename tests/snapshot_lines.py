"""The lines ``chartbook snapshot`` and ``chartbook run --snapshot`` say when a snapshot is made, for the tests that look for them.

Since the store decides how it keeps a snapshot
(``docs_src/design/snapshots-and-increments.md``, "What you see"), the
second line says so, in one of two forms, with counts and a size that are
not the same from one test to the next::

    Snapshot made: acme/rates at 4f2a91c
      2 assets; 5 files, 23.0 MB
    To see it in your catalog:
      chartbook catalog open

    Snapshot made: acme/rates at 4f2a91c
      2 assets; 2 of 5 files new, 409.6 KB (the rest is in the one made 2026-11-16 09:15 UTC)
    In a pipeline that depends on it, move to it with:
      chartbook lock inputs --update

``tests/test_snapshot_decides.py`` holds each of them to the byte. What is
here tells a test whose subject is something else that a snapshot was said
to be made **in the form that test expects**: a caller names the form, the
numbers are taken by pattern, and every other character is exact. A first
snapshot of a pipeline is the complete form; one said to be an increment
would not pass for it. And the counts are ones that can be: one file is
"1 file" and never "1 files", a snapshot has at least one file, and the
files in an increment's own folder are fewer than all of its files.
"""

import re
from typing import Optional

#: The line that follows, whichever way the snapshot is kept, before the command alone on its own
PIN_UPDATE = "In a pipeline that depends on it, move to it with:"
#: And the one that follows a pipeline's first, on which nothing depends yet
SEE_IT = "To see it in your catalog:"

#: How many files a snapshot's record lists: at least one, and "1 file" for one
_FILES = r"(?P<files>1 file|(?:[2-9]|[1-9]\d+) files)"
#: How many of them an increment's own folder holds: fewer, which :func:`_is` sees to
_OWN = r"(?P<own>0|[1-9]\d*)"
_SIZE = r"(?:\d+ bytes|\d+\.\d (?:KB|MB|GB))"
_WHEN = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC"

#: A complete snapshot: a pipeline's first, one where every file differs, one asked for with ``--complete``
COMPLETE = "complete"
#: One kept as an increment on a complete snapshot
INCREMENT = "increment"
#: The first line, of any
FIRST = re.compile(r"Snapshot made: \S+ at [0-9a-f]{7}(, in store .+)?")
_ASSETS = r"  (?:1 asset|(?:0|[2-9]|[1-9]\d+) assets); "

#: The second line of each form
MADE = {
    COMPLETE: re.compile(rf"{_ASSETS}{_FILES}, {_SIZE}"),
    INCREMENT: re.compile(rf"{_ASSETS}{_OWN} of {_FILES} new, {_SIZE} \(the rest is in the one made {_WHEN}\)"),
}


def _is(pattern: "re.Pattern", line: str) -> bool:
    """Whether a line is of one form, with counts that can be: an increment's own files are fewer than all of its files."""
    found = pattern.fullmatch(line)
    if found is None:
        return False
    own = found.groupdict().get("own")
    return own is None or int(own) < int(found["files"].split()[0])


def _made(lines: list, form: str) -> list:
    return [number for number, line in enumerate(lines[:-1]) if FIRST.fullmatch(line) and _is(MADE[form], lines[number + 1])]


def made_at(lines: list, form: str) -> Optional[int]:
    """Where a command's lines say that a snapshot was made and kept in *form* (:data:`COMPLETE` or :data:`INCREMENT`): the index of the first of the two that say so, which :data:`PIN_UPDATE` or :data:`SEE_IT` and its command follow; None if they do not say so."""
    return next((number for number in _made(lines, form) if PIN_UPDATE in lines[number + 2:] or SEE_IT in lines[number + 2:]), None)


def said_made(output: str, form: str) -> bool:
    """Whether a command's output says that a snapshot was made and kept in *form*, and what to type next."""
    return made_at(output.splitlines(), form) is not None


def said_made_for_this_run(output: str, form: str) -> bool:
    """Whether a command's output says that a snapshot was made in *form*, as it does of one that the run made to pin."""
    return bool(_made(output.splitlines(), form))
