"""The ``chartbook`` command: which ChartBook on this computer runs it.

ChartBook is used in two places. A project's own environment may have only
what reads pinned data, claims and tables: the client. The rest, which
runs, locks, snapshots and builds sites, is the tool, and one install of it
serves every project. Both answer to ``chartbook``, so whichever a shell
finds first starts here, and this module answers one question: which tool
should run this?

1. The one ``CHARTBOOK_TOOL`` names, by the path of its ``chartbook``
   command. A command that ChartBook started is brought back to the tool
   that started it this way.
2. This environment's own, where it has one (:func:`has_tool`).
3. One installed by uv, by pipx or by ChartBook, in the folders they use
   (:func:`tool_places`). These are fixed places, and not ``PATH``: there
   the first ``chartbook`` is often this very client, and telling a client
   from a tool would mean starting each one. None is started to look at it.
4. None: what to install is said.

A client hands every command over, and runs none of them in part, so that
the rule is one sentence.

**It never goes round in circles.** What is handed over to is told so
(:data:`HANDED_OVER_ENV_VAR`), and searches no further: it is the tool, or
the command stops with a message.

Only the standard library is imported here, and little of it, since this
runs at the start of every command.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import sys
from typing import Callable, Mapping, MutableMapping, Optional

#: The ``chartbook`` command of the tool to use: ``<environment>/bin/chartbook``,
#: or ``<environment>\\Scripts\\chartbook.exe`` on Windows.
TOOL_ENV_VAR = "CHARTBOOK_TOOL"

#: Set for the process a command is handed over to, and by nobody else: the
#: command that was started as the tool. It is taken out of the environment
#: as soon as it is read, so that no command that one starts sees it.
HANDED_OVER_ENV_VAR = "CHARTBOOK_HANDED_OVER"

#: The package that installs the tool, and so the name uv and pipx give its environment.
TOOL_PACKAGE = "chartbook-cli"

#: What to do on a computer with no tool.
INSTALL_IT = f"""\
Install it once, for every project:

    uv tool install {TOOL_PACKAGE}

Without uv:

    pipx install {TOOL_PACKAGE}
"""


class NoToolError(Exception):
    """Raised when there is no tool on this computer."""


class NotTheToolError(Exception):
    """Raised when what was named or found as the tool is not there, is not one, or does not start."""


def has_tool() -> bool:
    """Whether this environment has the tool, and not the client alone.

    While both are one package, that is whether two libraries that only the
    tool needs can be found. Neither is imported, which would slow every
    command.
    """
    from importlib.util import find_spec

    return all(find_spec(name) is not None for name in ("duckdb", "jinja2"))


# --- Where a tool may be -------------------------------------------------------


def _paths(platform: str):
    """How a platform writes its paths: said by name, so that Windows' places can be worked out, and tested, anywhere."""
    return ntpath if platform == "win32" else posixpath


def command_in(environment: str, platform: str = sys.platform) -> str:
    """The ``chartbook`` command of an environment."""
    if platform == "win32":
        return ntpath.join(environment, "Scripts", "chartbook.exe")
    return posixpath.join(environment, "bin", "chartbook")


def tool_places(environ: Mapping[str, str], home: str, platform: str = sys.platform) -> list[str]:
    """The environments a tool installed for every project may be in, in the order they are looked at.

    uv's folder of tools, then pipx's, then ChartBook's own. Where a
    variable moves one of them, only the folder it names is looked in, as
    uv and pipx do. Otherwise each default place either has had is: both
    go on using an older one where it is there.
    """
    paths = _paths(platform)
    data = environ.get("XDG_DATA_HOME", "")
    if not paths.isabs(data):
        data = paths.join(home, ".local", "share")  # as the XDG specification says of one that is not a full path
    support = paths.join(home, "Library", "Application Support")
    roaming = environ.get("APPDATA") or paths.join(home, "AppData", "Roaming")
    local = environ.get("LOCALAPPDATA") or paths.join(home, "AppData", "Local")

    if environ.get("UV_TOOL_DIR"):
        uv = [environ["UV_TOOL_DIR"]]
    elif platform == "win32":
        uv = [paths.join(roaming, "uv", "data", "tools"), paths.join(roaming, "uv", "tools")]
    else:
        uv = [paths.join(data, "uv", "tools")]
        if platform == "darwin":
            uv.insert(0, paths.join(support, "uv", "tools"))  # an earlier uv's, which it keeps to where it is there

    if environ.get("PIPX_HOME"):
        named = environ["PIPX_HOME"]
        pipx = [paths.join(home, named[2:]) if named[:2] in ("~/", "~\\") else named]
    else:
        pipx = [paths.join(home, ".local", "pipx")]
        if platform == "win32":
            pipx += [paths.join(home, "pipx"), paths.join(local, "pipx", "pipx"), paths.join(local, "pipx")]
        else:
            pipx.append(paths.join(support if platform == "darwin" else data, "pipx"))

    return [
        *(paths.join(folder, TOOL_PACKAGE) for folder in uv),
        *(paths.join(folder, "venvs", TOOL_PACKAGE) for folder in pipx),
        paths.join(home, ".chartbook", "tool"),
    ]


def find_tool(
    environ: Mapping[str, str], home: str, platform: str = sys.platform, is_file: Callable[[str], bool] = os.path.isfile
) -> Optional[str]:
    """The command of the first tool there is in :func:`tool_places`; None where there is none.

    This environment is passed over, should it be one of them: it is asked
    only once it is known to have no tool.
    """
    for environment in tool_places(environ, home, platform):
        command = command_in(environment, platform)
        if is_file(command) and not _same_folder(environment, sys.prefix):
            return command
    return None


def _same_folder(one: str, other: str) -> bool:
    """Whether two paths are one folder, by whatever links they are reached."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return os.path.normcase(os.path.abspath(one)) == os.path.normcase(os.path.abspath(other))


def _environment_of(command: str) -> str:
    """The environment a command belongs to: two folders up from the file itself, since uv and pipx link to it from ``~/.local/bin``."""
    return os.path.dirname(os.path.dirname(os.path.realpath(command)))


def _is_here(command: str) -> bool:
    """Whether a ``chartbook`` command is this environment's own.

    Told by the environment's folder (``sys.prefix``), and never by its
    Python: a virtual environment's is a link to the one it was made from,
    which many share.
    """
    return _same_folder(_environment_of(command), sys.prefix)


# --- Which one -----------------------------------------------------------------


def which_tool(environ: MutableMapping[str, str] = os.environ) -> Optional[str]:
    """The ``chartbook`` command to hand this one over to; None where this environment is to run it.

    :param environ: The environment variables, which
        :data:`HANDED_OVER_ENV_VAR` is taken out of.
    :raises NoToolError: If there is no tool on this computer.
    :raises NotTheToolError: If ``CHARTBOOK_TOOL`` names no tool, or this
        command was handed over to and has none.
    """
    handed_over = environ.pop(HANDED_OVER_ENV_VAR, "")
    named = environ.get(TOOL_ENV_VAR, "").strip()
    if handed_over:
        if has_tool():
            return None
        raise NotTheToolError(_not_a_tool_said(handed_over, bool(named)))
    if named:
        command = os.path.expanduser(named)
        if not os.path.isfile(command):
            raise NotTheToolError(
                f"{TOOL_ENV_VAR} names {named}, and there is no such file.\n"
                f"Set it to the chartbook command of the tool's environment, or unset it to have the tool looked for."
            )
        if not _is_here(command):
            return command
        if not has_tool():
            raise NotTheToolError(_not_a_tool_said(named, True))
        return None
    if has_tool():
        return None
    found = find_tool(environ, os.path.expanduser("~"))
    if found is None:
        raise NoToolError()
    return found


def _not_a_tool_said(command: str, named: bool) -> str:
    """What is said of a command that was to be the tool, and whose environment has only the client."""
    if named:
        return (
            f"{TOOL_ENV_VAR} names {command}, and its environment, {sys.prefix}, has no ChartBook tool, only the client.\n"
            f"Set it to the chartbook command of the tool's environment, or unset it to have the tool looked for."
        )
    return (
        f"The ChartBook tool at {command} is not whole: packages it needs are missing from {sys.prefix}.\n"
        f"Install it again, by what installed it:\n\n"
        f"    uv tool install --reinstall {TOOL_PACKAGE}\n\n"
        f"    pipx reinstall {TOOL_PACKAGE}"
    )


# --- Handing over --------------------------------------------------------------


def hand_over(command: str, arguments: list, platform: str = sys.platform) -> int:
    """Have a tool run the command, with these arguments, in this folder and with this terminal; its exit code.

    On Mac and Linux it takes the place of this process, and this does not
    return: signals, job control and the exit code are then its own. On
    Windows a process put in the place of another gives the prompt back at
    once, while it is still running, so it is started and waited for.

    :raises NotTheToolError: If it cannot be started.
    """
    environment = {**os.environ, HANDED_OVER_ENV_VAR: command}
    try:
        if platform == "win32":
            return _start_and_wait([command, *arguments], environment)
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.flush()
        os.execve(command, [command, *arguments], environment)
    except OSError as error:
        # A tool whose own Python is gone is one of these: the command is there, and what it is run by is not
        raise NotTheToolError(
            f"The ChartBook tool at {command} could not be started ({error.strerror or error}).\n"
            f"Install it again, by what installed it:\n\n"
            f"    uv tool install --reinstall {TOOL_PACKAGE}\n\n"
            f"    pipx reinstall {TOOL_PACKAGE}"
        ) from None
    raise AssertionError("os.execve returned")  # pragma: no cover - it replaces the process or raises


def _start_and_wait(command: list, environment: Mapping[str, str]) -> int:
    """Run a command to its end and give its exit code.

    Ctrl-C at a terminal reaches every process in it, so the tool gets its
    own, and decides what to do. This process only waits: left to itself,
    Python would stop waiting, and stop the tool a moment later. It is a
    handler that does nothing, and not one that ignores the signal, which
    the tool would inherit where processes inherit that.
    """
    import signal
    import subprocess

    before = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        code = subprocess.run(command, env=dict(environment)).returncode
    finally:
        signal.signal(signal.SIGINT, before if before is not None else signal.SIG_DFL)
    # Windows' codes for a process that was stopped are past what sys.exit takes there: the same 32 bits, signed
    return code - 2**32 if code > 2**31 - 1 else code


# --- The command ---------------------------------------------------------------


def _shown(folder: str) -> str:
    """A folder as a line shows it, with ``~`` for the user's own."""
    home = os.path.expanduser("~")
    inside = os.path.normcase(folder).startswith(os.path.normcase(os.path.join(home, "")))
    return "~" + folder[len(home):] if inside else folder


def _say_versions(command: Optional[str]) -> int:
    """Name the client and the tool it hands over to, a line each; the exit code.

    The tool is asked for its version, so that what is said is what would
    run, and one that does not start is found out here.

    :param command: The tool's command; None where there is none.
    """
    import subprocess

    from chartbook.__about__ import __version__

    try:
        sys.stdout.reconfigure(errors="replace")  # a folder's name the terminal has no letters for
    except (AttributeError, ValueError):
        pass
    print(f"chartbook {__version__} (client, in this project)", flush=True)
    if command is None:
        print(f"{TOOL_PACKAGE} (tool) is not on this computer. Install it once: uv tool install {TOOL_PACKAGE}")
        return 0
    try:
        asked = subprocess.run(
            [command, "--version"], env={**os.environ, HANDED_OVER_ENV_VAR: command},
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except OSError as error:
        raise NotTheToolError(f"The ChartBook tool at {command} could not be started ({error.strerror or error}).") from None
    words = asked.stdout.split()
    if asked.returncode or not words:
        raise NotTheToolError(asked.stderr.strip() or f"The ChartBook tool at {command} does not say its version.")
    print(f"{TOOL_PACKAGE} {words[-1]} (tool, {_shown(_environment_of(command))})")
    return 0


def _run_here() -> int:
    """Run the command in this process."""
    from chartbook.cli import main as command

    return command()


def main() -> int:
    """What ``chartbook`` runs."""
    arguments = sys.argv[1:]
    asks_version = arguments == ["--version"]
    try:
        try:
            command = which_tool()
        except NoToolError:
            if asks_version:
                return _say_versions(None)
            if arguments in ([], ["--help"]):
                # What there is to run can be read before there is a tool to run it
                try:
                    return _run_here()
                finally:
                    sys.stdout.flush()
                    sys.stderr.write(f"\nThese need the ChartBook tool, which isn't on this computer.\n{INSTALL_IT}")
            sys.stderr.write(f"This needs the ChartBook tool, which isn't on this computer.\n{INSTALL_IT}")
            return 1
        if command is None:
            return _run_here()
        if asks_version and not has_tool():
            return _say_versions(command)
        return hand_over(command, arguments)
    except NotTheToolError as error:
        sys.stderr.write(f"{error}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
