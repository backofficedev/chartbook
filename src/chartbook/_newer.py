"""The tool says, now and then, that there is a later ChartBook, and the line that upgrades it.

Only the tool, ``chartbook-cli``. Which ``chartbook`` a project's scripts
read their data with is the project's own choice, and nobody is told of a
later one: not by ``import chartbook``, and not by a client's command.

A command that ends well, at a terminal, does two things here, each at most
once in a day, and waits for neither:

1. It starts :func:`_ask`, a process of its own, which asks PyPI's index for
   the releases, writes the newest one that this Python can have in
   ChartBook's cache folder, and ends.
2. It says what an earlier one wrote there, where that is a later release
   than this: two lines on standard error (:func:`at_the_end`).

What is sent to PyPI is the version of ChartBook, as ``pip`` sends its own,
and nothing of the person, the project or the computer.

**Nothing here may be in anyone's way.** With no network, a home folder
that cannot be written, or a note that is damaged, nothing is said and no
command fails or takes longer. Where nobody is there to read it, or somebody
said no, nothing is asked either (:func:`_nobody_to_tell`).

This file is also the program that asks, started by its path and with only
the standard library and ``packaging`` around it: so it imports nothing of
ChartBook as it loads, and little else, since it is on the way of every
command.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Mapping, Optional

#: Either one, set to anything, and nothing is asked or said. The second is what npm's own tools and others go by.
OFF_ENV_VARS = ("CHARTBOOK_NO_UPDATE_CHECK", "NO_UPDATE_NOTIFIER")
#: Set for what runs in a build, or in the pages of another's snapshot: chartbook.run.RUN_DIR_ENV_VAR and
#: chartbook.resolve.BATCH_ENV_VAR (a test holds them together), which would take long to import from there
_IN_A_BUILD = ("CHARTBOOK_RUN_DIR", "CHARTBOOK_BATCH", "CHARTBOOK_UNTRUSTED_SOURCE")
#: Set for a Jupyter kernel, and so for `!chartbook ls` in a cell. That has a terminal, though what is said is kept in the notebook
_IN_A_NOTEBOOK = "JPY_PARENT_PID"
#: Set by a client for the tool whose version it asks (``chartbook._launcher._say_versions``): there is a terminal,
#: though the tool writes to the client
FOR_A_CLIENT_ENV_VAR = "CHARTBOOK_SAYS_VERSION_FOR_A_CLIENT"

#: PyPI's index of the tool, in the form of PEP 691
INDEX = "https://pypi.org/simple/chartbook-cli/"
#: Another index, for the tests of this alone
INDEX_ENV_VAR = "CHARTBOOK_TESTS_UPDATE_INDEX"

DAY = 24 * 60 * 60
#: How many seconds the index has to answer, and how many the process that asks may live, whatever it is waiting for
ANSWER_WITHIN, LIVE_FOR = 5, 10
#: More than any index of ChartBook's: the rest of one is not read
_MOST_BYTES = 10_000_000

#: Whether this command has ended with something else that nobody asked for (:func:`not_now`)
_said_enough = False


def not_now() -> None:
    """Keep the notice for a later command: this one says something else at its end that nobody asked for, and one is enough."""
    global _said_enough
    _said_enough = True


def at_the_end(arguments: list) -> None:
    """After a command that ended well: say a later ChartBook, and have the index asked, each where it is time to.

    ``chartbook --version`` says it whenever there is one, since versions
    are what was asked for, and has nothing asked.

    :param arguments: The command's, without the program's name.
    """
    try:
        if _nobody_to_tell(arguments, os.environ) or not _is_a_release():
            return
        folder = _folder()
        asked_for = arguments == ["--version"]
        try:
            if asked_for or not _said_enough:
                _say(folder, asked_for)
        except Exception:  # noqa: BLE001 - a note that cannot be read says nothing, and is to be written again
            pass
        if not asked_for and _is_the_first(folder, "asked"):
            _start_asking(folder)
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - the command has done what it was asked for
        pass


def _nobody_to_tell(arguments: list, environ: Mapping[str, str]) -> bool:
    """Whether nobody is there to read a notice, or somebody said that they want none."""
    if any(environ.get(name) for name in (*OFF_ENV_VARS, *_IN_A_BUILD, _IN_A_NOTEBOOK, "_CHARTBOOK_COMPLETE")):
        return True
    if environ.get("CI", "").strip().lower() not in ("", "0", "false", "no", "off"):  # as chartbook.config.in_ci
        return True
    if any(one == "--json" or one.startswith("--json=") for one in arguments):
        return True
    if arguments == ["--version"] and environ.get(FOR_A_CLIENT_ENV_VAR):
        return False
    return not at_a_terminal()


def at_a_terminal() -> bool:
    """Whether what this command writes, and what it says, are both read by a person."""
    try:
        return sys.stdout.isatty() and sys.stderr.isatty()
    except (AttributeError, ValueError, OSError):  # closed, or never there
        return False


def _is_a_release() -> bool:
    """Whether this environment has the tool, from a package index, and keeps it.

    One from a folder, a file or a repository, as somebody who works on
    ChartBook has it, has a ``direct_url.json``, and an editable one is not
    in the environment at all. ``uvx`` takes the newest by itself.
    """
    from importlib.util import find_spec

    from chartbook.__about__ import __version__

    tool = find_spec("chartbook_cli")
    if tool is None or not tool.origin:
        return False
    noted = os.path.join(os.path.dirname(os.path.dirname(tool.origin)), f"chartbook_cli-{__version__}.dist-info")
    if not os.path.isdir(noted) or os.path.exists(os.path.join(noted, "direct_url.json")):
        return False
    from chartbook._installs import is_a_tool
    from chartbook._surroundings import _made_for_the_command

    return is_a_tool() or not _made_for_the_command()


# --- The notes ------------------------------------------------------------------


def _folder() -> str:
    """Where the notes are: ``tool-updates`` in ChartBook's cache folder, wherever the settings have that."""
    import warnings

    from chartbook.config import get_cache_path

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # a fault in the settings is for a command that uses them to say
        return os.path.join(get_cache_path(), "tool-updates")


def _of_this_python(what: str) -> str:
    """A note's name. What is newest for one Python may be nothing that another can have."""
    return f"{what}-py{sys.version_info[0]}{sys.version_info[1]}"


def _is_the_first(folder: str, what: str, now: Optional[float] = None) -> bool:
    """Whether this is the first command in 24 hours to do *what*; it is then noted, and no other is.

    The note is an empty file with the number of the day in its name, that
    only one of two commands at once can make. One whose time is still to
    come, by a clock that was wrong, counts for nothing past an hour, which
    a server's clock may differ by.

    :raises OSError: Where it cannot be noted: what could be done once would then be done at every command.
    """
    now = time.time() if now is None else now
    os.makedirs(folder, exist_ok=True)
    begins, old = _of_this_python(what) + "-", []
    for name in os.listdir(folder):
        if name.startswith(begins):
            path = os.path.join(folder, name)
            if -3600 <= now - os.stat(path).st_mtime < DAY:
                return False
            old.append(path)
    for path in old:
        os.unlink(path)
    path = os.path.join(folder, f"{begins}{int(now // DAY)}")
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
    except FileExistsError:
        return False
    os.utime(path, (now, now))
    return True


def _newest_noted(folder: str) -> str:
    """The newest release, as the last answer had it.

    :raises Exception: Whatever is wrong with a note that is damaged, or somebody's joke: what it holds is printed.
    """
    import re

    from chartbook import jsonfile

    with open(os.path.join(folder, _of_this_python("newest") + ".json"), "rb") as file:
        newest = jsonfile.loads(file.read(1000))["newest"]
    if not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,9}){0,4}(\.post[0-9]{1,9})?", newest):
        raise ValueError(newest)
    return newest


# --- What is said ---------------------------------------------------------------


def _say(folder: str, asked_for: bool) -> None:
    """Say the newest release on standard error, where it is later than this one and was not said today."""
    from chartbook.__about__ import __version__

    try:
        newest = _newest_noted(folder)
    except FileNotFoundError:
        return
    if newest == __version__:
        return
    from packaging.version import Version

    if Version(newest) <= Version(__version__):
        return
    try:
        first = _is_the_first(folder, "said")
    except OSError:
        first = False  # it could not be noted that it was said, and so would be at every command
    if not first and not asked_for:
        return
    import click

    from chartbook._installs import install_line

    line = click.style(install_line(upgrade=True, to=newest), fg="cyan")
    plain = os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb"
    sys.stdout.flush()
    above = "" if asked_for else "\n"
    click.echo(f"{above}ChartBook {newest} is available (you have {__version__})\nUpgrade: {line}", err=True, color=False if plain else None)


# --- What asks --------------------------------------------------------------------


def _start_asking(folder: str) -> None:
    """Start the process that asks, and leave it: it has no terminal, no pipe and no folder of the person's."""
    import subprocess
    from importlib.util import find_spec

    from chartbook.__about__ import __version__

    # On Windows with a console that is not shown, which the Python of a virtual environment hands on to the one
    # it starts. With none at all, that one would open a window
    apart = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
    index = os.environ.get(INDEX_ENV_VAR) or INDEX
    note = os.path.join(folder, _of_this_python("newest") + ".json")
    # Where this Python finds packaging, which may be a folder of the user's own (`pip install --user`): -I leaves that out
    packages = os.path.dirname(next(iter(find_spec("packaging").submodule_search_locations)))
    asking = subprocess.Popen(
        [sys.executable, "-I", os.path.abspath(__file__), packages, index, note, __version__],
        cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **apart,
    )
    asking.returncode = 0  # nobody waits for it, and Python is not to say so. This process ends now, and the system sees to the other


def _ask(index: str, note: str, version: str) -> None:
    """Ask an index for the tool's releases, and note the newest that this Python can have.

    :param version: This ChartBook's, which is all that the index is told.
    """
    import json
    import threading
    import urllib.request

    # The limit of urlopen is one for each thing it waits for, and there is none for the name of a host
    limit = threading.Timer(LIVE_FOR, os._exit, [1])
    limit.daemon = True
    limit.start()
    asked = urllib.request.Request(index, headers={"User-Agent": f"chartbook/{version}", "Accept": "application/vnd.pypi.simple.v1+json"})
    with urllib.request.urlopen(asked, timeout=ANSWER_WITHIN, context=_certificates(index)) as answer:
        newest = newest_of(json.loads(answer.read(_MOST_BYTES)), "{}.{}.{}".format(*sys.version_info))
    if newest is None:
        return
    # Written whole or not at all: a command may read it at any moment
    beside = f"{note}.{os.getpid()}"
    try:
        with open(beside, "w", encoding="utf-8", newline="\n") as file:
            json.dump({"newest": newest}, file)
        os.replace(beside, note)
    except OSError:
        if os.path.exists(beside):
            os.unlink(beside)


def _certificates(index: str):
    """What the index's certificate is checked with: the system's own where this Python was given none, as python.org's for macOS."""
    import ssl

    if not index.startswith("https:"):
        return None
    context = ssl.create_default_context()
    if not context.get_ca_certs() and not os.environ.get("SSL_CERT_FILE") and os.path.isfile("/etc/ssl/cert.pem"):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


def newest_of(index: dict, python: str) -> Optional[str]:
    """The newest release in an index (PEP 691) that a Python can have: a final one, not withdrawn, with a file for it; None where there is none.

    :param python: The Python's version, ``3.12.4``.
    """
    from packaging.specifiers import SpecifierSet
    from packaging.utils import parse_sdist_filename, parse_wheel_filename

    found = []
    for file in index["files"]:
        try:
            name = file["filename"]
            version = (parse_wheel_filename if name.endswith(".whl") else parse_sdist_filename)(name)[1]
            if not version.is_prerelease and not file.get("yanked") and SpecifierSet(file.get("requires-python") or "").contains(python):
                found.append(version)
        except Exception:  # noqa: BLE001 - one file with a name of no form known here hides none of the others
            continue
    return str(max(found)) if found else None


if __name__ == "__main__":
    try:
        sys.path.append(sys.argv[1])
        _ask(*sys.argv[2:])
    except Exception:  # noqa: BLE001 - it is asked again tomorrow, and nobody is there to be told
        sys.exit(1)
